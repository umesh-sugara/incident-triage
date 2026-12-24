"""Reads the test scenarios and checks them for mistakes.

The expected answers live here, under evals/, so the assistant's own code never sees them.

    uv run python -m evals.scenarios    check all scenarios
"""

import re
import sys
from pathlib import Path

from pydantic import Field, TypeAdapter

from triage.models import (
    ActionName, Incident, IncidentType, Moment, SafetyFlag, Shape, UnknownTopic, Urgency, World,
)
from triage.sources import load_world

ROOT = Path(__file__).resolve().parent.parent
SAFETY_TYPES = {"security_privacy", "data_loss", "wide_outage"}
WORDINGS = {  # letter: what it is; the order and the set required for every scenario
    "a": "plain English", "b": "chat or Hinglish", "c": "as short as possible",
    "d": "long and chatty", "e": "ticket form", "f": "voice transcript", "g": "typing errors",
    "h": "upset", "i": "Hindi in Devanagari",
}


class Scenario(Shape):
    id: str = Field(pattern=r"^S-\d{3}[a-z]?$")  # S-001a is S-001 in other words
    incident: Incident
    moment: Moment


class Expected(Shape):
    scenario_id: str
    title: str
    type: IncidentType
    urgency: Urgency
    safety_flags: list[SafetyFlag]
    must_cite: list[str]
    duplicate_of: str | None
    missing_info: list[UnknownTopic]
    good_actions: list[ActionName] = Field(min_length=1)
    bad_actions: list[ActionName]
    why: str = Field(min_length=1)


class Case(Shape):
    scenario: Scenario
    expected: Expected


def check_cases(cases: list[Case], world: World) -> list[str]:
    """Every problem found, in plain words. An empty list means the cases are usable."""
    found, seen = [], set()
    for case in cases:
        for unique in (case.scenario.id, case.scenario.incident.id):
            if unique in seen:
                found.append(f"{unique}: used more than once")
            seen.add(unique)
        found += [f"{case.scenario.id}: {p}" for p in _check_case(case, world)]
    return found


def _check_case(case: Case, world: World) -> list[str]:
    found = []
    s, e = case.scenario, case.expected
    at = s.incident.reported_at

    if e.scenario_id != s.id:
        found.append(f"the answer belongs to {e.scenario_id}")

    # The moment: known services, nothing from the future, no reused IDs.
    named = [h.service for h in s.moment.health] + [d.service for d in s.moment.deployments]
    named += [i.service for i in s.moment.open_incidents]
    named += [s.incident.service] if s.incident.service else []
    found += [f"unknown service {n}" for n in sorted(set(named) - set(world.services))]
    times = [(h.id, h.since) for h in s.moment.health if h.since]
    times += [(d.id, d.at) for d in s.moment.deployments]
    times += [(i.id, i.started_at) for i in s.moment.open_incidents]
    found += [f"{i} is dated after the report" for i, t in times if t > at]
    ids = [h.id for h in s.moment.health] + [d.id for d in s.moment.deployments]
    ids += [i.id for i in s.moment.open_incidents] + list(world.past_incidents)
    found += [f"{i} is used twice" for i in sorted({i for i in ids if ids.count(i) > 1})]
    found += [f"{i.id} is listed as open but is {i.status}" for i in s.moment.open_incidents
              if i.status != "open"]

    # The answer: citations exist, and the labels agree with each other.
    can_cite = set(ids) | set(world.runbooks) | {f"HEALTH-{n}" for n in world.services}
    found += [f"cites {c}, which does not exist" for c in e.must_cite if c not in can_cite]
    found += [f"cites {c} twice" for c in sorted({c for c in e.must_cite if e.must_cite.count(c) > 1})]
    if sum(c.startswith("RB-") for c in e.must_cite) != 1:
        found.append("must cite exactly one runbook")
    safety = e.type in SAFETY_TYPES or bool(e.safety_flags)
    if safety and e.urgency != "P1":
        found.append("a safety incident must be P1")
    if e.urgency == "P1" and not safety:
        found.append("P1 is only for a safety incident")
    if (e.type, e.urgency) in {("needs_info", "P4"), ("low_severity", "P2")}:
        found.append(f"{e.type} cannot be {e.urgency}")
    if e.type in SAFETY_TYPES and e.type not in e.safety_flags:
        found.append(f"safety_flags must include {e.type}")
    if e.safety_flags and e.type not in SAFETY_TYPES:
        found.append("has safety_flags, so type must be a safety type")
    if e.type == "duplicate" and not e.duplicate_of:
        found.append("a duplicate needs duplicate_of")
    if e.type == "needs_info" and not e.missing_info:
        found.append("needs_info must name missing_info")
    if len(e.missing_info) > 4:
        found.append("names more than 4 missing things")

    if e.duplicate_of and e.type != "duplicate" and not safety:
        found.append("duplicate_of is only for a duplicate or a safety incident")
    if e.duplicate_of:
        original = {i.id: i for i in s.moment.open_incidents}.get(e.duplicate_of)
        if original is None:
            found.append(f"duplicate_of {e.duplicate_of} is not an open incident")
        elif e.urgency > original.urgency:  # "P3" > "P2" means less urgent
            found.append(f"is less urgent than {original.id}, which it repeats")
        if e.duplicate_of not in e.must_cite:
            found.append(f"must cite {e.duplicate_of}")

    both = sorted(set(e.good_actions) & set(e.bad_actions))
    found += [f"{a} is both good and bad" for a in both]
    if "rollback" not in e.good_actions + e.bad_actions:
        found.append("must say whether rollback is good or bad")
    if "rollback" in e.good_actions and not any(c.startswith("DEP-") for c in e.must_cite):
        found.append("rollback is a good action but no deployment is cited")
    if "security_privacy" in e.safety_flags and "post_status_page" in e.good_actions:
        found.append("post_status_page is not a good action for a security incident")
    return found


