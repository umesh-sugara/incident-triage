"""The page shows what the log holds, never answers a real report from saved answers, and cannot run
an action that the person did not see and approve."""

import json
import re
import time
from datetime import datetime
from pathlib import Path
from typing import get_args

import pytest
from fastapi.testclient import TestClient

from evals import run as evaluation
from evals.run import SavedAnswers
from evals.scenarios import load_cases
from triage.agent import AT_ONCE
from triage.llm import Reply, Unavailable
from triage.models import ACTION_NAMES, HIGH_IMPACT, IncidentType, Urgency
from triage.settings import load_settings
from triage.trace import Trace
from web import server

SETTINGS = load_settings()
NORMAL, UNSURE, HACKED = "S-001", "S-043", "S-008"  # approval, person, person and P1


def no_provider(*_):
    raise Unavailable("no key in the tests")


@pytest.fixture
def page(tmp_path):
    return open_page(tmp_path)


def open_page(folder, settings=SETTINGS, ask=no_provider, judge=no_provider) -> TestClient:
    return TestClient(server.make_app(settings, folder, ask, judge, no_provider),
                      base_url="http://127.0.0.1:8321")


def offered(page) -> dict[str, dict]:
    """Every report that the page has a saved answer for, by the ID of its case."""
    return {issue["id"] + letter: {"text": text, "source": issue["source"], "service": issue["service"]}
            for issue in page.get("/api/start").json()["issues"]
            for letter, text in issue["texts"].items()}


def form(page, example=None, answers="saved", **change) -> dict:
    values = offered(page)[example] if example else {
        "text": "The heart button does nothing", "source": "user", "service": None}
    return {"example": example, "answers": answers, **values, **change}


def finished(page, id) -> dict:
    for _ in range(400):
        run = page.get(f"/api/runs/{id}").json()
        if run["state"] != "running":
            return run
        time.sleep(0.02)
    raise AssertionError("the run did not finish")


def start(page, example=None, answers="saved", **change) -> dict:
    begun = page.post("/api/runs", json=form(page, example, answers, **change))
    assert begun.status_code == 201, begun.text
    return finished(page, begun.json()["id"])


def answer(page, run, card, approved=True, by="asha", **change):
    return page.post(f"/api/runs/{run['id']}/actions", json={
        "action": card["action"] | change, "approved": approved, "by": by})


def states(page, run) -> list[str]:
    return [c["state"] for c in page.get(f"/api/runs/{run['id']}").json()["result"]["cards"]]


def log(folder, run) -> list[dict]:
    return [json.loads(line) for line in
            (folder / f"{run['id']}.jsonl").read_text(encoding="utf-8").splitlines()]


# Starting a run

def test_every_example_replays_its_saved_answers_without_a_provider(page):
    """Fails when the instructions change and the examples have not been evaluated again."""
    types = set()
    for example in server.EXAMPLES:
        run = start(page, example)
        assert run["state"] == "done", (example, run["error"])
        assert run["answers"] == "saved" and run["example"] == example
        assert run["result"]["ai"] and run["result"]["estimate"]
        types.add(run["result"]["decision"]["final_type"])
    assert types == set(get_args(IncidentType))


def recorded(cases: int) -> dict[str, dict]:
    """The decisions of the last version in the evaluation, without the IDs of the run."""
    file = server.VERSIONS / str(cases) / "V4.2.json"
    return {case["id"]: plain(case["decision"])
            for case in json.loads(file.read_text(encoding="utf-8"))["cases"]}


def plain(decision: dict) -> dict:
    return decision | {"actions": [{k: v for k, v in action.items() if k != "id"}
                                   for action in decision["actions"]]}


def test_the_page_offers_all_cases_by_issue(page):
    start, cases = page.get("/api/start").json(), offered(page)
    titles = {issue["title"] for issue in start["issues"]}
    assert len(titles) == len(start["issues"]) == 50 and all(titles)
    for part, count in ("build", 400), ("final", 100):
        issues = [issue for issue in start["issues"] if issue["set"] == part]
        assert sum(len(issue["texts"]) for issue in issues) == count
        assert {issue["id"] + letter for issue in issues for letter in issue["texts"]} == set(recorded(count))
        assert f">{count} " in page.get("/").text  # the name of the list on the page
    assert set(start["names"]["wordings"]) == set(start["issues"][0]["texts"])
    assert set(start["examples"]) <= set(cases)


# One of each wording. For the last three the only model of the evaluation gave no usable answer.
@pytest.mark.parametrize("cases, id", [
    (400, "S-012a"), (400, "S-024b"), (400, "S-009c"), (400, "S-018d"), (400, "S-031f"),
    (400, "S-050g"), (400, "S-005i"), (100, "S-046"), (100, "S-019h"), (100, "S-040d"), (100, "S-040e")])
def test_a_replay_decides_the_same_as_the_evaluation(page, cases, id):
    run = start(page, id)
    assert run["state"] == "done" and run["example"] == id, run["error"]
    assert plain(run["result"]["decision"]) == recorded(cases)[id]


def test_the_samples_for_an_own_report_show_every_kind_of_incident_without_a_key(page):
    start_data, types = page.get("/api/start").json(), []
    for sample in start_data["samples"]:
        report = {k: sample[k] for k in ("text", "source", "service")}
        assert report not in offered(page).values()
        run = start(page, sample["example"], "live", **report)
        assert run["state"] == "done", (sample["title"], run["error"])
        types.append(run["result"]["decision"]["final_type"])
    assert sorted(types) == sorted(get_args(IncidentType))


