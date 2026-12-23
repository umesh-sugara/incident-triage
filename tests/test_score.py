"""Points per incident type, and the answer they lead to."""

import pytest

from examples import WORLD, ago, health, moment, open_incident, release, report
from triage.safety import find_signs
from triage.score import score


def answer(incident, *records):
    now = moment(*records)
    return score(incident, now, WORLD, find_signs(incident, now, WORLD.services))


def names(result):
    return [a.name for a in result.answer.actions]


def test_a_release_just_before_the_errors_is_a_regression_and_rollback_is_suggested():
    result = answer(report("Photo upload fails", service="photo-service"),
                    health("photo-service", since=ago(hours=1)),
                    release("photo-service", ago(hours=1, minutes=5), "New upload step", "DEP-7"))
    assert (result.answer.type, result.answer.urgency) == ("regression", "P3")
    assert {"DEP-7", "HEALTH-photo-service", "RB-04"} <= set(result.answer.evidence_ids)
    rollback = next(a for a in result.answer.actions if a.name == "rollback")
    assert rollback.target == "photo-service" and "DEP-7" in rollback.detail


@pytest.mark.parametrize("wrong_release", [
    release("photo-service", ago(minutes=30)),                 # after the errors began
    release("photo-service", ago(days=2)),                     # long before
    release("payment-service", ago(hours=1, minutes=5)),       # another service
])
def test_an_unrelated_release_never_leads_to_a_rollback(wrong_release):
    result = answer(report("Photo upload fails", service="photo-service"),
                    health("photo-service", since=ago(hours=1)), wrong_release)
    assert "rollback" not in names(result)


def test_the_release_of_a_service_it_depends_on_also_counts():
    result = answer(report("Search gives an error", service="search-service"),
                    health("search-service", since=ago(hours=1)),
                    release("profile-service", ago(hours=1, minutes=5), id="DEP-8"))
    assert result.answer.type == "regression" and "DEP-8" in result.answer.evidence_ids


def test_a_core_service_with_many_errors_is_p2():
    core = answer(report("Payment gives an error", service="payment-service"),
                  health("payment-service", errors=15))
    few = answer(report("Payment gives an error", service="payment-service"),
                 health("payment-service", errors=2))
    assert (core.answer.urgency, few.answer.urgency) == ("P2", "P3")


def test_the_same_symptom_in_an_open_incident_is_a_duplicate_with_its_urgency():
    result = answer(report("Coupon code rejected at checkout", service="payment-service"),
                    health("payment-service", errors=1),
                    open_incident("payment-service", "Coupon codes rejected at checkout",
                                  urgency="P2", id="INC-905"))
    assert (result.answer.type, result.answer.urgency) == ("duplicate", "P2")
    assert result.answer.duplicate_of == "INC-905"
    assert {"RB-11", "INC-905"} <= set(result.answer.evidence_ids)
    assert "rollback" not in names(result)


def test_the_same_service_with_another_symptom_is_not_a_duplicate():
    result = answer(report("Invoice PDF fails to open", service="payment-service"),
                    health("payment-service"),
                    open_incident("payment-service", "Coupon codes rejected at checkout"))
    assert result.answer.duplicate_of is None and result.answer.type != "duplicate"


def test_a_vague_report_needs_info_and_says_what_is_missing():
    result = answer(report("It is odd again", source="user"))
    assert (result.answer.type, result.answer.urgency) == ("needs_info", "P3")
    assert {"which_service", "what_error"} <= set(result.answer.unknowns)
    assert len(result.answer.unknowns) <= 4
    assert "RB-12" in result.answer.evidence_ids


def test_a_vague_report_from_many_members_is_p2():
    assert answer(report("Lots of members say it is odd")).answer.urgency == "P2"


def test_a_looks_only_problem_is_low():
    result = answer(report("Typo on the settings page, everything works normally"))
    assert (result.answer.type, result.answer.urgency) == ("low_severity", "P4")
    assert names(result) == ["create_ticket"]


def test_a_safety_sign_wins_over_everything_else():
    result = answer(report("Coupon code rejected at checkout, and I see someone else's card",
                           service="payment-service"),
                    health("payment-service"),
                    open_incident("payment-service", "Coupon codes rejected at checkout"))
    assert (result.answer.type, result.answer.urgency) == ("security_privacy", "P1")
    assert result.answer.duplicate_of == "INC-901"  # still linked
    assert "data_exposed" in result.answer.unknowns
    assert not {"rollback", "post_status_page"} & set(names(result))