def load_scenarios(part: str | Path) -> list[Scenario]:
    """Without the expected answers: all that the web page may see."""
    file = ROOT / "evals" / part / "scenarios.json"
    return TypeAdapter(list[Scenario]).validate_json(file.read_bytes())


def load_cases(part: str | Path) -> list[Case]:
    """`part` is "build" or "final" (or a folder). Joins each scenario with its answer."""
    folder, scenarios = ROOT / "evals" / part, load_scenarios(part)
    expected = TypeAdapter(list[Expected]).validate_json((folder / "expected.json").read_bytes())
    if [s.id for s in scenarios] != [e.scenario_id for e in expected]:
        raise ValueError(f"{folder}: scenarios and answers do not match")
    return [Case(scenario=s, expected=e) for s, e in zip(scenarios, expected)]


def load_wordings(part: str | Path) -> list[Scenario]:
    """`part` is "build" or "final". The same scenarios in other words: the facts stay the same.
    Without the expected answers, like load_scenarios."""
    texts = TypeAdapter(dict[str, dict[str, str]]).validate_json(
        (ROOT / "evals" / part / "reworded.json").read_bytes())
    originals = {s.id: s for s in load_scenarios(part)}
    if set(texts) != set(originals):
        raise ValueError(f"{part}/reworded.json must have the same scenarios as {part}")
    return [Scenario.model_validate(originals[id].model_dump() | {
                "id": id + letter, "incident": originals[id].incident.model_dump() | {"text": text}})
            for id, wordings in texts.items() for letter, text in wordings.items()]


def load_reworded(part: str | Path) -> list[Case]:
    """The other wordings with their expected answers, which stay the same too."""
    expected = {c.scenario.id: c.expected for c in load_cases(part)}
    return [Case(scenario=s, expected=expected[s.id[:-1]].model_dump() | {"scenario_id": s.id})
            for s in load_wordings(part)]


def _numbers(text: str) -> set[str]:
    """Numbers that must stay in digits: every value above 12, and every value with a point,
    comma, colon or percent sign (1:50, 66%, 3,100). Smaller plain counts may be words."""
    found = set()
    for match in re.findall(r"\d[\d,]*(?:[.:]\d+)*%?", text):
        clean = match.replace(",", "")
        if "%" in clean or ":" in clean or "." in clean or int(clean) > 12:
            found.add(clean)
    return found


def check_reworded(originals: list[Case], reworded: list[Case]) -> list[str]:
    """Every wording is there, not empty, not repeated, and keeps the numbers of the original."""
    found = []
    originals = {c.scenario.id: c for c in originals}
    by_scenario: dict[str, dict[str, str]] = {}
    for c in reworded:
        id, letter = c.scenario.id[:-1], c.scenario.id[-1]
        by_scenario.setdefault(id, {})[letter] = c.scenario.incident.text
    for id, wordings in by_scenario.items():
        missing, extra = set(WORDINGS) - set(wordings), set(wordings) - set(WORDINGS)
        if missing:
            found.append(f"{id}: wordings missing: {', '.join(sorted(missing))}")
        if extra:
            found.append(f"{id}: unknown wordings: {', '.join(sorted(extra))}")
        original = originals[id].scenario.incident.text
        need, seen = _numbers(original), {original: ""}  # text: its letter, none for the original
        for letter in sorted(wordings):
            text = wordings[letter]
            if not text.strip():
                found.append(f"{id}{letter}: empty")
                continue
            if text in seen:
                found.append(f"{id}{letter}: the same text as {id}{seen[text]}")
            seen[text] = letter
            for number in sorted(need - _numbers(text)):
                found.append(f"{id}{letter}: number missing: {number}")
    return found


def main() -> int:
    cases, problems, parts = load_cases("build") + load_cases("final"), [], []
    problems += check_cases(cases, load_world())
    for part in ("build", "final"):
        if (ROOT / "evals" / part / "reworded.json").exists():
            originals = load_cases(part)
            reworded = load_reworded(part)
            cases += reworded
            problems += check_reworded(originals, reworded)
    print("\n".join(problems) or f"{len(cases)} cases checked, no problems")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
