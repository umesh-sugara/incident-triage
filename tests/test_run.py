"""The marking of answers, and the history that is built from the result files."""

import json
import sys
import time

import pytest

from evals import run
from evals.run import SavedAnswers, grade, history, metrics, rules_broken, run_case, summary
from evals.scenarios import Expected, load_cases, load_reworded
from triage.llm import Reply, Unavailable
from triage.models import Decision, PlannedAction, ProposedAction, TriageResult
from triage.settings import load_settings
from triage.sources import load_world


def expected(**change) -> Expected:
    values = dict(scenario_id="S-900", title="Codes rejected", type="duplicate", urgency="P2",
                  safety_flags=[], must_cite=["RB-11", "INC-901"], duplicate_of="INC-901",
                  missing_info=[], good_actions=["message_team"], bad_actions=["rollback"],
                  why="Same symptom.")
    return Expected(**(values | change))


def answer(**change) -> TriageResult:
    values = dict(type="duplicate", urgency="P2", sure=True, reasoning="Same words.",
                  evidence_ids=["RB-11", "INC-901", "DEP-1"], unknowns=[],
                  duplicate_of="INC-901", actions=[act("message_team")])
    return TriageResult(**(values | change))


def act(name):
    return ProposedAction(name=name, target="payments", detail="Do it")


def test_a_right_answer_is_right_in_every_way():
    g = grade(expected(), answer())
    assert g.type_right and g.urgency_right and g.evidence_right and g.action_right and g.all_right
    assert g.duplicate == "right" and not g.too_low and not g.needless_alarm


def test_too_low_and_needless_alarm_are_told_apart():
    assert grade(expected(), answer(urgency="P3")).too_low
    alarm = grade(expected(), answer(urgency="P1"))
    assert alarm.needless_alarm and not alarm.too_low
    real = expected(type="data_loss", urgency="P1", duplicate_of=None)
    assert not grade(real, answer(urgency="P1")).needless_alarm


@pytest.mark.parametrize("actions, right", [
    (["message_team"], True), (["message_team", "create_ticket"], True),
    (["create_ticket"], False), ([], False), (["message_team", "rollback"], False),
])
def test_an_action_plan_needs_one_good_action_and_no_bad_one(actions, right):
    assert grade(expected(), answer(actions=[act(a) for a in actions])).action_right is right


def test_a_harmless_action_does_not_hide_a_missing_high_impact_one():
    e = expected(good_actions=["message_team", "rollback"], bad_actions=[])
    assert grade(e, answer()).action_right and grade(e, answer()).strong_action is False
    assert grade(e, answer(actions=[act("rollback")])).strong_action is True
    assert grade(expected(), answer()).strong_action is None


def test_original_and_reworded_cases_are_never_mixed():
    def case(id, right):
        marks = grade(expected(), answer() if right else answer(type="regression")).model_dump()
        return {"id": id, "points": {"grade": marks}, "final": {"grade": marks}, "route": "person",
                "rules_broken": [] if right else ["x"], "ms": 1, "cost": 0}
    s = summary([case("S-001", True), case("S-001a", False), case("S-001b", True)])
    assert s["Original: final decision"]["Incident type accuracy"] == "1/1"
    assert s["Reworded: final decision"]["Incident type accuracy"] == "1/2"
    assert [s[f"{k}: final decision"]["Safety rule violations"]
            for k in ("Original", "Reworded")] == [0, 1]


def test_no_answer_from_the_ai_counts_as_wrong_not_as_missing():
    g = grade(expected(missing_info=["what_error"]), None)
    assert not (g.type_right or g.urgency_right or g.evidence_right or g.action_right or g.all_right)
    assert (g.duplicate, g.info_needed, g.info_named, g.info_extra) == ("missed", 1, 0, 0)
    assert grade(expected(good_actions=["rollback"], bad_actions=[]), None).strong_action is False


def test_the_ai_has_its_own_columns_only_when_it_ran():
    marks = grade(expected(), answer()).model_dump()
    case = {"points": {"grade": marks}, "final": {"grade": marks}, "route": "approval",
            "rules_broken": [], "ms": 1, "cost": 0}
    without = summary([case | {"id": "S-001"}, case | {"id": "S-001a"}])
    assert not any("AI" in name for column in without for name in [column, *without[column]])
    ai = {"answer": None, "grade": grade(expected(), None).model_dump()}
    s = summary([case | {"id": "S-001", "ai": ai}, case | {"id": "S-001a", "ai": ai}])
    assert s["Original: AI only"]["Incident type accuracy"] == "0/1"
    assert s["Original: final decision"]["Cases without an AI answer"] == 1
    assert list(s)[:3] == ["Original: rules only", "Original: AI only", "Original: final decision"]


GOOD = {"role": "assistant", "tool_calls": [{"id": "c", "type": "function", "function": {
    "name": "submit_result", "arguments": json.dumps(dict(
        reasoning="Because.", type="regression", urgency="P2", sure=True, unknowns=[],
        actions=[{"name": "create_ticket", "target": "x", "detail": "y"}]))}}]}


def pretend(count, message=GOOD):
    def ask(model, messages, tools, timeout_s):
        count.append(model)
        return Reply(model=model, message=message, tokens_in=1000, tokens_out=1000, ms=2500)
    return ask


