"""Points for each incident type, with a reason for every point.

A sign of a safety type always wins, however many points the other types have. Then the score says
how strong the signs are. Otherwise the type with the most points wins and the score is its lead
over the next type, so weak or mixed signs give a low score. Both are out of 100.
"""

import re
from dataclasses import dataclass
from datetime import datetime, timedelta

from triage.models import (
    UNKNOWN_NAMES, Deployment, Incident, IncidentType, Moment, PastIncident, Point, ProposedAction, Runbook,
    Service, ServiceHealth, Sign, TriageResult, UnknownTopic, Urgency, World,
)

# The most serious first. With equal points the more serious type wins.
ORDER: list[IncidentType] = ["security_privacy", "data_loss", "wide_outage", "duplicate",
                             "regression", "needs_info", "low_severity"]
SAFETY = ORDER[:3]

RELEASE_WINDOW = timedelta(hours=2)   # a release this close before the problem may explain it
SAME_START = timedelta(minutes=30)
RECENT = timedelta(days=7)
DUPLICATE_AT = 60                     # points an open incident needs to be linked
MANY_ERRORS_PCT = 10                  # on a core service this makes a regression P2
SIGN_IN_DATA, SIGN_IN_WORDS = 100, 50 # one phrase is enough for P1, but not enough to be sure
NOTHING_FOUND = 0.5                   # needs_info rests on what the rules did not find, and they
                                      # may have missed it, so it is never sure

SYMPTOM = (r"\b(?:errors?|fail\w*|time[sd]? ?outs?|crash\w*|slow\w*|stuck|spin\w*|blank|empty"
           r"|missing|late|delay\w*|refused|reject\w*|twice|broken|cannot|can't|cant|unable"
           r"|not found|processing|5\d\d)\b")
LOOKS = (r"\b(?:colou?rs?|fonts?|icons?|labels?|buttons?|layout|logo|spelling|typos?|wording"
         r"|misspel\w*|design|align\w*|cut (?:off|to)|truncated)\b")
WISH = r"\b(?:annoying|by hand|manual(?:ly)?|would be (?:nice|good|great)|please add|wish)\b"
WORKS = r"\b(?:works?|working|fine|normal(?:ly)?|as before)\b|success=100%"
NOT_WORKING = r"\b(?:not|never|isn't|doesn't|stopped) (?:work\w*|fine|normal\w*)\b"
MANY = r"\b(?:many|lots|dozens|hundreds|thousands|flood\w*|filling up|everyone)\b"
WHEN = r"\b(?:since|today|yesterday|this (?:morning|afternoon|evening|week)|at \d|\d+ ?(?:am|pm))\b"
DEVICE = r"\b(?:iphone|ios|android|samsung|phone|laptop|browser|chrome|safari|version|web)\b"

SERVICE_RUNBOOK = {
    "chat-service": "RB-05", "auth-service": "RB-06", "payment-service": "RB-07",
    "photo-service": "RB-08", "notification-service": "RB-09", "search-service": "RB-10",
    "match-service": "RB-10",
}

# Too common to show that two texts are about the same thing.
COMMON = set("""a about after again all also am an and any are as at be been but by can cannot did do
does down few for from get gets had has have her him his how i if in into is it its just like me
member members more most my new no normal not now of off on one only or other our out over people
says see service she so some still than that the their them then there they this to today too two up
use used user users very was we were what when which who will with work works would yes you your
app min""".split())
SAME = {"picture": "photo", "image": "photo"}


@dataclass(frozen=True)
class Scored:
    answer: TriageResult
    points: list[Point]
    score: float


def _split(text: str) -> list[str]:
    return re.findall(r"[a-z]{3,}", re.sub(r"\blog(?:ging)? in\b", "login", text.lower()))


def roots(text: str) -> list[str]:
    """The words that carry meaning, cut to a simple root: 'paying' and 'payment' become 'pay'."""
    found = []
    for word in _split(text):
        if word in COMMON:
            continue
        for ending in ("ments", "ment", "ing", "ed", "es", "s"):
            if word.endswith(ending) and len(word) - len(ending) >= 3:
                word = word.removesuffix(ending)
                break
        found.append(SAME.get(word, word).removesuffix("e"))
    return [word for word in found if word != "servic"]


