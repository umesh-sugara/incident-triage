"""Joins the safety rules, the answer and the second opinion into one decision. If that is not certain
enough, a reviewer may be asked, and its answer is joined in the same way.

The answer is the AI's, or that of the points if every model failed. The second opinion comes from
a decision model, otherwise from the points. It never replaces the answer: it can add a safety
flag, raise the urgency and send the incident to a person.

Nothing here can take the urgency below the safety minimum, or below an open incident that either
of the two says this one repeats.
"""

from typing import get_args

from triage.models import (
    HIGH_IMPACT, NO_LINK, TYPE_NAMES, Decision, Estimate, PlannedAction, Point, SafetyFlag, Sign,
    TriageResult, Urgency,
)
from triage.safety import minimum_urgency
from triage.settings import Automation

SAFETY = get_args(SafetyFlag)
LIKELY = 0.5  # from here on the decision model says yes to a safety problem. Not a setting.


def decide(*, run_id: str, signs: list[Sign], points: list[Point], score: float,
           points_answer: TriageResult, ai_answer: TriageResult | None, ai_failed: bool,
           estimate: Estimate | None, estimate_failed: bool, opened: set[str],
           open_urgency: dict[str, Urgency], threshold: float, minimum_probability: float,
           automation: Automation) -> Decision:
    """`threshold` is for the score of the points, `minimum_probability` for an estimate."""
    answer, second = ai_answer or points_answer, estimate or points_answer
    first_name = "The AI" if ai_answer else "The scoring rules"
    second_name = "the decision model" if estimate else "the scoring rules"
    likely: dict[SafetyFlag, float] = {}
    chosen = [estimate.type] if estimate and estimate.type in SAFETY else []
    if estimate:
        score, threshold = estimate.type_probabilities[answer.type], minimum_probability
        likely = {f: p for f, p in estimate.flag_probabilities.items() if p >= LIKELY}

    # Each of them may find what the others miss.
    flags = list(dict.fromkeys([*(s.flag for s in signs), *likely, *chosen,
                                *([answer.type] if answer.type in SAFETY else [])]))
    lowest = minimum_urgency(flags)
    link = answer.duplicate_of
    if estimate and not link and answer.type in SAFETY:
        link = estimate.duplicate_of  # so that the open incident is not overlooked
    link = link if link in open_urgency else None

    why = [f"{TYPE_NAMES[s.flag]}: {s.reason}" for s in signs]
    why += [f"{TYPE_NAMES[f]}: the decision model gives this a probability of {p:.2f}"
            for f, p in likely.items()]
    why += [f"{TYPE_NAMES[f]}: the decision model chose this type" for f in chosen if f not in likely]
    urgency, floors = answer.urgency, {}
    if (i := second.duplicate_of) in open_urgency:
        floors[f"{i} (linked by {second_name})"] = open_urgency[i]
    if (ai_answer or estimate) and (i := answer.duplicate_of) in open_urgency:
        floors[f"{i} (linked by {first_name[0].lower()}{first_name[1:]})"] = open_urgency[i]
    if lowest:
        floors = {"the safety rules": lowest} | floors
    reason = min(floors, key=floors.get, default=None)
    if reason and floors[reason] < urgency:  # "P1" < "P4"
        why.append(f"Urgency raised from {urgency} to {floors[reason]}, the minimum set by {reason}")
        urgency = floors[reason]

    unsure = []
    if ai_failed:
        unsure.append("No AI model gave a usable answer, so this is the answer of the scoring rules")
    if estimate_failed:
        unsure.append("No decision model gave a usable answer, so the second opinion is that of "
                      "the scoring rules")
    if score < threshold:
        unsure.append(f"Confidence score {score:.2f} is below the required {threshold:.2f}")
    if ai_answer and not ai_answer.sure:
        unsure.append("The AI marked its own answer as uncertain")
    if answer.type != second.type:
        unsure.append(f"{first_name} chose the type {TYPE_NAMES[answer.type]}, "
                      f"{second_name} chose {TYPE_NAMES[second.type]}")
    if estimate and estimate.urgency != urgency:
        unsure.append(f"The urgency is {urgency}, the decision model chose {estimate.urgency}")
    if estimate and flags and answer.type == estimate.type and answer.type not in SAFETY:
        unsure.append("There is a sign of a safety problem, but the chosen type is "
                      f"{TYPE_NAMES[answer.type]}")
    if estimate and not flags:
        # A possible safety problem must be ruled out as surely as the type must be known.
        unsure += [f"{TYPE_NAMES[f]} is not ruled out: the decision model gives it a probability "
                   f"of {p:.2f}" for f, p in not_ruled_out(estimate, minimum_probability).items()]
    if answer.duplicate_of and not link:
        unsure.append(f"{answer.duplicate_of} is not an open incident, so the link was removed")
    if answer.duplicate_of != second.duplicate_of:
        unsure.append(f"{first_name} link{'s' if ai_answer else ''} "
                      f"{answer.duplicate_of or 'no incident'}, "
                      f"{second_name} link{'s' if estimate else ''} "
                      f"{second.duplicate_of or 'no incident'}")
    elif estimate and (p := estimate.link_probabilities.get(link or NO_LINK, 1)) < minimum_probability:
        unsure.append(f"{'The link to ' + link if link else 'That it repeats no open incident'} "
                      f"has a probability of only {p:.2f}")
    if never_opened := [i for i in answer.evidence_ids if i not in opened]:
        unsure.append(f"Cited without being opened, so removed: {', '.join(never_opened)}")
    route = "person" if unsure else "approval"

    may_run_alone = route == "approval" and not flags and score >= automation.minimum_score
    actions = [
        PlannedAction(**action.model_dump(), id=f"{run_id}-A{n}",
                      impact="high" if action.name in HIGH_IMPACT else "low",
                      needs_approval=action.name in HIGH_IMPACT or not may_run_alone
                      or action.name not in automation.allowed_actions)
        for n, action in enumerate(answer.actions, 1)]
    return Decision(
        safety_flags=flags, min_urgency=lowest, points=points,
        second_opinion=estimate.model if estimate else "scoring rules", score=score,
        final_type=answer.type, final_urgency=urgency, duplicate_of=link,
        evidence_ids=[i for i in answer.evidence_ids if i in opened],
        unknowns=answer.unknowns, actions=actions, route=route, why=why + unsure)


