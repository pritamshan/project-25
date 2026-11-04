"""Shared fixtures. Real network transports and the real .env file are off limits to every test."""

from __future__ import annotations

import asyncio

import httpx
import pytest

from backend import main
from backend.db import init_db, make_engine, new_session
from backend.openrouter import make_client
from backend.tournament import Tournament

MODEL = "mock/fixture-model"
# The braces check that the task is never treated as a template.
TASK = "Write a launch checklist for a {small} web app.\nInclude {{rollback}} steps."


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("a test tried to make a real network request")

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", refuse)
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", refuse)


@pytest.fixture(autouse=True)
def env_file(monkeypatch, tmp_path):
    """A test's own .env, empty unless the test writes one, so the real key is never read."""
    path = tmp_path / ".env"
    monkeypatch.setattr(main, "ENV_FILE", path)
    return path


@pytest.fixture
def db_url(tmp_path):
    return f"sqlite:///{tmp_path / 'test.db'}"


@pytest.fixture
def engine(db_url):
    engine = make_engine(db_url)
    init_db(engine)
    yield engine
    engine.dispose()


def play(engine, run_id, mock, transport=None, **kwargs):
    """Drive a run against a mock until it stops."""

    async def main():
        async with make_client(transport or mock.transport) as client:
            await Tournament(engine, client, run_id, **kwargs).play()

    asyncio.run(main())


def rows(engine, table, **equals):
    """All rows of a table matching the given column values."""
    from sqlmodel import select

    with new_session(engine) as session:
        query = select(table)
        for column, value in equals.items():
            query = query.where(getattr(table, column) == value)
        return list(session.exec(query))


def one(engine, table, **equals):
    found = rows(engine, table, **equals)
    assert len(found) == 1, f"expected one {table.__name__}, found {len(found)}"
    return found[0]