@pytest.mark.parametrize("change", [
    {"text": "Several friends say login fails"}, {"source": "user"}, {"service": "chat-service"},
    {"example": None}, {"example": "S-026"}])
def test_a_report_that_is_not_exactly_the_example_gets_no_saved_answer(page, tmp_path, change):
    refused = page.post("/api/runs", json=form(page, NORMAL) | change)
    assert refused.status_code == 409 and "saved answers" in refused.json()["detail"].lower()
    assert not list(tmp_path.glob("*.jsonl"))


def test_a_live_run_never_reads_the_saved_answers(tmp_path, monkeypatch):
    def forbidden(*_):
        raise AssertionError("a live run opened the saved answers")
    monkeypatch.setattr(server, "saved_answers", forbidden)
    asked = []

    def ask(model, *_):
        asked.append(model)
        raise Unavailable("offline")
    page = open_page(tmp_path, ask=ask)
    for example in (None, NORMAL):
        run = start(page, example, "live")
        assert run["answers"] == "live" and run["state"] == "done"
    assert asked == SETTINGS.models.order * 2


def test_a_missing_saved_answer_stops_the_run_and_asks_nobody(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "ANSWERS", tmp_path / "none.jsonl")

    def never(*_):
        raise AssertionError("a provider was asked")
    run = start(open_page(tmp_path / "runs", ask=never, judge=never), NORMAL)
    assert run["state"] == "failed" and "saved answer" in run["error"] and run["result"] is None


def test_the_saved_answers_are_read_once_and_before_the_first_visitor(tmp_path, monkeypatch):
    """The file has 30 MB. Read for every replay, four visitors at once would fill a small server."""
    read = []

    def reading(*given):
        read.append(given[0])
        return SavedAnswers(*given)
    monkeypatch.setattr(server, "SavedAnswers", reading)
    server.saved_answers.cache_clear()
    started(monkeypatch)
    assert read == [server.ANSWERS]
    page = open_page(tmp_path)
    for example in (NORMAL, UNSURE):
        assert start(page, example)["state"] == "done"
    assert read == [server.ANSWERS]


def test_without_a_provider_the_rules_answer_and_a_person_decides(page):
    run = start(page, None, "live", text="Someone hacked my account and changed my password")
    decision = run["result"]["decision"]
    assert decision["route"] == "person" and decision["final_urgency"] == "P1"
    assert run["result"]["ai"] is None and run["result"]["estimate"] is None


def test_an_own_report_uses_the_system_data_of_the_chosen_example(page, tmp_path):
    quiet = start(page, None, "live", text="Login fails for my friends")
    lunch = start(page, NORMAL, "live", text="Login fails for my friends")
    used = [next(e["output"]["moment"] for e in log(tmp_path, run) if e["step"] == "lookups")
            for run in (quiet, lunch)]
    assert {service["status"] for service in used[0]["health"]} == {"ok"}
    assert not used[0]["deployments"] and not used[0]["open_incidents"] and used[1]["deployments"]
    assert lunch["report"]["text"] == "Login fails for my friends"


@pytest.mark.parametrize("change", [
    {"text": "  "}, {"text": "x" * 8001}, {"source": "stranger"}, {"answers": "maybe"},
    {"extra": 1}])
def test_a_wrong_form_is_refused(page, tmp_path, change):
    assert page.post("/api/runs", json=form(page) | change).status_code == 422
    assert not list(tmp_path.glob("*.jsonl"))


def test_an_example_or_a_service_that_does_not_exist_is_refused(page, tmp_path):
    for change in {"example": "S-999", "answers": "live"}, {"service": "nope", "answers": "live"}:
        assert page.post("/api/runs", json=form(page) | change).status_code == 422
    assert not list(tmp_path.glob("*.jsonl"))


def test_the_page_never_gets_the_expected_answers(page):
    start = page.get("/api/start").json()
    assert {key for issue in start["issues"] for key in issue} == {
        "id", "set", "title", "source", "service", "system", "texts"}
    sent = json.dumps(start, ensure_ascii=False)
    secrets = [case.expected for part in ("build", "final") for case in load_cases(part)]
    assert not [e.scenario_id for e in secrets if e.why in sent or e.title in sent]


def test_the_page_knows_whether_there_is_a_key(page, monkeypatch):
    assert page.get("/api/start").json()["keys"] is False
    monkeypatch.setenv("OLLAMA_API_KEY", "x")
    assert page.get("/api/start").json()["keys"] is True


# What the page shows

def test_a_run_shows_the_decision_with_its_evidence_and_both_opinions(page):
    result = start(page, NORMAL)["result"]
    assert result["ai"]["reasoning"] and result["estimate"]["type_probabilities"]
    assert [d["id"] for d in result["evidence"]] == result["decision"]["evidence_ids"]
    kinds = {d["id"].split("-")[0]: d for d in result["evidence"]}
    assert kinds["HEALTH"]["title"] == "auth-service is degraded" and kinds["HEALTH"]["facts"]
    assert kinds["DEP"]["kind"] == "Release" and kinds["DEP"]["text"]
    assert kinds["RB"]["kind"] == "Runbook" and "1. " in kinds["RB"]["text"]


def test_every_step_of_the_log_is_on_the_page_and_can_be_opened(page, tmp_path):
    run = start(page, NORMAL)
    lines = log(tmp_path, run)
    assert [s["time"] for s in run["steps"]] == [line["time"] for line in lines]
    assert all(s["title"] and s["note"] for s in run["steps"])
    assert "open_runbooks" in " ".join(s["note"] for s in run["steps"])
    for n, line in enumerate(lines):
        assert page.get(f"/api/runs/{run['id']}/steps/{n}").json() == line
    assert page.get(f"/api/runs/{run['id']}/steps/{len(lines)}").status_code == 404


