"""The page: starts a run, shows what the log of that run holds, and passes on what a person
decided. It keeps no record of its own. Every check on an approval is in triage/actions.py, and every
check on a step of a runbook in triage/guide.py. A second tab shows how the versions compare, from the
result files of the evaluation.

    uv run python -m web.server     then open http://127.0.0.1:8321

It answers this computer only, unless the hosting service Render runs it.
"""

import json
import os
import re
import sys
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from secrets import token_hex
from typing import Annotated, Any, Literal

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from pydantic import Field, StringConstraints, ValidationError
from starlette.middleware.trustedhost import TrustedHostMiddleware

from evals.run import (
    ANSWERS, VERSIONS, SavedAnswers, one_model_each, saved_versions, test_sets,
)
from evals.scenarios import WORDINGS, Scenario, load_scenarios, load_wordings
from triage import guide
from triage.actions import MockTools, NotAllowed, answer_card, settle, stop_reason
from triage.llm import (
    Ask, Embed, Judge, Unavailable, ask as ask_provider, embed as embed_provider,
    judge as judge_provider,
)
from triage.models import (
    ACTION_NAMES, TYPE_NAMES, UNKNOWN_NAMES, Incident, IncidentType, Moment, PastIncident,
    PersonAnswer, PersonName, PlannedAction, Shape, Source, StepReport, TraceEvent, Urgency, World,
)
from triage.pipeline import triage
from triage.settings import Settings, SettingsError, load_key, load_settings
from triage.sources import Sources, load_world
from triage.trace import RUNS, Trace

HERE = Path(__file__).resolve().parent
HOST, PORT = "127.0.0.1", 8321
AT_ONCE = 4  # runs at the same time
# One title for every scenario of the evaluation. The titles do not give the answer away.
TITLES = {
    "build": {
        "S-001": "Login fails since lunch", "S-002": "Support queue filling up",
        "S-003": "Suggestions tab is empty", "S-004": "Slow pay screen for one bank",
        "S-005": "Login of a developer who left", "S-007": "Caller who hung up",
        "S-008": "Member says she was hacked", "S-009": "Login alert for one address",
        "S-010": "Search is painfully slow", "S-011": "Old photos show grey",
        "S-012": "City names cut off", "S-013": "Chat feels a bit off",
        "S-014": "Colour of the unread dot", "S-015": "Something has not arrived",
        "S-017": "Photo \u201cfile too large\u201d", "S-018": "An evening that went wrong",
        "S-020": "App \u201cacts strange\u201d", "S-021": "No picture upload since the update",
        "S-022": "Chat error alert", "S-024": "Refund still processing",
        "S-025": "Yearly plan payment fails", "S-026": "Queue alert, number 14",
        "S-027": "Colour of the pay button", "S-028": "Member pages do not open in admin",
        "S-029": "Receipt with the wrong details", "S-030": "Member export and an odd request",
        "S-031": "Gateway alert, 502 errors", "S-033": "More blank photos in the gallery",
        "S-034": "Reports export without a date", "S-035": "UPI payments not confirmed",
        "S-036": "CPU warning from a worker", "S-039": "214 payments without a record",
        "S-041": "Cannot send a chat message", "S-042": "Clean-up job still running",
        "S-043": "\u201capp not working\u201d", "S-044": "Wrong word on the login button",
        "S-047": "Admin search and accents", "S-048": "Email about a changed password",
        "S-049": "Profile text empty after buying", "S-050": "Age filter finds nobody",
    },
    "final": {
        "S-006": "Old address on receipts", "S-016": "Unknown name in the chat list",
        "S-019": "Chat list is empty", "S-023": "Profile changes not saved",
        "S-032": "Wheel keeps turning after the code", "S-037": "Login check, state unknown",
        "S-038": "Heart button does nothing", "S-040": "Login code for \u201cMeera\u201d",
        "S-045": "Messages stuck with a clock", "S-046": "Daily matches page is empty",
    },
}
EXAMPLES = ["S-001", "S-030", "S-026", "S-012", "S-043", "S-022", "S-042", "S-008"]  # every type
# To start a report of one's own from: one for every type, also when only the rules answer. "example"
# is the scenario whose system data fits, or None for a quiet day.
SAMPLES = [
    {"title": "Paying by UPI fails", "example": "S-035", "source": "user", "service": "payment-service",
     "text": "I tried to pay for the gold plan by UPI three times and it fails with an error. "
             "My card works."},
    {"title": "Nobody can log in", "example": "S-022", "source": "support", "service": "chat-service",
     "text": "Nobody can log in or send a message. The phones have not stopped ringing for ten minutes."},
    {"title": "Late push messages", "example": "S-026", "source": "support",
     "service": "notification-service",
     "text": "Members say push messages about new matches arrive two hours late since last night."},
    {"title": "Stranger in my account", "example": None, "source": "user", "service": None,
     "text": "Someone logged in to my account and sent messages to my matches. I never wrote them."},
    {"title": "Photos gone", "example": None, "source": "support", "service": "profile-service",
     "text": "A member says all her photos and her profile text are gone after she changed her phone."},
    {"title": "Wrong button colour", "example": None, "source": "employee", "service": "chat-service",
     "text": "The send button in the chat has the wrong colour on Android. Messages work fine."},
    {"title": "App behaves strangely", "example": None, "source": "user", "service": None,
     "text": "the app is behaving strangely since yesterday, please help"},
]
STEP_RESULTS = {"as_expected": "Done, as expected", "skipped": "Skipped",
                "unexpected": "Something unexpected"}
