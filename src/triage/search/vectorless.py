"""Vectorless search: no query and no index. The agent reads a contents list, like the one at the front
of a book, and opens the documents it chooses. The idea comes from PageIndex
(github.com/VectifyAI/PageIndex), which lets an AI find its way through the contents of long documents.
These documents are short, so one level of contents is enough and no extra AI call is needed."""

import re
from collections.abc import Iterable

from triage.models import PastIncident, Runbook

PURPOSE = re.compile(r"^## When to use\n+(.+?)(?=\n+## |\s*\Z)", re.MULTILINE | re.DOTALL)


def runbook_contents(books: Iterable[Runbook]) -> str:
    """One line for each runbook: ID, title and when to use it."""
    lines = []
    for book in books:
        purpose = PURPOSE.search(book.text)
        lines.append(f"{book.id} {book.title}" + (f": {' '.join(purpose[1].split())}" if purpose else ""))
    return "\n".join(lines)


def incident_contents(past: Iterable[PastIncident]) -> str:
    """One line for each service: the ID and title of its past incidents."""
    services: dict[str, list[str]] = {}
    for incident in past:
        services.setdefault(incident.service, []).append(f"{incident.id} {incident.title}")
    return "\n".join(f"{service}: {'; '.join(services[service])}" for service in sorted(services))