@pytest.mark.parametrize("step, note", [
    ({"step": "embedding", "input": "login errors", "model": "e",
      "output": {"reply": {"ms": 5}, "found": ["RB-04", "RB-01"]}}, "login errors: found RB-04, RB-01"),
    ({"step": "embedding_unavailable", "model": "e", "output": "timeout"},
     "timeout. Searched by words instead"),
    ({"step": "ai_lookup", "model": "m", "output": {"reply": {"ms": 5}, "found": [
        {"lookup": "open_runbooks", "arguments": {"ids": ["RB-04", "RB-01"]}},
        {"lookup": "service_health", "arguments": {}}]}}, "open_runbooks (RB-04, RB-01), service_health"),
    ({"step": "reviewer_lookup", "model": "m", "output": {"reply": {"ms": 5}, "found": [
        {"lookup": "open_runbooks", "arguments": {"ids": ["RB-04"]}}]}}, "open_runbooks (RB-04)"),
    ({"step": "reviewer_answer", "model": "m", "output": {"reply": {"ms": 5}, "problem": None}},
     "Passed the checks"),
    ({"step": "reviewer_unavailable", "model": "m", "output": "timeout"}, "timeout"),
])
def test_every_step_of_an_ai_is_shown_in_words(tmp_path, step, note):
    trace = Trace("r", tmp_path)
    trace.add(**step)
    assert server._step(trace.events()[0])["note"] == note


def test_the_page_shows_the_same_after_a_restart(page, tmp_path):
    run = start(page, NORMAL)
    answer(page, run, run["result"]["cards"][0])
    before = page.get(f"/api/runs/{run['id']}").json()
    assert open_page(tmp_path).get(f"/api/runs/{run['id']}").json() == before


def test_a_run_that_was_cut_off_says_so(page, tmp_path):
    run = start(page, NORMAL)
    file = tmp_path / f"{run['id']}.jsonl"
    file.write_text("".join(file.read_text(encoding="utf-8").splitlines(True)[:4]), encoding="utf-8")
    cut = page.get(f"/api/runs/{run['id']}").json()
    assert cut["state"] == "interrupted" and cut["result"] is None


def test_a_mistake_in_the_program_is_shown_and_logged(tmp_path, monkeypatch):
    def broken(*_, **__):
        raise RuntimeError("something broke")
    monkeypatch.setattr(server, "triage", broken)
    run = start(open_page(tmp_path), NORMAL)
    assert run["state"] == "failed" and "something broke" in run["error"]
    assert log(tmp_path, run)[-1]["step"] == "failed"


def test_a_damaged_log_is_reported(page, tmp_path):
    run = start(page, NORMAL)
    with (tmp_path / f"{run['id']}.jsonl").open("a", encoding="utf-8") as file:
        file.write('{"run_id": "x"')
    shown = page.get(f"/api/runs/{run['id']}")
    assert shown.status_code == 409 and "damaged" in shown.json()["detail"]
    refused = answer(page, run, run["result"]["cards"][0])
    assert refused.status_code == 409


@pytest.mark.parametrize("id", ["nope", "..%2F..%2Fconfig", "a.b", "%00"])
def test_a_run_that_does_not_exist_is_not_found(page, tmp_path, id):
    assert page.get(f"/api/runs/{id}").status_code == 404
    assert not list(tmp_path.glob("*.jsonl"))


def test_only_the_id_of_a_run_opens_a_file(page, tmp_path):
    run = start(page, NORMAL)
    text = (tmp_path / f"{run['id']}.jsonl").read_text(encoding="utf-8")
    (tmp_path / "notes.jsonl").write_text(text, encoding="utf-8")
    inside = open_page(tmp_path / "runs")
    for client, id in (page, "notes"), (inside, f"..%5C{run['id']}"), (inside, f"..%2F{run['id']}"):
        assert client.get(f"/api/runs/{id}").status_code == 404, id


# Approving

def test_an_approved_action_runs_once_and_says_it_is_a_mock(page, tmp_path):
    run = start(page, NORMAL)
    card = next(c for c in run["result"]["cards"] if c["action"]["name"] == "rollback")
    assert card["state"] == "waiting" and card["action"]["impact"] == "high"
    done = answer(page, run, card)
    assert done.status_code == 200
    after = next(c for c in done.json()["result"]["cards"] if c["action"] == card["action"])
    assert after["state"] == "done" and after["by"] == "asha" and "[mock]" in after["said"]
    assert answer(page, run, card).status_code == 409
    assert [e["step"] for e in log(tmp_path, run)].count("action_started") == 1
    assert states(page, run).count("waiting") == len(run["result"]["cards"]) - 1


def test_a_rejected_action_stays_rejected(page, tmp_path):
    run = start(page, NORMAL)
    card = run["result"]["cards"][1]
    refused = answer(page, run, card, approved=False)
    assert refused.status_code == 200 and refused.json()["result"]["cards"][1]["state"] == "rejected"
    assert answer(page, run, card, by="ravi").status_code == 409
    assert states(page, run)[1] == "rejected"
    assert "action_started" not in [e["step"] for e in log(tmp_path, run)]


@pytest.mark.parametrize("change", [
    {"target": "payment-service"}, {"detail": "Something else"}, {"impact": "low"}])
