"""Read-only access to the mock data. Remembers which documents a run opened."""

import re
from collections.abc import Callable
from copy import deepcopy
from pathlib import Path

from pydantic import TypeAdapter

from triage.models import (
    Deployment, Moment, PastIncident, Runbook, RunbookStep, Service, ServiceHealth, World,
)
from triage.search import keyword

Search = Callable[[str, dict[str, str]], list[str]]  # words and documents in, best IDs out
DATA = Path(__file__).resolve().parents[2] / "data"
STEP = re.compile(r"^\d+\. (\w+) \| (\w+) \| (.+)$", re.MULTILINE)


def load_world(data: Path = DATA) -> World:
    services = TypeAdapter(list[Service]).validate_json((data / "services.json").read_bytes())
    past = TypeAdapter(list[PastIncident]).validate_json((data / "past_incidents.json").read_bytes())
    runbooks = [_read_runbook(p) for p in sorted((data / "runbooks").glob("RB-*.md"))]
    return World({s.name: s for s in services}, {r.id: r for r in runbooks},
                 {i.id: i for i in past})


def _read_runbook(path: Path) -> Runbook:
    text = path.read_text(encoding="utf-8")
    id, title = text.splitlines()[0].removeprefix("# ").split(" ", 1)
    steps = [RunbookStep(action=a, impact=i, what=w) for a, i, w in STEP.findall(text)]
    return Runbook(id=id, title=title, text=text, steps=steps)


class Sources:
    """The lookups for one incident. Everything handed out is a copy."""

    def __init__(self, moment: Moment, world: World):
        self._moment, self._world = moment, world
        self.opened: set[str] = set()

    def fresh(self) -> "Sources":
        """The same data with nothing opened yet."""
        return Sources(self._moment, self._world)

    def _open(self, records: list) -> list:
        self.opened |= {r.id for r in records}
        return [r.model_copy(deep=True) for r in records]

    def health(self, service: str) -> ServiceHealth:
        if service not in self._world.services:
            raise KeyError(f"unknown service {service}")
        listed = [h for h in self._moment.health if h.service == service]
        normal = ServiceHealth(service=service, status="ok", error_rate_pct=0, p95_ms=0,
                               note="no problem reported")
        return self._open(listed or [normal])[0]

    def deployments(self) -> list[Deployment]:
        return self._open(self._moment.deployments)

    def open_incidents(self) -> list[PastIncident]:
        return self._open(self._moment.open_incidents)

    def past_incidents(self) -> list[PastIncident]:
        return self._open(list(self._world.past_incidents.values()))

    def runbooks(self) -> list[Runbook]:
        return self._open(list(self._world.runbooks.values()))

    # Only what a search found, or what was chosen from the contents, counts as opened.

    def search_past_incidents(self, query: str, search: Search = keyword.search) -> list[PastIncident]:
        past = self._world.past_incidents
        texts = {i.id: f"{i.title} {i.service} {i.summary} {i.cause}" for i in past.values()}
        return self._open([past[id] for id in search(query, texts)])

    def search_runbooks(self, query: str, search: Search = keyword.search) -> list[Runbook]:
        books = self._world.runbooks
        return self._open([books[id] for id in search(query, {b.id: b.text for b in books.values()})])

    def choose_past_incidents(self, ids: list[str]) -> list[PastIncident]:
        return self._open([self._world.past_incidents[id] for id in ids])

    def choose_runbooks(self, ids: list[str]) -> list[Runbook]:
        return self._open([self._world.runbooks[id] for id in ids])

    def contents(self) -> World:
        """Everything there is to choose from. Looking at the list opens nothing."""
        return deepcopy(self._world)

    def services(self) -> dict[str, Service]:
        return dict(self._world.services)
