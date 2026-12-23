"""Small made-up facts for the tests. None of these texts come from the scenarios."""

from datetime import datetime, timedelta

from triage.models import Deployment, Incident, Moment, PastIncident, ServiceHealth
from triage.sources import load_world

WORLD = load_world()
NOW = datetime(2026, 12, 1, 12, 0)


def ago(**time) -> datetime:
    return NOW - timedelta(**time)


def report(text, service=None, source="support") -> Incident:
    return Incident(id="REP-1", text=text, source=source, service=service, reported_at=NOW)


def health(service, status="degraded", errors=20.0, since=None, note="", p95=2000) -> ServiceHealth:
    return ServiceHealth(service=service, status=status, error_rate_pct=errors, p95_ms=p95,
                         since=since or ago(hours=1), note=note)


def release(service, at=None, summary="Small change", id="DEP-1") -> Deployment:
    return Deployment(id=id, service=service, version="1.2.3", at=at or ago(hours=1, minutes=5),
                      summary=summary)


def open_incident(service, title, summary="", urgency="P3", id="INC-901") -> PastIncident:
    return PastIncident(id=id, title=title, service=service, started_at=ago(hours=1),
                        status="open", urgency=urgency, summary=summary or title)


def moment(*records) -> Moment:
    kinds = {ServiceHealth: "health", Deployment: "deployments", PastIncident: "open_incidents"}
    found = {name: [] for name in kinds.values()}
    for record in records:
        found[kinds[type(record)]].append(record)
    return Moment(**found)