def words(text: str) -> set[str]:
    return set(roots(text))


def score(incident: Incident, moment: Moment, world: World, signs: list[Sign]) -> Scored:
    text = incident.text.lower().replace("\u2019", "'")
    said = words(incident.text)
    troubled = _failed_first(moment, signs) \
        or _troubled_service(incident, said, moment, world.services)
    release = _release_behind(troubled, moment, world.services)
    original, original_points = _open_incident(incident, said, moment, world.services)
    recent = _recent_release(incident, said, moment)

    points = [Point(type=s.flag, points=SIGN_IN_DATA if s.evidence_ids else SIGN_IN_WORDS,
                    reason=s.reason, evidence_ids=s.evidence_ids) for s in signs]
    points += original_points if original else []
    points += _regression_points(said, troubled, release)
    points += _needs_info_points(text, incident, said, troubled or original, world.services)
    points += _low_severity_points(text, incident, troubled)

    totals = {t: sum(p.points for p in points if p.type == t) for t in ORDER}
    if signs:
        best = next(t for t in SAFETY if totals[t])
        sure = min(totals[best], 100) / 100
    else:
        best = max(ORDER, key=lambda t: totals[t])  # the first of equals, so the most serious
        sure = min(totals[best] - sorted(totals.values())[-2], 100) / 100
        if best == "needs_info":
            sure = min(sure, NOTHING_FOUND)
    if best not in {*SAFETY, "duplicate"}:
        original = None

    runbook = world.runbooks[_runbook_for(best, incident, troubled, release)]
    past = _similar_past(incident, said, world)
    cited = [runbook.id]
    cited += [original.id] if original else []
    cited += [i for s in signs for i in s.evidence_ids]
    cited += [troubled.id] if troubled else []
    cited += [f"HEALTH-{original.service}"] if original else []
    cited += [r.id for r in (release, recent) if r] + [p.id for p in past]
    unknowns = _unknowns(best, text, incident, said, troubled, world.services)
    return Scored(
        answer=TriageResult(
            type=best, urgency=_urgency(best, text, troubled, original, world.services),
            sure=True,  # how sure the points are is the score
            evidence_ids=list(dict.fromkeys(cited)), unknowns=unknowns,
            reasoning=" ".join(f"{reason.rstrip('.')}." for reason in dict.fromkeys(
                [p.reason for p in points if p.type == best]
                + [f"{r.id} may be related: {r.summary}" for r in (release, recent) if r]
                + [f"{p.id} was similar and is resolved: {p.title}" for p in past]
                + [f"Next steps follow {runbook.id}, {runbook.title}"])),
            duplicate_of=original.id if original else None,
            actions=_actions(best, runbook, incident, troubled, release,
                             original, unknowns, world.services)),
        points=points, score=sure)


# What the facts have to do with the report

def _named(said: set[str], service: Service) -> int:
    """How clearly the report is about this service: 2 for its name, 1 for what it does."""
    if said & words(service.name.removesuffix("-service").replace("-", " ")):
        return 2
    return 1 if said & words(service.does) else 0


def _failed_first(moment: Moment, signs: list[Sign]) -> ServiceHealth | None:
    """In a wide outage: the service that failed first, because the others may only follow it."""
    failing = {i for s in signs if s.flag == "wide_outage" for i in s.evidence_ids}
    return min((h for h in moment.health if h.id in failing),
               key=lambda h: (h.since or datetime.max, -h.error_rate_pct), default=None)


def _troubled_service(incident: Incident, said: set[str], moment: Moment,
                      services: dict[str, Service]) -> ServiceHealth | None:
    """The health record that best explains the report, if any does."""
    best, best_fit = None, 1
    for h in moment.health:
        if h.status == "ok":
            continue
        fit = 2 if h.service == incident.service else 0
        fit += _named(said, services[h.service]) + min(len(said & words(h.note)), 3)
        if fit > best_fit:
            best, best_fit = h, fit
    return best


def _release_behind(health: ServiceHealth | None, moment: Moment,
                    services: dict[str, Service]) -> Deployment | None:
    """The release just before the problem started: its own first, then one it depends on."""
    if health is None or health.since is None:
        return None
    for names in ({health.service}, set(services[health.service].depends_on)):
        close = [d for d in moment.deployments
                 if d.service in names and timedelta(0) <= health.since - d.at <= RELEASE_WINDOW]
        if close:
            note = words(health.note)
            return max(close, key=lambda d: (len(words(d.summary) & note), d.at))
    return None