QUIET_DAY = Moment(health=[], deployments=[], open_incidents=[])
# The browser loads and runs only this page's own files, and no other page can embed it.
HEADERS = {
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; "
                               "connect-src 'self'; img-src 'self'; base-uri 'none'; "
                               "form-action 'none'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}


class RunForm(Shape):
    example: str | None  # the ID of a case: its system data is used, also for a report of one's own
    answers: Literal["saved", "live"]
    # The page takes 5000 characters. The rest is room for what the step guide found.
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=8000)]
    source: Source
    service: str | None


class AnswerForm(Shape):
    type: IncidentType
    urgency: Urgency
    by: PersonName


class GuideForm(Shape):
    runbook: str
    by: PersonName


class StepForm(Shape):
    step: int = Field(strict=True)  # the number of the step that the person saw
    result: str
    note: str
    by: str


class ActionForm(Shape):
    action: PlannedAction  # as the person saw it
    approved: bool = Field(strict=True)
    by: PersonName


def make_app(settings: Settings, folder: Path = RUNS / "web", ask: Ask = ask_provider,
             judge: Judge = judge_provider, embed: Embed = embed_provider,
             names: Iterable[str] = (HOST, "localhost")) -> FastAPI:
    app = FastAPI(openapi_url=None)  # this also turns off its documentation pages
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=[*names])
    world = load_world()
    issues = {part: load_scenarios(part) for part in TITLES}
    cases = {s.id: s for part in TITLES for s in issues[part] + load_wordings(part)}
    offered = [_issue(part, s, cases) for part in TITLES for s in issues[part]]
    pool, running = ThreadPoolExecutor(AT_ONCE), set()

    @app.middleware("http")
    async def add_headers(request, call_next):
        response = await call_next(request)
        response.headers.update(HEADERS)
        return response

    @app.exception_handler(NotAllowed)
    def say_why_not(_, refused: NotAllowed) -> JSONResponse:
        return JSONResponse({"detail": str(refused)}, 409)

    def run(trace: Trace, incident: Incident, moment: Moment, saved: bool) -> None:
        try:
            answers = saved_answers(ANSWERS) if saved else None
            # The evaluation, which saved the answers, asked one model of each kind.
            outcome = triage(incident, Sources(moment, world),
                             one_model_each(settings) if saved else settings, trace,
                             answers or ask, answers.judge if answers else judge,
                             answers.embed if answers else embed)
            for action in outcome.decision.actions:
                if not action.needs_approval:
                    MockTools(trace).run(action, None)
        except Exception as error:  # nobody waits for this thread, so the log must say it
            trace.add("failed", output=f"{type(error).__name__}: {error}")
        finally:
            running.discard(trace.run_id)

    def open_log(id: str) -> tuple[Trace, list[TraceEvent]]:
        if not re.fullmatch(r"\d{8}-\d{6}-[0-9a-f]{6}", id) or not (folder / f"{id}.jsonl").exists():
            raise HTTPException(404, "There is no such run")
        trace = Trace(id, folder)
        try:
            return trace, trace.events()
        except ValueError:
            raise HTTPException(409, "The log of this run is damaged, so nothing can be "
                                     "approved here. Handle the report by hand") from None

    def show(id: str) -> dict:
        busy = id in running  # asked before reading, or a run that ends in between looks cut off
        _, events = open_log(id)
        return view(id, events, busy, world)

    @app.get("/")
    def page() -> FileResponse:
        return FileResponse(HERE / "page.html", media_type="text/html")

    @app.get("/page.css")
    def style() -> FileResponse:
        return FileResponse(HERE / "page.css", media_type="text/css")

    @app.get("/page.js")
    def script() -> FileResponse:
        return FileResponse(HERE / "page.js", media_type="text/javascript")

    @app.get("/api/start")
    def start() -> dict:
        return {
            "keys": any(load_key(name) for name in ("OLLAMA_API_KEY", "GEMINI_API_KEY")),
            "issues": offered, "examples": EXAMPLES, "samples": SAMPLES,
            "services": [{"name": s.name, "does": s.does} for s in world.services.values()],
            "names": {"types": TYPE_NAMES, "actions": ACTION_NAMES, "unknowns": UNKNOWN_NAMES,
                      "results": STEP_RESULTS, "wordings": {"": "as first reported"} | WORDINGS},
        }

    @app.get("/api/versions")
    def versions() -> list[dict]:
        return [{"cases": int(folder.name), "versions": found} for folder in test_sets(VERSIONS)
                if (found := [version(f) for f in saved_versions(folder)])]

    @app.post("/api/runs", status_code=201)
    def begin(form: RunForm) -> dict:
        example = cases.get(form.example)
        if form.example and not example:
            raise HTTPException(422, "There is no such example")
        if form.service and form.service not in world.services:
            raise HTTPException(422, "There is no such service")
        written = {"text": form.text, "source": form.source, "service": form.service}
        unchanged = example and written == _report(example.incident)
        if form.answers == "saved" and not unchanged:
            raise HTTPException(409, "Saved answers belong to the unchanged cases only. "
                                     "Ask the AI for this report")
        now = datetime.now()
        id = f"{now:%Y%m%d-%H%M%S}-{token_hex(3)}"
        incident = example.incident if unchanged else Incident(
            id=f"R-{id}", reported_at=example.incident.reported_at if example else now, **written)
        trace = Trace(id, folder)
        trace.add("run", output={"answers": form.answers, "example": form.example,
                                 "unchanged": bool(unchanged)})
        running.add(id)
        pool.submit(run, trace, incident, example.moment if example else QUIET_DAY,
                    form.answers == "saved")
        return {"id": id}

    @app.get("/api/runs/{id}")
    def look(id: str) -> dict:
        return show(id)

    @app.get("/api/runs/{id}/steps/{n}")
    def step(id: str, n: int) -> TraceEvent:
        _, events = open_log(id)
        if not 0 <= n < len(events):
            raise HTTPException(404, "There is no such step")
        return events[n]

    @app.post("/api/runs/{id}/answer")
    def settle_answer(id: str, form: AnswerForm) -> dict:
        trace, _ = open_log(id)
        settle(trace, PersonAnswer(**form.model_dump(), at=datetime.now()))
        return show(id)

    @app.post("/api/runs/{id}/actions")
    def answer_action(id: str, form: ActionForm) -> dict:
        trace, _ = open_log(id)
        answer_card(trace, form.action, form.approved, form.by)
        return show(id)

    @app.post("/api/runs/{id}/guide")
    def start_guide(id: str, form: GuideForm) -> dict:
        trace, _ = open_log(id)
        guide.start(trace, world, form.runbook, form.by)
        return show(id)

    @app.post("/api/runs/{id}/guide/step")
    def report_step(id: str, form: StepForm) -> dict:
        trace, _ = open_log(id)
        try:
            said = StepReport(**form.model_dump(exclude={"step"}), at=datetime.now())
        except ValidationError as wrong:
            raise HTTPException(422, wrong.errors()[0]["msg"]) from None
        guide.report(trace, world, form.step, said)
        return show(id)

    return app