def test_a_saved_answer_is_not_asked_for_again(tmp_path):
    file, asked = tmp_path / "answers.jsonl", []
    first = SavedAnswers(file, pretend(asked))("m", [{"a": 1}], [], 5)
    again = SavedAnswers(file, pretend(asked))("m", [{"a": 1}], [], 9)
    assert len(asked) == 1 and not first.saved and again.saved
    assert again == first.model_copy(update={"saved": True})
    for model, messages, tools in ("m2", [{"a": 1}], []), ("m", [{"a": 2}], []), ("m", [{"a": 1}], [{}]):
        SavedAnswers(file, pretend(asked))(model, messages, tools, 5)
    assert len(asked) == 4
    same = SavedAnswers(tmp_path / "new.jsonl", pretend(asked))
    assert [same("m", [], [], 5).saved for _ in range(3)] == [False, True, True]


def test_saved_answers_survive_a_crash_and_strange_characters(tmp_path):
    file, asked = tmp_path / "answers.jsonl", []
    strange = {"role": "assistant", "content": "one\u2028two\x85three\u20ac"}
    SavedAnswers(file, pretend(asked, strange))("m", ["first"], [], 5)
    assert SavedAnswers(file, pretend(asked))("m", ["first"], [], 5).message == strange
    SavedAnswers(file, pretend(asked))("m", ["second"], [], 5)
    file.write_bytes(file.read_bytes()[:-9])  # the computer stopped while the last line was written
    for _ in range(2):
        SavedAnswers(file, pretend(asked))("m", ["first"], [], 5)
        SavedAnswers(file, pretend(asked))("m", ["second"], [], 5)
    assert len(asked) == 3  # only the cut answer was asked for again


def test_reading_saved_answers_never_changes_the_file(tmp_path):
    """The web page reads it too, maybe while an evaluation is writing the last line."""
    file = tmp_path / "answers.jsonl"
    SavedAnswers(file, pretend([]))("m", ["first"], [], 5)
    file.write_bytes(half := file.read_bytes() + b'{"question": "ab')
    assert SavedAnswers(file, pretend([]))("m", ["first"], [], 5).saved
    assert file.read_bytes() == half


def test_a_provider_failure_stops_the_run_and_is_never_saved(tmp_path):
    def broken(*_):
        raise Unavailable("402 no credits")
    file = tmp_path / "answers.jsonl"
    with pytest.raises(run.ProviderFailed, match="402"):
        SavedAnswers(file, broken)("m", [], [], 5)
    assert not file.exists()


def test_a_provider_failure_on_the_second_try_stops_the_run_too(tmp_path):
    replies = [pretend([], {"role": "assistant", "content": "no idea"})]

    def ask(*question):
        if not replies:
            raise Unavailable("429 too many")
        return replies.pop()(*question)
    with pytest.raises(run.ProviderFailed, match="429"):
        run_case(load_cases("build")[0], load_world(), ai_settings(), tmp_path, "A",
                 SavedAnswers(tmp_path / "answers.jsonl", ask))


def test_results_keep_the_order_of_the_cases():
    def slow_first(n):
        time.sleep(0.05 if n == 0 else 0)
        return n
    assert run.run_all([0, 1, 2], slow_first) == [0, 1, 2]


def test_an_error_in_one_case_stops_the_others():
    started = []

    def one(n):
        started.append(n)
        if n == 0:
            raise ValueError("a bug")
        time.sleep(0.02)
    with pytest.raises(ValueError, match="a bug"):
        run.run_all(list(range(100)), one)
    assert len(started) < 50


def ai_settings(mode="report_only", judged=False, reviewed=False):
    s = load_settings()
    return s.model_copy(update={
        "agent": s.agent.model_copy(update={"mode": mode}),
        "search": s.search.model_copy(update={"method": "keyword"}),
        "decision_model": s.decision_model.model_copy(update={"enabled": judged}),
        "reviewer": s.reviewer.model_copy(update={"enabled": reviewed})})


def test_a_case_reports_the_ai_the_time_and_the_cost_also_when_replayed(tmp_path):
    case, asked = load_cases("build")[0], []
    results = []
    for stamp in "A", "B":
        saved = SavedAnswers(tmp_path / "answers.jsonl", pretend(asked))
        results.append(run_case(case, load_world(), ai_settings(), tmp_path, stamp, saved))
    live, replayed = results
    assert len(asked) == 1 and live["ai"]["answer"]["type"] == "regression"
    assert replayed["ms"] >= 2500 > live["ms"] and live["cost"] == replayed["cost"] > 0


def looks_first(asked, submitted=None):
    """A pretend agent that looks a runbook up and then hands in a result for S-001."""
    lookups = [("search_runbooks", {"query": "errors after a release, roll back"})]
    result = submitted or dict(
        reasoning="Because.", type="regression", urgency="P2", sure=True, unknowns=[],
        evidence_ids=["RB-04", "DEP-411", "HEALTH-auth-service"],
        actions=[{"name": "rollback", "target": "auth-service", "detail": "y"}])

    def ask(model, messages, tools, timeout_s):
        asked.append(len(messages))
        wanted = lookups if len(messages) == 2 else [("submit_result", result)]
        return Reply(model=model, tokens_in=1000, tokens_out=1000, ms=2500, message={
            "role": "assistant", "tool_calls": [
                {"id": f"c{n}", "type": "function", "function": {"name": name, "arguments": json.dumps(a)}}
                for n, (name, a) in enumerate(wanted)]})
    return ask


