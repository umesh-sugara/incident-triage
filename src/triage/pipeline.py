"""One incident from start to end. Used by the web page and by the evaluation run."""

from dataclasses import dataclass

from triage.agent import Answered, ask_decision_model, run_agent, run_reviewer
from triage.decide import after_review, decide, worth_a_review
from triage.llm import (
    Ask, Embed, Judge, ask as ask_provider, embed as embed_provider, judge as judge_provider,
)
from triage.models import Decision, Estimate, Incident, Moment, Sign, TriageResult, World
from triage.safety import find_signs
from triage.score import score
from triage.settings import Settings
from triage.sources import Sources
from triage.trace import Trace


@dataclass(frozen=True)
class Outcome:
    """What the AI said, what the second opinion was, what the reviewer said if one was needed, and
    what the code decided. Kept apart.
    `opened` are the documents behind the answer that was used: the AI's own, or the code's."""

    signs: list[Sign]
    ai: TriageResult | None
    estimate: Estimate | None
    points: TriageResult
    review: Answered | None
    decision: Decision
    opened: set[str]


def triage(incident: Incident, sources: Sources, settings: Settings, trace: Trace,
           ask: Ask = ask_provider, judge: Judge = judge_provider,
           embed: Embed = embed_provider) -> Outcome:
    trace.add("report", output=incident)

    services = sources.services()
    unknown = incident.service if incident.service not in services else None
    if unknown:  # the report is not checked data, and a wrong name must not stop the safety rules
        incident = incident.model_copy(update={"service": None})
    moment = Moment(health=[sources.health(name) for name in services],
                    deployments=sources.deployments(), open_incidents=sources.open_incidents())
    world = World(services, {r.id: r for r in sources.runbooks()},
                  {i.id: i for i in sources.past_incidents()})
    trace.add("lookups", output={"moment": moment, "opened": sorted(sources.opened),
                                 "unknown_service": unknown})

    signs = find_signs(incident, moment, services)
    trace.add("safety", output=signs)

    use_ai = settings.agent.mode != "off"
    first = run_agent(incident, sources, settings, trace, ask, embed) if use_ai else None
    ai, opened = (first.answer, first.opened) if first else (None, sources.opened)

    second = settings.decision_model.enabled
    estimate = ask_decision_model(incident, sources, settings, trace, judge) if second else None

    scored = score(incident, moment, world, signs)
    trace.add("points", output={"answer": scored.answer, "points": scored.points,
                                "score": scored.score})

    open_urgency = {i.id: i.urgency for i in moment.open_incidents}
    decision = decide(
        run_id=trace.run_id, signs=signs, points=scored.points, score=scored.score,
        points_answer=scored.answer, ai_answer=ai, ai_failed=use_ai and not ai,
        estimate=estimate, estimate_failed=second and not estimate, opened=opened,
        open_urgency=open_urgency,
        threshold=settings.scoring_rules.minimum_score,
        minimum_probability=settings.decision_model.minimum_probability,
        automation=settings.automation)
    review = None
    if settings.reviewer.enabled and worth_a_review(decision, ai, estimate,
                                                    settings.decision_model.minimum_probability):
        review = run_reviewer(incident, sources, settings, trace, first.model, ask, embed)
        decision = after_review(decision, review and review.answer, open_urgency)
    trace.add("decision", output=decision, input={
        "ai": ai, "estimate": estimate, "points": scored.answer,
        "review": review and {"model": review.model, "answer": review.answer}})
    return Outcome(signs, ai, estimate, scored.answer, review, decision, opened)
