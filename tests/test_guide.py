"""The guide shows the cited runbook's own steps one at a time, runs nothing, and stops the whole plan
when something new comes up."""

from concurrent.futures import ThreadPoolExecutor

import pytest

from examples import NOW, WORLD
from triage.actions import MockTools, NotAllowed, answer_card, settle
from triage.guide import follow, report, start
from triage.models import Decision, PersonAnswer, PlannedAction, StepReport
from triage.trace import Trace

RUNBOOK = WORLD.runbooks["RB-04"]  # message_team, rollback, look, create_ticket


def action(n, name, impact="low") -> PlannedAction:
    return PlannedAction(id=f"RUN-A{n}", name=name, target="identity", detail="Undo DEP-1",
                         impact=impact, needs_approval=True)


PLAN = [action(1, "message_team"), action(2, "rollback", "high")]


def decided(folder, **change) -> Trace:
    values = dict(safety_flags=[], min_urgency=None, points=[], second_opinion="scoring rules",
                  score=0.9, final_type="regression", final_urgency="P2", duplicate_of=None,
                  evidence_ids=["DEP-1", "RB-04", "RB-06"], unknowns=[], actions=PLAN,
                  route="approval", why=[])
    trace = Trace("RUN", folder)
    trace.add("decision", output=Decision(**(values | change)))
    return trace


@pytest.fixture
def trace(tmp_path) -> Trace:
    return decided(tmp_path)


def begin(trace, runbook="RB-04", by="asha"):
    start(trace, WORLD, runbook, by)


def say(trace, step, result="as_expected", note="", by="asha"):
    report(trace, WORLD, step, StepReport(result=result, note=note, by=by, at=NOW))


def now(trace):
    return follow(trace.events(), WORLD).now


def approve(trace, planned):
    answer_card(trace, planned, True, "asha")


def lines(trace) -> list[str]:
    return [e.step for e in trace.events()]


def test_nothing_is_followed_before_a_person_starts(trace):
    assert follow(trace.events(), WORLD) is None


def test_a_person_is_led_through_the_steps_one_at_a_time(trace):
    begin(trace)
    approve(trace, PLAN[0])
    approve(trace, PLAN[1])
    for n, result in enumerate(["as_expected", "as_expected", "as_expected", "skipped"], 1):
        assert now(trace) == n
        say(trace, n, result, "A ticket exists already" if result == "skipped" else "")
    guide = follow(trace.events(), WORLD)
    assert guide.now is None and guide.stopped is None and guide.runbook == RUNBOOK
    assert [r["result"] for r in guide.reports] == ["as_expected"] * 3 + ["skipped"]


def test_only_the_open_step_can_be_reported(trace):
    with pytest.raises(NotAllowed, match="No guide"):
        say(trace, 1)
    begin(trace)
    for wrong in (0, 2, 5):
        with pytest.raises(NotAllowed, match="not the open step"):
            say(trace, wrong, "skipped", "Not needed")
    say(trace, 1, "skipped", "Not needed")
    with pytest.raises(NotAllowed, match="not the open step"):  # a double click
        say(trace, 1, "skipped", "Not needed")
    assert now(trace) == 2


def test_two_clicks_at_the_same_time_report_one_step(trace):
    begin(trace)

    def click(_):
        try:
            say(trace, 1, "skipped", "Not needed")
            return True
        except NotAllowed:
            return False
    with ThreadPoolExecutor(8) as pool:
        assert sum(pool.map(click, range(8))) == 1
    assert now(trace) == 2


def test_the_guide_runs_nothing(trace):
    begin(trace)
    for n in range(1, 5):
        say(trace, n, "as_expected" if n == 3 else "skipped", "Not needed")
    assert lines(trace) == ["decision", "guide_started"] + ["guide_step"] * 4


def test_a_step_with_an_action_counts_as_done_only_after_its_own_approval(trace):
    begin(trace)
    with pytest.raises(NotAllowed, match="Message a team has not run"):
        say(trace, 1)
    approve(trace, PLAN[0])
    say(trace, 1)
    with pytest.raises(NotAllowed, match="Roll back a release has not run"):
        say(trace, 2)
    answer_card(trace, PLAN[1], False, "asha")
    with pytest.raises(NotAllowed, match="has not run"):  # a rejection is not a result either
        say(trace, 2)
    say(trace, 2, "skipped", "Rejected: the release is not the cause")
    assert now(trace) == 3


def test_an_action_that_was_not_proposed_can_only_be_skipped(tmp_path):
    trace = decided(tmp_path, actions=PLAN[:1])
    begin(trace)
    say(trace, 1, "skipped", "They know already")
    with pytest.raises(NotAllowed, match="has not run"):
        say(trace, 2)


@pytest.mark.parametrize("result", ["skipped", "unexpected"])
def test_a_step_that_did_not_go_as_planned_needs_a_note(result):
    for note in ("", "   "):
        with pytest.raises(ValueError, match="note"):
            StepReport(result=result, note=note, by="asha", at=NOW)
    assert StepReport(result="as_expected", note="", by="asha", at=NOW)


