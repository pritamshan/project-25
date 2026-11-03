"""Request budget: reserve before sending, count every attempt, pace live sends."""

from __future__ import annotations

import asyncio
import time
from collections import Counter, deque

from sqlalchemy.engine import Engine
from sqlmodel import Session, func, select

from .config import ATTEMPT_CAP, MAX_FAILED_ATTEMPTS, MAX_STARTS_PER_MINUTE
from .db import begin_write, new_session
from .models import ApiRequest, Run, utcnow
from .openrouter import Reply


class RequestRefused(Exception):
    """Raised instead of sending a request that must not be sent."""


def usage(session: Session, run_id: str) -> dict:
    """Attempts, outcomes, tokens and cost of one run, computed from its request records."""
    requests = session.exec(select(ApiRequest).where(ApiRequest.run_id == run_id)).all()
    statuses = Counter(r.status for r in requests)
    return {
        "attempts": len(requests),
        "succeeded": statuses["succeeded"],
        "failed": statuses["failed"],
        "unknown": statuses["unknown"],
        "in_flight": statuses["reserved"],
        "prompt_tokens": sum(r.prompt_tokens or 0 for r in requests),
        "completion_tokens": sum(r.completion_tokens or 0 for r in requests),
        "cost": sum(r.cost or 0 for r in requests),
    }


def live_attempts_today(session: Session) -> int:
    midnight = utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    return session.exec(
        select(func.count())
        .select_from(ApiRequest)
        .where(ApiRequest.live, ApiRequest.created_at >= midnight)
    ).one()


def can_finish(used: dict) -> bool:
    """False once so many attempts are lost that the planned calls no longer fit under the cap."""
    return used["failed"] + used["unknown"] <= MAX_FAILED_ATTEMPTS


def reserve(engine: Engine, request: ApiRequest) -> ApiRequest:
    """Record an attempt before it is sent, or refuse it. Atomic across threads and processes."""
    with new_session(engine) as session:
        begin_write(session)
        run = session.get(Run, request.run_id)
        if run.status != "running":
            raise RequestRefused(f"the run is {run.status}")
        used = usage(session, run.id)
        if used["attempts"] >= ATTEMPT_CAP:
            raise RequestRefused(f"all {ATTEMPT_CAP} attempts for this run are used")
        if not can_finish(used):
            raise RequestRefused(
                f"{used['failed'] + used['unknown']} attempts failed, so {run.planned_calls} "
                f"successes no longer fit under the {ATTEMPT_CAP}-attempt cap"
            )
        if request.live:
            still_needed = run.planned_calls - used["succeeded"] - used["in_flight"]
            if live_attempts_today(session) + still_needed > ATTEMPT_CAP:
                raise RequestRefused("today's live allowance cannot cover the rest of this run")
        session.add(request)
        session.commit()
        return request
