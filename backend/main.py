"""FastAPI backend. The database is the source of truth; the frontend polls it."""

from __future__ import annotations

import asyncio
import logging
import random
from contextlib import asynccontextmanager

import httpx
from dotenv import dotenv_values
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from sqlmodel import Session, select

from .budget import live_attempts_today, usage
from .config import (ALLOWED_ORIGINS, ATTEMPT_CAP, COMPETITORS, DATABASE_URL, ENV_FILE, HOST,
                     MOCK_DELAY, MOCK_MODEL, PLANNED_CALLS, PORT, RUBRIC)
from .db import init_db, make_engine, new_session
from .engine import build_deck, deal_cards
from .mock import MockOpenRouter
from .models import Agent, Attack, Defence, Evaluation, Event, Match, Run
from .openrouter import ProviderError, free_requests_left, make_client
from .schemas import CreateRunRequest, ResumeRequest
from .tournament import RunRefused, Tournament, create_run, mark_interrupted, resume_run

logger = logging.getLogger("arena")


def new_transport(live: bool) -> httpx.AsyncBaseTransport:
    """OpenRouter for live runs, the fixture mock for the rest."""
    return httpx.AsyncHTTPTransport() if live else MockOpenRouter(delay=MOCK_DELAY).transport


def new_client(app: FastAPI, live: bool) -> httpx.AsyncClient:
    """Only a live client carries the key, so a mock run can never send it anywhere."""
    return make_client(new_transport(live), app.state.api_key if live else "")


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = dotenv_values(ENV_FILE, interpolate=False)
    app.state.api_key = (settings.get("OPENROUTER_API_KEY") or "").strip()
    app.state.model = MOCK_MODEL
    if app.state.api_key:
        app.state.model = (settings.get("OPENROUTER_MODEL") or "").strip()
        if not app.state.model:
            raise RuntimeError(f"OPENROUTER_API_KEY is set but OPENROUTER_MODEL is empty in {ENV_FILE}")
    app.state.engine = make_engine(DATABASE_URL)
    init_db(app.state.engine)
    mark_interrupted(app.state.engine)
    app.state.tasks = set()
    yield
    for task in app.state.tasks:
        task.cancel()
    await asyncio.gather(*app.state.tasks, return_exceptions=True)
    app.state.engine.dispose()


# FastAPI can record and export telemetry. This app reports to nobody, so every part is off.
app = FastAPI(title="Project 25", lifespan=lifespan, telemetry={
    "tracing": False, "metrics": False, "logs": False, "operation_spans": False,
    "auto_configure": False,
})
app.add_middleware(CORSMiddleware, allow_origins=ALLOWED_ORIGINS, allow_methods=["GET", "POST"],
                   allow_headers=["content-type"])
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])


def get_session(request: Request):
    with new_session(request.app.state.engine) as session:
        yield session


def local_origin(request: Request) -> None:
    """Stop other web pages open in the browser from starting runs."""
    origin = request.headers.get("origin")
    if origin and origin not in ALLOWED_ORIGINS:
        raise HTTPException(403, "requests are only accepted from the local app")


async def check_allowance(app: FastAPI, needed: int) -> int:
    """Ask OpenRouter how many free-model requests are left today. Too few or unknown: refuse."""
    try:
        async with new_client(app, live=True) as client:
            remaining = await free_requests_left(client)
    except ProviderError as exc:
        raise HTTPException(502, str(exc)) from exc
    if remaining < needed:
        raise HTTPException(409, f"OpenRouter allows {remaining} more free-model requests today "
                                 f"and this run may need {needed}. Nothing was sent.")
    return remaining


def _play_in_background(app: FastAPI, run_id: str, live: bool) -> None:
    async def play():
        async with new_client(app, live) as client:
            await Tournament(app.state.engine, client, run_id).play()

    def done(task: asyncio.Task):
        app.state.tasks.discard(task)
        if not task.cancelled() and task.exception():
            logger.error("tournament %s crashed", run_id, exc_info=task.exception())

    task = asyncio.create_task(play())
    app.state.tasks.add(task)
    task.add_done_callback(done)


def _find_run(session: Session, run_id: str) -> Run:
    run = session.get(Run, run_id)
    if run is None:
        raise HTTPException(404, "run not found")
    return run


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@app.get("/api/config")
def get_config(request: Request, session: Session = Depends(get_session)):
    used_today = live_attempts_today(session)
    return {
        "mode": "live" if request.app.state.api_key else "mock",
        "competitors": COMPETITORS,
        "models": [request.app.state.model],
        "deck_size": len(build_deck()),
        "rubric": {name: weight for name, (weight, _) in RUBRIC.items()},
        "planned_calls": PLANNED_CALLS,
        "attempt_cap": ATTEMPT_CAP,
        "live_attempts_today": used_today,
        "local_budget_remaining": max(ATTEMPT_CAP - used_today, 0),
    }