@lru_cache
def saved_answers(file: Path) -> SavedAnswers:
    """Read once, because the file is large. A replay never writes to it."""
    return SavedAnswers(file, *[_replay_only] * 3)


def _replay_only(*_):
    raise Unavailable("there is no saved answer for this question. Run the evaluation again")


# From the log to the page

def view(id: str, events: list[TraceEvent], busy: bool, world: World) -> dict:
    """Everything the page shows about one run."""
    first = {e.step: e for e in reversed(events)}
    output = {step: e.output for step, e in first.items()}
    decision, begun = output.get("decision"), output.get("run") or {}
    moment = Moment.model_validate(output["lookups"]["moment"]) if "lookups" in output else QUIET_DAY
    state = ("running" if busy else "failed" if "failed" in output
             else "done" if decision else "interrupted")
    result = None
    if decision:
        records = documents(moment, world)
        inputs = first["decision"].input
        cards = _cards(decision, events, settled="person_answer" in output)
        result = {
            **inputs, "decision": decision, "person": output.get("person_answer"),
            "cards": cards,
            "evidence": [records[i] for i in decision["evidence_ids"]],
            "guide": _guide(decision, cards, events, world),
        }
    return {
        "id": id, "state": state, "error": output.get("failed"), "started": events[0].time,
        "answers": begun.get("answers"), "example": begun.get("example"),
        "report": _report(Incident.model_validate(output["report"])) if "report" in output else None,
        "steps": [_step(e) for e in events], "result": result,
    }


