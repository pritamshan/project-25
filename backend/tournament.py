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

    async def spawn_solutions(self) -> None:
        """Phase 1: every competitor without a solution writes one."""
        with new_session(self.engine) as session:
            waiting = [a for a in self._agents(session).values() if a.initial_solution is None]
        await self._gather(
            self._call("spawn", spawn_prompt(self.run_row.task, agent.card), parse_solution,
                       partial(self._save_solution, agent.id), agent_id=agent.id)
            for agent in waiting
        )

    def open_round(self) -> list[Match]:
        """The matches still to be decided, pairing the survivors when a round is complete."""
        with new_session(self.engine) as session:
            unfinished = session.exec(
                select(Match)
                .where(Match.run_id == self.run_id, Match.status != "decided")
                .order_by(Match.number)
            ).all()
            if unfinished:
                return list(unfinished)
            alive = [a for a in self._agents(session).values() if a.status == "active"]
            if len(alive) < 2:
                return []

            run = session.get(Run, self.run_id)
            run.current_round += 1
            entrants = [(a.id, a.card["reasoning_mode"]["name"]) for a in alive]
            pairs, bye = pair_round(entrants, run.seed, run.current_round)
            solutions = {a.id: a.current_solution for a in alive}
            matches = [
                Match(run_id=run.id, round=run.current_round, number=number,
                      agent_1_id=first, agent_2_id=second, solution_1_in=solutions[first],
                      solution_2_in=solutions[second], is_championship=len(alive) == 2)
                for number, (first, second) in enumerate(pairs, 1)
            ]
            session.add_all(matches)
            _record(session, run.id, "round_started", round_number=run.current_round)
            if bye:
                run.bye_agent_id = bye
                _record(session, run.id, "bye", agent_id=bye, round_number=run.current_round)
                _record(session, run.id, "advanced", agent_id=bye,
                        round_number=run.current_round, via="bye")
            session.commit()
            return matches

    async def run_attacks(self, matches: list[Match]) -> None:
        """Phase 2: both sides attack. Neither prompt can contain the other side's attacks."""
        calls = []
        with new_session(self.engine) as session:
            agents = self._agents(session)
            for match in matches:
                done = {a.attacker_id for a in self._rows(session, Attack, match)}
                for attacker_id, target_id, own, target in _sides(match):
                    if attacker_id in done:
                        continue
                    prompt = attack_prompt(self.run_row.task, agents[attacker_id].card, own, target)
                    calls.append(self._call(
                        "attack", prompt, parse_attacks,
                        partial(self._save_attack, match.id, attacker_id, target_id),
                        match_id=match.id, agent_id=attacker_id,
                    ))
                if len(done) < 2:
                    session.get(Match, match.id).status = "attacking"
            session.commit()
        await self._gather(calls)

    async def run_defences(self, matches: list[Match]) -> None:
        """Phase 3: each side answers every attack against it and revises."""
        calls = []
        with new_session(self.engine) as session:
            agents = self._agents(session)
            for match in matches:
                received = {a.target_id: a.records for a in self._rows(session, Attack, match)}
                done = {d.defender_id for d in self._rows(session, Defence, match)}
                for defender_id, _, own, _ in _sides(match):
                    if defender_id in done:
                        continue
                    attacks = received[defender_id]
                    prompt = defence_prompt(self.run_row.task, agents[defender_id].card, own, attacks)
                    parse = partial(parse_defence, attack_ids=[a["id"] for a in attacks],
                                    previous=own)
                    calls.append(self._call(
                        "defence", prompt, parse,
                        partial(self._save_defence, match.id, defender_id),
                        match_id=match.id, agent_id=defender_id,
                    ))
                if len(done) < 2:
                    session.get(Match, match.id).status = "defending"
            session.commit()
        await self._gather(calls)

    async def judge_matches(self, matches: list[Match]) -> None:
        """Phase 4: one blind judge call per match. Phase 5 follows as each verdict is saved."""
        calls = []
        with new_session(self.engine) as session:
            for match in matches:
                received = {a.target_id: a.records for a in self._rows(session, Attack, match)}
                defences = {d.defender_id: d for d in self._rows(session, Defence, match)}
                mapping = blind_mapping(match.agent_1_id, match.agent_2_id, self.run_row.seed,
                                        match.round, match.number)
                candidates = {
                    label: {"solution": defences[agent_id].revised_solution,
                            "attacks": received[agent_id],
                            "responses": defences[agent_id].records}
                    for label, agent_id in mapping.items()
                }
                ids = {label: [a["id"] for a in c["attacks"]] for label, c in candidates.items()}
                calls.append(self._call(
                    "judge",
                    judge_prompt(self.run_row.task, candidates, match.is_championship),
                    partial(parse_verdict, attack_ids=ids),
                    partial(self._save_verdict, match.id, mapping),
                    match_id=match.id,
                ))
                session.get(Match, match.id).status = "judging"
            session.commit()
        await self._gather(calls)

    # -- saving results ------------------------------------------------------

    def _save_solution(self, agent_id: str, session: Session, solution: str) -> None:
        agent = session.get(Agent, agent_id)
        agent.initial_solution = agent.current_solution = solution
        _record(session, self.run_id, "solution_submitted", agent_id=agent_id)

    def _save_attack(self, match_id: str, attacker_id: str, target_id: str,
                     session: Session, records: list[dict]) -> None:
        session.add(Attack(match_id=match_id, attacker_id=attacker_id, target_id=target_id,
                           records=records))
        _record(session, self.run_id, "attack_submitted", match=session.get(Match, match_id),
                agent_id=attacker_id, count=len(records))

    def _save_defence(self, match_id: str, defender_id: str, session: Session,
                      defence: tuple[list[dict], str]) -> None:
        records, revised = defence
        session.add(Defence(match_id=match_id, defender_id=defender_id, records=records,
                            revised_solution=revised))
        conceded = sum(r["decision"] == "CONCEDE" for r in records)
        _record(session, self.run_id, "defence_submitted", match=session.get(Match, match_id),
                agent_id=defender_id, conceded=conceded, rebutted=len(records) - conceded)

    def _save_verdict(self, match_id: str, mapping: dict, session: Session,
                      verdict: Verdict) -> None:
        """Phase 5: store the verdict, let Python decide and apply the result, all or nothing."""
        winner_label, totals, rule = decide(verdict)
        loser_label = "B" if winner_label == "A" else "A"

        run = session.get(Run, self.run_id)
        match = session.get(Match, match_id)
        for defence in self._rows(session, Defence, match):
            session.get(Agent, defence.defender_id).current_solution = defence.revised_solution
        winner = session.get(Agent, mapping[winner_label])
        loser = session.get(Agent, mapping[loser_label])

        session.add(Evaluation(match_id=match.id, mapping=mapping, verdict=verdict.model_dump(),
                               preferred_id=mapping[verdict.preferred]))
        match.status = "decided"
        match.winner_id, match.loser_id = winner.id, loser.id
        match.decided_by, match.judge_reason = rule, verdict.reason
        match.scores = {
            mapping[label]: {
                "total": totals[label],
                "criteria": candidate.scores.model_dump(),
                "fatal": candidate.fatal_flaw is not None,
                "standing": standing_attacks(candidate),
            }
            for label, candidate in (("A", verdict.candidates.A), ("B", verdict.candidates.B))
        }
        loser.status, loser.eliminated_round = "eliminated", match.round
        _record(session, run.id, "match_decided", match=match, agent_id=winner.id,
                decided_by=rule)
        _record(session, run.id, "eliminated", match=match, agent_id=loser.id)

        if not match.is_championship:
            _record(session, run.id, "advanced", match=match, agent_id=winner.id, via="match")
            return
        winner.status = "champion"
        run.champion_agent_id = winner.id
        run.final_response, run.final_source = final_answer(
            verdict, winner_label, winner.current_solution
        )
        if run.final_source != "judge_polish":
            kind = "synthesis_mismatch" if verdict.final_response else "synthesis_missing"
            _record(session, run.id, kind, match=match, agent_id=winner.id)
        run.status, run.finished_at = "completed", utcnow()
        _record(session, run.id, "champion", match=match, agent_id=winner.id)

    # -- plumbing --------------------------------------------------------------

    async def _call(self, phase: str, prompt: str, parse, save,
                    match_id: str | None = None, agent_id: str | None = None) -> None:
        """One logical call: reserve, send, validate, save. At most two attempts."""
        feedback = None
        for attempt in range(1, MAX_ATTEMPTS_PER_CALL + 1):
            async with self._slots:
                if self.pacer:
                    await self.pacer.wait()
                if self._stopped:
                    return
                try:
                    request = reserve(self.engine, ApiRequest(
                        run_id=self.run_id, phase=phase, match_id=match_id, agent_id=agent_id,
                        model=self.run_row.model, attempt=attempt, live=self.run_row.live,
                    ))
                except RequestRefused as exc:
                    self._stopped = True
                    raise PhaseError(phase, str(exc)) from exc

                reply = await query_model(
                    self.client, self.run_row.model,
                    retry_prompt(prompt, feedback) if feedback else prompt,
                )
                error, result = reply.error, None
                if error is None:
                    try:
                        result = parse(reply.content)
                    except ValueError as exc:
                        feedback = str(exc)
                        error = f"invalid output: {feedback}"[:1000]
                with new_session(self.engine) as session:
                    if error is None:
                        save(session, result)
                    finish(session, request.id, reply, error)
                    session.commit()

            if error is None:
                return
            if attempt == MAX_ATTEMPTS_PER_CALL or (reply.error and not reply.retryable):
                break
            await asyncio.sleep(reply.retry_after)

        self._stopped = True  # queued calls are never sent
        raise PhaseError(phase, error)

    async def _gather(self, calls) -> None:
        """Let every call in flight finish and be saved before reporting a failure."""
        for result in await asyncio.gather(*calls, return_exceptions=True):
            if isinstance(result, BaseException):
                raise result

    def _agents(self, session: Session) -> dict[str, Agent]:
        query = select(Agent).where(Agent.run_id == self.run_id).order_by(Agent.slot)
        return {agent.id: agent for agent in session.exec(query)}

    def _rows(self, session: Session, table: type[Attack] | type[Defence], match: Match) -> list:
        return session.exec(select(table).where(table.match_id == match.id)).all()

    def _fail(self, phase: str, message: str) -> None:
        with new_session(self.engine) as session:
            run = session.get(Run, self.run_id)
            run.status, run.failed_phase, run.error = "failed", phase, message
            _close_open_requests(session, "the run failed before a reply was recorded")
            _record(session, self.run_id, "run_failed", phase=phase, error=message)
            session.commit()
