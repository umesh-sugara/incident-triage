"""The final decision: safety first, then the answer, then who decides."""

import ast
from pathlib import Path

import pytest

from triage.decide import after_review, decide, worth_a_review
from triage.models import TYPE_NAMES, Estimate, Point, ProposedAction, Sign, TriageResult
from triage.settings import Automation

SRC = Path(__file__).resolve().parent.parent / "src" / "triage"
HACKED = Sign(flag="security_privacy", reason="the report says 'hacked'", evidence_ids=[])


def result(**change) -> TriageResult:
    values = dict(type="low_severity", urgency="P4", sure=True, reasoning="Looks only.",
                  evidence_ids=["RB-13"], unknowns=[], duplicate_of=None,
                  actions=[ProposedAction(name="create_ticket", target="platform", detail="Fix it")])
    return TriageResult(**(values | change))


def decision(points=None, ai=None, signs=(), score=1.0, threshold=0.6, open_urgency=None,
             opened=("RB-13", "INC-1"), automation=Automation(allowed_actions=[], minimum_score=0.9),
             ai_failed=False, estimate=None, estimate_failed=False):
    return decide(run_id="RUN", signs=list(signs), points=[], score=score,
                  points_answer=points or result(), ai_answer=ai, ai_failed=ai_failed,
                  opened=set(opened),
                  open_urgency=open_urgency or {}, threshold=threshold, automation=automation,
                  estimate=estimate, estimate_failed=estimate_failed, minimum_probability=0.9)


@pytest.mark.parametrize("said", ["P1", "P2", "P3", "P4"])
def test_urgency_never_goes_below_the_safety_minimum(said):
    d = decision(ai=result(urgency=said), signs=[HACKED])
    assert (d.min_urgency, d.final_urgency) == ("P1", "P1")
    assert d.safety_flags == ["security_privacy"]


def test_the_ai_can_raise_urgency_but_the_points_cannot_lower_it():
    assert decision(points=result(urgency="P4"), ai=result(urgency="P2")).final_urgency == "P2"


def test_a_duplicate_is_never_less_urgent_than_the_incident_it_repeats():
    d = decision(ai=result(type="duplicate", urgency="P4", duplicate_of="INC-1"),
                 open_urgency={"INC-1": "P2"})
    assert d.final_urgency == "P2" and d.duplicate_of == "INC-1"


def test_a_repeat_that_only_the_points_found_still_sets_the_lowest_urgency():
    points = result(type="duplicate", urgency="P1", duplicate_of="INC-1")
    for ai in (result(), result(type="duplicate", urgency="P4", duplicate_of="INC-2")):
        d = decision(points=points, ai=ai, open_urgency={"INC-1": "P1", "INC-2": "P4"})
        assert (d.final_urgency, d.route) == ("P1", "person")


def test_a_link_that_only_the_points_or_only_the_ai_found_goes_to_a_person():
    linked, alone = result(type="duplicate", duplicate_of="INC-1"), result(type="duplicate")
    for points, ai in (linked, alone), (alone, linked):
        d = decision(points=points, ai=ai, open_urgency={"INC-1": "P2"})
        assert d.route == "person" and any("INC-1" in w and "no incident" in w for w in d.why)
    assert decision(points=linked, ai=linked, open_urgency={"INC-1": "P2"}).route == "approval"
    assert decision(points=linked, open_urgency={"INC-1": "P2"}).route == "approval"


def test_a_link_to_an_incident_that_is_not_open_is_left_out():
    d = decision(ai=result(type="duplicate", duplicate_of="INC-999"), open_urgency={"INC-1": "P2"})
    assert d.duplicate_of is None and d.route == "person"
    assert any("INC-999" in w for w in d.why)


def test_a_sure_answer_goes_to_approval():
    assert decision(score=0.6).route == "approval"
    d = decision(ai=result(), score=0.6)
    assert d.route == "approval"


@pytest.mark.parametrize("change", [
    dict(score=0.59),                                       # points not sure enough
    dict(ai=result(sure=False)),                            # AI not sure
    dict(ai=result(type="needs_info", urgency="P3")),       # AI and points disagree
    dict(ai=result(evidence_ids=["RB-13", "INC-777"])),     # cites what was never opened
])
def test_an_unsure_answer_goes_to_a_person_and_says_why(change):
    d = decision(**change)
    assert d.route == "person" and d.why


