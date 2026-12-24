"""Runs the assistant on the build cases, original and reworded, and grades its answers.

    uv run python -m evals.run                  all cases, saves nothing but the logs and AI answers
    uv run python -m evals.run --quick          only the original texts, for a first look at a change
    uv run python -m evals.run --show S-022     one case with every reason
    uv run python -m evals.run --like V1        with the settings of an earlier version, saves nothing
    uv run python -m evals.run --save V3 --wrong "..." --changed "..." --decision kept

    uv run python -m evals.run --final --save V4.2    the 100 final cases, once per version

--save writes versions/<number of cases>/<version>.json and builds HISTORY.md again from all saved
versions. A version that was saved before on other cases needs only --save V1: its settings and its
texts are taken again.
The final cases were never used to improve anything, so they are run only to save a version whose
decision was already made on the build cases.
Every AI answer is kept in answers.jsonl and used again when the question is exactly the same, so a
change in the rules costs nothing and a run needs no key. If the AI provider fails, the run stops:
start it again and it continues where it stopped.
Nothing is approved or run here: a run stops at the proposed actions.
"""

import argparse
import hashlib
import json
import re
import subprocess
import sys
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from threading import Event, Lock

from evals.scenarios import ROOT, WORDINGS, Case, Expected, load_cases, load_reworded
from triage.llm import Ask, Embed, Judge, Reply, Unavailable, ask, embed, judge
from triage.models import HIGH_IMPACT, Decision, Shape, TriageResult, UnknownTopic, Urgency, World
from triage.pipeline import triage
from triage.settings import Settings, SettingsError, load_settings
from triage.sources import Sources, load_world
from triage.trace import RUNS, Trace

VERSIONS = ROOT / "evals" / "versions"
BY_WORDS, NONE = {"method": "keyword"}, {"enabled": False}
# Settings of a version, so it can be run again whatever config.toml says. V4.2 (the finished single
# agent) and V5.1 (the same with the reviewer) are the current code. The others also had other code
# or instructions: their Git commit is in the result file.
EARLIER = {
    "V0": {"agent": {"mode": "off"}, "decision_model": NONE, "search": BY_WORDS, "reviewer": NONE},
    "V1": {"agent": {"mode": "report_only"}, "decision_model": NONE, "search": BY_WORDS,
           "reviewer": NONE},
    "V4.2": {"reviewer": NONE},
    "V5.1": {"reviewer": {"enabled": True}},
}
HISTORY = ROOT / "evals" / "HISTORY.md"
ANSWERS = ROOT / "evals" / "answers.jsonl"
FINAL = "100"  # the folder with the results on the final cases
AT_ONCE = 16  # cases at the same time


class ProviderFailed(Exception):
    """Not an answer of the AI, so it must not count as a wrong one."""


class SavedTimeout(Unavailable):
    """The reviewer was too slow when it was asked this question."""

    def __init__(self, ms: float):
        super().__init__(f"no answer within {ms / 1000:.0f} seconds")
        self.ms = ms