def _issue(part: str, original: Scenario, cases: dict[str, Scenario]) -> dict:
    """One scenario with all its wordings, by their letter. The original has none."""
    return {
        "id": original.id, "set": part, "title": TITLES[part][original.id],
        "source": original.incident.source, "service": original.incident.service,
        "texts": {letter: cases[original.id + letter].incident.text for letter in ["", *WORDINGS]},
        "system": system(original.moment),
    }


def _report(incident: Incident) -> dict:
    return incident.model_dump(include={"text", "source", "service"})


def _cards(decision: dict, events: list[TraceEvent], settled: bool) -> list[dict]:
    cards = []
    unanswered = ("outdated" if stop_reason(events)
                  else "waiting" if decision["route"] == "approval" or settled else "locked")
    for action in decision["actions"]:
        card = {"action": action, "state": unanswered, "by": None, "said": None}
        by = None
        for e in events:
            if e.step not in ("approval", "action_started", "action_done") or e.input["id"] != action["id"]:
                continue
            if e.step == "approval":
                by = e.output and e.output["by"]
                if e.output and not e.output["approved"] and card["state"] == unanswered:
                    card |= {"state": "rejected", "by": by}
            elif e.step == "action_started":  # stays like this if the program stopped here
                card |= {"state": "unclear", "by": by}
            else:
                card |= {"state": "done", "said": e.output}
        cards.append(card)
    return cards


def _guide(decision: dict, cards: list[dict], events: list[TraceEvent], world: World) -> dict:
    """The cited runbooks, and how far a person has come in the last one that was started. A step is
    sent only when it is its turn."""
    followed = {e.input for e in events if e.step == "guide_started"}
    cited = [world.runbooks[i] for i in decision["evidence_ids"] if i in world.runbooks]
    shown = {"cited": len(cited), "open": None, "stopped": None, "now": None,
             "left": [{"id": r.id, "title": r.title} for r in cited if r.id not in followed]}
    if not (at := guide.follow(events, world)):
        return shown
    steps = [{"n": n, **step.model_dump(), "report": report} for n, (step, report) in
             enumerate(zip(at.runbook.steps, [*at.reports, None]), 1) if report or n == at.now]
    if at.now:
        shown["now"] = {
            "n": at.now, "ran": guide.has_run(at.step, events),
            "cards": [{"id": c["action"]["id"], "state": c["state"]} for c in cards
                      if c["action"]["name"] == at.step.action]}
    escalate = at.runbook.text.partition("## Escalate when")[2].strip()
    return shown | {"stopped": at.stopped, "open": {
        "id": at.runbook.id, "title": at.runbook.title, "total": len(at.runbook.steps),
        "escalate": escalate, "steps": steps}}