def test_an_action_that_differs_from_the_log_does_not_run(page, tmp_path, change):
    run = start(page, NORMAL)
    refused = answer(page, run, run["result"]["cards"][1], **change)
    assert refused.status_code == 409
    assert "action_started" not in [e["step"] for e in log(tmp_path, run)]
    assert states(page, run)[1] == "waiting"


@pytest.mark.parametrize("by", ["", "   ", "x" * 81, "\u200b", "\u2060 \u00ad", "...",
                                "\u115f", "\u1160", "\u3164", "\uffa0"])
def test_an_approval_needs_a_name(page, by):
    run = start(page, NORMAL)
    assert answer(page, run, run["result"]["cards"][0], by=by).status_code == 422
    assert states(page, run)[0] == "waiting"


def test_a_name_may_be_in_any_script(page):
    run = start(page, NORMAL)
    assert answer(page, run, run["result"]["cards"][0], by="आशा").status_code == 200


@pytest.mark.parametrize("approved", ["yes", "false", 1, 0, None])
def test_only_a_plain_yes_or_no_answers_a_card(page, tmp_path, approved):
    run = start(page, NORMAL)
    assert answer(page, run, run["result"]["cards"][0], approved).status_code == 422
    assert "approval" not in [e["step"] for e in log(tmp_path, run)]


def settle(page, run, type, urgency, by="asha"):
    return page.post(f"/api/runs/{run['id']}/answer",
                     json={"type": type, "urgency": urgency, "by": by})


def test_an_action_that_was_cut_off_is_shown_as_unclear_and_does_not_run_again(page, tmp_path):
    run = start(page, NORMAL)
    card = run["result"]["cards"][0]
    answer(page, run, card)
    file = tmp_path / f"{run['id']}.jsonl"
    file.write_text("".join(file.read_text(encoding="utf-8").splitlines(True)[:-1]), encoding="utf-8")
    assert log(tmp_path, run)[-1]["step"] == "action_started" and states(page, run)[0] == "unclear"
    assert answer(page, run, card).status_code == 409


def test_an_action_that_has_run_cannot_be_rejected(page):
    run = start(page, NORMAL)
    answer(page, run, run["result"]["cards"][0])
    refused = answer(page, run, run["result"]["cards"][0], approved=False)
    assert refused.status_code == 409 and "already run" in refused.json()["detail"]
    assert states(page, run)[0] == "done"


def test_an_unsure_answer_is_settled_before_anything_runs(page):
    run = start(page, UNSURE)
    assert run["result"]["decision"]["route"] == "person" and set(states(page, run)) == {"locked"}
    refused = answer(page, run, run["result"]["cards"][0])
    assert refused.status_code == 409 and "settle" in refused.json()["detail"]
    settled = settle(page, run, "wide_outage", "P1").json()["result"]
    assert settled["person"]["type"] == "wide_outage" and settled["person"]["by"] == "asha"
    assert settled["decision"]["final_type"] == "needs_info"  # what the assistant said stays visible
    assert {c["state"] for c in settled["cards"]} == {"waiting"}
    assert settle(page, run, "needs_info", "P3").status_code == 409
    assert answer(page, run, run["result"]["cards"][0]).status_code == 200


def test_the_page_offers_no_urgency_below_the_safety_minimum(page):
    run = start(page, HACKED)
    assert run["result"]["decision"]["min_urgency"] == "P1"
    assert settle(page, run, "low_severity", "P3").status_code == 409
    assert settle(page, run, "low_severity", "P1").status_code == 200


def test_an_action_that_the_settings_freed_runs_by_itself(tmp_path):
    free = SETTINGS.automation.model_copy(update={"allowed_actions": ["create_ticket"]})
    page = open_page(tmp_path, SETTINGS.model_copy(update={"automation": free}))
    cards = {c["action"]["name"]: c for c in start(page, NORMAL)["result"]["cards"]}
    assert cards["create_ticket"]["state"] == "done" and cards["create_ticket"]["by"] is None
    assert cards["rollback"]["state"] == cards["message_team"]["state"] == "waiting"
    unsure = start(page, UNSURE)
    assert set(states(page, unsure)) == {"locked"}


# The step guide

def follow(page, run, runbook="RB-04", by="asha"):
    return page.post(f"/api/runs/{run['id']}/guide", json={"runbook": runbook, "by": by})


def tell(page, run, step, result="skipped", note="Not needed", by="asha"):
    return page.post(f"/api/runs/{run['id']}/guide/step",
                     json={"step": step, "result": result, "note": note, "by": by})


def test_nobody_settles_or_follows_the_guide_under_a_blank_name(page, tmp_path):
    run, blank, plain = start(page, NORMAL), "\u3164", "a name needs a letter or a digit"
    settled = settle(page, run, "regression", "P2", by=blank)
    begun = follow(page, run, by=blank)
    assert follow(page, run).status_code == 200
    told = tell(page, run, 1, by=blank)
    assert [r.status_code for r in (settled, begun, told)] == [422] * 3
    assert settled.json()["detail"][0]["msg"] == told.json()["detail"] == plain
    steps = [e["step"] for e in log(tmp_path, run)]
    assert "person_answer" not in steps and steps.count("guide_started") == 1


