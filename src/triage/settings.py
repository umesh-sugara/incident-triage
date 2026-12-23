"""Reads config.toml and the keys in .env. A wrong or missing setting stops the program with a
clear message. A missing key does not: the next model is tried, and in the end a person decides."""

import os
import tomllib
from pathlib import Path
from typing import Literal

from pydantic import Field, ValidationError, field_validator, model_validator

from triage.models import HIGH_IMPACT, ActionName, Shape

ROOT = Path(__file__).resolve().parents[2]
CONFIG, KEYS = ROOT / "config.toml", ROOT / ".env"


class SettingsError(Exception):
    pass


class Models(Shape):
    order: list[str] = Field(min_length=1)
    timeout_s: float = Field(gt=0)


class Agent(Shape):
    mode: Literal["off", "report_only", "lookups"]
    max_steps: int = Field(ge=2)  # one to look things up, one to hand in the result


class DecisionModel(Shape):
    enabled: bool
    order: list[str] = Field(min_length=1)
    timeout_s: float = Field(gt=0)
    minimum_probability: float = Field(ge=0.5, le=1)


class Search(Shape):
    method: Literal["keyword", "vectorless", "vector"]
    embedding_model: str  # only for vector
    timeout_s: float = Field(gt=0)


class Reviewer(Shape):
    enabled: bool
    model: str
    backup_model: str

    @model_validator(mode="after")
    def never_the_model_of_the_first_answer(self) -> "Reviewer":
        if self.model == self.backup_model:
            raise ValueError("model and backup_model must be two different models")
        return self


class ScoringRules(Shape):
    minimum_score: float = Field(ge=0, le=1)


class Automation(Shape):
    allowed_actions: list[ActionName]
    minimum_score: float = Field(ge=0, le=1)

    @field_validator("allowed_actions")
    @classmethod
    def only_low_impact(cls, names: list[str]) -> list[str]:
        if risky := sorted(HIGH_IMPACT & set(names)):
            raise ValueError(f"{', '.join(risky)} always needs a person's approval")
        return names


class Settings(Shape):
    models: Models
    agent: Agent
    decision_model: DecisionModel
    search: Search
    reviewer: Reviewer
    scoring_rules: ScoringRules
    automation: Automation
    prices: dict[str, tuple[float, float]]  # USD per million tokens: input, output

    @model_validator(mode="after")
    def every_model_has_a_price(self) -> "Settings":
        used = [*self.models.order, *self.decision_model.order, self.search.embedding_model]
        if self.reviewer.enabled:
            used += [self.reviewer.model, self.reviewer.backup_model]
        if missing := [m for m in used if m not in self.prices]:
            raise ValueError(f"no price for {', '.join(missing)}")
        return self

    @model_validator(mode="after")
    def a_reviewer_needs_two_opinions(self) -> "Settings":
        if self.reviewer.enabled and not (self.agent.mode == "lookups" and self.decision_model.enabled):
            raise ValueError("the reviewer needs agent mode lookups and a decision model")
        return self


def load_settings(path: Path = CONFIG) -> Settings:
    try:
        return Settings.model_validate(tomllib.loads(path.read_text(encoding="utf-8")))
    except FileNotFoundError:
        raise SettingsError(f"{path} is missing") from None
    except tomllib.TOMLDecodeError as error:
        raise SettingsError(f"{path} cannot be read: {error}") from None
    except ValidationError as error:
        wrong = [f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in error.errors()]
        raise SettingsError(f"{path} is wrong. " + "; ".join(wrong)) from None


def load_key(name: str) -> str | None:
    """From .env, otherwise from the environment."""
    lines = KEYS.read_text(encoding="utf-8-sig").splitlines() if KEYS.exists() else []
    pairs = dict(line.split("=", 1) for line in lines if "=" in line)
    found = {key.strip(): value.strip().strip("'\"") for key, value in pairs.items()}
    return found.get(name) or os.environ.get(name) or None
