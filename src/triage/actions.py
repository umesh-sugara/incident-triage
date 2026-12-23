"""What a person decided, the mock tools, and the check that stands in front of every one of them.

Nothing real is touched. There is no tool to close an incident or lower its urgency.
"""

import re
from datetime import datetime
from threading import Lock

from triage.decide import SAFETY
from triage.models import (
    HIGH_IMPACT, TYPE_NAMES, Approval, Decision, PersonAnswer, PlannedAction, TraceEvent,
)
from triage.safety import minimum_urgency
from triage.trace import Trace

ONE_AT_A_TIME = Lock()  # so two clicks at the same moment cannot both count
OUT_OF_DATE = "Something new came up in the step guide, so triage the report again with it"


class NotAllowed(Exception):
    """The action did not run. The message says why."""


def check(action: PlannedAction, approval: Approval | None) -> None:
    """The name decides whether approval is needed, not only the label on the action."""
    if action.name not in HIGH_IMPACT and not action.needs_approval and approval is None:
        return
    if approval is None:
        raise NotAllowed(f"{action.id} {action.name}: not approved yet")
    if not approval.approved:
        raise NotAllowed(f"{action.id} {action.name}: rejected by {approval.by}")
    if approval.action_id != action.id or approval.exact_action != action:
        raise NotAllowed(f"{action.id} {action.name}: changed after approval, so it needs a new approval")


def pretend(action: PlannedAction) -> str:
    return f"[mock] {action.name} on {action.target}: {action.detail}"


class MockTools:
    """Runs each action of one run at most once. The run's log is the record of what has started,
    so a restart does not forget it, and an action that cannot be logged does not run."""

    def __init__(self, trace: Trace):
        self.trace = trace

    def run(self, action: PlannedAction, approval: Approval | None) -> str:
        self.trace.add("approval", input=action, output=approval)
        try:
            check(action, approval)
            with ONE_AT_A_TIME:
                self._start(action)
        except NotAllowed as refused:
            self.trace.add("action_blocked", input=action, output=str(refused))
            raise
        said = pretend(action)
        self.trace.add("action_done", input=action, output=said)
        return said

    def _start(self, action: PlannedAction) -> None:
        if not re.fullmatch(rf"{self.trace.run_id}-A[1-9][0-9]*", action.id):
            raise NotAllowed(f"{action.id} {action.name}: belongs to a different run")
        try:
            events = self.trace.events()
            steps = [(e.step, e.output) for e in events
                     if e.step in ("approval", "action_started") and e.input["id"] == action.id]
            rejected = [o["by"] for step, o in steps if step == "approval" and o and not o["approved"]]
            stopped = stop_reason(events)  # it may have come since the approval was checked
        except (ValueError, TypeError, KeyError):
            raise NotAllowed(f"{action.id} {action.name}: the log of this run is damaged, so it "
                             "cannot be ruled out that the action has already run") from None
        if any(step == "action_started" for step, _ in steps):
            raise NotAllowed(f"{action.id} {action.name}: has already run")
        if rejected:
            raise NotAllowed(f"{action.id} {action.name}: was already rejected by {rejected[0]}")
        if stopped:
            raise NotAllowed(OUT_OF_DATE)
        self.trace.add("action_started", input=action)


def settle(trace: Trace, answer: PersonAnswer) -> None:
    """A person confirms or corrects the type and urgency. Once per run, never below the safety
    minimum, and a duplicate never below the open incident it repeats."""
    with ONE_AT_A_TIME:
        events = trace.events()
        decision = decision_in(events)
        if earlier := settled_by(events):
            raise NotAllowed(f"The answer was already settled by {earlier}")
        flags = [*decision.safety_flags, *([answer.type] if answer.type in SAFETY else [])]
        lowest = minimum_urgency(flags)
        if lowest and answer.urgency > lowest:  # "P4" > "P1" means less urgent
            raise NotAllowed(f"{TYPE_NAMES[flags[0]]} is suspected, so the urgency cannot be set "
                             f"below {lowest} here")
        if answer.type == "duplicate" and (link := decision.duplicate_of):
            known = next((e.output["moment"]["open_incidents"] for e in events if e.step == "lookups"), [])
            lowest = next((i["urgency"] for i in known if i["id"] == link), decision.final_urgency)
            if answer.urgency > lowest:
                raise NotAllowed(f"This repeats {link}, which is {lowest}, so it cannot be less urgent. "
                                 "If it is something else, choose another type")
        trace.add("person_answer", output=answer)


def answer_card(trace: Trace, shown: PlannedAction, approved: bool, by: str) -> str:
    """A person approves or rejects one action. `shown` is the action as the person saw it. What
    runs is the action in the log, and only if the two are the same. Says what happened."""
    answer = Approval(action_id=shown.id, exact_action=shown, approved=approved, by=by,
                      at=datetime.now())
    with ONE_AT_A_TIME:  # so an action cannot start while its rejection is being written
        events = trace.events()
        decision = decision_in(events)
        planned = next((a for a in decision.actions if a.id == shown.id), None)
        problem = None
        if not planned:
            problem = f"{shown.id} is not an action of this run"
        elif shown != planned:
            problem = f"{shown.id} {planned.name}: is not what was shown, so load the page again"
        elif approved and decision.route == "person" and not settled_by(events):
            problem = "The answer is unsure: a person must settle its type and urgency first"
        elif approved and stop_reason(events):
            problem = OUT_OF_DATE
        elif not approved and any(e.step == "action_started" and e.input["id"] == shown.id
                                  for e in events):
            problem = f"{shown.id} {planned.name}: has already run, so it cannot be rejected"
        if problem:
            trace.add("action_blocked", input=shown, output=problem)
            raise NotAllowed(problem)
        if not approved:
            trace.add("approval", input=planned, output=answer)
            return f"rejected by {answer.by}"
    return MockTools(trace).run(planned, answer)


def decision_in(events: list[TraceEvent]) -> Decision:
    found = next((e.output for e in events if e.step == "decision"), None)
    if not found:
        raise NotAllowed("The triage of this report is not finished")
    return Decision.model_validate(found)


def settled_by(events: list[TraceEvent]) -> str | None:
    return next((e.output["by"] for e in events if e.step == "person_answer"), None)


def stop_reason(events: list[TraceEvent]) -> str | None:
    """Why the step guide ended before its last step. From then on the plan is out of date."""
    return next((e.output["stops"] for e in events if e.step == "guide_step" and e.output["stops"]), None)