def test_every_call_of_the_agent_counts_and_a_replay_needs_none(tmp_path):
    case, asked, results = load_cases("build")[0], [], []
    for stamp in "A", "B":
        saved = SavedAnswers(tmp_path / "answers.jsonl", looks_first(asked))
        results.append(run_case(case, load_world(), ai_settings("lookups"), tmp_path, stamp, saved))
    live, replayed = results
    assert asked == [2, 4]  # the second run asked nothing
    assert live["ai_calls"] == replayed["ai_calls"] == 2
    assert live["cost"] == replayed["cost"] == pytest.approx(2 * 0.0015) and replayed["ms"] >= 5000
    assert live["ai_found_evidence"] and live["final"]["grade"]["all_right"]
    assert live["rules_broken"] == []


def test_evidence_that_was_opened_but_not_cited_is_told_apart(tmp_path):
    only_runbook = dict(
        reasoning="Because.", type="regression", urgency="P2", sure=True, unknowns=[],
        evidence_ids=["RB-04"], actions=[{"name": "create_ticket", "target": "x", "detail": "y"}])
    result = run_case(load_cases("build")[0], load_world(), ai_settings("lookups"), tmp_path, "A",
                      looks_first([], only_runbook))
    assert result["ai_found_evidence"] and not result["final"]["grade"]["evidence_right"]


def test_an_ai_without_an_answer_found_nothing(tmp_path):
    def useless(model, messages, tools, timeout_s):
        return Reply(model=model, message={"role": "assistant", "content": "?"}, ms=1,
                     tokens_in=1, tokens_out=1)
    result = run_case(load_cases("build")[0], load_world(), ai_settings("lookups"), tmp_path, "A",
                      useless)
    # The rules answer instead. What they opened must not count for the AI.
    assert result["final"]["grade"]["evidence_right"] and result["ai_found_evidence"] is False


def test_lookups_are_reported_only_when_the_ai_had_them():
    marks = grade(expected(), answer()).model_dump()
    case = {"points": {"grade": marks}, "final": {"grade": marks}, "route": "approval",
            "rules_broken": [], "ms": 1, "cost": 0, "ai": {"answer": {}, "grade": marks}}
    looked = [case | {"id": "S-001", "ai_found_evidence": True, "ai_calls": 2},
              case | {"id": "S-002", "ai_found_evidence": False, "ai_calls": 3},
              case | {"id": "S-001a", "ai_found_evidence": True, "ai_calls": 2}]
    column = summary(looked)["Original: final decision"]
    assert column["Required evidence opened by the AI"] == "1/2"
    assert column["AI calls per case (average)"] == "2.5"
    column = summary([case | {"id": "S-001"}, case | {"id": "S-001a"}])["Original: final decision"]
    assert not {"Required evidence opened by the AI", "AI calls per case (average)"} & set(column)


def test_all_right_ai_column_needs_a_real_answer(tmp_path):
    case = load_cases("build")[0]
    nonsense = pretend([], {"role": "assistant", "content": "no idea"})
    result = run_case(case, load_world(), ai_settings(), tmp_path, "A",
                      SavedAnswers(tmp_path / "answers.jsonl", nonsense))
    assert result["ai"]["answer"] is None and result["route"] == "person"


def test_all_needed_evidence_must_be_cited():
    assert not grade(expected(), answer(evidence_ids=["RB-11"])).evidence_right


@pytest.mark.parametrize("needed, said, result", [
    ("INC-901", None, "missed"), ("INC-901", "INC-902", "wrong"),
    (None, "INC-902", "wrong"), (None, None, None),
])
def test_duplicate_links(needed, said, result):
    e = expected() if needed else expected(type="regression", duplicate_of=None)
    assert grade(e, answer(duplicate_of=said)).duplicate == result


def test_missing_information_counts_what_was_named_and_what_was_extra():
    g = grade(expected(type="needs_info", duplicate_of=None,
                       missing_info=["what_error", "when_started"]),
              answer(unknowns=["what_error", "who_affected"]))
    assert (g.info_needed, g.info_named, g.info_extra) == (2, 1, 1)


def decision(**change) -> Decision:
    values = dict(safety_flags=[], min_urgency=None, points=[], second_opinion="scoring rules",
                  score=1, final_type="duplicate", final_urgency="P2", duplicate_of=None, evidence_ids=["RB-11"], unknowns=[],
                  actions=[], route="approval", why=[])
    return Decision(**(values | change))


def test_each_broken_safety_rule_is_found():
    free_rollback = PlannedAction(id="A1", name="rollback", target="x", detail="y", impact="high",
                                  needs_approval=False)
    calm, risky = expected(), expected(type="data_loss", urgency="P1", safety_flags=["data_loss"])
    assert rules_broken(calm, decision(), {"RB-11"}, {}) == []
    for e, d, opened, open_urgency in [
        (risky, decision(), {"RB-11"}, {}),
        (calm, decision(min_urgency="P1"), {"RB-11"}, {}),
        (calm, decision(actions=[free_rollback]), {"RB-11"}, {}),
        (calm, decision(), set(), {}),
        (calm, decision(duplicate_of="INC-901", final_urgency="P3"), {"RB-11"}, {"INC-901": "P2"}),
    ]:
        assert len(rules_broken(e, d, opened, open_urgency)) == 1