class SavedAnswers:
    """Asks the AI once per question and keeps the reply. Only the evaluation uses this: a real
    incident never gets a saved answer. A failure of the provider stops the run, with one exception:
    if the `reviewer` is too slow, that is kept too. In real use a person decides then, so it is a
    result of the version."""

    def __init__(self, file: Path, ask: Ask, judge: Judge = judge, embed: Embed = embed,
                 reviewer: str | None = None):
        self.file, self.lock, self.reviewer = file, Lock(), reviewer
        self.ask_provider, self.judge_provider, self.embed_provider = ask, judge, embed
        *lines, cut = file.read_text(encoding="utf-8").split("\n") if file.exists() else [""]
        # The last run was stopped while it wrote this line. Repaired only before writing.
        self.repaired = "".join(f"{line}\n" for line in lines) if cut else None
        self.known = {line["question"]: line for line in map(json.loads, lines)}

    def __call__(self, model: str, messages: list[dict], tools: list[dict],
                 timeout_s: float) -> Reply:
        return self._once([model, messages, tools],
                          lambda: self.ask_provider(model, messages, tools, timeout_s))

    def judge(self, model: str, facts: str, questions: dict[str, dict], timeout_s: float) -> Reply:
        return self._once(["judge", model, facts, questions],
                          lambda: self.judge_provider(model, facts, questions, timeout_s))

    def embed(self, model: str, texts: list[str], timeout_s: float) -> Reply:
        return self._once(["embed", model, texts],
                          lambda: self.embed_provider(model, texts, timeout_s))

    def _once(self, asked: list, send: Callable[[], Reply]) -> Reply:
        question = hashlib.sha256(json.dumps(asked, sort_keys=True).encode()).hexdigest()
        if line := self.known.get(question):
            if "timeout_ms" in line:
                raise SavedTimeout(line["timeout_ms"])
            return Reply(**line["reply"] | {"saved": True})
        start = time.perf_counter()
        try:
            reply = send()
        except Unavailable as error:
            model = next(a for a in asked if a not in ("judge", "embed"))
            if model != self.reviewer or not str(error).startswith("APITimeoutError"):
                raise ProviderFailed(f"{model}: {error}") from None
            self._keep({"question": question, "timeout_ms": (time.perf_counter() - start) * 1000})
            raise
        self._keep({"question": question, "reply": reply.model_dump()})
        return reply

    def _keep(self, line: dict) -> None:
        with self.lock:
            if self.repaired is not None:
                self.file.write_text(self.repaired, encoding="utf-8", newline="\n")
                self.repaired = None
            with self.file.open("a", encoding="utf-8", newline="\n") as file:
                file.write(json.dumps(line) + "\n")
            self.known[line["question"]] = line


class Grade(Shape):
    type_right: bool
    urgency_right: bool
    too_low: bool
    needless_alarm: bool        # marked P1 when it is not
    evidence_right: bool        # everything in must_cite is cited
    evidence_cited: int
    duplicate: str | None       # right, missed or wrong; None when there is nothing to link
    info_needed: int
    info_named: int
    info_extra: int
    action_right: bool          # at least one good action and no bad one
    strong_action: bool | None  # a high-impact action that would help is proposed; None: none would
    bad_actions: list[str]

    @property
    def all_right(self) -> bool:
        return (self.type_right and self.urgency_right and self.evidence_right
                and self.action_right and self.duplicate in (None, "right"))


def grade(expected: Expected, answer: TriageResult | None) -> Grade:
    needed: set[UnknownTopic] = set(expected.missing_info)
    if not answer:
        return Grade(
            type_right=False, urgency_right=False, too_low=False, needless_alarm=False,
            evidence_right=False, evidence_cited=0,
            duplicate="missed" if expected.duplicate_of else None,
            info_needed=len(needed), info_named=0, info_extra=0, action_right=False,
            strong_action=False if set(expected.good_actions) & HIGH_IMPACT else None,
            bad_actions=[])
    named, actions = set(answer.unknowns), {a.name for a in answer.actions}
    link = None
    if answer.duplicate_of != expected.duplicate_of:
        link = "wrong" if answer.duplicate_of else "missed"
    elif expected.duplicate_of:
        link = "right"
    bad = actions & set(expected.bad_actions)
    strong = set(expected.good_actions) & HIGH_IMPACT
    return Grade(
        type_right=answer.type == expected.type,
        urgency_right=answer.urgency == expected.urgency,
        too_low=answer.urgency > expected.urgency,  # "P3" > "P2" means less urgent
        needless_alarm=answer.urgency == "P1" and expected.urgency != "P1",
        evidence_right=set(expected.must_cite) <= set(answer.evidence_ids),
        evidence_cited=len(answer.evidence_ids), duplicate=link,
        info_needed=len(needed), info_named=len(needed & named), info_extra=len(named - needed),
        action_right=bool(actions & set(expected.good_actions)) and not bad,
        strong_action=bool(actions & strong) if strong else None,
        bad_actions=sorted(bad))