def test_the_guide_shows_only_the_steps_up_to_the_open_one(page):
    run = start(page, NORMAL)
    before = run["result"]["guide"]
    assert [r["id"] for r in before["left"]] == ["RB-04"] and before["open"] is None
    guide = follow(page, run).json()["result"]["guide"]
    assert guide["left"] == [] and [s["n"] for s in guide["open"]["steps"]] == [1]
    assert guide["open"]["total"] == 4 and guide["open"]["escalate"]
    guide = tell(page, run, 1).json()["result"]["guide"]
    assert [s["n"] for s in guide["open"]["steps"]] == [1, 2]
    assert guide["open"]["steps"][0]["report"]["note"] == "Not needed"
    assert guide["now"]["n"] == 2 and guide["open"]["steps"][1]["what"].startswith("Roll back")


def test_a_step_with_an_action_waits_for_the_card_of_that_action(page):
    run = start(page, NORMAL)
    card = next(c for c in run["result"]["cards"] if c["action"]["name"] == "message_team")
    now = follow(page, run).json()["result"]["guide"]["now"]
    assert now == {"n": 1, "ran": False, "cards": [{"id": card["action"]["id"], "state": "waiting"}]}
    refused = tell(page, run, 1, "as_expected", "")
    assert refused.status_code == 409 and "has not run" in refused.json()["detail"]
    assert answer(page, run, card).json()["result"]["guide"]["now"]["ran"] is True
    assert tell(page, run, 1, "as_expected", "").status_code == 200


def test_the_open_step_knows_that_its_card_was_rejected(page):
    run = start(page, NORMAL)
    card = next(c for c in run["result"]["cards"] if c["action"]["name"] == "message_team")
    follow(page, run)
    now = answer(page, run, card, approved=False).json()["result"]["guide"]["now"]
    assert now["cards"][0]["state"] == "rejected" and now["ran"] is False


@pytest.mark.parametrize("step", [True, "1", 1.0])
def test_the_number_of_a_step_must_be_a_number(page, step):
    run = start(page, NORMAL)
    follow(page, run)
    assert tell(page, run, step).status_code == 422


def test_the_end_of_a_guide_is_shown_and_nothing_was_run(page, tmp_path):
    run = start(page, NORMAL)
    follow(page, run)
    for n in range(1, 5):
        shown = tell(page, run, n).json()
    guide = shown["result"]["guide"]
    assert guide["now"] is None and guide["stopped"] is None and len(guide["open"]["steps"]) == 4
    assert "action_started" not in [e["step"] for e in log(tmp_path, run)]


def test_something_new_stops_the_guide_and_the_open_cards(page):
    run = start(page, NORMAL)
    follow(page, run)
    shown = tell(page, run, 1, "skipped", "A member can see another member's photos").json()
    guide = shown["result"]["guide"]
    assert guide["now"] is None and "Security or privacy" in guide["stopped"]
    assert shown["steps"][-1]["title"] == "Guide stopped"
    card = next(c for c in shown["result"]["cards"] if c["action"]["name"] == "rollback")
    refused = answer(page, run, card)
    assert refused.status_code == 409 and "triage the report again" in refused.json()["detail"]


def test_a_stopped_plan_shows_its_open_cards_as_out_of_date(page):
    run = start(page, NORMAL)
    answer(page, run, run["result"]["cards"][0])
    follow(page, run)
    tell(page, run, 1, "unexpected", "The errors began before the release")
    assert states(page, run) == ["done"] + ["outdated"] * (len(run["result"]["cards"]) - 1)


@pytest.mark.parametrize("change", [
    {"note": ""}, {"result": "fine"}, {"by": " "}, {"note": "x" * 1001}, {"step": "one"}])
def test_a_wrong_report_of_a_step_is_refused(page, tmp_path, change):
    run = start(page, NORMAL)
    follow(page, run)
    assert tell(page, run, **({"step": 1} | change)).status_code == 422
    assert "guide_step" not in [e["step"] for e in log(tmp_path, run)]


def test_every_step_of_the_guide_is_in_the_log_in_words(page):
    run = start(page, NORMAL)
    follow(page, run)
    steps = tell(page, run, 1).json()["steps"]
    assert [(s["title"], s["note"]) for s in steps[-2:]] == [
        ("Guide starts", "RB-04, by asha"),
        ("Guide step", "RB-04 step 1, skipped, by asha: Not needed")]


def test_an_answer_without_a_runbook_has_no_guide(page, tmp_path):
    run = start(page, NORMAL)
    file = tmp_path / f"{run['id']}.jsonl"
    file.write_text(file.read_text(encoding="utf-8").replace('"RB-04"', '"DEP-411"'), encoding="utf-8")
    guide = page.get(f"/api/runs/{run['id']}").json()["result"]["guide"]
    assert guide["cited"] == 0 and guide["left"] == []
    assert follow(page, run).status_code == 409


# Other websites, and text that tries to be code

def test_only_this_computer_is_answered(page):
    for host in ("evil.example", "192.168.1.5:8321"):
        assert page.get("/", headers={"host": host}).status_code == 400
    assert page.get("/", headers={"host": "localhost:8321"}).status_code == 200


def started(monkeypatch, **environment) -> dict:
    """What `python -m web.server` hands to the web server."""
    for name in ("RENDER_EXTERNAL_HOSTNAME", "PORT"):
        monkeypatch.delenv(name, raising=False)
    for name, value in environment.items():
        monkeypatch.setenv(name, value)
    seen = {}
    monkeypatch.setattr(server.uvicorn, "run", lambda app, **options: seen.update(options, app=app))
    server.main()
    return seen