# When something new comes up

def stopped(trace):
    guide = follow(trace.events(), WORLD)
    assert guide.now is None
    return guide.stopped


def test_an_unexpected_result_stops_the_guide(trace):
    begin(trace)
    say(trace, 1, "unexpected", "The team says the release was never live")
    assert "did not go as expected" in stopped(trace)
    with pytest.raises(NotAllowed, match="triage the report again"):
        say(trace, 2, "skipped", "Not needed")
    with pytest.raises(NotAllowed, match="triage the report again"):
        begin(trace, "RB-06")


@pytest.mark.parametrize("result", ["as_expected", "skipped"])
@pytest.mark.parametrize("note, name", [
    ("Done, but a member now sees another member's photos", "Security or privacy"),
    ("Fine. Some messages have been deleted from the chats since then", "Data loss")])
def test_a_new_safety_sign_stops_the_guide_even_if_the_person_went_on(trace, result, note, name):
    begin(trace)
    approve(trace, PLAN[0])
    say(trace, 1, result, note)
    assert name in stopped(trace)


def test_a_safety_problem_that_is_known_already_does_not_stop_the_guide(tmp_path):
    note = "Done, but a member now sees another member's photos"
    known = decided(tmp_path / "flagged", safety_flags=["security_privacy"], min_urgency="P1",
                    final_type="security_privacy", final_urgency="P1", evidence_ids=["RB-01"])
    named = decided(tmp_path / "named", evidence_ids=["RB-01"])
    settle(named, PersonAnswer(type="security_privacy", urgency="P1", by="asha", at=NOW))
    for trace in (known, named):
        begin(trace, "RB-01")
        say(trace, 1, "skipped", note)
        assert now(trace) == 2


def test_after_a_stop_no_action_of_the_old_plan_can_be_approved(trace, tmp_path):
    begin(trace)
    say(trace, 1, "unexpected", "Errors began before the release")
    for log in (trace, Trace("RUN", tmp_path)):  # also after a restart
        with pytest.raises(NotAllowed, match="triage the report again"):
            answer_card(log, PLAN[1], True, "asha")
    assert "action_started" not in lines(trace)
    assert answer_card(trace, PLAN[1], False, "asha") == "rejected by asha"


def test_a_stop_that_comes_while_an_action_is_approved_still_holds_it_back(trace, monkeypatch):
    begin(trace)
    write = Trace.add

    def add(self, step, *args, **values):
        write(self, step, *args, **values)
        if step == "approval":  # a second person reports at this very moment
            say(self, 1, "unexpected", "Errors began before the release")
    monkeypatch.setattr(Trace, "add", add)
    with pytest.raises(NotAllowed, match="triage the report again"):
        approve(trace, PLAN[1])
    assert "action_started" not in lines(trace) and lines(trace)[-1] == "action_blocked"


def test_after_a_stop_an_action_freed_by_the_settings_does_not_run_either(trace):
    begin(trace)
    say(trace, 1, "unexpected", "Errors began before the release")
    freed = PlannedAction(**PLAN[0].model_dump() | {"needs_approval": False})
    with pytest.raises(NotAllowed, match="triage the report again"):
        MockTools(trace).run(freed, None)
    assert "action_started" not in lines(trace)


# What can be followed

def test_only_a_cited_runbook_can_be_followed(trace):
    for other in ("RB-05", "RB-99", "DEP-1", ""):
        with pytest.raises(NotAllowed, match="does not cite"):
            begin(trace, other)
    assert "guide_started" not in lines(trace)


def test_an_unsure_answer_is_settled_first(tmp_path):
    trace = decided(tmp_path, route="person")
    with pytest.raises(NotAllowed, match="settle"):
        begin(trace)
    settle(trace, PersonAnswer(type="regression", urgency="P2", by="asha", at=NOW))
    begin(trace)
    assert now(trace) == 1


def test_one_runbook_after_the_other_and_each_once(trace):
    begin(trace)
    with pytest.raises(NotAllowed, match="RB-04 is not finished"):
        begin(trace, "RB-06")
    for n in range(1, 5):
        say(trace, n, "skipped", "Not needed")
    with pytest.raises(NotAllowed, match="No step is open"):
        say(trace, 5, "skipped", "Not needed")
    with pytest.raises(NotAllowed, match="RB-04 was already followed"):
        begin(trace)
    begin(trace, "RB-06")
    assert now(trace) == 1 and follow(trace.events(), WORLD).runbook.id == "RB-06"


def test_no_guide_before_the_triage_is_finished(tmp_path):
    trace = Trace("RUN", tmp_path)
    trace.add("report")
    with pytest.raises(NotAllowed, match="not finished"):
        begin(trace)


def test_the_guide_goes_on_after_a_restart(trace, tmp_path):
    begin(trace)
    say(trace, 1, "skipped", "They know already", by="ravi")
    guide = follow(Trace("RUN", tmp_path).events(), WORLD)
    assert guide.now == 2 and guide.reports[0]["by"] == "ravi"