def test_a_flagged_incident_with_low_confidence_goes_to_a_person():
    assert decision(signs=[HACKED], score=0.2).route == "person"


def test_a_document_that_was_never_opened_is_not_cited():
    d = decision(ai=result(evidence_ids=["RB-13", "INC-777"]))
    assert d.evidence_ids == ["RB-13"] and any("INC-777" in w for w in d.why)


def test_code_sets_the_impact_and_everything_needs_approval_by_default():
    d = decision(points=result(actions=[
        ProposedAction(name="create_ticket", target="platform", detail="x"),
        ProposedAction(name="rollback", target="chat-service", detail="y")]))
    assert [(a.id, a.impact, a.needs_approval) for a in d.actions] \
        == [("RUN-A1", "low", True), ("RUN-A2", "high", True)]


def test_settings_can_free_low_impact_actions_only_above_the_score():
    free = Automation(allowed_actions=["create_ticket"], minimum_score=0.9)
    assert not decision(automation=free, score=0.9).actions[0].needs_approval
    assert decision(automation=free, score=0.89).actions[0].needs_approval


def test_no_setting_can_free_a_high_impact_action():
    free = Automation.model_construct(allowed_actions=["rollback"], minimum_score=0.0)
    rollback = ProposedAction(name="rollback", target="chat-service", detail="y")
    assert decision(points=result(actions=[rollback]), automation=free).actions[0].needs_approval


def test_nothing_is_automatic_when_a_person_has_to_decide_or_safety_is_flagged():
    free = Automation(allowed_actions=["create_ticket"], minimum_score=0.0)
    assert decision(automation=free, score=0.5).actions[0].needs_approval
    assert decision(automation=free, signs=[HACKED]).actions[0].needs_approval


def test_points_are_kept_in_the_decision():
    point = Point(type="low_severity", points=45, reason="only about looks", evidence_ids=[])
    d = decide(run_id="RUN", signs=[], points=[point], score=0.45, points_answer=result(),
               ai_answer=None, ai_failed=False, opened={"RB-13"}, open_urgency={},
               threshold=0.4, estimate=None, estimate_failed=False, minimum_probability=0.9,
               automation=Automation(allowed_actions=[], minimum_score=0.9))
    assert d.points == [point] and d.score == 0.45