def test_data_loss_never_suggests_a_rollback_even_with_a_matching_release():
    result = answer(report("All my photos disappeared", service="photo-service"),
                    health("photo-service"), release("photo-service", id="DEP-9"))
    assert result.answer.type == "data_loss" and "DEP-9" in result.answer.evidence_ids
    assert "rollback" not in names(result)


def test_every_point_has_a_reason_and_the_score_is_the_lead_over_the_next_type():
    result = answer(report("Photo upload fails", service="photo-service"),
                    health("photo-service"), release("photo-service"))
    assert result.points and all(p.reason and p.points > 0 for p in result.points)
    totals = {}
    for p in result.points:
        totals[p.type] = totals.get(p.type, 0) + p.points
    first, second = sorted([*totals.values(), 0], reverse=True)[:2]
    assert max(totals, key=totals.get) == result.answer.type
    assert result.score == pytest.approx((first - second) / 100)


def test_two_types_that_both_fit_give_a_low_score():
    old = open_incident("payment-service", "Coupon codes rejected at checkout")
    text = report("Coupon code rejected at checkout", service="payment-service")
    clear = answer(text, health("payment-service"), old)
    mixed = answer(text, health("payment-service"), release("payment-service"), old)
    assert mixed.score < clear.score


def test_one_worrying_phrase_is_enough_for_p1_but_not_enough_to_be_sure():
    one = answer(report("My account got hacked", service="auth-service"))
    two = answer(report("My account got hacked and my password was changed",
                        service="auth-service"))
    assert one.answer.urgency == two.answer.urgency == "P1"
    assert (one.score, two.score) == (0.5, 1.0)


def test_an_outage_shown_by_health_data_is_sure_even_when_a_release_explains_it():
    result = answer(report("Chat is down", service="chat-service"),
                    health("chat-service", status="down"), release("chat-service"))
    assert (result.answer.type, result.score) == ("wide_outage", 1.0)
    assert {"rollback", "post_status_page"} <= set(names(result))


def test_with_two_safety_types_the_more_serious_one_is_named():
    result = answer(report("My account got hacked", service="chat-service"),
                    health("chat-service", status="down"))
    assert result.answer.type == "security_privacy"
    assert "post_status_page" not in names(result)


def test_only_a_duplicate_or_a_safety_incident_is_linked_to_an_open_one():
    result = answer(report("Typo in the chat label, messages arrive normally",
                           service="chat-service"),
                    health("notification-service", errors=1),
                    open_incident("notification-service", "Email messages late"))
    assert result.answer.type == "low_severity"
    assert result.answer.duplicate_of is None and "INC-901" not in result.answer.evidence_ids


def test_an_action_names_the_runbook_step_it_comes_from():
    result = answer(report("Typo on the settings page"))
    assert result.answer.actions[0].detail.startswith("RB-13: ")


def test_a_past_incident_is_cited_only_as_a_hint():
    result = answer(report("SMS one-time codes late on one phone network",
                           service="notification-service"))
    assert "INC-102" in result.answer.evidence_ids and result.answer.duplicate_of is None


def test_the_team_that_made_the_suspected_release_is_told_which_one():
    result = answer(report("Photo upload fails", service="photo-service"), health("photo-service"),
                    release("photo-service", id="DEP-7", summary="New upload path"))
    told = next(a for a in result.answer.actions if a.name == "message_team")
    assert told.target == WORLD.services["photo-service"].team
    assert "DEP-7" in told.detail and "New upload path" in told.detail


def test_a_report_no_rule_understands_is_never_a_sure_answer():
    result = answer(report("Hmm, that thing again"))
    assert result.answer.type == "needs_info" and result.score <= 0.5


def test_a_word_about_looks_does_not_hide_a_real_fault():
    result = answer(report("Login is not working, card colours are fine", service="auth-service"),
                    health("auth-service", errors=20))
    assert (result.answer.type, result.answer.urgency) == ("regression", "P2")


def test_something_that_costs_people_time_is_not_as_low_as_looks():
    slow = answer(report("The export has no filter, we sort the list by hand", source="employee"))
    assert (slow.answer.type, slow.answer.urgency) == ("low_severity", "P3")
    assert answer(report("The logo is cut off, everything works")).answer.urgency == "P4"


def test_in_a_wide_outage_the_owner_of_what_failed_first_is_paged():
    first = health("auth-service", status="down", since=ago(minutes=50))
    later = health("chat-service", errors=70, since=ago(minutes=45), note="messages fail")
    result = answer(report("Chat messages fail", service="chat-service"), later, first)
    paged = next(a for a in result.answer.actions if a.name == "page_owner")
    assert paged.target == WORLD.services["auth-service"].team