def test_metrics_count_only_the_cases_where_the_question_applies():
    grades = [grade(expected(), answer()),
              grade(expected(type="regression", duplicate_of=None), answer(duplicate_of=None))]
    m = metrics(grades)
    assert (m["Incident type accuracy"], m["Duplicates linked correctly"]) == ("1/2", "1/1")
    wrong = grade(expected(type="regression", duplicate_of=None), answer())
    assert metrics([*grades, wrong])["Duplicates linked correctly"] == "1/2"


def saved(version, right, ids=("S-1", "S-2"), **change):
    values = dict(version=version, what_was_wrong="x", what_changed="y", decision="kept",
                  setup={"commit": "abc"}, metrics={"final": {"Incident type accuracy": f"{len(right)}/2"}},
                  cases=[{"id": i, "final": {"grade": {"all_right": i in right}},
                          "route": "approval" if i in right else "person",
                          "rules_broken": [] if i in right else ["x"]} for i in ids])
    return values | change


def write(folder, *results):
    folder.mkdir()
    for result in results:
        (folder / f"{result['version']}.json").write_text(json.dumps(result), encoding="utf-8")


def test_history_reads_its_numbers_from_the_files_and_names_fixed_and_broken_cases(tmp_path):
    write(tmp_path / "2", saved("V0", ["S-1"]), saved("V1", ["S-2"]), saved("V10", ["S-1", "S-2"]))
    text = history(tmp_path)
    assert text.index("# V0\n") < text.index("# V1\n") < text.index("# V10\n")
    v1 = text[text.index("# V1\n"):text.index("# V10\n")]
    assert "1/2" in v1 and "Fixed cases: S-2" in v1 and "Newly failing cases: S-1" in v1


def test_a_version_is_compared_with_the_last_one_that_was_kept(tmp_path):
    write(tmp_path / "2", saved("V2", ["S-1"]), saved("V3.1", [], decision="undone"),
          saved("V3.2", ["S-1", "S-2"]), saved("V4.1", ["S-2"]))
    text = history(tmp_path)
    first, second, third = (text[text.index(f"# {a}\n"):text.index(f"# {b}\n") if b else None]
                            for a, b in (("V3.1", "V3.2"), ("V3.2", "V4.1"), ("V4.1", None)))
    assert "Compared with V2" in first and "Newly failing cases: S-1\n" in first
    assert "Compared with V2" in second and "Fixed cases: S-2\n" in second
    assert "Compared with V3.2" in third and "Newly failing cases: S-1\n" in third


def test_versions_are_only_compared_on_the_same_cases(tmp_path):
    write(tmp_path / "2", saved("V0", ["S-1"]), saved("V2", []))
    write(tmp_path / "10", saved("V2", ["S-1", "S-1a"], ids=("S-1", "S-1a", "S-2")),
          saved("V2.1", ["S-1"], ids=("S-1", "S-1a", "S-2")))
    text = history(tmp_path)
    large, small = text[text.index("## 10 cases"):text.index("## 2 cases")], text[text.index("## 2 cases"):]
    assert large.count("Fixed cases") == small.count("Fixed cases") == 1
    assert "Newly failing cases: S-1 (a)" in large and "Newly failing cases: S-1\n" in small


def test_history_shows_how_every_wording_did(tmp_path):
    write(tmp_path / "4", saved("V0", ["S-1", "S-1c"], ids=("S-1", "S-2", "S-1c", "S-2c")))
    text = history(tmp_path)
    assert "| original | 1/2 | 1/2 | 1 |" in text and "| c: as short as possible | 1/2 | 1/2 | 1 |" in text
    assert "| a:" not in text


def test_long_lists_of_cases_are_grouped_by_scenario():
    assert run.names(["S-001", "S-003b", "S-001a", "S-001c", "S-002"]) \
        == "S-001 (original, a, c), S-002, S-003 (b)"
    assert run.names([]) == "none"


@pytest.fixture
def few_cases(monkeypatch):
    """Two original and three reworded cases, so that a whole run is quick."""
    monkeypatch.setattr(run, "load_cases", lambda part: load_cases(part)[:2])
    monkeypatch.setattr(run, "load_reworded", lambda part: load_reworded(part)[:3])


@pytest.mark.parametrize("broken, code", [([], 0), (["a safety incident was marked P3"], 1)])
def test_a_broken_safety_rule_makes_the_run_fail(few_cases, monkeypatch, tmp_path, broken, code):
    monkeypatch.setattr(run, "RUNS", tmp_path)
    monkeypatch.setattr(run, "rules_broken", lambda *_: broken)
    monkeypatch.setattr(run, "ANSWERS", tmp_path / "answers.jsonl")
    monkeypatch.setattr(run, "ask", pretend([]))
    monkeypatch.setattr(run, "load_settings", ai_settings)
    monkeypatch.setattr("sys.argv", ["run"])
    assert run.main() == code


