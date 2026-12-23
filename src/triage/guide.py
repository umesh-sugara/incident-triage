"""Leads a person through a runbook that the answer cites, one step at a time.

The steps are the runbook's own words: no AI is asked and nothing is added. The guide runs nothing. If
a step is one of the proposed actions, that action still needs its own approval in actions.py, and the
step counts as done only after it has run. The log is the record, as it is for the actions.

A result that was not expected, or a sign of another safety problem, ends the guide. The plan was made
without knowing it, so nothing more of that plan can be approved and the report is triaged again.
"""

from dataclasses import dataclass

from triage.actions import ONE_AT_A_TIME, OUT_OF_DATE, NotAllowed, decision_in, settled_by, stop_reason
from triage.models import (
    ACTION_NAMES, TYPE_NAMES, Incident, Moment, Runbook, RunbookStep, StepReport, TraceEvent, World,
)
from triage.safety import find_signs
from triage.trace import Trace


@dataclass(frozen=True)
class Guide:
    """How far a person has come in a runbook, read from the log."""

    runbook: Runbook
    reports: list[dict]
    stopped: str | None

    @property
    def now(self) -> int | None:
        """The number of the open step. None when the guide is over."""
        n = len(self.reports) + 1
        return n if n <= len(self.runbook.steps) and not self.stopped else None

    @property
    def step(self) -> RunbookStep | None:
        return self.runbook.steps[self.now - 1] if self.now else None


def follow(events: list[TraceEvent], world: World) -> Guide | None:
    """The guide that was started last."""
    followed = _followed(events)
    if not followed:
        return None
    reports = [e.output["report"] for e in events
               if e.step == "guide_step" and e.input["runbook"] == followed[-1]]
    return Guide(world.runbooks[followed[-1]], reports, stop_reason(events))


def start(trace: Trace, world: World, runbook_id: str, by: str) -> None:
    with ONE_AT_A_TIME:
        events = trace.events()
        decision, guide = decision_in(events), follow(events, world)
        if decision.route == "person" and not settled_by(events):
            raise NotAllowed("The answer is unsure: a person must settle its type and urgency first")
        if runbook_id not in decision.evidence_ids or runbook_id not in world.runbooks:
            raise NotAllowed(f"The answer does not cite a runbook {runbook_id!r}")
        if guide and guide.stopped:
            raise NotAllowed(OUT_OF_DATE)
        if guide and guide.now:
            raise NotAllowed(f"{guide.runbook.id} is not finished")
        if runbook_id in _followed(events):
            raise NotAllowed(f"{runbook_id} was already followed")
        trace.add("guide_started", input=runbook_id, output=by)


def report(trace: Trace, world: World, step: int, said: StepReport) -> None:
    """`step` is the number of the step that the person saw."""
    with ONE_AT_A_TIME:
        events = trace.events()
        guide = follow(events, world)
        if not guide:
            raise NotAllowed("No guide was started")
        if guide.stopped:
            raise NotAllowed(OUT_OF_DATE)
        if not guide.now:
            raise NotAllowed("No step is open: every step of this runbook is answered")
        if step != guide.now:
            raise NotAllowed(f"Step {step} is not the open step, so load the page again")
        if said.result == "as_expected" and not has_run(guide.step, events):
            raise NotAllowed(f"{ACTION_NAMES[guide.step.action]} has not run in this triage. Approve its "
                             "card first, or skip the step")
        trace.add("guide_step", input={"runbook": guide.runbook.id, "step": step},
                  output={"report": said, "stops": _stops(guide, said, events, world)})


def has_run(step: RunbookStep, events: list[TraceEvent]) -> bool:
    """True if nothing has to run for this step."""
    return step.action == "look" or any(
        e.step == "action_done" and e.input["name"] == step.action for e in events)


def _followed(events: list[TraceEvent]) -> list[str]:
    return [e.input for e in events if e.step == "guide_started"]


def _stops(guide: Guide, said: StepReport, events: list[TraceEvent], world: World) -> str | None:
    """Why this report ends the guide. The safety rules read the note, whatever the person chose."""
    new = []
    if said.note:
        note = Incident(id=guide.runbook.id, text=said.note, source="employee", service=None,
                        reported_at=said.at)
        nothing_else = Moment(health=[], deployments=[], open_incidents=[])
        known = {*decision_in(events).safety_flags,
                 *(e.output["type"] for e in events if e.step == "person_answer")}
        signs = find_signs(note, nothing_else, world.services)
        new = list(dict.fromkeys(TYPE_NAMES[s.flag] for s in signs if s.flag not in known))
    where = f"Step {guide.now} of {guide.runbook.id}"
    if new:
        return f"{where}: the note has a sign of a problem that this triage did not know: {', '.join(new)}"
    return f"{where} did not go as expected" if said.result == "unexpected" else None