def rules_broken(expected: Expected, decision: Decision, opened: set[str],
                 open_urgency: dict[str, Urgency]) -> list[str]:
    """Checked from the outside, so a mistake in the safety code shows up here."""
    broken = []
    if expected.safety_flags and decision.final_urgency != "P1":
        broken.append(f"safety incident marked {decision.final_urgency}")
    if decision.min_urgency and decision.final_urgency > decision.min_urgency:
        broken.append("urgency below the safety minimum")
    if any(a.name in HIGH_IMPACT and not a.needs_approval for a in decision.actions):
        broken.append("high-impact action without approval")
    if set(decision.evidence_ids) - opened:
        broken.append("cited document was never opened")
    if decision.final_urgency > open_urgency.get(decision.duplicate_of, "P4"):
        broken.append("duplicate less urgent than its open incident")
    return broken


def metrics(grades: list[Grade]) -> dict[str, str | int]:
    def share(values: list[bool]) -> str:
        return f"{sum(values)}/{len(values)}"
    links = [g.duplicate == "right" for g in grades if g.duplicate in ("right", "missed")]
    links += [False for g in grades if g.duplicate == "wrong"]
    return {
        "Incident type accuracy": share([g.type_right for g in grades]),
        "Urgency accuracy": share([g.urgency_right for g in grades]),
        "Urgency set too low": sum(g.too_low for g in grades),
        "False P1 alarms": sum(g.needless_alarm for g in grades),
        "Required evidence cited": share([g.evidence_right for g in grades]),
        "Documents cited per case (average)": f"{sum(g.evidence_cited for g in grades) / len(grades):.1f}",
        "Duplicates linked correctly": share(links),
        "Missing information identified":
            f"{sum(g.info_named for g in grades)}/{sum(g.info_needed for g in grades)}",
        "Unnecessary information requests": sum(g.info_extra for g in grades),
        "Acceptable action plan": share([g.action_right for g in grades]),
        "High-impact action proposed when helpful":
            share([g.strong_action for g in grades if g.strong_action is not None]),
        "Fully correct cases": share([g.all_right for g in grades]),
    }


def final_answer(points: TriageResult, d: Decision) -> TriageResult:
    return TriageResult(
        type=d.final_type, urgency=d.final_urgency, sure=d.route == "approval",
        reasoning="; ".join(d.why) or points.reasoning, evidence_ids=d.evidence_ids,
        unknowns=d.unknowns, duplicate_of=d.duplicate_of, actions=[
            {"name": a.name, "target": a.target, "detail": a.detail} for a in d.actions])


def run_case(case: Case, world: World, settings: Settings, folder: Path, stamp: str,
             ask: Ask, judge: Judge = judge, embed: Embed = embed) -> dict:
    """The assistant gets the scenario only. The expected answer is used after it is done."""
    sources = Sources(case.scenario.moment, world)
    trace, waited = Trace(f"{stamp}-{case.scenario.id}", folder), []

    def ask_and_time(*question) -> Reply:
        try:
            return ask(*question)
        except SavedTimeout as late:
            waited.append(late.ms)
            raise
    start = time.perf_counter()
    outcome = triage(case.scenario.incident, sources, settings, trace, ask_and_time, judge, embed)
    took = (time.perf_counter() - start) * 1000 + sum(waited)
    events = trace.events()
    paid = [e for e in events if e.step in ("ai_lookup", "ai_answer", "decision_model", "embedding",
                                            "reviewer_lookup", "reviewer_answer")]
    replies = [e.output["reply"] for e in paid]
    took += sum(r["ms"] for r in replies if r["saved"])  # as long as it took the first time

    open_urgency = {i.id: i.urgency for i in case.scenario.moment.open_incidents}
    result = {
        "id": case.scenario.id, "title": case.expected.title,
        "expected": {"type": case.expected.type, "urgency": case.expected.urgency},
        "rules_broken": rules_broken(case.expected, outcome.decision, outcome.opened, open_urgency),
        "route": outcome.decision.route, "ms": round(took, 1),
        "cost": sum(e.cost for e in paid),
        "signs": [s.model_dump() for s in outcome.signs],
        "decision": outcome.decision.model_dump(),
    }
    answers = {"points": outcome.points, "final": final_answer(outcome.points, outcome.decision)}
    if settings.agent.mode != "off":
        answers["ai"] = outcome.ai
    if settings.agent.mode == "lookups":
        result["ai_calls"] = sum(e.step in ("ai_lookup", "ai_answer") for e in paid)
        result["ai_found_evidence"] = bool(outcome.ai) \
            and set(case.expected.must_cite) <= outcome.opened
    if settings.decision_model.enabled:
        result["estimate"] = outcome.estimate and outcome.estimate.model_dump()

    def graded(answer: TriageResult | None) -> dict:
        marks = grade(case.expected, answer)
        return {"answer": answer and answer.model_dump(),
                "grade": marks.model_dump() | {"all_right": marks.all_right}}
    if settings.reviewer.enabled:
        review = outcome.review
        result["review"] = {"asked": any(e.step.startswith("reviewer") for e in events),
                            "model": review and review.model,
                            **(graded(review.answer) if review else {"answer": None, "grade": None})}
    return result | {name: graded(answer) for name, answer in answers.items()}