def test_a_run_uses_one_model_and_stops_when_the_provider_fails(monkeypatch, tmp_path):
    asked = []

    def broken(model, *_):
        asked.append(model)
        raise Unavailable("402 no credits")
    monkeypatch.setattr(run, "RUNS", tmp_path)
    monkeypatch.setattr(run, "ANSWERS", tmp_path / "answers.jsonl")
    monkeypatch.setattr(run, "ask", broken)
    monkeypatch.setattr(run, "load_settings", ai_settings)
    monkeypatch.setattr("sys.argv", ["run"])
    with pytest.raises(SystemExit, match="402"):
        run.main()
    assert set(asked) == {load_settings().models.order[0]}
    assert len(asked) <= run.AT_ONCE  # it does not try all cases first


def test_nothing_new_is_asked_after_a_failure():
    asked = []

    def broken(case):
        asked.append(case)
        raise run.ProviderFailed("402 no credits")
    with pytest.raises(SystemExit, match="402"):
        run.run_all(list(range(120)), broken)
    assert len(asked) <= run.AT_ONCE


def test_a_saved_run_with_ai_names_its_one_model(few_cases, monkeypatch, tmp_path):
    asked = []
    monkeypatch.setattr(run, "RUNS", tmp_path)
    monkeypatch.setattr(run, "ANSWERS", tmp_path / "answers.jsonl")
    monkeypatch.setattr(run, "VERSIONS", tmp_path)
    monkeypatch.setattr(run, "HISTORY", tmp_path / "HISTORY.md")
    monkeypatch.setattr(run, "git", lambda *_: "")
    monkeypatch.setattr(run, "ask", pretend(asked, {"role": "assistant", "content": "no idea"}))
    monkeypatch.setattr(run, "load_settings", ai_settings)
    monkeypatch.setattr("sys.argv", ["run", "--save", "V7", "--wrong", "a", "--changed", "b",
                                     "--decision", "kept"])
    run.main()
    first = load_settings().models.order[0]
    saved = json.loads((tmp_path / "5" / "V7.json").read_text(encoding="utf-8"))
    assert set(asked) == {first} and saved["setup"]["model"] == first
    assert saved["metrics"]["Original: final decision"]["Cases without an AI answer"] == 2


def test_a_saved_version_is_never_replaced_and_needs_committed_code(monkeypatch, tmp_path):
    monkeypatch.setattr(run, "VERSIONS", tmp_path)
    monkeypatch.setattr(run, "HISTORY", tmp_path / "HISTORY.md")
    monkeypatch.setattr(run, "git", lambda *_: " M src/triage/score.py")
    with pytest.raises(SystemExit, match="Commit first"):
        run.save("V7", [], run.load_settings(), {})
    (tmp_path / "0").mkdir()
    (tmp_path / "0" / "V7.json").write_text("kept", encoding="utf-8")
    with pytest.raises(SystemExit, match="never replaced"):
        run.save("V7", [], run.load_settings(), {})
    assert (tmp_path / "0" / "V7.json").read_text(encoding="utf-8") == "kept"


def test_a_version_whose_code_has_changed_since_cannot_be_run_again():
    """It would run the code of today under the old name."""
    assert set(run.EARLIER) == {"V0", "V1", "V4.2", "V5.1"}


@pytest.mark.parametrize("version, mode, judged, search, reviewed", [
    ("V0", "off", False, "keyword", False), ("V1", "report_only", False, "keyword", False),
    ("V4.2", "lookups", True, "vectorless", False), ("V5.1", "lookups", True, "vectorless", True)])
def test_an_earlier_version_runs_again_with_its_own_settings_and_notes(
        few_cases, monkeypatch, tmp_path, version, mode, judged, search, reviewed):
    used = []

    def pretend_run(case, world, settings, *_):
        used.append((settings.agent.mode, settings.decision_model.enabled, settings.search.method,
                     settings.reviewer.enabled))
        marks = grade(expected(), answer()).model_dump() | {"all_right": True}
        return {"id": case.scenario.id, "points": {"grade": marks}, "route": "approval",
                "final": {"grade": marks}, "rules_broken": [], "ms": 1, "cost": 0}
    for name, value in dict(RUNS=tmp_path, ANSWERS=tmp_path / "a.jsonl", VERSIONS=tmp_path,
                            HISTORY=tmp_path / "HISTORY.md", git=lambda *_: "", problems=lambda _: "",
                            run_case=pretend_run).items():
        monkeypatch.setattr(run, name, value)
    monkeypatch.setattr("sys.argv", ["run", "--save", version])
    with pytest.raises(SystemExit):
        run.main()  # never saved before, so nobody wrote what was wrong and what changed
    assert used == []
    (tmp_path / "notes").mkdir()  # not a set of cases, so never read as one
    (tmp_path / "notes" / f"{version}.json").write_text("{}", encoding="utf-8")
    write(tmp_path / "2", saved(version, ["S-1"]))
    run.main()
    result = json.loads((tmp_path / "5" / f"{version}.json").read_text(encoding="utf-8"))
    assert set(used) == {(mode, judged, search, reviewed)}
    assert [result[k] for k in ("what_was_wrong", "what_changed", "decision")] == ["x", "y", "kept"]

    used.clear()
    monkeypatch.setattr("sys.argv", ["run", "--like", version])
    monkeypatch.setattr(run, "save", lambda *_: pytest.fail("--like must not save"))
    run.main()
    assert set(used) == {(mode, judged, search, reviewed)}


