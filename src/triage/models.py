"""The shapes of the data that moves through the system."""

from dataclasses import dataclass
from math import isclose
from typing import Annotated, Any, Literal

from pydantic import (
    AfterValidator, BaseModel, ConfigDict, Field, NaiveDatetime, StringConstraints, field_validator,
    model_validator,
)
from pydantic_core import PydanticCustomError

IncidentType = Literal[
    "security_privacy", "data_loss", "wide_outage",
    "duplicate", "regression", "needs_info", "low_severity",
]
Urgency = Literal["P1", "P2", "P3", "P4"]  # P1 is the most urgent
SafetyFlag = Literal["security_privacy", "data_loss", "wide_outage"]
ActionName = Literal[
    "create_ticket", "message_team", "page_owner",                          # low impact
    "rollback", "restart_service", "turn_off_feature", "post_status_page",  # high impact
]
HIGH_IMPACT: frozenset[str] = frozenset(
    {"rollback", "restart_service", "turn_off_feature", "post_status_page"})
Impact = Literal["low", "high"]
UnknownTopic = Literal[
    "who_affected", "when_started", "which_service", "what_error", "how_to_reproduce",
    "device_or_version", "recent_change", "data_exposed", "still_happening",
]
Source = Literal["support", "monitoring", "employee", "user"]
NO_LINK = "none"  # what a decision model answers when the report repeats no open incident
# How types, actions and missing information are written for people.
TYPE_NAMES: dict[IncidentType, str] = {
    "security_privacy": "Security or privacy", "data_loss": "Data loss",
    "wide_outage": "Widespread outage", "duplicate": "Duplicate", "regression": "Regression",
    "needs_info": "Needs more information", "low_severity": "Low severity",
}
ACTION_NAMES: dict[ActionName, str] = {
    "create_ticket": "Create a ticket", "message_team": "Message a team",
    "page_owner": "Page the owner", "rollback": "Roll back a release",
    "restart_service": "Restart a service", "turn_off_feature": "Turn off a feature",
    "post_status_page": "Post on the status page",
}
UNKNOWN_NAMES: dict[UnknownTopic, str] = {
    "who_affected": "who is affected", "when_started": "when it started",
    "which_service": "which part of the app", "what_error": "the exact error or behaviour",
    "how_to_reproduce": "the steps to reproduce it",
    "device_or_version": "the device and app version", "recent_change": "any recent change",
    "data_exposed": "what data was exposed", "still_happening": "whether it is still happening",
}


class Shape(BaseModel):
    """Unknown fields are refused. All times are local, with no zone."""

    model_config = ConfigDict(extra="forbid")


class Fixed(Shape):
    """Cannot be changed once made, so what a person approved stays what they approved."""

    model_config = ConfigDict(frozen=True)

    def model_copy(self, *, update: dict | None = None, deep: bool = False) -> "Fixed":
        """A copy with changes would let a refusal become an approval, so it is refused too."""
        if update:
            raise TypeError(f"{type(self).__name__} cannot be changed, make a new one instead")
        return super().model_copy(deep=deep)


class Incident(Shape):
    id: str
    text: str = Field(min_length=1)
    source: Source
    service: str | None
    reported_at: NaiveDatetime


class Service(Shape):
    name: str
    does: str
    team: str
    core: bool
    depends_on: list[str]


class ServiceHealth(Shape):
    service: str
    status: Literal["ok", "degraded", "down"]
    error_rate_pct: float = Field(ge=0, le=100)
    p95_ms: int = Field(ge=0)
    since: NaiveDatetime | None = None
    note: str = ""

    @property
    def id(self) -> str:
        return f"HEALTH-{self.service}"


class Deployment(Shape):
    id: str = Field(pattern=r"^DEP-\d+$")
    service: str
    version: str
    at: NaiveDatetime
    summary: str


class PastIncident(Shape):
    id: str = Field(pattern=r"^INC-\d+$")
    title: str
    service: str
    started_at: NaiveDatetime
    status: Literal["open", "resolved"]
    urgency: Urgency
    summary: str
    cause: str = ""
    fix: str = ""


class Moment(Shape):
    """What the systems looked like when the report came in. Services not listed are normal."""

    health: list[ServiceHealth]
    deployments: list[Deployment]
    open_incidents: list[PastIncident]