def _recent_release(incident: Incident, said: set[str], moment: Moment) -> Deployment | None:
    """A release that touches what the report is about. Worth reading, but proves nothing."""
    def fit(d: Deployment) -> int:
        return len(said & words(d.summary)) + (d.service == incident.service)
    close = [d for d in moment.deployments
             if fit(d) >= 2 and incident.reported_at - d.at <= RECENT]
    return max(close, key=fit, default=None)


def _open_incident(incident: Incident, said: set[str], moment: Moment,
                   services: dict[str, Service]) -> tuple[PastIncident | None, list[Point]]:
    best, best_points = None, []
    for old in moment.open_incidents:
        points = []

        def add(count: int, reason: str, *evidence: str) -> None:
            points.append(Point(type="duplicate", points=count, reason=reason,
                                evidence_ids=[old.id, *evidence]))

        if old.service == incident.service:
            add(30, f"{old.id} affects the same service, {old.service}")
        elif _named(said, services[old.service]):
            add(20, f"The report appears to concern {old.service}, as does {old.id}")
        started_with = [h for h in moment.health if h.service == old.service and h.status != "ok"
                        and h.since and abs(h.since - old.started_at) <= SAME_START]
        symptom = words(" ".join([old.title, old.summary, *(h.note for h in started_with)]))
        if shared := said & symptom:
            as_written = dict.fromkeys(w for w in _split(incident.text) if words(w) & shared)
            add(15 * min(len(shared), 3), f"{old.id} describes the same symptoms: {', '.join(as_written)}")
        if started_with:
            add(15, f"{old.service} has been unhealthy since {old.id} began", started_with[0].id)
        if timedelta(0) <= incident.reported_at - old.started_at <= RECENT:
            add(10, f"{old.id} began before this report and remains open")
        # Without a shared symptom it is only the same service, not the same problem.
        if shared and sum(p.points for p in points) > sum(p.points for p in best_points):
            best, best_points = old, points
    if sum(p.points for p in best_points) < DUPLICATE_AT:
        return None, []
    return best, best_points


def _similar_past(incident: Incident, said: set[str], world: World) -> list[PastIncident]:
    """At most one resolved incident with the same service and symptom."""
    def fit(old: PastIncident) -> int:
        return len(said & words(f"{old.title} {old.summary}"))
    alike = [p for p in world.past_incidents.values()
             if p.service == incident.service and fit(p) >= 3]
    return sorted(alike, key=fit, reverse=True)[:1]


# Points

def _regression_points(said: set[str], health: ServiceHealth | None,
                       release: Deployment | None) -> list[Point]:
    if health is None:
        return []
    points = [(40, f"{health.service} is unhealthy, which matches the report: {health.note}", [health.id])]
    if release and release.service == health.service:
        points.append((40, f"{release.id} was released shortly before the problem began", [release.id]))
    elif release:
        points.append((25, f"{release.id} was released to {release.service}, a dependency, "
                           "shortly before the problem began", [release.id]))
    if release and words(release.summary) & (said | words(health.note)):
        points.append((20, f"{release.id} changed the affected part: {release.summary}",
                       [release.id]))
    return [Point(type="regression", points=n, reason=r, evidence_ids=e) for n, r, e in points]


def _says_what_is_wrong(text: str) -> bool:
    return any(re.search(p, text) for p in (SYMPTOM, LOOKS, WISH))


def _needs_info_points(text: str, incident: Incident, said: set[str], explained: object,
                       services: dict[str, Service]) -> list[Point]:
    points = []
    if not explained:
        points.append((30, "No health problem or open incident explains the report"))
    if not _says_what_is_wrong(text):
        points.append((40, "The report does not say what goes wrong"))
    if not incident.service and not any(_named(said, s) for s in services.values()):
        points.append((30, "The report does not say which part of the app is affected"))
    return [Point(type="needs_info", points=n, reason=r, evidence_ids=[]) for n, r in points]