def test_it_listens_only_on_this_computer_unless_render_runs_it(monkeypatch):
    for environment in ({}, {"PORT": "10000"}, {"RENDER_EXTERNAL_HOSTNAME": ""}):
        seen = started(monkeypatch, **environment)
        assert (seen["host"], seen["port"]) == ("127.0.0.1", 8321), environment
        assert TestClient(seen["app"], base_url="http://127.0.0.1:8321").get("/").status_code == 200


def test_on_render_it_answers_to_its_public_name_and_to_no_other(monkeypatch):
    seen = started(monkeypatch, RENDER_EXTERNAL_HOSTNAME="demo.onrender.com", PORT="10000")
    assert (seen["host"], seen["port"]) == ("0.0.0.0", 10000)
    online = TestClient(seen["app"], base_url="https://demo.onrender.com")
    assert online.get("/").status_code == 200
    for host in ("evil.example", "demo.onrender.com.evil.example", "127.0.0.1"):
        assert online.get("/", headers={"host": host}).status_code == 400, host


@pytest.mark.parametrize("type", ["text/plain", "application/x-www-form-urlencoded", None])
def test_another_website_cannot_send_an_approval(page, tmp_path, type):
    """A browser sends these types without asking first. JSON it does not send to another site."""
    run = start(page, NORMAL)
    body = json.dumps({"action": run["result"]["cards"][0]["action"], "approved": True, "by": "x"})
    sent = page.post(f"/api/runs/{run['id']}/actions", content=body,
                     headers={"content-type": type} if type else {})
    assert sent.status_code == 422
    assert "approval" not in [e["step"] for e in log(tmp_path, run)]
    assert "access-control-allow-origin" not in sent.headers


def test_the_page_loads_nothing_from_outside_and_runs_only_its_own_script(page):
    for path in ("/", "/page.css", "/page.js"):
        got = page.get(path)
        assert got.status_code == 200 and not re.search(r"https?://|//cdn", got.text), path
        rules = got.headers["content-security-policy"]
        assert "default-src 'none'" in rules and "script-src 'self'" in rules
        assert "unsafe" not in rules and got.headers["x-content-type-options"] == "nosniff"
    for path in ("/docs", "/redoc", "/openapi.json", "/server.py", "/../config.toml"):
        assert page.get(path).status_code == 404, path


def test_no_browser_extension_can_replace_a_function_of_the_page(page):
    """An ad blocker sets its own `window.open`. In a plain script that was also the page's `open`,
    so no button and no tab did anything. The names of a module are its own."""
    assert re.findall(r"<script[^>]*>", page.get("/").text) == ['<script src="/page.js" type="module">']


def test_texts_are_never_put_on_the_page_as_html():
    script = (Path(server.__file__).parent / "page.js").read_text(encoding="utf-8")
    for way in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(",
                "createContextualFragment", "srcdoc"):
        assert way not in script


def test_a_report_with_html_comes_back_as_plain_text(page):
    text = "<img src=x onerror=alert(1)> the heart button does nothing"
    run = page.get(f"/api/runs/{start(page, None, 'live', text=text)['id']}")
    assert run.headers["content-type"] == "application/json" and run.json()["report"]["text"] == text


def test_the_progress_of_a_run_knows_every_step_up_to_the_decision(page):
    """The page sorts the steps of the log into stages. One that it does not know would be left out."""
    script = (Path(server.__file__).parent / "page.js").read_text(encoding="utf-8")
    known = set(re.findall(r'"([a-z_]+)"', re.search(r"const STAGES = \{(.*?)\};", script, re.S)[1]))
    runs = [start(page, example) for example in server.EXAMPLES] + [start(page, None, "live")]
    for run in runs:
        begun, *steps = [s["step"] for s in run["steps"]]
        assert begun == "run" and set(steps[:steps.index("decision") + 1]) <= known
    assert "ai_answer" in [s["step"] for s in runs[0]["steps"]]
    assert "ai_unavailable" in [s["step"] for s in runs[-1]["steps"]]


def test_the_result_says_in_plain_words_what_every_type_and_action_means():
    """A new type or action without a sentence would be shown as "undefined"."""
    script = (Path(server.__file__).parent / "page.js").read_text(encoding="utf-8")
    for name, wanted in {"MEANINGS": get_args(IncidentType), "EFFECTS": ACTION_NAMES,
                         "LEVELS": get_args(Urgency)}.items():
        texts = re.search(rf"^const {name} = \{{(.*?)\}};", script, re.S | re.M)[1]
        assert set(re.findall(r'(\w+): "\w[^"]+"', texts)) == set(wanted)


# How it works

def test_no_function_of_the_page_replaces_another_one():
    """The browser takes the last of two functions with the same name, without an error."""
    script = (Path(server.__file__).parent / "page.js").read_text(encoding="utf-8")
    names = re.findall(r"^(?:async )?function (\w+)", script, re.M)
    assert names and len(names) == len(set(names))


def test_every_step_first_says_what_it_is_and_why_it_matters(page):
    about = re.findall(r'<article id="about-(\w+)" hidden>(.*?)</article>', page.get("/").text, re.S)
    assert len(about) == 14
    for step, text in about:
        gist = re.match(r'\s*<h2>.*?</h2>\s*<dl class="gist">\s*<dt>What it is</dt><dd>(.*?)</dd>'
                        r'\s*<dt>Why it matters</dt><dd>(.*?)</dd>\s*</dl>', text, re.S)
        assert gist, step
        assert all(5 <= len(part.split()) <= 26 for part in gist.groups()), step


