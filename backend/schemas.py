"""Pydantic schemas: what the models must return, and what the API accepts.

Every parser raises ValueError when a reply cannot be used.
"""

from __future__ import annotations

import json
import re
from typing import Annotated, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, ValidationError, field_validator

from .config import MAX_ATTACKS

REVISION_MARKER = "=== REVISED SOLUTION ==="


def _upper(value):
    return value.strip().upper() if isinstance(value, str) else value


def _label(value):
    """Accept "a" or "Candidate A" for "A"."""
    value = _upper(value)
    return value.removeprefix("CANDIDATE").strip() if isinstance(value, str) else value


def _not_bool(value):
    if isinstance(value, bool):
        raise ValueError("a score must be a number from 0 to 10")
    return value


Category = Annotated[Literal["WRONG", "MISSING", "BREAKS", "VAGUE"], BeforeValidator(_upper)]
Severity = Annotated[Literal["FATAL", "MAJOR", "MINOR"], BeforeValidator(_upper)]
Decision = Annotated[Literal["CONCEDE", "REBUT"], BeforeValidator(_upper)]
Finding = Annotated[Literal["FIXED", "REBUTTED", "STANDING"], BeforeValidator(_upper)]
Label = Annotated[Literal["A", "B"], BeforeValidator(_label)]
Score = Annotated[float, BeforeValidator(_not_bool), Field(ge=0, le=10, allow_inf_nan=False)]


# ---------------------------------------------------------------------------
# Model output
# ---------------------------------------------------------------------------


class _Output(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)


class AttackItem(_Output):
    category: Category
    severity: Severity
    where: str = Field(min_length=1)
    problem: str = Field(min_length=1)


class AttackList(_Output):
    attacks: list[AttackItem]

    @field_validator("attacks", mode="before")
    @classmethod
    def _keep_strongest(cls, value):
        return value[:MAX_ATTACKS] if isinstance(value, list) else value


class DefenceResponse(_Output):
    id: int
    decision: Decision
    reason: str = Field(min_length=1)


class DefenceList(_Output):
    responses: list[DefenceResponse]


class Scores(_Output):
    correctness: Score
    completeness: Score
    robustness: Score
    specificity: Score
    clarity: Score


class FatalFlaw(_Output):
    description: str = Field(min_length=1)
    evidence: str = Field(min_length=1)


class AttackCheck(_Output):
    id: int
    verdict: Finding
    note: str = ""


class CandidateVerdict(_Output):
    scores: Scores
    fatal_flaw: FatalFlaw | None = None
    attack_checks: list[AttackCheck]

    @field_validator("fatal_flaw", mode="before")
    @classmethod
    def _no_flaw(cls, value):
        return None if value in (False, "", {}, "none", "None") else value


class Candidates(_Output):
    A: CandidateVerdict
    B: CandidateVerdict


class FinalResponse(_Output):
    based_on: Label
    text: str = Field(min_length=1)


class Verdict(_Output):
    candidates: Candidates
    preferred: Label
    reason: str = Field(min_length=1)
    final_response: FinalResponse | None = None

    @field_validator("final_response", mode="wrap")
    @classmethod
    def _drop_unusable_polish(cls, value, handler):
        # A bad polish must not throw away a good verdict.
        try:
            return handler(value)
        except ValidationError:
            return None
