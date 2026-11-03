"""SQLite engine and session helpers."""

from __future__ import annotations

from pathlib import Path

from sqlalchemy.engine import Engine
from sqlmodel import Session, SQLModel, create_engine

from . import models  # noqa: F401  (registers the tables)


def make_engine(url: str) -> Engine:
    return create_engine(url, connect_args={"check_same_thread": False, "timeout": 30})


def init_db(engine: Engine) -> None:
    """Create the database folder and any missing tables."""
    Path(engine.url.database).parent.mkdir(parents=True, exist_ok=True)
    SQLModel.metadata.create_all(engine)


def new_session(engine: Engine) -> Session:
    """A session whose objects stay readable after commit."""
    return Session(engine, expire_on_commit=False)


def begin_write(session: Session) -> None:
    """Take SQLite's write lock now, so a check and the insert after it cannot race.

    Call it first thing on a new session.
    """
    session.connection().exec_driver_sql("BEGIN IMMEDIATE")
