"""Database tables."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import JSON, Column, UniqueConstraint
from sqlmodel import Field, SQLModel


def _new_id() -> str:
    return str(uuid.uuid4())


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Run(SQLModel, table=True):
    """One tournament. Usage totals are computed from its ApiRequest rows."""

    __tablename__ = "runs"

    id: str = Field(default_factory=_new_id, primary_key=True)
    task: str
    seed: int
    model: str
    live: bool = False
    status: str = "running"  # running | completed | failed | interrupted
    current_round: int = 0
    planned_calls: int
    bye_agent_id: str | None = None
    champion_agent_id: str | None = None
    final_response: str | None = None
    final_source: str | None = None  # judge_polish | winner_revision
    rubric: dict = Field(default_factory=dict, sa_column=Column(JSON))
    failed_phase: str | None = None
    error: str | None = None
    created_at: datetime = Field(default_factory=utcnow)
    finished_at: datetime | None = None


class Agent(SQLModel, table=True):
    """One competitor in one run."""

    __tablename__ = "agents"

    id: str = Field(default_factory=_new_id, primary_key=True)
    run_id: str = Field(index=True)
    slot: int
    name: str
    card: dict = Field(default_factory=dict, sa_column=Column(JSON))
    model: str
    initial_solution: str | None = None
    current_solution: str | None = None  # changes only when a match is decided
    status: str = "active"  # active | eliminated | champion
    eliminated_round: int | None = None


class Match(SQLModel, table=True):
    """One knockout match. Sides 1 and 2 are bracket positions, not the judge's A and B."""

    __tablename__ = "matches"
    __table_args__ = (UniqueConstraint("run_id", "round", "number"),)

    id: str = Field(default_factory=_new_id, primary_key=True)
    run_id: str = Field(index=True)
    round: int
    number: int
    agent_1_id: str
    agent_2_id: str
    solution_1_in: str
    solution_2_in: str
    status: str = "pending"  # pending | attacking | defending | judging | decided
    is_championship: bool = False
    winner_id: str | None = None
    loser_id: str | None = None
    decided_by: str | None = None
    judge_reason: str | None = None
    scores: dict | None = Field(default=None, sa_column=Column(JSON))


class Attack(SQLModel, table=True):
    """The attacks one competitor made in one match."""

    __tablename__ = "attacks"
    __table_args__ = (UniqueConstraint("match_id", "attacker_id"),)

    id: str = Field(default_factory=_new_id, primary_key=True)
    match_id: str = Field(index=True)
    attacker_id: str
    target_id: str
    records: list = Field(default_factory=list, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=utcnow)


class Defence(SQLModel, table=True):
    """One competitor's answers to the attacks, and its revised solution."""

    __tablename__ = "defences"
    __table_args__ = (UniqueConstraint("match_id", "defender_id"),)

    id: str = Field(default_factory=_new_id, primary_key=True)
    match_id: str = Field(index=True)
    defender_id: str
    records: list = Field(default_factory=list, sa_column=Column(JSON))
    revised_solution: str
    created_at: datetime = Field(default_factory=utcnow)


class Evaluation(SQLModel, table=True):
    """The judge's validated verdict and who A and B really were."""

    __tablename__ = "evaluations"

    id: str = Field(default_factory=_new_id, primary_key=True)
    match_id: str = Field(unique=True, index=True)
    mapping: dict = Field(default_factory=dict, sa_column=Column(JSON))
    verdict: dict = Field(default_factory=dict, sa_column=Column(JSON))
    preferred_id: str
    created_at: datetime = Field(default_factory=utcnow)


class Event(SQLModel, table=True):
    """Tournament history, in order."""

    __tablename__ = "events"

    id: int | None = Field(default=None, primary_key=True)
    run_id: str = Field(index=True)
    type: str
    round: int | None = None
    match_id: str | None = None
    agent_id: str | None = None
    payload: dict = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=utcnow)


class ApiRequest(SQLModel, table=True):
    """One attempt to call the model, written before it is sent."""

    __tablename__ = "api_requests"

    id: str = Field(default_factory=_new_id, primary_key=True)
    run_id: str = Field(index=True)
    phase: str
    match_id: str | None = None
    agent_id: str | None = None
    model: str
    attempt: int
    live: bool = False
    status: str = "reserved"  # reserved | succeeded | failed | unknown
    error: str | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    cost: float | None = None
    created_at: datetime = Field(default_factory=utcnow)
    finished_at: datetime | None = None