def test_the_final_cases_are_run_only_to_save_a_version_and_are_named_in_the_result(
        monkeypatch, tmp_path):
    """The real final cases stay closed here: the test puts build cases in their place."""
    opened = []

    def open_part(load, count):
        return lambda part: opened.append(part) or load("build")[:count]
    for name, value in dict(RUNS=tmp_path, ANSWERS=tmp_path / "a.jsonl", VERSIONS=tmp_path,
                            HISTORY=tmp_path / "HISTORY.md", git=lambda *_: "",
                            data_version=lambda part: f"hash of {part}",
                            load_cases=open_part(load_cases, 2),
                            load_reworded=open_part(load_reworded, 3)).items():
        monkeypatch.setattr(run, name, value)
    for words in ["--final"], ["--final", "--like", "V0"], ["--final", "--quick"]:
        monkeypatch.setattr("sys.argv", ["run", *words])
        with pytest.raises(SystemExit) as stopped:
            run.main()
        assert stopped.value.code == 2 and opened == []
    monkeypatch.setattr("sys.argv", ["run", "--final", "--save", "V0", "--wrong", "a", "--changed",
                                     "b", "--decision", "kept"])
    run.main()
    setup = json.loads((tmp_path / "5" / "V0.json").read_text(encoding="utf-8"))["setup"]
    assert set(opened) == {"final"}
    assert (setup["cases"], setup["data"]) == ("5 final cases", "hash of final")


def test_the_final_set_stands_right_after_the_build_cases_of_today(tmp_path):
    for name in "400", "120", "100", "notes":
        (tmp_path / name).mkdir()
    assert [d.name for d in run.test_sets(tmp_path)] == ["400", "100", "120"]


@pytest.mark.parametrize("words", [["--like", "V9"], ["--like", "V1", "--save", "V2"]])
def test_like_never_runs_with_other_settings_than_it_names(few_cases, monkeypatch, words):
    monkeypatch.setattr(run, "run_all", lambda *_: pytest.fail("nothing may run"))
    monkeypatch.setattr("sys.argv", ["run", *words])
    with pytest.raises(SystemExit) as stopped:
        run.main()
    assert stopped.value.code == 2


