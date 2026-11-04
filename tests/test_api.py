"""The HTTP layer, with the tournament running in the background against the mock."""

from __future__ import annotations

import time

import httpx
import pytest
from fastapi.testclient import TestClient

from backend import main, tournament
from backend.budget import Pacer, reserve
from backend.mock import MockOpenRouter
from backend.models import ApiRequest
from backend.tournament import create_run
from conftest import MODEL, TASK

NEW_RUN = {"task": TASK, "seed": 7, "model": MODEL, "confirmed": True}
KEY = "sk-or-v1-test-only"
LIVE_MODEL = "test/free-model:free"
LIVE_RUN = {**NEW_RUN, "model": LIVE_MODEL}


@pytest.fixture
def mock(monkeypatch, db_url):
    mock = MockOpenRouter()
    monkeypatch.setattr(main, "DATABASE_URL", db_url)
    monkeypatch.setattr(main, "new_transport", lambda live: mock.transport)
    monkeypatch.setattr(tournament, "live_pacer", Pacer(1000))  # live tests are not slowed
    return mock


def go_live(env_file):
    env_file.write_text(f"OPENROUTER_API_KEY={KEY}\nOPENROUTER_MODEL={LIVE_MODEL}\n")


def serve():
    return TestClient(main.app, base_url="http://127.0.0.1")


def wait_for(client, run_id, status):
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        data = client.get(f"/api/runs/{run_id}").json()
        if data["run"]["status"] == status:
            return data
        time.sleep(0.02)
    raise AssertionError(f"run never became {status}")


def test_config(mock):
    with serve() as client:
        config = client.get("/api/config").json()
    assert (config["mode"], config["models"]) == ("mock", [MODEL])
    assert (config["planned_calls"], config["attempt_cap"]) == (37, 45)
    assert len(config["competitors"]) == 7 and config["deck_size"] == 96
    assert config["local_budget_remaining"] == 45


def test_preview_matches_the_run_that_follows(mock):
    with serve() as client:
        preview = client.get("/api/preview?seed=7").json()
        assert preview == client.get("/api/preview?seed=7").json()
        assert "seed" in client.get("/api/preview").json()
        run_id = client.post("/api/runs", json=NEW_RUN).json()["id"]
        data = wait_for(client, run_id, "completed")
    assert [a["card"] for a in data["agents"]] == [c["card"] for c in preview["competitors"]]


def test_a_run_from_start_to_evidence(mock):
    with serve() as client:
        response = client.post("/api/runs", json=NEW_RUN)
        assert response.status_code == 201
        run_id = response.json()["id"]
        data = wait_for(client, run_id, "completed")

        assert data["run"]["task"] == TASK and data["run"]["final_response"]
        assert data["usage"]["succeeded"] == 37 and data["usage"]["cap"] == 45
        assert len(data["matches"]) == 6
        assert all(m["attacks_in"] == 2 and m["defences_in"] == 2 for m in data["matches"])
        assert all(a["has_solution"] and "initial_solution" not in a for a in data["agents"])

        match_id = data["matches"][-1]["id"]
        match = client.get(f"/api/runs/{run_id}/matches/{match_id}").json()
        assert len(match["attacks"]) == 2 and len(match["defences"]) == 2
        assert all(a["initial_solution"] for a in match["agents"])
        assert set(match["evaluation"]["mapping"]) == {"A", "B"}
        assert match["match"]["is_championship"] and match["match"]["decided_by"]

        history = client.get("/api/runs").json()
        assert [(r["id"], r["status"]) for r in history] == [(run_id, "completed")]
        assert history[0]["champion"]
        assert client.post(f"/api/runs/{run_id}/resume",
                           json={"confirmed": True}).status_code == 409

    with serve() as client:  # history survives a restart
        assert client.get(f"/api/runs/{run_id}").json()["run"]["status"] == "completed"
    assert len(mock.calls) == 37


@pytest.mark.parametrize("change, status", [
    ({"confirmed": False}, 400),
    ({"model": "someone/else"}, 400),
    ({"task": "   "}, 422),
    ({"task": ""}, 422),
    ({"task": "x" * 20_001}, 422),
    ({"seed": -1}, 422),
])
def test_bad_start_requests_spend_nothing(mock, change, status):
    with serve() as client:
        assert client.post("/api/runs", json={**NEW_RUN, **change}).status_code == status
        assert client.get("/api/runs").json() == []
    assert mock.calls == []


def test_other_sites_cannot_start_or_read(mock):
    with serve() as client:
        foreign = {"origin": "https://example.com"}
        assert client.post("/api/runs", json=NEW_RUN, headers=foreign).status_code == 403
        assert client.post("/api/runs/x/resume", json={"confirmed": True},
                           headers=foreign).status_code == 403
        assert "access-control-allow-origin" not in client.get("/api/runs", headers=foreign).headers
        assert client.get("/api/runs", headers={"host": "evil.example"}).status_code == 400
        local = {"origin": "http://localhost:3000"}
        response = client.get("/api/config", headers=local)
        assert response.headers["access-control-allow-origin"] == "http://localhost:3000"
    assert mock.calls == []


def test_unknown_ids(mock):
    with serve() as client:
        assert client.get("/api/runs/nope").status_code == 404
        assert client.get("/api/runs/nope/matches/nope").status_code == 404
        assert client.post("/api/runs/nope/resume",
                           json={"confirmed": True}).status_code == 404
        assert client.post("/api/runs/nope/resume",
                           json={"confirmed": False}).status_code == 400


def test_startup_recovers_a_run_left_by_a_dead_process(mock, engine):
    run = create_run(engine, TASK, 7, MODEL)  # still "running", with a request never answered
    reserve(engine, ApiRequest(run_id=run.id, phase="spawn", model=MODEL, attempt=1))

    with serve() as client:  # the app opens the same database
        data = client.get(f"/api/runs/{run.id}").json()
        assert data["run"]["status"] == "interrupted"
        assert (data["usage"]["unknown"], data["usage"]["in_flight"]) == (1, 0)
    assert mock.calls == []


def test_shutdown_interrupts_and_resume_finishes(mock):
    mock.delay = 5
    with serve() as client:
        run_id = client.post("/api/runs", json=NEW_RUN).json()["id"]
        assert client.post("/api/runs", json=NEW_RUN).status_code == 409  # one at a time
        while len(mock.calls) < 4:
            time.sleep(0.01)

    mock.delay = 0
    with serve() as client:
        data = client.get(f"/api/runs/{run_id}").json()
        assert data["run"]["status"] == "interrupted"
        assert data["usage"]["unknown"] == 4
        assert len(mock.calls) == 4  # nothing restarted by itself
        assert client.post(f"/api/runs/{run_id}/resume",
                           json={"confirmed": True}).status_code == 200
        data = wait_for(client, run_id, "completed")
    assert (data["usage"]["attempts"], data["usage"]["succeeded"]) == (41, 37)