@app.get("/api/preview")
def preview_cards(seed: int | None = None):
    """The cards a seed will deal."""
    seed = random.randrange(1_000_000) if seed is None else seed
    cards = deal_cards(seed, len(COMPETITORS))
    return {"seed": seed,
            "competitors": [{"name": n, "card": c} for n, c in zip(COMPETITORS, cards)]}


@app.post("/api/runs", status_code=201, dependencies=[Depends(local_origin)])
async def start_run(body: CreateRunRequest, request: Request):
    app = request.app
    if not body.confirmed:
        raise HTTPException(400, "confirm the request budget before starting")
    if body.model != app.state.model:
        raise HTTPException(400, f"unknown model: {body.model}")
    live = bool(app.state.api_key)
    remaining = await check_allowance(app, ATTEMPT_CAP) if live else None
    try:
        run = create_run(app.state.engine, body.task, body.seed, body.model, live=live,
                         provider_remaining=remaining)
    except RunRefused as exc:
        raise HTTPException(409, str(exc)) from exc
    _play_in_background(app, run.id, live)
    return {"id": run.id}


@app.post("/api/runs/{run_id}/resume", dependencies=[Depends(local_origin)])
async def resume(run_id: str, body: ResumeRequest, request: Request):
    app = request.app
    if not body.confirmed:
        raise HTTPException(400, "confirm before spending more requests")
    with new_session(app.state.engine) as session:
        run = _find_run(session, run_id)
        attempts_left = ATTEMPT_CAP - usage(session, run_id)["attempts"]
    remaining = None
    if run.live:
        if not app.state.api_key:
            raise HTTPException(409, "this run uses OpenRouter: put the key in .env and restart")
        remaining = await check_allowance(app, attempts_left)
    try:
        resume_run(app.state.engine, run_id, provider_remaining=remaining)
    except LookupError as exc:
        raise HTTPException(404, "run not found") from exc
    except RunRefused as exc:
        raise HTTPException(409, str(exc)) from exc
    _play_in_background(app, run_id, run.live)
    return {"id": run_id}


@app.get("/api/runs")
def list_runs(session: Session = Depends(get_session)):
    runs = session.exec(select(Run).order_by(Run.created_at.desc())).all()
    champions = {
        a.id: a.name
        for a in session.exec(select(Agent).where(Agent.status == "champion"))
    }
    return [
        {"id": r.id, "task": r.task, "status": r.status, "current_round": r.current_round,
         "champion": champions.get(r.champion_agent_id), "created_at": r.created_at}
        for r in runs
    ]


@app.get("/api/runs/{run_id}")
def get_run(run_id: str, session: Session = Depends(get_session)):
    """Everything the live bracket needs. Solutions stay in the match detail."""
    run = _find_run(session, run_id)
    agents = session.exec(select(Agent).where(Agent.run_id == run_id).order_by(Agent.slot)).all()
    matches = session.exec(
        select(Match).where(Match.run_id == run_id).order_by(Match.round, Match.number)
    ).all()
    match_ids = [m.id for m in matches]
    attacks = session.exec(select(Attack.match_id).where(Attack.match_id.in_(match_ids))).all()
    defences = session.exec(select(Defence.match_id).where(Defence.match_id.in_(match_ids))).all()
    events = session.exec(select(Event).where(Event.run_id == run_id).order_by(Event.id)).all()
    return {
        "run": run,
        "agents": [
            {**a.model_dump(exclude={"initial_solution", "current_solution"}),
             "has_solution": a.initial_solution is not None}
            for a in agents
        ],
        "matches": [
            {**m.model_dump(exclude={"solution_1_in", "solution_2_in"}),
             "attacks_in": attacks.count(m.id), "defences_in": defences.count(m.id)}
            for m in matches
        ],
        "events": events,
        "usage": {**usage(session, run_id), "planned": run.planned_calls, "cap": ATTEMPT_CAP},
    }


@app.get("/api/runs/{run_id}/matches/{match_id}")
def get_match(run_id: str, match_id: str, session: Session = Depends(get_session)):
    """All the evidence of one match."""
    match = session.get(Match, match_id)
    if match is None or match.run_id != run_id:
        raise HTTPException(404, "match not found")
    return {
        "match": match,
        # current_solution is left out: it may come from a later round than this match.
        "agents": [session.get(Agent, a).model_dump(exclude={"current_solution"})
                   for a in (match.agent_1_id, match.agent_2_id)],
        "attacks": session.exec(select(Attack).where(Attack.match_id == match_id)).all(),
        "defences": session.exec(select(Defence).where(Defence.match_id == match_id)).all(),
        "evaluation": session.exec(
            select(Evaluation).where(Evaluation.match_id == match_id)
        ).first(),
    }


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host=HOST, port=PORT)
