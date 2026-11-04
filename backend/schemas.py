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


_DECODER = json.JSONDecoder(strict=False)
_ENDS_STRING = re.compile(r"\s*(?:[,:}\]]|$)")


def extract_json(text: str) -> dict:
    """The first JSON object in a reply, ignoring code fences and chatter around it.

    One repair is tried, for the fault seen in live judge replies: a double quote inside a
    string value left unescaped (a quoted phrase in a note). The schemas still check the result.
    """
    start = text.find("{")
    if start == -1:
        raise ValueError("no JSON object found")
    try:
        return _DECODER.raw_decode(text, start)[0]
    except json.JSONDecodeError as exc:
        first = exc
    try:
        return _DECODER.raw_decode(_escape_stray_quotes(text[start:]))[0]
    except json.JSONDecodeError:
        near = text[max(start, first.pos - 60) : first.pos + 20].replace("\n", " ")
        raise ValueError(
            f"the JSON is not valid ({first.msg} at character {first.pos - start}, near: {near!r}). "
            'Inside string values write \\" for a double quote, or use single quotes.'
        ) from None


def _escape_stray_quotes(text: str) -> str:
    """Escape a double quote inside a string unless what follows it can only end the string."""
    out, in_string, i = [], False, 0
    while i < len(text):
        ch = text[i]
        if in_string and ch == "\\":
            out.append(text[i : i + 2])
            i += 2
            continue
        if ch == '"':
            if not in_string:
                in_string = True
            elif _ENDS_STRING.match(text, i + 1):
                in_string = False
            else:
                ch = '\\"'
        out.append(ch)
        i += 1
    return "".join(out)


def parse_solution(text: str) -> str:
    if not text.strip():
        raise ValueError("the solution is empty")
    return text.strip()


def parse_attacks(text: str) -> list[dict]:
    """Attack records, numbered from 1 in the order given."""
    attacks = AttackList.model_validate(extract_json(text)).attacks
    return [{"id": number, **attack.model_dump()} for number, attack in enumerate(attacks, 1)]


def parse_defence(text: str, attack_ids: list[int], previous: str) -> tuple[list[dict], str]:
    """The answer to every attack, and the complete revised solution."""
    head, marker, revised = text.partition(REVISION_MARKER)
    revised = revised.strip()
    if not marker or not revised:
        raise ValueError(f"expected the line {REVISION_MARKER} followed by the revised solution")
    responses = DefenceList.model_validate(extract_json(head)).responses
    if sorted(r.id for r in responses) != sorted(attack_ids):
        raise ValueError(f"answer each of these attack ids exactly once: {attack_ids}")
    if any(r.decision == "CONCEDE" for r in responses) and revised == previous.strip():
        raise ValueError("an attack was conceded but the solution did not change")
    return [r.model_dump() for r in responses], revised


def parse_verdict(text: str, attack_ids: dict[str, list[int]]) -> Verdict:
    """Validate a judge reply. attack_ids maps "A" and "B" to the attacks each received."""
    verdict = Verdict.model_validate(extract_json(text))
    for label, expected in attack_ids.items():
        checked = [c.id for c in getattr(verdict.candidates, label).attack_checks]
        if sorted(checked) != sorted(expected):
            raise ValueError(f"candidate {label} needs exactly one check for each id: {expected}")
    return verdict


# ---------------------------------------------------------------------------
# API requests
# ---------------------------------------------------------------------------


class CreateRunRequest(BaseModel):
    task: str = Field(min_length=1, max_length=20_000)
    seed: int = Field(ge=0, le=2**31 - 1)
    model: str
    confirmed: bool = False

    @field_validator("task")
    @classmethod
    def _not_blank(cls, value):
        # The task is not stripped: every competitor gets exactly what the user typed.
        if not value.strip():
            raise ValueError("the task is blank")
        return value


class ResumeRequest(BaseModel):
    confirmed: bool = False