def _step(e: TraceEvent) -> dict:
    reply = e.output.get("reply") if isinstance(e.output, dict) else None
    title, note = _in_words(e)
    return {"step": e.step, "title": title, "note": note, "time": e.time, "model": e.model, "cost": e.cost,
            "ms": reply and reply["ms"]}


def _in_words(e: TraceEvent) -> tuple[str, str]:
    """The title of a step and one line about what happened in it."""
    out = e.output
    match e.step:
        case "run":
            return "Run started", ("The AI's saved answers are replayed" if out["answers"] == "saved"
                                   else "The AI models are asked now")
        case "report":
            return "Report", f"Source: {out['source']}. Service: {out['service'] or 'not named'}"
        case "lookups":
            moment = out["moment"]
            wrong = [h["service"] for h in moment["health"] if h["status"] != "ok"]
            return "System data", (
                f"Not healthy: {', '.join(wrong) or 'none'}. Releases: {len(moment['deployments'])}. "
                f"Open incidents: {len(moment['open_incidents'])}")
        case "safety":
            return "Safety rules", "; ".join(s["reason"] for s in out) or "No sign of a safety problem"
        case "ai_lookup" | "reviewer_lookup":
            return "AI looks up" if e.step == "ai_lookup" else "Reviewer looks up", ", ".join(
                f["lookup"] + (f" ({q})" if (q := _query(f["arguments"])) else "") for f in out["found"])
        case "ai_answer" | "reviewer_answer":
            return "AI answers" if e.step == "ai_answer" else "Reviewer answers", (
                f"Not usable: {out['problem']}" if out["problem"] else "Passed the checks")
        case "embedding":
            return "Search by meaning", f"{e.input}: found {', '.join(out['found']) or 'nothing'}"
        case "embedding_unavailable":
            return "No answer", f"{out}. Searched by words instead"
        case "ai_unavailable" | "decision_model_unavailable" | "reviewer_unavailable":
            return "No answer", str(out)
        case "decision_model":
            return "Second opinion", (f"Not usable: {out['problem']}" if out["problem"]
                                      else "A probability for every type and safety problem")
        case "points":
            answer = out["answer"]
            return "Scoring rules", f"{TYPE_NAMES[answer['type']]}, {answer['urgency']}"
        case "decision":
            goes_to = "actions wait for approval" if out["route"] == "approval" else "a person decides"
            return "Decision", f"{TYPE_NAMES[out['final_type']]}, {out['final_urgency']}: {goes_to}"
        case "person_answer":
            return "Person decides", f"{TYPE_NAMES[out['type']]}, {out['urgency']}, by {out['by']}"
        case "approval":
            said = "Freed by the settings" if not out else (
                f"{'Approved' if out['approved'] else 'Rejected'} by {out['by']}")
            return "Approval", f"{said}: {ACTION_NAMES[e.input['name']]}"
        case "action_started":
            return "Action starts", ACTION_NAMES[e.input["name"]]
        case "action_done":
            return "Action done", str(out)
        case "action_blocked":
            return "Action refused", str(out)
        case "guide_started":
            return "Guide starts", f"{e.input}, by {out}"
        case "guide_step":
            said, where = out["report"], f"{e.input['runbook']} step {e.input['step']}"
            note = f": {said['note']}" if said["note"] else ""
            return "Guide stopped" if out["stops"] else "Guide step", (
                f"{where}, {STEP_RESULTS[said['result']].lower()}, by {said['by']}{note}")
        case "failed":
            return "Stopped", str(out)
    return e.step, "-"


def _query(arguments: Any) -> str | None:
    """The model writes the arguments, so they can be anything."""
    if not isinstance(arguments, dict):
        return None
    return ", ".join(str(v) for value in arguments.values()
                     for v in (value if isinstance(value, list) else [value]))