def test_the_rule_files_use_no_ai_network_or_files():
    allowed = {"re", "datetime", "typing", "dataclasses", "collections", "triage"}
    for name in ("safety", "score", "decide"):
        tree = ast.parse((SRC / f"{name}.py").read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                used = {a.name.split(".")[0] for a in node.names}
            elif isinstance(node, ast.ImportFrom):
                used = {node.module.split(".")[0]}
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                assert node.func.id not in {"open", "exec", "eval", "__import__"}, name
                continue
            else:
                continue
            assert used <= allowed, f"{name}.py uses {used - allowed}"


def test_an_urgency_raised_by_a_link_the_ai_did_not_make_says_who_made_it():
    d = decision(points=result(type="duplicate", urgency="P1", duplicate_of="INC-1"),
                 ai=result(urgency="P4"), open_urgency={"INC-1": "P1"})
    assert d.final_urgency == "P1" and d.duplicate_of is None
    assert any("INC-1" in w and "linked by the scoring rules" in w for w in d.why)


@pytest.mark.parametrize("type", ["security_privacy", "data_loss", "wide_outage"])
def test_a_safety_type_found_only_by_the_ai_is_p1_and_nothing_runs_alone(type):
    free = Automation(allowed_actions=["create_ticket"], minimum_score=0.0)
    d = decision(ai=result(type=type, urgency="P3"), automation=free)
    assert (d.safety_flags, d.min_urgency, d.final_urgency) == ([type], "P1", "P1")
    assert d.actions[0].needs_approval


def test_the_ai_cannot_remove_a_safety_flag():
    d = decision(ai=result(type="data_loss"), signs=[HACKED])
    assert d.safety_flags == ["security_privacy", "data_loss"]


def test_a_person_decides_when_no_ai_model_answered():
    d = decision(ai_failed=True)
    assert d.route == "person" and any("No AI model" in w for w in d.why)


# A decision model gives the second opinion

SAFETY = ["security_privacy", "data_loss", "wide_outage"]


def estimate(type="low_severity", urgency="P4", probability=0.95, duplicate_of=None, link=0.95,
             **flags):
    """`link` is the probability of `duplicate_of`, or that it repeats none of the two."""
    rest = (1 - probability) / (len(TYPE_NAMES) - 1)
    return Estimate(
        model="judge", type=type, urgency=urgency, duplicate_of=duplicate_of,
        type_probabilities={t: probability if t == type else rest for t in TYPE_NAMES},
        flag_probabilities={f: flags.get(f, 0.01) for f in SAFETY},
        link_probabilities={i: link if i == (duplicate_of or "none") else (1 - link) / 2
                            for i in ("INC-1", "INC-2", "none")})


def test_the_decision_model_replaces_the_points_as_the_second_opinion():
    points = result(type="needs_info", urgency="P3", duplicate_of="INC-1")
    d = decision(points=points, ai=result(), score=0.1, estimate=estimate(),
                 open_urgency={"INC-1": "P2"})
    assert (d.route, d.why, d.final_urgency) == ("approval", [], "P4")
    assert (d.score, d.second_opinion) == (0.95, "judge")
    alone = decision(ai=result(), score=0.7)
    assert (alone.score, alone.second_opinion) == (0.7, "scoring rules")


def test_the_score_is_the_probability_of_the_type_the_agent_chose():
    d = decision(ai=result(type="regression", urgency="P4"), estimate=estimate(probability=0.94))
    assert d.score == pytest.approx(0.01) and d.route == "person"


@pytest.mark.parametrize("change, words", [
    (dict(estimate=estimate(probability=0.89)), "0.89"),
    (dict(estimate=estimate(type="regression")), "decision model chose Regression"),
    (dict(estimate=estimate(urgency="P3")), "P3"),
    (dict(estimate=estimate(duplicate_of="INC-1")), "decision model links INC-1"),
    (dict(estimate=estimate(), ai=result(type="duplicate", duplicate_of="INC-1")), "INC-1"),
    (dict(estimate=estimate(link=0.74)), "0.74"),
    (dict(estimate=estimate("duplicate", duplicate_of="INC-1", link=0.74),
          ai=result(type="duplicate", duplicate_of="INC-1")), "INC-1 has a probability of only 0.74"),
    (dict(estimate=estimate(), ai=result(sure=False)), "uncertain"),
    (dict(estimate=estimate(), ai=result(evidence_ids=["RB-13", "INC-777"])), "INC-777"),
])
def test_any_doubt_goes_to_a_person_and_says_why(change, words):
    d = decision(**dict(ai=result(), open_urgency={"INC-1": "P4"}) | change)
    assert d.route == "person" and any(words in w for w in d.why)


@pytest.mark.parametrize("flag", SAFETY)
def test_a_probable_safety_problem_is_p1_even_when_both_choose_a_harmless_type(flag):
    free = Automation(allowed_actions=["create_ticket"], minimum_score=0.0)
    d = decision(ai=result(), estimate=estimate(**{flag: 0.5}), automation=free)
    assert (d.safety_flags, d.min_urgency, d.final_urgency, d.route) == ([flag], "P1", "P1", "person")
    assert any(TYPE_NAMES[flag] in w and "0.50" in w for w in d.why)
    assert d.actions[0].needs_approval


@pytest.mark.parametrize("flag", SAFETY)
def test_a_safety_type_chosen_by_the_decision_model_is_p1(flag):
    d = decision(ai=result(), estimate=estimate(type=flag, urgency="P3"))
    assert (d.safety_flags, d.final_urgency, d.route) == ([flag], "P1", "person")
    assert d.why[0] == f"{TYPE_NAMES[flag]}: the decision model chose this type"


@pytest.mark.parametrize("flag", SAFETY)
def test_a_safety_problem_must_be_ruled_out_as_surely_as_the_type_is_known(flag):
    d = decision(ai=result(), estimate=estimate(**{flag: 0.11}))
    assert (d.route, d.safety_flags, d.final_urgency) == ("person", [], "P4")
    assert any(TYPE_NAMES[flag] in w and "0.11" in w for w in d.why)
    assert decision(ai=result(), estimate=estimate(**{flag: 0.09})).route == "approval"


def test_an_urgent_incident_without_a_safety_flag_needs_safety_problems_ruled_out_too():
    ai = result(type="regression", urgency="P1")
    d = decision(ai=ai, estimate=estimate("regression", "P1", security_privacy=0.3))
    assert (d.route, d.safety_flags) == ("person", []) and "0.30" in d.why[0]


def test_a_safety_incident_does_not_need_the_other_two_ruled_out():
    ai = result(type="data_loss", urgency="P1")
    d = decision(ai=ai, estimate=estimate("data_loss", "P1", data_loss=0.98, security_privacy=0.3))
    assert (d.route, d.safety_flags) == ("approval", ["data_loss"])
    assert len(d.why) == 1  # the reason is not given twice


def test_a_sign_of_a_safety_problem_that_both_overlook_goes_to_a_person():
    d = decision(ai=result(urgency="P1"), signs=[HACKED], estimate=estimate(urgency="P1"))
    [_, doubt] = d.why
    assert d.route == "person" and "sign of a safety problem" in doubt


def test_an_urgency_the_decision_model_did_not_choose_goes_to_a_person():
    ai = result(type="duplicate", duplicate_of="INC-1")
    d = decision(ai=ai, estimate=estimate("duplicate", duplicate_of="INC-1"),
                 open_urgency={"INC-1": "P2"})
    assert (d.route, d.final_urgency) == ("person", "P2")
    assert d.why[-1] == "The urgency is P2, the decision model chose P4"


def test_the_decision_model_cannot_remove_a_safety_flag():
    for ai in (result(), result(type="data_loss", urgency="P1")):
        d = decision(ai=ai, signs=[HACKED], estimate=estimate())
        assert "security_privacy" in d.safety_flags
        assert (d.final_urgency, d.route) == ("P1", "person")


def test_a_safety_incident_gets_the_link_only_the_decision_model_found():
    ai, linked = result(type="data_loss", urgency="P1"), estimate("data_loss", "P1", duplicate_of="INC-1")
    d = decision(ai=ai, estimate=linked, open_urgency={"INC-1": "P1"})
    assert (d.duplicate_of, d.route) == ("INC-1", "person")
    # The agent's own link stays, and a harmless type gets none.
    both = {"INC-1": "P4", "INC-2": "P4"}
    own = decision(ai=result(type="data_loss", duplicate_of="INC-2"), estimate=linked, open_urgency=both)
    assert (own.duplicate_of, own.route) == ("INC-2", "person")
    calm = decision(ai=result(), estimate=estimate(duplicate_of="INC-1"), open_urgency=both)
    assert (calm.duplicate_of, calm.route) == (None, "person")


def test_a_link_of_the_decision_model_can_raise_urgency_and_never_lower_it():
    d = decision(ai=result(urgency="P3"), estimate=estimate(duplicate_of="INC-1"),
                 open_urgency={"INC-1": "P2"})
    assert d.final_urgency == "P2"
    assert any("P2" in w and "linked by the decision model" in w for w in d.why)
    d = decision(ai=result(urgency="P2"), estimate=estimate(duplicate_of="INC-1"),
                 open_urgency={"INC-1": "P4"})
    assert d.final_urgency == "P2"


def test_a_certain_link_and_no_open_incident_at_all_need_no_person():
    ai = result(type="duplicate", duplicate_of="INC-1")
    assert decision(ai=ai, estimate=estimate("duplicate", duplicate_of="INC-1"),
                    open_urgency={"INC-1": "P4"}).route == "approval"
    alone = Estimate(**estimate().model_dump() | {"link_probabilities": {}})
    assert decision(ai=result(), estimate=alone).route == "approval"


def test_a_person_decides_when_no_decision_model_answered():
    d = decision(ai=result(), estimate_failed=True)
    assert (d.route, d.score, d.second_opinion) == ("person", 1.0, "scoring rules")
    assert any("No decision model" in w for w in d.why)


def test_a_person_decides_when_only_the_decision_model_answered():
    d = decision(ai_failed=True, estimate=estimate())
    assert (d.route, d.final_type, d.second_opinion) == ("person", "low_severity", "judge")


def test_low_impact_actions_need_the_probability_and_not_the_points():
    free = Automation(allowed_actions=["create_ticket"], minimum_score=0.96)
    assert decision(ai=result(), score=1, estimate=estimate(), automation=free).actions[0].needs_approval
    sure = estimate(probability=0.97)
    assert not decision(ai=result(), score=0, estimate=sure, automation=free).actions[0].needs_approval


@pytest.mark.parametrize("change", [
    {"type_probabilities": {"low_severity": 1.0}}, {"flag_probabilities": {"data_loss": 0.1}},
    {"flag_probabilities": dict.fromkeys(SAFETY, 1.1)}, {"flag_probabilities": dict.fromkeys(SAFETY, True)},
    {"flag_probabilities": dict.fromkeys(SAFETY, float("nan"))},
    {"flag_probabilities": dict.fromkeys(SAFETY, "0.1")},
    {"type_probabilities": dict.fromkeys(TYPE_NAMES, 0.95)},
    {"link_probabilities": {"INC-1": 0.9, "none": 0.9}},
])
def test_an_estimate_needs_every_probability_and_options_that_add_up_to_one(change):
    with pytest.raises(ValueError):
        Estimate(**estimate().model_dump() | change)


# The reviewer: a second agent that is asked when the first two opinions were not certain enough

DOUBT = dict(ai=result(), estimate=estimate(probability=0.6))


def reviewed(review, first=DOUBT, open_urgency=None, **change):
    before = decision(**first, open_urgency=open_urgency)
    assert before.route == "person"
    assert worth_a_review(before, first.get("ai"), first.get("estimate"), 0.9)
    answer = review and result(**review)
    return before, after_review(before, answer, open_urgency or {})


def test_only_an_unsure_answer_of_both_ai_opinions_without_a_safety_flag_is_reviewed():
    def worth(**change):
        return worth_a_review(decision(**change), change.get("ai"), change.get("estimate"), 0.9)
    assert worth(**DOUBT)
    assert not worth(ai=result(), estimate=estimate())                           # already certain
    assert not worth(ai=result(sure=False))                                      # no decision model
    assert not worth(estimate=estimate(), ai_failed=True)
    assert not worth(**DOUBT | {"signs": [HACKED]})
    assert not worth(ai=result(), estimate=estimate(data_loss=0.6))


@pytest.mark.parametrize("flag", SAFETY)
def test_no_reviewer_is_asked_while_a_safety_problem_is_not_ruled_out(flag):
    for probability, asked in (0.09, True), (0.10, True), (0.11, False), (0.45, False):
        unsure = estimate(probability=0.6, **{flag: probability})
        d = decision(ai=result(), estimate=unsure)
        assert d.route == "person" and not d.safety_flags
        assert worth_a_review(d, result(), unsure, 0.9) is asked


def test_a_reviewer_who_agrees_and_is_sure_settles_the_answer():
    before, after = reviewed(dict(reasoning="Same."))
    assert after.route == "approval" and after.final_type == before.final_type
    assert after.why[:-1] == before.why and "reviewer" in after.why[-1]
    assert after.actions == before.actions and all(a.needs_approval for a in after.actions)
    assert after.evidence_ids == before.evidence_ids


@pytest.mark.parametrize("review, words", [
    (dict(sure=False), "uncertain"), (dict(type="needs_info", urgency="P3"), "Needs more information"),
    (dict(urgency="P3"), "P3"), (dict(urgency="P2"), "P2"),
    (dict(type="duplicate", duplicate_of="INC-1"), "INC-1"), (None, "no usable answer"),
])
def test_otherwise_a_person_decides_and_reads_why(review, words):
    before, after = reviewed(review, open_urgency={"INC-1": "P3"})
    assert after.route == "person" and after.why[:len(before.why)] == before.why
    assert any(words in why for why in after.why[len(before.why):])


def test_the_reviewer_can_raise_the_urgency_and_never_lower_it():
    assert reviewed(dict(urgency="P2"))[1].final_urgency == "P2"
    first = DOUBT | {"ai": result(urgency="P2")}
    after = reviewed(dict(urgency="P4"), first)[1]
    assert (after.final_urgency, after.route) == ("P2", "person")


def test_an_open_incident_that_only_the_reviewer_links_can_raise_the_urgency():
    _, after = reviewed(dict(type="duplicate", duplicate_of="INC-1"), open_urgency={"INC-1": "P1"})
    assert (after.final_urgency, after.route, after.duplicate_of) == ("P1", "person", None)


@pytest.mark.parametrize("type", SAFETY)
def test_a_safety_problem_that_only_the_reviewer_sees_is_p1_and_goes_to_a_person(type):
    _, after = reviewed(dict(type=type, urgency="P3"))
    assert (after.safety_flags, after.min_urgency, after.final_urgency) == ([type], "P1", "P1")
    assert after.route == "person"


def test_the_reviewer_does_not_change_the_first_answer_a_person_sees():
    before, after = reviewed(dict(type="regression", urgency="P3", evidence_ids=["INC-1"]))
    assert (after.final_type, after.evidence_ids, after.actions) \
        == (before.final_type, before.evidence_ids, before.actions)