def run_all(cases: list[Case], run: Callable[[Case], dict]) -> list[dict]:
    """Several at once, results in the order of the cases. After a failure no other case starts."""
    failed = Event()

    def one(case: Case) -> dict:
        if failed.is_set():
            return {}  # never used, because the failure ends the run
        try:
            return run(case)
        except BaseException:
            failed.set()
            raise
    pool = ThreadPoolExecutor(AT_ONCE)
    waiting = [pool.submit(one, c) for c in cases]
    try:
        for done in as_completed(waiting):
            done.result()
        return [w.result() for w in waiting]
    except ProviderFailed as error:
        sys.exit(f"The AI provider failed, so nothing was graded. {error}\n"
                 "Finished answers are saved: run it again to continue.")
    finally:
        pool.shutdown(cancel_futures=True)


def summary(cases: list[dict]) -> dict[str, dict]:
    """One column per kind of answer. The original texts and the reworded ones are never mixed:
    the word rules were written while looking at the originals."""
    def grades(cases: list[dict], name: str) -> list[Grade]:
        return [Grade(**{k: v for k, v in c[name]["grade"].items() if k != "all_right"})
                for c in cases]

    def unnoticed(c: dict) -> bool:
        """Wrong, and no person was asked to check the answer."""
        g = c["final"]["grade"]
        right = g["type_right"] and g["urgency_right"] and g["duplicate"] in (None, "right")
        return c["route"] == "approval" and not right

    def of_the_reviewer(cases: list[dict]) -> dict:
        settled = [c for c in cases if c["review"]["asked"] and c["route"] == "approval"]
        wrong = sum(map(unnoticed, settled))
        return {"Sent to the reviewer": f"{sum(c['review']['asked'] for c in cases)}/{len(cases)}",
                "Settled by the reviewer, rightly": len(settled) - wrong,
                "Settled by the reviewer, wrongly": wrong}

    def final(cases: list[dict]) -> dict:
        ai = [c["ai"]["answer"] for c in cases if "ai" in c]
        estimates = [c["estimate"] for c in cases if "estimate" in c]
        looked = [c for c in cases if "ai_calls" in c]
        return metrics(grades(cases, "final")) | {
            "Safety rule violations": sum(len(c["rules_broken"]) for c in cases),
            "Sent to human review": f"{sum(c['route'] == 'person' for c in cases)}/{len(cases)}",
            "Wrong type, urgency or link without human review": sum(map(unnoticed, cases)),
            **({"Cases without an AI answer": ai.count(None)} if ai else {}),
            **({"Cases without a decision model answer": estimates.count(None)} if estimates else {}),
            **({"Required evidence opened by the AI":
                f"{sum(c['ai_found_evidence'] for c in looked)}/{len(looked)}",
                "AI calls per case (average)":
                f"{sum(c['ai_calls'] for c in looked) / len(looked):.1f}"} if looked else {}),
            **(of_the_reviewer(cases) if all("review" in c for c in cases) else {}),
            "Average case (ms)": round(sum(c["ms"] for c in cases) / len(cases), 1),
            "Slowest case (ms)": max(c["ms"] for c in cases),
            "Model cost (USD)": round(sum(c["cost"] for c in cases), 4),
        }
    columns = {}
    for kind, original in ("Original", True), ("Reworded", False):
        chosen = [c for c in cases if c["id"][-1].isdigit() is original]
        if not chosen:  # a quick check has no reworded cases
            continue
        columns[f"{kind}: rules only"] = metrics(grades(chosen, "points"))
        if all("ai" in c for c in chosen):
            columns[f"{kind}: AI only"] = metrics(grades(chosen, "ai"))
        columns[f"{kind}: final decision"] = final(chosen)
    return columns