def test_the_diagram_says_what_the_settings_and_the_results_say(page):
    """Its texts are written by hand, so this fails when one of them is out of date."""
    html = page.get("/").text
    about = dict(re.findall(r'<article id="about-(\w+)" hidden>(.*?)</article>', html, re.S))
    assert re.findall(r'data-about="(\w+)"', html) == list(about)
    models = {key: re.findall(r"<code>(.*?)</code>", text) for key, text in about.items()}
    assert models["agent"] == list(SETTINGS.models.order)
    assert models["second"] == list(SETTINGS.decision_model.order)
    assert f"{SETTINGS.agent.max_steps} calls, {SETTINGS.models.timeout_s:g} s each" in about["agent"]
    assert f"{SETTINGS.decision_model.timeout_s:g} s each" in about["second"]
    assert f"at least {SETTINGS.decision_model.minimum_probability}<" in about["sure"]
    assert f">{SETTINGS.decision_model.minimum_probability} or more<" in html
    assert SETTINGS.search.method == "vectorless" and "Vectorless" in about["documents"]
    assert AT_ONCE == 3 and "up to three at a time" in about["documents"]
    assert not SETTINGS.reviewer.enabled and "turned off" in about["sure"]
    assert not SETTINGS.automation.allowed_actions and "Also approved by a person" in about["approve"]
    high, low = re.findall(r"<dt>(?:High|Low) impact</dt><dd>(.*?)</dd>", about["approve"])
    for name, title in ACTION_NAMES.items():
        assert title.lower() in (high if name in HIGH_IMPACT else low).lower(), name

    [final] = [s for s in page.get("/api/versions").json() if s["cases"] == 100]
    [now] = [v for v in final["versions"] if v["version"] == "V4.2"]
    [rules] = [v for v in final["versions"] if v["version"] == "V0"]
    assert (f"Rules alone got {rules['right']} of the final 100 cases right, with the AI it is "
            f"{now['right']}") in " ".join(about["agent"].split())
    assert f"{now['person']} of the final 100 cases" in about["settle"]
    assert f"{now['ms'] / 1000:.0f} s and ${now['cost']:.3f} for a whole report" in about["agent"]


@pytest.mark.parametrize(("path", "id"), [("normal", "S-001"), ("unsafe", "S-030"), ("unclear", "S-043")])
def test_the_walkthrough_says_what_really_happened_to_the_report(page, tmp_path, path, id):
    """Its lines are written by hand too. Every value in them must be the one in the log of the run."""
    html = " ".join(page.get("/").text.split())
    issues = {i["id"]: i["title"] for i in page.get("/api/start").json()["issues"]}
    assert re.search(rf'<button [^>]*value="{path}"[^>]*>[^<]*<b>{issues[id]}</b>', html)
    said = {step: line for step, text in re.findall(r'<article id="about-(\w+)" hidden>(.*?)</article>', html)
            for line in re.findall(rf'<p class="{path}">(.*?)</p>', text)}
    assert list(said) == re.findall(r'data-about="(\w+)"', html)

    run = start(page, id)
    events = {e["step"]: e for e in log(tmp_path, run)}
    result, decision = run["result"], run["result"]["decision"]
    names = {"security_privacy": "security or privacy", "regression": "regression",
             "needs_info": "needs more information"}
    outcome, urgency = names[decision["final_type"]], decision["final_urgency"]
    numbers = ["no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"]

    assert run["report"]["text"] in said["report"]
    moment = events["lookups"]["output"]["moment"]
    broken = [s for s in moment["health"] if s["status"] != "ok"]
    assert ("Every service is healthy" in said["facts"]) == (not broken)
    for service in broken:
        assert f"{service['error_rate_pct']:.0f}%" in said["facts"] and service["since"][11:16] in said["facts"]
        release = max(d["at"] for d in moment["deployments"]
                      if d["service"] == service["service"] and d["at"] <= service["since"])
        assert f"went out at {release[11:16]}" in said["facts"]
        minutes = (datetime.fromisoformat(service["since"]) - datetime.fromisoformat(release)).seconds // 60
        assert f"{numbers[minutes]} minutes after the new version" in said["agent"]
    assert ("one open incident" in said["facts"]) == (len(moment["open_incidents"]) == 1)
    assert broken or moment["open_incidents"] or "no incident is open" in said["facts"]
    assert ("At least P1" in said["safety"]) == (decision["min_urgency"] == "P1")
    assert ("No danger sign" in said["safety"]) == (not decision["safety_flags"])
    assert all(re.search("'(.+?)'", s["reason"])[1] in said["safety"] for s in events["safety"]["output"])
    for step in ("agent", "second", "points"):
        assert outcome in said[step].lower() and urgency in said[step], step
    backup = events["points"]["output"]["answer"]
    assert (backup["type"], backup["urgency"]) == (decision["final_type"], urgency)

    calls = events["ai_lookup"]["output"]["reply"]["message"]["tool_calls"]
    opened = {i for call in calls for i in json.loads(call["function"]["arguments"])["ids"]}
    assert set(re.findall(r"(?:RB|INC)-\d+", said["documents"])) == opened
    assert [e["step"] for e in log(tmp_path, run)].count("ai_answer") == 1 and "first time" in said["check"]
    assert set(re.findall(r"(?:RB|INC|DEP)-\d+", said["check"])) == {
        i for i in decision["evidence_ids"] if not i.startswith("HEALTH")}

    judged = events["decision_model"]["output"]["reply"]["message"]["answers"]
    known = {f"{p:.2f}" for a in judged.values() for p in [a.get("noul"), *a.get("probabilities", {}).values()]
             if p is not None}
    assert f"{decision['score']:.2f}" in said["second"] and f"{decision['score']:.2f}" in said["sure"]
    assert set(re.findall(r"0\.\d\d", said["second"] + said["sure"])) <= known
    straight = decision["route"] == "approval"
    needed = SETTINGS.decision_model.minimum_probability
    assert said["sure"].startswith("<b>Yes.</b>" if straight else "<b>No.</b>") and "Both agree" in said["sure"]
    assert (f"is above {needed}." if straight else f"Above {1 - needed:.1g}, a person") in said["sure"]
    assert said["settle"].startswith("<b>Skipped.</b>") == straight

    actions = [card["action"] for card in result["cards"]]
    words = {"message_team": "ask the reporter" if path == "unclear" else "tell the identity team",
             "rollback": "roll back", "turn_off_feature": "turn off", "page_owner": "page the owner",
             "create_ticket": "create a ticket"}
    count, listed, impact = re.fullmatch(r"(\w+) actions wait: (.*?)\. (.*)\.", said["approve"]).groups()
    assert count.lower() == numbers[len(actions)] and len(listed.split(", ")) == len(actions)
    assert all(part.startswith(words[a["name"]]) for part, a in zip(listed.split(", "), actions))
    twice = {"rollback": "The rollback asks twice", "turn_off_feature": "Turning off asks twice"}
    assert [impact] == ([twice[a["name"]] for a in actions if a["impact"] == "high"] or ["Both are low impact"])
    assert "create_ticket" in [a["name"] for a in actions] and "ticket" in said["tool"]
    if not straight:
        settle(page, run, decision["final_type"], urgency)
    guide = follow(page, run, result["guide"]["left"][0]["id"]).json()["result"]["guide"]["open"]
    assert f"{guide['id']} has {numbers[guide['total']]} steps" in said["steps"]
    assert guide["steps"][0]["what"].split(".")[0].lower() in said["steps"].lower()
    assert f"{numbers[len(run['steps'])].capitalize()} entries" in said["trace"]
    seconds, cost = (sum(s[key] or 0 for s in run["steps"]) for key in ("ms", "cost"))
    assert f"{seconds / 1000:.0f} s" in said["trace"] and f"${cost:.3f}" in said["trace"]


