"""No action runs without a person approving that exact action, and none runs twice."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event, Thread

import pytest

from examples import NOW
from triage.actions import MockTools, NotAllowed, answer_card, settle
from triage.models import Approval, Decision, PersonAnswer, PlannedAction
from triage.trace import Trace


def action(name="rollback", impact="high", needs_approval=True, **change) -> PlannedAction:
    values = dict(id="RUN-A1", name=name, target="chat-service", detail="Undo DEP-1",
                  impact=impact, needs_approval=needs_approval)
    return PlannedAction(**(values | change))


def yes(planned, approved=True, **change) -> Approval:
    values = dict(action_id=planned.id, exact_action=planned, approved=approved, by="asha", at=NOW)
    return Approval(**(values | change))


@pytest.fixture
def trace(tmp_path) -> Trace:
    return Trace("RUN", tmp_path)


def steps(trace) -> list[str]:
    return [e.step for e in trace.events()]


def test_an_approved_action_runs_and_says_it_is_a_mock(trace):
    said = MockTools(trace).run(action(), yes(action()))
    assert "mock" in said.lower() and "chat-service" in said


@pytest.mark.parametrize("name", ["rollback", "restart_service", "turn_off_feature",
                                  "post_status_page", "create_ticket"])
def test_nothing_runs_without_approval(trace, name):
    with pytest.raises(NotAllowed):
        MockTools(trace).run(action(name), None)
    assert steps(trace) == ["approval", "action_blocked"]


def test_a_refused_action_does_not_run(trace):
    with pytest.raises(NotAllowed):
        MockTools(trace).run(action(), yes(action(), approved=False))


@pytest.mark.parametrize("change", [
    {"target": "payment-service"}, {"detail": "Undo DEP-2"}, {"name": "restart_service"},
    {"id": "RUN-A2"},
])
def test_if_any_detail_changes_the_old_approval_is_void(trace, change):
    old = yes(action())
    with pytest.raises(NotAllowed):
        MockTools(trace).run(action(**change), old)


def test_an_action_and_an_approval_cannot_be_changed_once_made():
    planned = action()
    approval, refusal = yes(planned), yes(planned, approved=False)
    for thing, field, value in [(planned, "target", "payment-service"), (refusal, "approved", True),
                                (approval.exact_action, "name", "restart_service"),
                                (approval, "exact_action", action(target="payment-service"))]:
        with pytest.raises(ValueError, match="frozen"):
            setattr(thing, field, value)


def test_an_approval_whose_id_and_action_disagree_is_void(trace):
    with pytest.raises(NotAllowed):
        MockTools(trace).run(action(), yes(action(), action_id="RUN-A9"))


def test_one_approval_runs_the_action_once_even_after_a_restart(trace, tmp_path):
    MockTools(trace).run(action(), yes(action()))
    with pytest.raises(NotAllowed, match="already"):
        MockTools(trace).run(action(), yes(action()))
    with pytest.raises(NotAllowed, match="already"):
        MockTools(Trace("RUN", tmp_path)).run(action(), yes(action()))


def test_two_clicks_at_the_same_time_run_the_action_once(trace, monkeypatch):
    read, first_is_reading, second_is_reading = trace.events, Event(), Event()

    def events():
        seen = read()
        if first_is_reading.is_set():
            second_is_reading.set()
        else:
            first_is_reading.set()
            second_is_reading.wait(0.5)  # without the lock, the second click gets here in time
        return seen
    monkeypatch.setattr(trace, "events", events)

    def click():
        try:
            return MockTools(trace).run(action(), yes(action()))
        except NotAllowed:
            return None
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(click)
        assert first_is_reading.wait(5)
        second = pool.submit(click)
        assert [bool(first.result()), bool(second.result())] == [True, False]
    monkeypatch.undo()
    assert steps(trace).count("action_started") == 1


def test_lines_written_at_the_same_time_do_not_damage_the_log(trace):
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda n: trace.add("step", output="x" * 500), range(200)))
    assert len(trace.events()) == 200


@pytest.mark.parametrize("damage", ['{"run_id":"RUN","step":"act', "\n"])
def test_nothing_runs_when_the_log_is_damaged(trace, damage):
    trace.add("report")
    with trace.path.open("a", encoding="utf-8", newline="\n") as log:
        log.write(damage)
    with pytest.raises(NotAllowed, match="log"):
        MockTools(trace).run(action(), yes(action()))


def test_a_refusal_cannot_be_copied_into_an_approval():
    with pytest.raises(TypeError):
        yes(action(), approved=False).model_copy(update={"approved": True})
    assert yes(action()).model_copy() == yes(action())


def test_an_action_of_another_run_does_not_run(trace):
    for id in ("OTHER-A1", "RUN-A1-A1", "RUN-Ax", "RUN", "RUN-A01", "RUN-A\u0663"):
        other = action(id=id)
        with pytest.raises(NotAllowed, match="different run"):
            MockTools(trace).run(other, yes(other))


def test_a_high_impact_action_marked_free_still_needs_approval(trace):
    with pytest.raises(NotAllowed):
        MockTools(trace).run(action(needs_approval=False), None)
    with pytest.raises(NotAllowed):  # a wrong impact label does not help either
        MockTools(trace).run(action(impact="low", needs_approval=False), None)


def test_a_low_impact_action_that_settings_freed_runs(trace):
    free = action("create_ticket", impact="low", needs_approval=False)
    assert "mock" in MockTools(trace).run(free, None).lower()


def test_an_approval_needs_a_name():
    with pytest.raises(ValueError):
        yes(action(), by=" ")


def test_the_log_shows_the_approval_the_start_and_the_end(trace):
    MockTools(trace).run(action(), yes(action()))
    assert steps(trace) == ["approval", "action_started", "action_done"]
    assert trace.events()[0].output["by"] == "asha"


def fails_at(trace, monkeypatch, step):
    real = trace.add

    def add(name, *args, **more):
        if name == step:
            raise OSError("disk full")
        real(name, *args, **more)
    monkeypatch.setattr(trace, "add", add)


@pytest.mark.parametrize("step", ["approval", "action_started"])
def test_an_action_that_cannot_be_logged_does_not_run(trace, monkeypatch, step):
    ran = []
    monkeypatch.setattr("triage.actions.pretend", ran.append)
    fails_at(trace, monkeypatch, step)
    with pytest.raises(OSError):
        MockTools(trace).run(action(), yes(action()))
    assert ran == []


def test_if_only_the_last_line_is_lost_the_log_still_shows_it_started(trace, monkeypatch, tmp_path):
    fails_at(trace, monkeypatch, "action_done")
    with pytest.raises(OSError):
        MockTools(trace).run(action(), yes(action()))
    again = Trace("RUN", tmp_path)
    assert steps(again)[-1] == "action_started"
    with pytest.raises(NotAllowed, match="already"):
        MockTools(again).run(action(), yes(action()))


def test_a_run_id_cannot_point_outside_the_log_folder(tmp_path):
    for bad in ("../escape", "a/b", "a\\b", "", "C:x"):
        with pytest.raises(ValueError):
            Trace(bad, tmp_path)


def test_a_report_with_odd_line_breaks_does_not_break_the_log(trace):
    trace.add("report", output="one\u2028two\u0085three\nfour\r\nfive")
    assert trace.events()[0].output == "one\u2028two\u0085three\nfour\r\nfive"


def test_a_rejected_action_stays_rejected(trace, tmp_path):
    with pytest.raises(NotAllowed, match="rejected by asha"):
        MockTools(trace).run(action(), yes(action(), approved=False))
    for log in (trace, Trace("RUN", tmp_path)):  # also after a restart
        with pytest.raises(NotAllowed, match="already rejected by asha"):
            MockTools(log).run(action(), yes(action(), by="ravi"))
    other = action(id="RUN-A2")
    assert "mock" in MockTools(trace).run(other, yes(other)).lower()


# What the page calls: a person settles the answer, then answers one card after the other.

def decided(trace, route="approval", flags=(), actions=None, **change) -> Decision:
    values = dict(
        safety_flags=list(flags), min_urgency="P1" if flags else None, points=[],
        second_opinion="scoring rules", score=0.9, final_type="regression",
        final_urgency="P1" if flags else "P3", duplicate_of=None, evidence_ids=[], unknowns=[],
        actions=actions or [action()], route=route, why=[])
    decision = Decision(**(values | change))
    trace.add("decision", output=decision)
    return decision


def person(type="regression", urgency="P3", by="asha") -> PersonAnswer:
    return PersonAnswer(type=type, urgency=urgency, by=by, at=NOW)


def test_a_card_runs_the_action_that_the_person_saw(trace):
    decided(trace)
    assert "chat-service" in answer_card(trace, action(), True, "asha")
    approval = next(e for e in trace.events() if e.step == "approval").output
    assert approval["by"] == "asha" and approval["exact_action"]["detail"] == "Undo DEP-1"


@pytest.mark.parametrize("change", [
    {"target": "payment-service"}, {"detail": "Undo DEP-2"}, {"name": "create_ticket"},
    {"impact": "low"}, {"needs_approval": False}, {"id": "RUN-A2"}])
def test_a_card_that_shows_something_else_than_the_log_is_refused(trace, change):
    decided(trace)
    for approved in (True, False):
        with pytest.raises(NotAllowed):
            answer_card(trace, action(**change), approved, "asha")
        assert steps(trace)[-1] == "action_blocked"
    assert "action_started" not in steps(trace)
    assert "chat-service" in answer_card(trace, action(), True, "asha")  # it was not rejected either


def test_a_rejected_card_does_not_run_later(trace):
    decided(trace)
    assert answer_card(trace, action(), False, "asha") == "rejected by asha"
    assert steps(trace) == ["decision", "approval"]  # a choice of the person, not a refusal
    with pytest.raises(NotAllowed, match="already rejected by asha"):
        answer_card(trace, action(), True, "ravi")
    assert "action_started" not in steps(trace)


def test_an_action_that_has_run_cannot_be_rejected_any_more(trace):
    """Otherwise the person would believe that they stopped it."""
    decided(trace)
    answer_card(trace, action(), True, "asha")
    with pytest.raises(NotAllowed, match="already run"):
        answer_card(trace, action(), False, "ravi")
    assert steps(trace)[-1] == "action_blocked"


def test_a_rejection_that_comes_while_the_action_starts_is_not_confirmed(tmp_path):
    """The action runs in this case, so nobody may be told that it was rejected."""
    said = []

    def reject():
        try:
            said.append(answer_card(Trace("RUN", tmp_path), action(), False, "ravi"))
        except NotAllowed as refused:
            said.append(str(refused))

    class Slow(Trace):
        def add(self, step, *values, **more):
            if step == "action_started":  # allowed, but not in the log yet
                second.start()
                second.join(0.3)
            super().add(step, *values, **more)
    second, trace = Thread(target=reject), Slow("RUN", tmp_path)
    decided(trace)
    assert "mock" in answer_card(trace, action(), True, "asha").lower()
    second.join()
    assert len(said) == 1 and "already run" in said[0]


def test_no_card_can_be_answered_before_the_triage_is_finished(trace):
    trace.add("report")
    with pytest.raises(NotAllowed, match="not finished"):
        answer_card(trace, action(), True, "asha")
    with pytest.raises(NotAllowed, match="not finished"):
        settle(trace, person())


def test_an_unsure_answer_must_be_settled_before_any_action(trace):
    decided(trace, route="person")
    with pytest.raises(NotAllowed, match="settle"):
        answer_card(trace, action(), True, "asha")
    assert "action_started" not in steps(trace) and steps(trace)[-1] == "action_blocked"
    settle(trace, person())
    assert "mock" in answer_card(trace, action(), True, "asha").lower()


def test_an_action_can_be_rejected_before_the_answer_is_settled(trace):
    decided(trace, route="person")
    assert answer_card(trace, action(), False, "asha") == "rejected by asha"


def test_an_answer_is_settled_once(trace):
    decided(trace)  # a person may also correct an answer that went straight to approval
    settle(trace, person("low_severity", "P4"))
    with pytest.raises(NotAllowed, match="already settled by asha"):
        settle(trace, person("regression", "P2", by="ravi"))
    assert [e.output["type"] for e in trace.events() if e.step == "person_answer"] == ["low_severity"]


def test_two_people_cannot_settle_the_answer_at_the_same_moment(trace):
    decided(trace)

    def click(n):
        try:
            settle(trace, person(by=f"person {n}"))
            return True
        except NotAllowed:
            return False
    with ThreadPoolExecutor(8) as pool:
        assert sum(pool.map(click, range(8))) == 1


@pytest.mark.parametrize(("flags", "type"), [
    (["security_privacy"], "low_severity"), (["data_loss"], "data_loss"), ([], "wide_outage")])
def test_a_person_cannot_go_below_the_safety_minimum_here(trace, flags, type):
    decided(trace, route="person", flags=flags)
    for urgency in ("P2", "P3", "P4"):
        with pytest.raises(NotAllowed, match="P1"):
            settle(trace, person(type, urgency))
    assert "person_answer" not in steps(trace)
    settle(trace, person(type, "P1"))


def repeats(trace, incident="INC-905", urgency="P2"):
    trace.add("lookups", output={"moment": {"open_incidents": [{"id": "INC-905", "urgency": "P2"}]}})
    decided(trace, final_type="duplicate", final_urgency=urgency, duplicate_of=incident)


def test_a_person_cannot_set_a_duplicate_below_the_open_incident_it_repeats(trace):
    repeats(trace)
    for urgency in ("P3", "P4"):
        with pytest.raises(NotAllowed, match="INC-905, which is P2"):
            settle(trace, person("duplicate", urgency))
    assert "person_answer" not in steps(trace)
    settle(trace, person("duplicate", "P2"))


def test_a_person_who_says_it_is_something_else_is_not_bound_by_the_link(trace):
    repeats(trace)
    settle(trace, person("low_severity", "P4"))
    assert steps(trace)[-1] == "person_answer"


def test_a_link_to_an_incident_the_log_does_not_know_keeps_the_urgency(trace):
    repeats(trace, "INC-1", "P1")
    with pytest.raises(NotAllowed, match="INC-1, which is P1"):
        settle(trace, person("duplicate", "P2"))


def test_without_a_safety_sign_a_person_may_choose_any_urgency(trace):
    decided(trace, route="person")
    settle(trace, person("low_severity", "P4"))


def test_there_is_no_tool_to_close_an_incident_or_lower_its_urgency():
    with pytest.raises(ValueError):
        action("close_incident")
    assert not [n for n in dir(MockTools) if "close" in n or "lower" in n]