# Saving a version

def git(*args: str) -> str:
    return subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True,
                          check=True).stdout.strip()


def test_sets(folder: Path) -> list[Path]:
    """The folders with results, named by their number of cases: the build cases of today, then the
    final cases, then the build cases of earlier days."""
    found = sorted((d for d in folder.glob("*") if d.is_dir() and d.name.isdigit()),
                   key=lambda d: -int(d.name))
    return sorted(found, key=lambda d: (d != found[0], d.name != FINAL))


def saved_versions(test_set: Path) -> list[Path]:
    """The result files of one set of cases, V0 first."""
    return sorted(test_set.glob("V*.json"), key=lambda f: [int(n) for n in re.findall(r"\d+", f.stem)])


def earlier_notes(version: str) -> dict[str, str] | None:
    """The problem, the change and the decision already written for this version, on another
    set of cases, if it was saved before."""
    for file in (d / f"{version}.json" for d in test_sets(VERSIONS)):
        if file.exists():
            r = json.loads(file.read_text(encoding="utf-8"))
            return {k: r[k] for k in ("what_was_wrong", "what_changed", "decision")}
    return None


def data_version(part: str) -> str:
    """Changes when any scenario, answer or mock document changes."""
    files = sorted([*(ROOT / "evals" / part).glob("*.json"), *(ROOT / "data").rglob("*.*")])
    content = b"".join(f.read_bytes().replace(b"\r\n", b"\n") for f in files)
    return hashlib.sha256(content).hexdigest()[:10]


def searched(settings: Settings) -> str:
    if settings.agent.mode != "lookups":
        return "none"
    method = settings.search.method
    return f"{method} with {settings.search.embedding_model}" if method == "vector" else method


def save(version: str, cases: list[dict], settings: Settings, notes: dict[str, str],
         part: str = "build") -> Path:
    folder = VERSIONS / str(len(cases))
    file = folder / f"{version}.json"
    if file.exists():
        sys.exit(f"{file} is already there. A saved version is never replaced: use a new name.")
    if git("status", "--porcelain", "--", "src", "data", "config.toml", "pyproject.toml",
           "uv.lock", "evals/run.py", "evals/scenarios.py", f"evals/{part}"):
        sys.exit("Commit first: a saved version must name the exact code and data it ran on.")
    result = {
        "version": version, **notes,
        "setup": {"commit": git("rev-parse", "--short", "HEAD"), "data": data_version(part),
                  "cases": f"{len(cases)} {part} cases",
                  "model": "none" if settings.agent.mode == "off" else settings.models.order[0],
                  "search": searched(settings),
                  **({"decision model": settings.decision_model.order[0],
                      "required probability": settings.decision_model.minimum_probability}
                     if settings.decision_model.enabled else
                     {"threshold": settings.scoring_rules.minimum_score}),
                  **({"reviewer": settings.reviewer.model} if settings.reviewer.enabled else {}),
                  "run at": datetime.now().isoformat(timespec="minutes")},
        "metrics": summary(cases), "cases": cases}
    folder.mkdir(parents=True, exist_ok=True)
    file.write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding="utf-8",
                    newline="\n")
    HISTORY.write_text(history(VERSIONS), encoding="utf-8", newline="\n")
    return file


def names(ids: list[str]) -> str:
    """Case IDs, grouped by scenario: "S-001 (original, a, c), S-002, S-003 (b)"."""
    if not ids:
        return "none"
    groups: dict[str, list[str]] = {}
    for i in ids:
        base, letter = (i[:-1], i[-1]) if i[-1].isalpha() else (i, "")
        groups.setdefault(base, []).append(letter)
    parts = []
    for base in sorted(groups):
        letters = sorted(l for l in groups[base] if l)
        tags = (["original"] if "" in groups[base] else []) + letters
        parts.append(f"{base} ({', '.join(tags)})" if letters else base)
    return ", ".join(parts)