class RunbookStep(Shape):
    action: ActionName | Literal["look"]
    impact: Impact | Literal["none"]
    what: str


class Runbook(Shape):
    id: str = Field(pattern=r"^RB-\d+$")
    title: str
    text: str
    steps: list[RunbookStep]


@dataclass(frozen=True)
class World:
    """The fictional company: the same for every incident."""

    services: dict[str, Service]
    runbooks: dict[str, Runbook]
    past_incidents: dict[str, PastIncident]


class Sign(Shape):
    """One reason to treat the incident as a safety incident."""

    flag: SafetyFlag
    reason: str
    evidence_ids: list[str]


class Point(Shape):
    type: IncidentType
    points: int = Field(gt=0)
    reason: str = Field(min_length=1)
    evidence_ids: list[str]


class ProposedAction(Fixed):
    name: ActionName
    target: str = Field(min_length=1)
    detail: str = Field(min_length=1)


class PlannedAction(ProposedAction):
    """A proposed action after the code has set its ID, impact and need for approval."""

    id: str
    impact: Impact
    needs_approval: bool


class TriageResult(Shape):
    """One answer: from the AI, or from the points."""

    type: IncidentType
    urgency: Urgency
    sure: bool
    reasoning: str
    evidence_ids: list[str]
    unknowns: list[UnknownTopic]
    duplicate_of: str | None
    actions: list[ProposedAction]


Probability = Annotated[float, Field(ge=0, le=1, strict=True)]  # strict: "0.5" and true are refused


class Estimate(Shape):
    """The answer of a decision model. `flag_probabilities` are three separate yes/no questions,
    so a safety problem shows up even when another type fits better."""

    model: str
    type: IncidentType
    type_probabilities: dict[IncidentType, Probability] = Field(min_length=7)   # every type
    urgency: Urgency
    flag_probabilities: dict[SafetyFlag, Probability] = Field(min_length=3)     # every flag
    duplicate_of: str | None
    link_probabilities: dict[str, Probability]  # every open incident and "none"; empty if none is open

    @field_validator("type_probabilities", "link_probabilities")
    @classmethod
    def options_add_up_to_one(cls, options: dict[str, float]) -> dict[str, float]:
        """Otherwise the required probability would mean nothing."""
        if options and not isclose(sum(options.values()), 1, abs_tol=0.05):
            raise ValueError(f"the probabilities add up to {sum(options.values()):.2f}, not to 1")
        return options


class Decision(Shape):
    """The final word, always made by code. `route` says who settles the answer itself:
    "approval" = the answer stands and only the actions need approval; "person" = it is unsure."""

    safety_flags: list[SafetyFlag]
    min_urgency: Urgency | None
    points: list[Point]
    second_opinion: str         # who gave it: the scoring rules or a decision model
    score: float = Field(ge=0, le=1)
    final_type: IncidentType
    final_urgency: Urgency
    duplicate_of: str | None
    evidence_ids: list[str]
    unknowns: list[UnknownTopic]
    actions: list[PlannedAction]
    route: Literal["approval", "person"]
    why: list[str]


BLANK_LETTERS = "\u115f\u1160\u3164\uffa0"  # Hangul fillers: letters to Unicode, but nothing is shown


def _readable(name: str) -> str:
    if not any(c.isalnum() and c not in BLANK_LETTERS for c in name):
        raise PydanticCustomError("blank_name", "a name needs a letter or a digit")
    return name


PersonName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80),
                       AfterValidator(_readable)]


class PersonAnswer(Fixed):
    """The type and urgency that a person confirmed or corrected."""

    type: IncidentType
    urgency: Urgency
    by: PersonName
    at: NaiveDatetime


class Approval(Fixed):
    action_id: str
    exact_action: PlannedAction
    approved: bool
    by: PersonName
    at: NaiveDatetime


class StepReport(Fixed):
    """What a person found at one step of a runbook."""

    result: Literal["as_expected", "skipped", "unexpected"]
    note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)]
    by: PersonName
    at: NaiveDatetime

    @model_validator(mode="after")
    def says_why(self) -> "StepReport":
        if self.result != "as_expected" and not self.note:
            raise ValueError("a note must say why")
        return self


class TraceEvent(Shape):
    run_id: str
    step: str
    time: NaiveDatetime
    input: Any = None
    output: Any = None
    model: str | None = None
    cost: float = 0