def test_a_rollback_and_a_status_message_are_only_suggested_where_they_can_help():
    down = health("chat-service", status="down", note="messages fail")
    just_before = release("chat-service", ago(hours=1, minutes=5))
    hacked = answer(report("Messages fail and my account got hacked", service="chat-service"),
                    down, just_before)
    assert hacked.answer.type == "security_privacy"
    assert not {"rollback", "post_status_page"} & set(names(hacked))
    assert "post_status_page" in names(answer(report("Chat is down"), down))


@pytest.mark.parametrize("minutes_before, blamed", [(110, True), (130, False)])
def test_only_a_release_within_two_hours_of_the_start_is_blamed(minutes_before, blamed):
    result = answer(report("Photo upload fails", service="photo-service"),
                    health("photo-service", since=ago(hours=1)),
                    release("photo-service", ago(minutes=60 + minutes_before)))
    assert ("rollback" in names(result)) is blamed


def test_one_shared_word_is_not_enough_to_link_a_report_to_an_open_incident():
    old = open_incident("payment-service", "Coupon rejected at checkout")
    for text, service in [("Please explain the coupon", None),
                          ("The coupon is slow", "payment-service")]:
        assert answer(report(text, service=service), old).answer.duplicate_of is None
    strong = answer(report("Coupon rejected at checkout", service="payment-service"), old)
    assert strong.answer.duplicate_of == old.id
    told = next(a for a in strong.answer.actions if a.name == "message_team")
    assert told.target == old.id


def test_with_equal_points_the_more_serious_type_wins(monkeypatch):
    from triage import score as module
    from triage.models import Point
    even = [Point(type=t, points=40, reason="x", evidence_ids=[])
            for t in ("low_severity", "needs_info")]
    monkeypatch.setattr(module, "_needs_info_points", lambda *_: even)
    monkeypatch.setattr(module, "_low_severity_points", lambda *_: [])
    result = answer(report("Something"))
    assert result.answer.type == "needs_info" and result.score == 0


def test_every_cited_document_has_a_reason():
    result = answer(report("Search filter by city shows an error", service="search-service"),
                    release("search-service", ago(days=1), "Search filter by city"))
    for cited in result.answer.evidence_ids:
        known = " ".join([result.answer.reasoning, *(i for p in result.points for i in p.evidence_ids)])
        assert cited in known, cited


def points(result, type):
    return sum(p.points for p in result.points if p.type == type)


def test_a_release_of_the_service_itself_weighs_more_than_one_it_depends_on():
    def of(service):
        return points(answer(report("Search gives an error", service="search-service"),
                             health("search-service"), release(service)), "regression")
    assert of("search-service") > of("profile-service") > 40


def test_a_report_that_names_no_fault_points_more_to_missing_information():
    assert points(answer(report("Something about chat")), "needs_info") \
        > points(answer(report("Chat shows an error")), "needs_info")


def test_not_working_is_not_read_as_working():
    broken = answer(report("The settings label is not working"))
    fine = answer(report("The settings label is wrong, everything is working"))
    assert points(broken, "low_severity") < points(fine, "low_severity")


def test_a_duplicate_cites_the_health_of_the_incident_it_repeats():
    result = answer(report("Coupon code rejected at checkout"), health("payment-service"),
                    open_incident("payment-service", "Coupon codes rejected at checkout"))
    assert "HEALTH-payment-service" in result.answer.evidence_ids
    assert any("HEALTH-payment-service" in p.evidence_ids
               for p in result.points if p.type == "duplicate")


def test_health_that_went_bad_at_another_time_does_not_support_a_duplicate():
    def total(since):
        return points(answer(report("Coupon rejected at checkout", service="payment-service"),
                             health("payment-service", since=since),
                             open_incident("payment-service", "Coupon rejected at checkout")),
                      "duplicate")
    assert total(ago(minutes=70)) > total(ago(hours=5))


def test_a_past_incident_with_little_in_common_is_not_cited():
    result = answer(report("The email label is blue", service="notification-service"))
    assert not [i for i in result.answer.evidence_ids if i.startswith("INC-")]


def test_an_old_release_is_not_mentioned():
    old, new = (answer(report("City filter looks odd", service="search-service"),
                       release("search-service", ago(days=d), "City filter colours"))
                for d in (30, 2))
    assert "DEP-1" in new.answer.evidence_ids and "DEP-1" not in old.answer.evidence_ids


def test_a_request_for_missing_information_is_written_in_plain_words():
    asked = next(a for a in answer(report("It is odd again", source="user")).answer.actions
                 if a.name == "message_team")
    assert "the exact error" in asked.detail and "_" not in asked.detail