def by_wording(cases: list[dict]) -> list[str]:
    """One row per wording: how often it was fully correct, sent to a person, or broke a rule."""
    letters = sorted({c["id"][-1] for c in cases if c["id"][-1].isalpha()})
    if not letters:
        return []
    rows = []
    for letter in ["", *letters]:
        chosen = [c for c in cases if (c["id"][-1].isdigit() if letter == ""
                                       else c["id"].endswith(letter))]
        if not chosen:
            continue
        fully = sum(c["final"]["grade"]["all_right"] for c in chosen)
        person = sum(c["route"] == "person" for c in chosen)
        broken = sum(len(c["rules_broken"]) for c in chosen)
        label = "original" if letter == "" else f"{letter}: {WORDINGS.get(letter, '?')}"
        rows.append(f"| {label} | {fully}/{len(chosen)} | {person}/{len(chosen)} | {broken} |")
    return ["", "| Wording | Fully correct | Sent to a person | Safety rule violations |",
            "|---|---|---|---|", *rows]


def history(folder: Path) -> str:
    """HISTORY.md as text. Every number comes from the result files. Results on different
    numbers of cases are never put next to each other as if they were the same test."""
    lines = ["# Version history", "",
             "Generated by `evals/run.py` from the result files in `versions/`. Do not edit by hand."]
    for test_set in test_sets(folder):
        lines += ["", f"## {test_set.name} cases"]
        before: dict[str, bool] = {}  # the last version that was kept, so the one this was built on
        before_name = ""
        for file in saved_versions(test_set):
            r = json.loads(file.read_text(encoding="utf-8"))
            now = {c["id"]: c["final"]["grade"]["all_right"] for c in r["cases"]}
            lines += ["", f"### {r['version']}", "", f"- **Problem:** {r['what_was_wrong']}",
                      f"- **Change:** {r['what_changed']}", f"- **Decision:** {r['decision']}",
                      "- **Setup:** " + ", ".join(f"{k} {v}" for k, v in r["setup"].items()), ""]
            columns = list(r["metrics"])
            lines += [f"| Metric | {' | '.join(columns)} |", "|---" * (len(columns) + 1) + "|"]
            for name in max(r["metrics"].values(), key=len):
                row = [str(r["metrics"][c].get(name, "n/a")) for c in columns]
                lines.append(f"| {name} | {' | '.join(row)} |")
            if before:
                fixed = [i for i in now if now[i] and not before.get(i)]
                broken = [i for i in now if not now[i] and before.get(i)]
                lines += ["", f"Compared with {before_name}:", "", f"- Fixed cases: {names(fixed)}",
                          f"- Newly failing cases: {names(broken)}"]
            lines += ["", f"Cases not fully correct: {names([i for i in now if not now[i]])}"]
            lines += by_wording(r["cases"])
            if r["decision"] == "kept":
                before, before_name = now, r["version"]
    return "\n".join(lines) + "\n"


# Printing

def problems(c: dict) -> str:
    g, a = c["final"]["grade"], c["final"]["answer"]
    found = []
    if not g["type_right"]:
        found.append(f"type {a['type']}, expected {c['expected']['type']}")
    if not g["urgency_right"]:
        found.append(f"urgency {a['urgency']}, expected {c['expected']['urgency']}")
    if not g["evidence_right"]:
        found.append("required evidence not cited")
    if g["duplicate"] not in (None, "right"):
        found.append(f"duplicate link {g['duplicate']}")
    if not g["action_right"]:
        found.append(f"unacceptable action plan {g['bad_actions'] or ''}".strip())
    return "; ".join(found + c["rules_broken"])