def not_ruled_out(estimate: Estimate, minimum_probability: float) -> dict[SafetyFlag, float]:
    return {f: p for f, p in estimate.flag_probabilities.items() if 1 - p < minimum_probability}


def worth_a_review(decision: Decision, ai_answer: TriageResult | None, estimate: Estimate | None,
                   minimum_probability: float) -> bool:
    """Only for an answer that two AI opinions were not certain of. A possible safety problem goes
    straight to a person, also when it is only not ruled out: two language models that agree are
    no proof that it is absent."""
    return bool(decision.route == "person" and not decision.safety_flags and ai_answer and estimate
                and not not_ruled_out(estimate, minimum_probability))


def after_review(first: Decision, review: TriageResult | None,
                 open_urgency: dict[str, Urgency]) -> Decision:
    """A sure reviewer with the same result settles the answer. In every other case a person decides
    and reads what the reviewer says. The first answer stays as it is, and so does the approval of
    its actions: a reviewer can only add a safety flag and raise the urgency."""
    if not review:
        return first.model_copy(update={"why": [
            *first.why, "The reviewer gave no usable answer, so a person decides"]})
    flags = [*first.safety_flags, *([review.type] if review.type in SAFETY else [])]
    lowest = minimum_urgency(flags)
    urgency = min(filter(None, [first.final_urgency, review.urgency, lowest,
                                open_urgency.get(review.duplicate_of)]))  # "P1" < "P4"

    differs = []
    if not review.sure:
        differs.append("The reviewer marked its own answer as uncertain")
    if review.type != first.final_type:
        differs.append(f"The reviewer chose the type {TYPE_NAMES[review.type]}")
    if review.urgency != first.final_urgency:
        differs.append(f"The reviewer chose the urgency {review.urgency}, not {first.final_urgency}")
    if review.duplicate_of != first.duplicate_of:
        differs.append(f"The reviewer links {review.duplicate_of or 'no incident'}, "
                       f"not {first.duplicate_of or 'no incident'}")
    if urgency < first.final_urgency:
        differs.append(f"Urgency raised from {first.final_urgency} to {urgency} after the review")
    return first.model_copy(update={
        "safety_flags": flags, "min_urgency": lowest, "final_urgency": urgency,
        "route": "person" if differs else "approval",
        "why": [*first.why, *(differs or ["A reviewer on another model worked it out again, came to the "
                                          "same result and is sure of it"])]})