# From a result file to the page

@lru_cache
def version(file: Path) -> dict:
    """One version of the assistant on one set of cases. A saved version is never replaced, so each
    file is read once."""
    saved = json.loads(file.read_text(encoding="utf-8"))
    final = [column for name, column in saved["metrics"].items() if name.endswith("final decision")]

    def count(metric: str) -> int | None:
        """Of the original and the reworded cases together: "35/40" is 35. None if this version was
        saved before the metric existed."""
        found = [str(column[metric]).split("/")[0] for column in final if metric in column]
        return sum(map(int, found)) if found else None
    cases = saved["cases"]
    real = [c["expected"]["urgency"] == "P1" for c in cases]
    marked = [c["decision"]["final_urgency"] == "P1" for c in cases]
    return {
        "version": saved["version"], "problem": saved["what_was_wrong"],
        "change": saved["what_changed"], "decision": saved["decision"], "setup": saved["setup"],
        "right": count("Fully correct cases"), "person": count("Sent to human review"),
        "p1": {"real": sum(real), "marked": sum(marked), "found": sum(map(all, zip(real, marked)))},
        "unnoticed": count("Wrong type, urgency or link without human review"),
        "broken": count("Safety rule violations"),
        "cost": sum(c["cost"] for c in cases) / len(cases),
        "ms": sum(c["ms"] for c in cases) / len(cases), "metrics": saved["metrics"],
    }


# Records, as a person reads them

def documents(moment: Moment, world: World) -> dict[str, dict]:
    """Every document that can be cited, by its ID."""
    listed = {h.service: h for h in moment.health}
    found = [_health(h) for h in listed.values()] + _releases(moment)
    found += [_incident(i) for i in [*moment.open_incidents, *world.past_incidents.values()]]
    found += [_document(r.id, "Runbook", r.title, [], r.text.split("\n", 1)[1].strip())
              for r in world.runbooks.values()]
    return {d["id"]: d for d in found}


def system(moment: Moment) -> list[dict]:
    """What was unusual or new when the report came in."""
    return [*(_health(h) for h in moment.health if h.status != "ok"), *_releases(moment),
            *(_incident(i) for i in moment.open_incidents)]


def _health(h) -> dict:
    facts = [] if h.status == "ok" else [
        f"{h.error_rate_pct:g}% errors", f"slowest 5% take over {h.p95_ms:,} ms",
        *([f"since {_when(h.since)}"] if h.since else [])]
    title = f"{h.service} is {'healthy' if h.status == 'ok' else h.status}"
    return _document(h.id, "Health", title, facts, h.note)


def _releases(moment: Moment) -> Iterable[dict]:
    return [_document(d.id, "Release", f"{d.service} {d.version}", [_when(d.at)], d.summary)
            for d in moment.deployments]


def _incident(i: PastIncident) -> dict:
    more = [f"Cause: {i.cause}"] * bool(i.cause) + [f"Fix: {i.fix}"] * bool(i.fix)
    return _document(i.id, "Open incident" if i.status == "open" else "Past incident", i.title,
                     [i.service, i.urgency, _when(i.started_at)], "\n".join([i.summary, *more]))


def _document(id: str, kind: str, title: str, facts: list[str], text: str) -> dict:
    return {"id": id, "kind": kind, "title": title, "facts": facts, "text": text}


def _when(time: datetime) -> str:
    return f"{time.day} {time:%b, %H:%M}"


def main() -> None:
    try:
        settings = load_settings()
    except SettingsError as error:
        sys.exit(str(error))
    saved_answers(ANSWERS)  # before the first visitor
    if public := os.environ.get("RENDER_EXTERNAL_HOSTNAME"):  # Render sets this name and the port
        uvicorn.run(make_app(settings, names=[public]), host="0.0.0.0",
                    port=int(os.environ.get("PORT", 10000)), log_level="warning")
    else:
        print(f"Open http://{HOST}:{PORT} (stop with Ctrl+C)")
        uvicorn.run(make_app(settings), host=HOST, port=PORT, log_level="warning")


if __name__ == "__main__":
    main()