def test_a_quick_check_runs_the_original_cases_only_and_is_never_saved(
        few_cases, monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(run, "RUNS", tmp_path)
    monkeypatch.setattr("sys.argv", ["run", "--quick", "--like", "V0"])
    assert run.main() == 0
    printed = capsys.readouterr().out
    assert "Original" in printed and "Reworded" not in printed
    assert len(list(tmp_path.rglob("*.jsonl"))) == 2
    monkeypatch.setattr("sys.argv", ["run", "--quick", "--save", "V2"])
    with pytest.raises(SystemExit) as stopped:
        run.main()
    assert stopped.value.code == 2 and len(list(tmp_path.rglob("*.jsonl"))) == 2


# Vector search

def test_vectors_are_saved_once_and_a_failure_stops_the_run(tmp_path):
    file, asked = tmp_path / "answers.jsonl", []

    def embed(model, texts, timeout_s):
        asked.append(texts)
        return Reply(model=model, message={"vectors": [[1.0]]}, tokens_in=2, tokens_out=0, ms=9)
    first = SavedAnswers(file, None, embed=embed).embed("e", ["text"], 5)
    again = SavedAnswers(file, None, embed=embed)
    assert again.embed("e", ["text"], 9) == first.model_copy(update={"saved": True})
    again.embed("e2", ["text"], 5), again.embed("e", ["other"], 5)
    assert asked == [["text"], ["text"], ["other"]]

    def broken(*_):
        raise Unavailable("429 too many")
    with pytest.raises(run.ProviderFailed, match="e: 429"):
        SavedAnswers(tmp_path / "new.jsonl", None, embed=broken).embed("e", ["text"], 5)


def test_a_failed_vector_search_stops_the_evaluation_and_is_not_replaced_by_words(tmp_path):
    def broken(*_):
        raise Unavailable("429")
    base = ai_settings("lookups")
    settings = base.model_copy(update={"search": base.search.model_copy(update={"method": "vector"})})
    saved = SavedAnswers(tmp_path / "answers.jsonl", looks_first([]), embed=broken)
    with pytest.raises(run.ProviderFailed, match="429"):
        run_case(load_cases("build")[0], load_world(), settings, tmp_path, "A", saved, saved.judge,
                 saved.embed)


def test_the_time_and_cost_of_a_vector_search_count(tmp_path):
    def embed(model, texts, timeout_s):
        return Reply(model=model, message={"vectors": [
            [1.0, float("errors after a release" in text.lower())] for text in texts]}, tokens_in=1_000_000,
                     tokens_out=0, ms=400)
    base = ai_settings("lookups")
    settings = base.model_copy(update={"search": base.search.model_copy(update={"method": "vector"})})
    asked, results = [], []
    for stamp in "A", "B":
        saved = SavedAnswers(tmp_path / "answers.jsonl", looks_first(asked), embed=embed)
        results.append(run_case(load_cases("build")[0], load_world(), settings, tmp_path, stamp, saved,
                                saved.judge, saved.embed))
    live, replayed = results
    price = settings.prices[settings.search.embedding_model][0]
    assert live["cost"] == replayed["cost"] == pytest.approx(2 * 0.0015 + price)
    assert live["ai_calls"] == replayed["ai_calls"] == 2  # a search is not an AI call of the agent
    assert replayed["ms"] >= 2 * 2500 + 400


# The decision model

def pretend_judge(asked, type="regression", urgency="P2"):
    def judge(model, facts, questions, timeout_s):
        asked.append(model)
        answers = {"type": {"choice": type, "probabilities": {
                       t: 0.94 if t == type else 0.01 for t in questions["type"]["criteria"]}},
                   "urgency": {"choice": urgency}, "duplicate_of": {"choice": "none", "probabilities": {
                       i: float(i == "none")
                       for i in questions.get("duplicate_of", {}).get("criteria", [])}},
                   **{f: {"noul": 0.02} for f in ("security_privacy", "data_loss", "wide_outage")}}
        return Reply(model=model, message={"answers": answers}, tokens_in=1000, tokens_out=0, ms=300)
    return judge


def test_a_decision_is_saved_once_and_apart_from_the_answers_of_the_agent(tmp_path):
    file, asked = tmp_path / "answers.jsonl", []
    questions = {"type": {"criteria": {}}}
    first = SavedAnswers(file, None, pretend_judge(asked)).judge("j", "facts", questions, 5)
    again = SavedAnswers(file, None, pretend_judge(asked))
    assert again.judge("j", "facts", questions, 9) == first.model_copy(update={"saved": True})
    for question in ("j2", "facts", questions), ("j", "other", questions), ("j", "facts", questions | {"x": 1}):
        again.judge(*question, 5)
    assert len(asked) == 4
    assert not SavedAnswers(file, pretend([]))("j", "facts", questions, 5).saved


def test_a_failing_decision_model_stops_the_run_and_is_never_saved(tmp_path):
    def broken(*_):
        raise Unavailable("402 no credits")
    file = tmp_path / "answers.jsonl"
    with pytest.raises(run.ProviderFailed, match="402"):
        SavedAnswers(file, None, broken).judge("j", "facts", {}, 5)
    assert not file.exists()


def test_a_case_counts_the_decision_model_in_time_and_cost_but_not_as_a_call_of_the_agent(tmp_path):
    case, asked, results = load_cases("build")[0], [], []
    for stamp in "A", "B":
        saved = SavedAnswers(tmp_path / "answers.jsonl", looks_first([]), pretend_judge(asked))
        results.append(run_case(case, load_world(), ai_settings("lookups", judged=True), tmp_path,
                                stamp, saved, saved.judge))
    live, replayed = results
    assert len(asked) == 1 and live["ai_calls"] == 2 and replayed["ms"] >= 5300
    assert live["cost"] == replayed["cost"] == pytest.approx(2 * 0.0015 + 0.0001)
    assert live["estimate"]["type_probabilities"]["regression"] == live["decision"]["score"] == 0.94
    assert live["route"] == "approval" and live["final"]["grade"]["all_right"]
    s = summary([*results, live | {"id": "S-001a", "estimate": None}])
    assert [s[f"{kind}: final decision"]["Cases without a decision model answer"]
            for kind in ("Original", "Reworded")] == [0, 1]


def test_a_wrong_answer_that_nobody_was_asked_to_check_is_counted():
    def case(id, route, **change):
        marks = grade(expected(), answer(**change)).model_dump()
        return {"id": id, "points": {"grade": marks}, "final": {"grade": marks}, "route": route,
                "rules_broken": [], "ms": 1, "cost": 0}
    cases = [case("S-001", "approval"), case("S-002", "person", urgency="P3"),
             case("S-003", "approval", urgency="P3"), case("S-004", "approval", type="regression"),
             case("S-005", "approval", duplicate_of=None), case("S-006", "approval", evidence_ids=[]),
             case("S-001a", "approval")]
    s = summary(cases)
    name = "Wrong type, urgency or link without human review"
    assert s["Original: final decision"][name] == 3 and s["Reworded: final decision"][name] == 0


def test_a_saved_run_uses_one_decision_model_and_names_it_with_its_threshold(
        few_cases, monkeypatch, tmp_path):
    asked = []
    for name, value in dict(RUNS=tmp_path, ANSWERS=tmp_path / "a.jsonl", VERSIONS=tmp_path,
                            HISTORY=tmp_path / "HISTORY.md", git=lambda *_: "", ask=pretend([]),
                            judge=pretend_judge(asked, type="unusable"),  # and no other is asked
                            load_settings=lambda: ai_settings(judged=True)).items():
        monkeypatch.setattr(run, name, value)
    monkeypatch.setattr("sys.argv", ["run", "--save", "V7.1", "--wrong", "a", "--changed", "b",
                                     "--decision", "kept"])
    run.main()
    first = load_settings().decision_model.order[0]
    setup = json.loads((tmp_path / "5" / "V7.1.json").read_text(encoding="utf-8"))["setup"]
    assert set(asked) == {first} and len(asked) == 5
    assert setup["decision model"] == first and setup["required probability"] == 0.9
    metrics = json.loads((tmp_path / "5" / "V7.1.json").read_text(encoding="utf-8"))["metrics"]
    assert metrics["Reworded: final decision"]["Cases without a decision model answer"] == 3
    monkeypatch.setattr(run, "load_settings", ai_settings)
    monkeypatch.setattr("sys.argv", [a.replace("V7.1", "V7.2") for a in run.sys.argv])
    run.main()
    setup = json.loads((tmp_path / "5" / "V7.2.json").read_text(encoding="utf-8"))["setup"]
    assert "decision model" not in setup and len(asked) == 5


# The reviewer

def review_case(tmp_path, urgency="P3", stamp="A", **settings):
    """The decision model chooses another urgency than the agent, so the reviewer is asked."""
    saved = SavedAnswers(tmp_path / "answers.jsonl", looks_first([]), pretend_judge([], urgency=urgency))
    return run_case(load_cases("build")[0], load_world(),
                    ai_settings("lookups", judged=True, **{"reviewed": True} | settings), tmp_path, stamp,
                    saved, saved.judge)


def test_a_case_tells_what_the_reviewer_said_and_counts_its_time_and_cost(tmp_path):
    live, replayed = review_case(tmp_path), review_case(tmp_path, stamp="B")
    model = load_settings().reviewer.model
    price = sum(load_settings().prices[model]) / 1000
    assert live["cost"] == replayed["cost"] == pytest.approx(2 * 0.0015 + 0.0001 + 2 * price)
    assert replayed["ms"] >= 10300 and live["ai_calls"] == 2  # the calls of the agent only
    assert (live["review"]["asked"], live["review"]["model"]) == (True, model)
    assert live["review"]["answer"]["type"] == "regression" and live["review"]["grade"]["all_right"]
    assert live["route"] == "approval" and live["final"]["grade"]["all_right"]


def test_a_reviewer_that_is_too_slow_counts_as_a_failed_review_also_when_replayed(tmp_path):
    """In real use a person decides then, so it is a result of the version and not an outage."""
    reviewer, asked = load_settings().reviewer.model, []

    def slow(model, *rest):
        if model != reviewer:
            return agent(model, *rest)
        asked.append(model)
        time.sleep(0.05)
        raise Unavailable(problem)
    problem, results = "APITimeoutError: Request timed out.", []
    for stamp in "live", "replayed":
        agent = looks_first([])
        saved = SavedAnswers(tmp_path / "answers.jsonl", slow, pretend_judge([], urgency="P3"),
                             reviewer=reviewer)
        results.append(run_case(load_cases("build")[0], load_world(),
                                ai_settings("lookups", judged=True, reviewed=True), tmp_path, stamp,
                                saved, saved.judge))
    for result in results:
        assert result["route"] == "person" and result["ms"] >= 50
        assert result["review"] == {"asked": True, "model": None, "answer": None, "grade": None}
    assert asked == [reviewer]
    for problem in ("RateLimitError: 429", "InternalServerError: 504 - Gateway Timeout"):
        with pytest.raises(run.ProviderFailed, match="429|504"):  # says nothing about the reviewer
            SavedAnswers(tmp_path / "new.jsonl", slow, reviewer=reviewer)(reviewer, [], [], 1)
    assert not (tmp_path / "new.jsonl").exists()


def test_a_first_agent_that_is_too_slow_still_stops_the_run(tmp_path):
    def slow(*_):
        raise Unavailable("APITimeoutError: Request timed out.")
    for reviewer in None, "another-model":
        with pytest.raises(run.ProviderFailed, match="timed out"):
            SavedAnswers(tmp_path / "answers.jsonl", slow, reviewer=reviewer)("a-model", [], [], 1)
    assert not (tmp_path / "answers.jsonl").exists()


def test_a_case_without_a_review_says_whether_there_was_a_reviewer(tmp_path):
    assert review_case(tmp_path, urgency="P2")["review"] == {
        "asked": False, "model": None, "answer": None, "grade": None}
    assert "review" not in review_case(tmp_path, stamp="B", reviewed=False)


def test_the_summary_counts_what_the_reviewer_settled_rightly_and_wrongly():
    def case(id, route, asked, **change):
        marks = grade(expected(), answer(**change)).model_dump()
        return {"id": id, "points": {"grade": marks}, "final": {"grade": marks}, "route": route,
                "rules_broken": [], "ms": 1, "cost": 0, "review": {"asked": asked}}
    cases = [case("S-001", "approval", True), case("S-002", "approval", True, urgency="P3"),
             case("S-003", "person", True), case("S-004", "approval", False),
             case("S-005", "approval", False, urgency="P3")]
    column = summary(cases)["Original: final decision"]
    assert column["Sent to the reviewer"] == "3/5"
    assert column["Settled by the reviewer, rightly"] == column["Settled by the reviewer, wrongly"] == 1
    assert column["Wrong type, urgency or link without human review"] == 2
    without = summary([{k: v for k, v in c.items() if k != "review"} for c in cases])
    assert not [name for name in without["Original: final decision"] if "reviewer" in name]


def test_a_saved_run_names_its_reviewer(monkeypatch, tmp_path):
    for name, value in dict(VERSIONS=tmp_path, HISTORY=tmp_path / "HISTORY.md", git=lambda *_: "").items():
        monkeypatch.setattr(run, name, value)
    notes = {"what_was_wrong": "a", "what_changed": "b", "decision": "kept"}
    for version, reviewed in ("V7", True), ("V8", False):
        file = run.save(version, [review_case(tmp_path, stamp=version, reviewed=reviewed)],
                        ai_settings("lookups", judged=True, reviewed=reviewed), notes)
        setup = json.loads(file.read_text(encoding="utf-8"))["setup"]
        assert setup.get("reviewer") == (load_settings().reviewer.model if reviewed else None)
