"""One incident from start to end, with its log, its data and its settings."""

import json

import pytest

from examples import NOW, WORLD, ago, health, moment, open_incident, release, report
from triage.actions import MockTools, NotAllowed
from triage.models import Approval
from triage.pipeline import triage
from triage.settings import SettingsError, load_settings
from triage.sources import Sources
from triage.trace import Trace

BASE = load_settings()
SETTINGS = BASE.model_copy(update={
    "agent": BASE.agent.model_copy(update={"mode": "off"}),
    "decision_model": BASE.decision_model.model_copy(update={"enabled": False})})


def run(tmp_path, incident, *records):
    trace = Trace("RUN-1", tmp_path)
    return triage(incident, Sources(moment(*records), WORLD), SETTINGS, trace), trace


def lines(tmp_path):
    text = (tmp_path / "RUN-1.jsonl").read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines()]


def test_a_run_gives_a_decision_and_logs_every_step(tmp_path):
    outcome, _ = run(tmp_path, report("Photo upload fails", service="photo-service"),
                     health("photo-service"), release("photo-service", id="DEP-7"))
    assert outcome.ai is None and outcome.decision.final_type == "regression"
    log = lines(tmp_path)
    assert [e["step"] for e in log] == ["report", "lookups", "safety", "points", "decision"]
    assert all(e["run_id"] == "RUN-1" and e["time"] for e in log)
    assert log[-1]["output"]["final_urgency"] == outcome.decision.final_urgency


def test_the_log_keeps_what_the_decision_was_made_from(tmp_path):
    outcome, _ = run(tmp_path, report("Photo upload fails", service="photo-service"),
                     health("photo-service"))
    asked = lines(tmp_path)[-1]["input"]
    assert asked == {"ai": None, "estimate": None, "points": outcome.points.model_dump(), "review": None}


def test_a_service_nobody_knows_does_not_stop_the_safety_rules(tmp_path):
    outcome, _ = run(tmp_path, report("My account got hacked", service="nope-service"))
    assert outcome.decision.final_urgency == "P1"
    assert "nope-service" in json.dumps(lines(tmp_path)[1]["output"])


def test_every_cited_document_was_opened_in_that_run(tmp_path):
    outcome, _ = run(tmp_path, report("Coupon code rejected", service="payment-service"),
                     health("payment-service"), open_incident("payment-service", "Coupon rejected"))
    opened = lines(tmp_path)[1]["output"]["opened"]
    assert outcome.decision.evidence_ids and set(outcome.decision.evidence_ids) <= set(opened)


def test_a_proposed_action_runs_after_approval_and_lands_in_the_same_log(tmp_path):
    outcome, trace = run(tmp_path, report("Photo upload fails", service="photo-service"),
                         health("photo-service"), release("photo-service"))
    rollback = next(a for a in outcome.decision.actions if a.name == "rollback")
    with pytest.raises(NotAllowed):
        MockTools(trace).run(rollback, None)
    approval = Approval(action_id=rollback.id, exact_action=rollback, approved=True, by="asha",
                        at=NOW)
    MockTools(trace).run(rollback, approval)
    assert [e["step"] for e in lines(tmp_path)][-5:] \
        == ["approval", "action_blocked", "approval", "action_started", "action_done"]


def test_a_service_that_is_not_listed_is_normal_and_can_still_be_opened():
    sources = Sources(moment(), WORLD)
    assert sources.health("chat-service").status == "ok"
    assert "HEALTH-chat-service" in sources.opened


def test_looking_things_up_cannot_change_the_data():
    sources = Sources(moment(health("chat-service", errors=5)), WORLD)
    sources.health("chat-service").error_rate_pct = 99
    assert sources.health("chat-service").error_rate_pct == 5


def test_every_runbook_step_is_read():
    for runbook in WORLD.runbooks.values():
        assert runbook.title and runbook.steps, runbook.id


GOOD = """
[models]
order = ["a"]
timeout_s = 60
[prices]
a = [0.3, 1.2]
j = [0.1, 0]
e = [0.2, 0]
[agent]
mode = "off"
max_steps = 8
[search]
method = "keyword"
embedding_model = "e"
timeout_s = 5
[decision_model]
enabled = true
order = ["j"]
timeout_s = 10
minimum_probability = 0.9
[reviewer]
enabled = false
model = "b"
backup_model = "c"
[scoring_rules]
minimum_score = 0.6
[automation]
allowed_actions = []
minimum_score = 0.9
"""
OFF = """enabled = false
model = "b"
backup_model = "c"
"""


@pytest.mark.parametrize("old, new, named", [
    ("minimum_score = 0.6\n", "", "scoring_rules.minimum_score"),
    ('method = "keyword"', 'method = "magic"', "method"),
    ("e = [0.2, 0]\n", "", "no price for e"),
    ("minimum_score = 0.6", "minimum_score = 1.4", "scoring_rules.minimum_score"),
    ("minimum_score = 0.6", "minimum_score = 'high'", "scoring_rules.minimum_score"),
    ("allowed_actions = []", 'allowed_actions = ["rollback"]', "rollback"),
    ("minimum_score = 0.9", "minimum_score = -1", "automation.minimum_score"),
    ("max_steps = 8", "max_steps = 8\nmax_stepz = 9", "max_stepz"),
    ("max_steps = 8", "max_steps = 1", "max_steps"),
    ('mode = "off"', 'mode = "on"', "mode"),
    ('order = ["a"]', 'order = ["a", "z"]', "no price for z"),
    ('order = ["j"]', 'order = ["j", "y"]', "no price for y"),
    ('order = ["j"]', 'order = []', "decision_model.order"),
    ("minimum_probability = 0.9", "minimum_probability = 1.1", "minimum_probability"),
    ("minimum_probability = 0.9", "minimum_probability = 0.4", "minimum_probability"),
    ("minimum_probability = 0.9\n", "", "minimum_probability"),
    (OFF, OFF.replace("false", "true"), "no price for b, c"),
    (OFF, OFF.replace("false", 'true').replace('"b"', '"a"').replace('"c"', '"e"'), "lookups"),
    (OFF, OFF.replace('"c"', '"b"'), "two different models"),
])
def test_a_wrong_setting_stops_with_a_clear_message(tmp_path, old, new, named):
    file = tmp_path / "config.toml"
    file.write_text(GOOD, encoding="utf-8")
    assert load_settings(file).scoring_rules.minimum_score == 0.6
    file.write_text(GOOD.replace(old, new), encoding="utf-8")
    with pytest.raises(SettingsError, match=named):
        load_settings(file)


def test_a_missing_settings_file_stops_with_a_clear_message(tmp_path):
    with pytest.raises(SettingsError, match="config.toml"):
        load_settings(tmp_path / "config.toml")