def _low_severity_points(text: str, incident: Incident,
                         health: ServiceHealth | None) -> list[Point]:
    points = []
    broken = re.search(SYMPTOM, text) or re.search(NOT_WORKING, text)
    if health and broken:
        return []  # a fault that the health data confirms is not about looks
    if re.search(LOOKS, text):
        points.append((45, "The report concerns appearance or wording"))
    elif re.search(WISH, text):
        points.append((45, "The report requests an improvement"))
    elif incident.source == "monitoring" and not health:
        points.append((45, "The health data shows no problem behind this alert"))
    if re.search(WORKS, re.sub(NOT_WORKING, "", text)):
        points.append((25, "The report says the feature still works"))
    if points and not health:
        points.append((20, "No health problem matches the report"))
    return [Point(type="low_severity", points=n, reason=r, evidence_ids=[]) for n, r in points]


# The rest of the answer

def _urgency(type: IncidentType, text: str, health: ServiceHealth | None,
             original: PastIncident | None, services: dict[str, Service]) -> Urgency:
    if type in SAFETY:
        return "P1"
    if type == "duplicate":
        return original.urgency
    if type == "low_severity":  # P4 is for looks and noise. A wish means it costs someone time
        wish = re.search(WISH, text) and not re.search(LOOKS, text)
        return "P3" if wish else "P4"
    if type == "regression":
        many = services[health.service].core and health.error_rate_pct >= MANY_ERRORS_PCT
        return "P2" if many else "P3"
    return "P2" if re.search(MANY, text) else "P3"


def _unknowns(type: IncidentType, text: str, incident: Incident, said: set[str],
              health: ServiceHealth | None, services: dict[str, Service]) -> list[UnknownTopic]:
    """What a person needs next and the report does not say. At most four."""
    if type == "security_privacy":
        return ["data_exposed", "who_affected"]
    if type == "data_loss":
        return ["who_affected", "still_happening"]
    if type != "needs_info":
        return []
    missing: list[UnknownTopic] = []
    if not incident.service and not any(_named(said, s) for s in services.values()):
        missing.append("which_service")
    missing.append("what_error")
    if not re.search(WHEN, text):
        missing.append("when_started")
    if not re.search(DEVICE, text) and incident.source != "monitoring":
        missing.append("device_or_version")
    missing.append("who_affected" if incident.source == "support" else "how_to_reproduce")
    return missing[:4]


def _runbook_for(type: IncidentType, incident: Incident, health: ServiceHealth | None,
                 release: Deployment | None) -> str:
    if type == "regression" and not release:
        return SERVICE_RUNBOOK.get(health.service, "RB-04")
    if type == "low_severity" and incident.source == "monitoring":
        return "RB-11"  # a noisy alert
    return {"security_privacy": "RB-01", "data_loss": "RB-02", "wide_outage": "RB-03",
            "duplicate": "RB-11", "regression": "RB-04", "needs_info": "RB-12",
            "low_severity": "RB-13"}[type]


def _actions(type: IncidentType, runbook: Runbook, incident: Incident,
             health: ServiceHealth | None, release: Deployment | None,
             original: PastIncident | None, unknowns: list[UnknownTopic],
             services: dict[str, Service]) -> list[ProposedAction]:
    """The runbook's steps that fit the facts. The points suggest only two high-impact actions:
    a rollback of the release behind the problem, and a status message in a wide outage."""
    service = health.service if health else incident.service
    team = services[service].team if service else "platform"
    actions = []
    for step in runbook.steps:
        target, detail = team, f"{runbook.id}: {step.what}"
        if step.action == "rollback":
            if not release or type not in {"regression", "wide_outage"}:
                continue
            target = release.service
            detail = f"Roll back {release.id} ({release.version}): {release.summary}"
        elif step.action == "post_status_page":
            if type != "wide_outage":
                continue
            target = "status page"
        elif step.action not in {"create_ticket", "message_team", "page_owner"}:
            continue
        elif step.action == "message_team" and type == "duplicate":
            target = original.id
        elif step.action == "message_team" and type == "needs_info":
            detail += f" Still missing: {', '.join(UNKNOWN_NAMES[u] for u in unknowns)}."
        elif step.action == "message_team" and type == "regression" and release:
            target = services[release.service].team
            detail += f" Suspected cause: {release.id} on {release.service} ({release.summary})."
        actions.append(ProposedAction(name=step.action, target=target, detail=detail))
    return actions
