"""The log of one run: one JSON line per step, written at once."""

import re
from datetime import datetime
from pathlib import Path
from threading import Lock
from typing import Any

from pydantic_core import to_jsonable_python

from triage.models import TraceEvent

RUNS = Path(__file__).resolve().parents[2] / "runs"
ONE_AT_A_TIME = Lock()  # lines written at the same moment would mix, or be read half written


class Trace:
    def __init__(self, run_id: str, folder: Path = RUNS):
        if not re.fullmatch(r"[A-Za-z0-9_-]+", run_id):
            raise ValueError(f"run_id {run_id!r}: only letters, digits, - and _ are allowed")
        folder.mkdir(parents=True, exist_ok=True)
        self.run_id, self.path = run_id, folder / f"{run_id}.jsonl"

    def add(self, step: str, input: Any = None, output: Any = None, model: str | None = None,
            cost: float = 0) -> None:
        event = TraceEvent(run_id=self.run_id, step=step, time=datetime.now(),
                           input=to_jsonable_python(input), output=to_jsonable_python(output),
                           model=model, cost=cost)
        with ONE_AT_A_TIME, self.path.open("a", encoding="utf-8", newline="\n") as log:
            log.write(event.model_dump_json() + "\n")

    def events(self) -> list[TraceEvent]:
        if not self.path.exists():
            return []
        with ONE_AT_A_TIME, self.path.open(encoding="utf-8", newline="\n") as log:
            return [TraceEvent.model_validate_json(line) for line in log]