# Version history

def test_the_version_history_counts_the_same_as_the_result_files(page):
    sets = page.get("/api/versions").json()
    assert {s["cases"] for s in sets} == {int(d.name) for d in evaluation.VERSIONS.iterdir()}
    for test_set in sets:
        folder = evaluation.VERSIONS / str(test_set["cases"])
        assert {v["version"] for v in test_set["versions"]} == {f.stem for f in folder.glob("V*.json")}
        for shown in test_set["versions"]:
            saved = json.loads((folder / f"{shown['version']}.json").read_text(encoding="utf-8"))
            cases = saved["cases"]
            assert shown["right"] == sum(c["final"]["grade"]["all_right"] for c in cases)
            assert shown["person"] == sum(c["route"] == "person" for c in cases)
            assert shown["broken"] == sum(len(c["rules_broken"]) for c in cases)
            assert shown["cost"] == pytest.approx(sum(c["cost"] for c in cases) / len(cases), abs=1e-5)
            assert shown["ms"] == pytest.approx(sum(c["ms"] for c in cases) / len(cases), abs=1)
            assert (shown["change"], shown["decision"]) == (saved["what_changed"], saved["decision"])
            assert shown["metrics"] == saved["metrics"]


def test_the_history_shows_how_many_p1_incidents_were_found_and_how_many_alarms_were_right(page):
    """Recall is found / real, precision is found / marked."""
    shown = {(s["cases"], v["version"]): v for s in page.get("/api/versions").json() for v in s["versions"]}
    assert shown[100, "V0"]["p1"] == {"real": 40, "marked": 17, "found": 17}
    assert shown[100, "V4.2"]["p1"] == {"real": 40, "marked": 40, "found": 40}
    assert shown[400, "V4.2"]["p1"] == {"real": 140, "marked": 150, "found": 140}
    for (cases, name), v in shown.items():
        false_alarms = sum(column["False P1 alarms"] for title, column in v["metrics"].items()
                           if title.endswith("final decision"))
        assert v["p1"]["marked"] - v["p1"]["found"] == false_alarms, (cases, name)


def test_the_history_has_the_versions_in_order_and_no_single_cases(page):
    [build] = [s for s in page.get("/api/versions").json() if s["cases"] == 400]
    assert [v["version"] for v in build["versions"]][:4] == ["V0", "V1", "V2", "V2.1"]
    assert all("cases" not in v for v in build["versions"]) and "grade" not in json.dumps(build)


def test_without_results_the_history_is_empty(page, tmp_path, monkeypatch):
    monkeypatch.setattr(server, "VERSIONS", tmp_path)
    assert page.get("/api/versions").json() == []


def test_the_log_says_of_every_ai_answer_whether_it_was_saved(tmp_path):
    saved = SavedAnswers(server.ANSWERS, no_provider, no_provider)

    def ask(model, messages, tools, timeout_s) -> Reply:
        return saved(model, messages, tools, timeout_s).model_copy(update={"saved": False})
    for page, answers in (open_page(tmp_path, ask=ask), "live"), (open_page(tmp_path), "saved"):
        lines = log(tmp_path, start(page, NORMAL, answers))
        marks = [e["output"]["reply"]["saved"] for e in lines if e["step"] in ("ai_lookup", "ai_answer")]
        assert marks and set(marks) == {answers == "saved"}