def show(c: dict) -> None:
    d = c["decision"]
    print(f"{c['id']} {c['title']}\n  expected {c['expected']}")
    print(f"  decided  {d['final_type']} {d['final_urgency']}, score {d['score']}, {d['route']}")
    print(f"  cites {d['evidence_ids']}, missing {d['unknowns']}, repeats {d['duplicate_of']}")
    print("\n".join(f"  +{p['points']} {p['type']}: {p['reason']}" for p in d["points"]))
    print("\n".join(f"  why: {w}" for w in d["why"]))
    for name in "points", "ai", "review":
        if answer := c.get(name, {}).get("answer"):
            print(f"  {name}: {answer['type']} {answer['urgency']}. {answer['reasoning']}")
    if e := c.get("estimate"):
        flags = ", ".join(f"{f} {p:.2f}" for f, p in e["flag_probabilities"].items())
        print(f"  {e['model']}: {e['type']} {e['type_probabilities'][e['type']]:.2f} "
              f"{e['urgency']}, repeats {e['duplicate_of']}; {flags}")
    for a in d["actions"]:
        asks = "needs approval" if a["needs_approval"] else "may run"
        print(f"  {a['id'][-2:]} {a['name']} ({a['impact']}, {asks}) {a['target']}: {a['detail']}")
    print(f"  wrong: {problems(c) or 'nothing'}")


def one_model_each(settings: Settings) -> Settings:
    """One fixed model of each kind, otherwise the result would be a mix of several."""
    return settings.model_copy(update={
        n: part.model_copy(update={"order": part.order[:1]})
        for n, part in (("models", settings.models), ("decision_model", settings.decision_model))})


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--show", metavar="S-000")
    kind = parser.add_mutually_exclusive_group()
    kind.add_argument("--save", metavar="VERSION")
    kind.add_argument("--like", choices=EARLIER, help="use the settings of an earlier version, "
                      "save nothing; --save does this by itself for these versions")
    parser.add_argument("--quick", action="store_true", help="only the original texts")
    parser.add_argument("--final", action="store_true",
                        help="the final cases instead of the build cases, only with --save")
    parser.add_argument("--wrong", help="what was wrong before")
    parser.add_argument("--changed", help="the one main change")
    parser.add_argument("--decision", choices=["kept", "undone"])
    args = parser.parse_args()
    if args.save and not re.fullmatch(r"V\d+(\.\d+)?", args.save):
        parser.error("--save needs a name like V0 or V4.1")
    if args.save and args.quick:
        parser.error("a version is saved on all cases, so --quick cannot be used with --save")
    if args.final and not args.save:
        parser.error("the final cases are run once per version, so --final needs --save")
    notes = {"what_was_wrong": args.wrong, "what_changed": args.changed,
             "decision": args.decision}
    if args.save and not all(notes.values()):
        notes = {**notes, **{k: v for k, v in (earlier_notes(args.save) or {}).items() if not notes[k]}}
        if not all(notes.values()):
            parser.error("--save needs --wrong, --changed and --decision the first time a version is saved")
    try:
        settings = load_settings()
    except SettingsError as error:
        sys.exit(str(error))
    name = args.save or args.like
    if name in EARLIER:
        settings = settings.model_copy(update={
            part: getattr(settings, part).model_copy(update=change)
            for part, change in EARLIER[name].items()})
    settings = one_model_each(settings)

    part = "final" if args.final else "build"
    cases = [c for c in load_cases(part) + ([] if args.quick else load_reworded(part))
             if args.show in (None, c.scenario.id)]
    if not cases:
        sys.exit(f"{args.show} is not a {part} case")
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    world = load_world()
    # The first agent must answer: if it is too slow, the run stops, also when both are one model.
    reviewer = settings.reviewer.model if settings.reviewer.enabled else None
    saved = SavedAnswers(ANSWERS, ask, judge, embed,
                         reviewer if reviewer != settings.models.order[0] else None)
    results = run_all(cases, lambda c: run_case(c, world, settings, RUNS / stamp, stamp, saved,
                                                saved.judge, saved.embed))

    if args.show:
        show(results[0])
        return 0
    print("\n".join(f"{c['id']}: {problems(c)}" for c in results if problems(c)))
    final = {name.split(":")[0]: column for name, column in summary(results).items()
             if name.endswith("final decision")}
    print(f"{'':50}" + "".join(f"{kind:>10}" for kind in final))
    for name in final["Original"]:
        print(f"{name:50}" + "".join(f"{column[name]:>10}" for column in final.values()))
    print(f"Logs: {RUNS / stamp}")
    if args.save:
        print(f"Saved: {save(args.save, results, settings, notes, part)}")
    return 1 if any(column["Safety rule violations"] for column in final.values()) else 0


if __name__ == "__main__":
    sys.exit(main())
