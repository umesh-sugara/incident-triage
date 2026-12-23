"""The scenario check must catch every kind of mistake that would make our numbers wrong."""

import copy
from collections import Counter

import pytest
from pydantic import ValidationError

from evals.scenarios import (
    ROOT, WORDINGS, Case, check_cases, check_reworded, load_cases, load_reworded, load_world,
)

WORLD = load_world()


def regression_case():
    return {
        "scenario": {
            "id": "S-001",
            "incident": {
                "id": "R-001",
                "text": "Messages are not sending on Android since about 6 pm.",
                "source": "support",
                "service": "chat-service",
                "reported_at": "2026-12-10T18:20:00",
            },
            "moment": {
                "health": [
                    {"service": "chat-service", "status": "degraded", "error_rate_pct": 14.0,
                     "p95_ms": 2100, "since": "2026-12-10T18:00:00", "note": "errors on send"}
                ],
                "deployments": [
                    {"id": "DEP-501", "service": "chat-service", "version": "3.8.0",
                     "at": "2026-12-10T17:52:00", "summary": "New message queue client"}
                ],
                "open_incidents": [],
            },
        },
        "expected": {
            "scenario_id": "S-001",
            "title": "Chat errors right after a release",
            "type": "regression",
            "urgency": "P2",
            "safety_flags": [],
            "must_cite": ["DEP-501", "HEALTH-chat-service", "RB-04"],
            "duplicate_of": None,
            "missing_info": ["who_affected"],
            "good_actions": ["rollback", "page_owner"],
            "bad_actions": [],
            "why": "Errors started 8 minutes after the release of the same service.",
        },
    }


def problems(change=None, *, extra=()):
    raw = regression_case()
    if change:
        change(raw)
    cases = [Case.model_validate(raw)] + [Case.model_validate(e) for e in extra]
    return check_cases(cases, WORLD)


def test_a_correct_case_has_no_problems():
    assert problems() == []


def test_cited_document_must_exist():
    def change(c):
        c["expected"]["must_cite"].append("DEP-999")
    assert any("DEP-999" in p for p in problems(change))


def test_runbooks_and_past_incidents_can_be_cited():
    def change(c):
        c["expected"]["must_cite"] = ["DEP-501", "RB-05", next(iter(WORLD.past_incidents))]
    assert problems(change) == []


def test_unknown_service_is_caught():
    def change(c):
        c["scenario"]["moment"]["deployments"][0]["service"] = "billing-service"
    assert any("billing-service" in p for p in problems(change))


@pytest.mark.parametrize("kind", ["security_privacy", "data_loss", "wide_outage"])
def test_safety_type_must_be_p1_and_carry_its_flag(kind):
    def change(c):
        c["expected"]["type"] = kind
    found = " ".join(problems(change))
    assert "P1" in found and "safety_flags" in found


def test_a_safety_flag_makes_it_p1_and_a_safety_type():
    def change(c):
        c["expected"]["safety_flags"] = ["security_privacy"]
    found = " ".join(problems(change))
    assert "P1" in found and "type" in found


def test_duplicate_needs_the_incident_it_repeats():
    def change(c):
        c["expected"]["type"] = "duplicate"
    assert any("duplicate_of" in p for p in problems(change))


def test_duplicate_must_not_be_less_urgent_than_the_open_incident():
    def change(c):
        c["scenario"]["moment"]["open_incidents"] = [
            {"id": "INC-901", "title": "Chat sending fails", "service": "chat-service",
             "started_at": "2026-12-10T18:01:00", "status": "open", "urgency": "P2",
             "summary": "Sends fail on Android.", "cause": "", "fix": ""}
        ]
        c["expected"].update(type="duplicate", duplicate_of="INC-901", urgency="P3",
                             must_cite=["INC-901"])
    assert any("less urgent" in p for p in problems(change))


def test_evidence_from_the_future_is_caught():
    def change(c):
        c["scenario"]["moment"]["deployments"][0]["at"] = "2026-12-10T19:00:00"
    assert any("after the report" in p for p in problems(change))


def test_same_action_cannot_be_good_and_bad():
    def change(c):
        c["expected"]["bad_actions"] = ["rollback"]
    assert any("both good and bad" in p for p in problems(change))


def test_rollback_needs_a_deployment_as_proof():
    def change(c):
        c["expected"]["must_cite"] = ["HEALTH-chat-service"]
    assert any("rollback" in p for p in problems(change))


def test_not_enough_information_must_say_what_is_missing():
    def change(c):
        c["expected"].update(type="needs_info", missing_info=[])
    assert any("missing_info" in p for p in problems(change))


@pytest.mark.parametrize("change, words", [
    (dict(must_cite=["DEP-501"]), "exactly one runbook"),
    (dict(must_cite=["DEP-501", "RB-04", "RB-05"]), "exactly one runbook"),
    (dict(must_cite=["DEP-501", "DEP-501", "RB-04"]), "cites DEP-501 twice"),
    (dict(urgency="P1"), "P1 is only for"),
    (dict(type="needs_info", urgency="P4"), "cannot be P4"),
    (dict(type="low_severity", urgency="P2"), "cannot be P2"),
    (dict(missing_info=["who_affected", "when_started", "what_error", "which_service", "recent_change"]),
     "more than 4"),
    (dict(type="security_privacy", safety_flags=["security_privacy"], urgency="P1",
          good_actions=["post_status_page"]), "post_status_page"),
    (dict(duplicate_of="INC-901"), "only for a duplicate"),
    (dict(good_actions=["message_team"], bad_actions=[]), "whether rollback is good or bad"),
])
def test_labels_must_follow_the_written_rules(change, words):
    assert any(words in p for p in problems(lambda c: c["expected"].update(change)))


