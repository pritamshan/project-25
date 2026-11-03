"""Runs a tournament: spawn, then attack, defend and judge each round until one is left.

A saved row means that step is done. Each result is saved in the same transaction that marks
its request successful, so resuming never repeats a saved call.
"""

from __future__ import annotations

import asyncio
from functools import partial

import httpx
from sqlalchemy.engine import Engine
from sqlmodel import Session, select

from .budget import (Pacer, RequestRefused, can_finish, finish, live_attempts_today, live_pacer,
                     reserve, usage)
from .config import (ATTEMPT_CAP, COMPETITORS, MAX_ATTEMPTS_PER_CALL, MAX_CONCURRENCY,
                     PLANNED_CALLS, RUBRIC)
from .db import begin_write, new_session
from .engine import (blind_mapping, deal_cards, decide, final_answer, pair_round,
                     standing_attacks)
from .models import Agent, ApiRequest, Attack, Defence, Evaluation, Event, Match, Run, utcnow
from .openrouter import query_model
from .prompts import attack_prompt, defence_prompt, judge_prompt, retry_prompt, spawn_prompt
from .schemas import Verdict, parse_attacks, parse_defence, parse_solution, parse_verdict


class RunRefused(Exception):
    """A run cannot be created or resumed."""


class PhaseError(Exception):
    """A call failed for good, so the run stops."""

    def __init__(self, phase: str, message: str):
        super().__init__(message)
        self.phase = phase


# ---------------------------------------------------------------------------
# Starting and stopping runs
# ---------------------------------------------------------------------------


def create_run(engine: Engine, task: str, seed: int, model: str, live: bool = False,
               provider_remaining: int | None = None) -> Run:
    """Save a new run and its seven competitors. Only one run may be active."""
    with new_session(engine) as session:
        begin_write(session)
        _refuse_if_busy(session)
        if live and live_attempts_today(session) + PLANNED_CALLS > ATTEMPT_CAP:
            raise RunRefused("today's live allowance is too small for a whole tournament")
        run = Run(
            task=task, seed=seed, model=model, live=live, planned_calls=PLANNED_CALLS,
            rubric={name: {"weight": w, "anchors": text} for name, (w, text) in RUBRIC.items()},
        )
        session.add(run)
        cards = deal_cards(seed, len(COMPETITORS))
        for slot, (name, card) in enumerate(zip(COMPETITORS, cards)):
            session.add(Agent(run_id=run.id, slot=slot, name=name, card=card, model=model))
        _record(session, run.id, "run_created", seed=seed, model=model,
                provider_remaining=provider_remaining)
        session.commit()
        return run


def resume_run(engine: Engine, run_id: str, provider_remaining: int | None = None) -> Run:
    """Set a stopped run going again. Saved work is kept and past attempts still count."""
    with new_session(engine) as session:
        begin_write(session)
        run = session.get(Run, run_id)
        if run is None:
            raise LookupError(run_id)
        if run.status not in ("failed", "interrupted"):
            raise RunRefused(f"a {run.status} run cannot be resumed")
        _refuse_if_busy(session)
        used = usage(session, run_id)
        if not can_finish(used):
            raise RunRefused("too few attempts are left to finish this run")
        still_needed = run.planned_calls - used["succeeded"]
        if run.live and live_attempts_today(session) + still_needed > ATTEMPT_CAP:
            raise RunRefused("today's live allowance is too small to finish this run")
        run.status, run.failed_phase, run.error = "running", None, None
        _record(session, run_id, "run_resumed", provider_remaining=provider_remaining)
        session.commit()
        return run


def mark_interrupted(engine: Engine) -> None:
    """After a stop, nothing is running and open requests have unknown outcomes."""
    with new_session(engine) as session:
        for run in session.exec(select(Run).where(Run.status == "running")).all():
            run.status = "interrupted"
            _record(session, run.id, "run_interrupted")
        _close_open_requests(session, "stopped before a reply was recorded")
        session.commit()


def _refuse_if_busy(session: Session) -> None:
    if session.exec(select(Run).where(Run.status == "running")).first():
        raise RunRefused("another tournament is already running")


def _close_open_requests(session: Session, reason: str) -> None:
    for request in session.exec(select(ApiRequest).where(ApiRequest.status == "reserved")).all():
        request.status, request.error = "unknown", reason


def _record(session: Session, run_id: str, kind: str, match: Match | None = None,
            agent_id: str | None = None, round_number: int | None = None, **payload) -> None:
    """Add one event to the tournament history."""
    session.add(Event(
        run_id=run_id, type=kind, agent_id=agent_id, payload=payload,
        match_id=match.id if match else None,
        round=match.round if match else round_number,
    ))


def _sides(match: Match) -> tuple:
    """(competitor, opponent, own solution, opponent's solution) for both sides."""
    return (
        (match.agent_1_id, match.agent_2_id, match.solution_1_in, match.solution_2_in),
        (match.agent_2_id, match.agent_1_id, match.solution_2_in, match.solution_1_in),
    )


# ---------------------------------------------------------------------------
# The tournament
# ---------------------------------------------------------------------------


class Tournament:
    """Takes one run from wherever it stopped to a champion."""

    def __init__(self, engine: Engine, client: httpx.AsyncClient, run_id: str,
                 pacer: Pacer | None = None):
        self.engine = engine
        self.client = client
        self.run_id = run_id
        with new_session(engine) as session:
            self.run_row = session.get(Run, run_id)  # only its fixed fields are used
        self.pacer = pacer or (live_pacer if self.run_row.live else None)
        self._slots = asyncio.Semaphore(MAX_CONCURRENCY)
        self._stopped = False

    async def play(self) -> None:
        if self.run_row.status != "running":
            return
        try:
            await self.spawn_solutions()
            while matches := self.open_round():
                await self.run_attacks(matches)
                await self.run_defences(matches)
                await self.judge_matches(matches)
        except PhaseError as exc:
            self._fail(exc.phase, str(exc))
        except asyncio.CancelledError:
            mark_interrupted(self.engine)
            raise
        except Exception as exc:
            self._fail("internal", repr(exc))
            raise