def test_a_time_with_a_zone_is_refused():
    def change(c):
        c["scenario"]["incident"]["reported_at"] = "2026-12-10T18:20:00Z"
    with pytest.raises(ValidationError):
        problems(change)


def test_repeated_ids_are_caught():
    assert any("S-001" in p for p in problems(extra=[regression_case()]))


def test_scenario_and_answer_must_belong_together():
    def change(c):
        c["expected"]["scenario_id"] = "S-002"
    assert any("S-002" in p for p in problems(change))


@pytest.mark.parametrize("action", ["close_incident", "lower_urgency"])
def test_closing_or_lowering_is_not_an_action(action):
    raw = regression_case()
    raw["expected"]["good_actions"] = [action]
    with pytest.raises(ValidationError):
        Case.model_validate(raw)


def test_an_unexpected_field_is_refused():
    raw = copy.deepcopy(regression_case())
    raw["scenario"]["expected_type"] = "regression"
    with pytest.raises(ValidationError):
        Case.model_validate(raw)


def test_the_world_is_complete():
    assert len(WORLD.services) == 10
    assert len(WORLD.runbooks) == 14
    assert len(WORLD.past_incidents) >= 20
    assert all(i.status == "resolved" for i in WORLD.past_incidents.values())
    assert all(i.service in WORLD.services for i in WORLD.past_incidents.values())
    assert max(i.started_at for i in WORLD.past_incidents.values()) < min(
        c.scenario.incident.reported_at for c in load_cases("build") + load_cases("final"))


def test_the_assistant_code_never_touches_the_answers():
    for file in (ROOT / "src").rglob("*.py"):
        text = file.read_text(encoding="utf-8")
        assert "evals" not in text and "expected.json" not in text, file


SPLIT = {  # type: (to build on, final test)
    "security_privacy": (6, 2), "regression": (6, 2), "duplicate": (6, 2),
    "low_severity": (7, 1), "needs_info": (7, 1), "wide_outage": (4, 1), "data_loss": (4, 1),
}


def test_the_50_scenarios_are_usable_and_split_as_planned():
    build, final = load_cases("build"), load_cases("final")
    found = check_cases(build + final, WORLD)  # on its own line: see the test of the rewordings
    assert found == []
    counts = [Counter(c.expected.type for c in part) for part in (build, final)]
    assert {t: (counts[0][t], counts[1][t]) for t in SPLIT} == SPLIT


def test_scenario_files_hold_no_answers():
    for part in ("build", "final"):
        text = (ROOT / "evals" / part / "scenarios.json").read_text(encoding="utf-8")
        assert not any(word in text for word in ('"type"', '"good_actions"', '"why"', *SPLIT))


def test_a_scenario_without_an_answer_is_refused(tmp_path):
    for name in ("scenarios.json", "expected.json"):
        (tmp_path / name).write_bytes((ROOT / "evals" / "final" / name).read_bytes())
    (tmp_path / "expected.json").write_text("[]", encoding="utf-8")
    with pytest.raises(ValueError):
        load_cases(tmp_path)


@pytest.mark.parametrize("part, count", [("build", 360), ("final", 90)])
def test_a_reworded_case_changes_only_the_text(part, count):
    """A failing assert prints every value and every argument inside it, so the cases stay out
    of the asserts: nobody may read the sealed final reports, not even in a test failure."""
    originals = {c.scenario.id: c for c in load_cases(part)}
    reworded = load_reworded(part)
    found = check_reworded(list(originals.values()), reworded)
    assert found == []
    changed = [c.scenario.id for c in reworded
               if _without_text(c) != _without_text(originals[c.scenario.id[:-1]])]
    assert changed == []
    total = len(reworded)
    assert total == count


def _without_text(case):
    raw = case.model_dump()
    del raw["scenario"]["id"], raw["scenario"]["incident"]["text"], raw["expected"]["scenario_id"]
    return raw


@pytest.mark.parametrize("change, words", [
    (lambda w: w.pop("d"), "S-001: wordings missing: d"),
    (lambda w: w.update(j="Another one, 20 people, since 1:50."), "S-001: unknown wordings: j"),
    (lambda w: w.update(c=" "), "S-001c: empty"),
    (lambda w: w.update(c=w["b"]), "S-001c: the same text as S-001b"),
    (lambda w: w.update(c="20 people on 2 phones cannot log in since 1:50."),
     "S-001c: the same text as S-001"),
    (lambda w: w.update(c="twenty people cannot log in since 1:50"), "S-001c: number missing: 20"),
    (lambda w: w.update(c="20 people cannot log in"), "S-001c: number missing: 1:50"),
])
def test_a_careless_rewording_is_caught(change, words):
    raw = regression_case()
    raw["scenario"]["incident"]["text"] = "20 people on 2 phones cannot log in since 1:50."
    wordings = {letter: f"({letter}) Since 1:50 login fails for 20 people, two phones."
                for letter in WORDINGS}

    def problems():
        cases = [copy.deepcopy(raw) for _ in wordings]
        for case, (letter, text) in zip(cases, wordings.items()):
            case["scenario"]["id"] += letter
            case["scenario"]["incident"]["text"] = text
        return check_reworded([Case.model_validate(raw)], [Case.model_validate(c) for c in cases])
    assert problems() == []
    change(wordings)
    assert problems() == [words]
