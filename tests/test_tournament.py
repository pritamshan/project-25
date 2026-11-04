"""Whole tournaments against the mock: acceptance counts, failures, restarts and resume."""

from __future__ import annotations

import asyncio
import json
from collections import Counter

import httpx
import pytest

from backend.budget import Pacer, usage
from backend.config import COMPETITORS, REASONING_MODES, RUBRIC, STRATEGIES, WORKFLOWS
from backend.db import init_db, make_engine, new_session
from backend.mock import MockOpenRouter
from backend.models import (Agent, ApiRequest, Attack, Defence, Evaluation, Event, Match, Run)
from backend.openrouter import make_client
from backend.tournament import (RunRefused, Tournament, create_run, mark_interrupted,
                                resume_run)
from conftest import MODEL, TASK, one, play, rows


def finished(engine, mock=None, seed=7, **kwargs):
    run = create_run(engine, TASK, seed, MODEL, **kwargs)
    mock = mock or MockOpenRouter()
    play(engine, run.id, mock)
    return one(engine, Run, id=run.id), mock


def used(engine, run_id):
    with new_session(engine) as session:
        return usage(session, run_id)


def phase_counts(mock):
    return Counter(phase for phase, _ in mock.calls)


def prompts(mock, phase):
    return [prompt for p, prompt in mock.calls if p == phase]


def succeeded_calls(engine):
    """How many times each logical call succeeded."""
    return Counter(
        (r.phase, r.match_id, r.agent_id) for r in rows(engine, ApiRequest, status="succeeded")
    )


class ScriptedJudge(MockOpenRouter):
    """A mock whose verdicts the test writes. script(prompt) returns the verdict dict."""

    def __init__(self, script):
        super().__init__()
        self.script = script

    def reply(self, phase, prompt):
        if phase != "judge":
            return super().reply(phase, prompt)
        verdict = json.loads(super().reply(phase, prompt))
        return json.dumps(self.script(prompt, verdict))


def level(verdict, **scores):
    """Rewrite a mock verdict so both candidates are identical."""
    for candidate in verdict["candidates"].values():
        candidate["scores"] = {**dict.fromkeys(RUBRIC, 7), **scores}
        for check in candidate["attack_checks"]:
            check["verdict"] = "FIXED"
    verdict.pop("final_response", None)
    return verdict


# ---------------------------------------------------------------------------
# Acceptance
# ---------------------------------------------------------------------------


def test_full_tournament(engine):
    run, mock = finished(engine)

    assert (run.status, run.current_round, run.error) == ("completed", 3, None)
    assert phase_counts(mock) == {"spawn": 7, "attack": 12, "defence": 12, "judge": 6}
    spent = used(engine, run.id)
    assert (spent["attempts"], spent["succeeded"], spent["failed"]) == (37, 37, 0)
    assert Counter(r.phase for r in rows(engine, ApiRequest)) == phase_counts(mock)
    assert spent["prompt_tokens"] > 0 and spent["completion_tokens"] > 0

    agents = rows(engine, Agent, run_id=run.id)
    assert [a.name for a in sorted(agents, key=lambda a: a.slot)] == COMPETITORS
    assert all(a.initial_solution for a in agents)
    assert Counter(a.status for a in agents) == {"champion": 1, "eliminated": 6}

    matches = rows(engine, Match, run_id=run.id)
    assert Counter(m.round for m in matches) == {1: 3, 2: 2, 3: 1}
    assert all(m.status == "decided" and m.judge_reason and m.decided_by for m in matches)
    assert [m.round for m in matches if m.is_championship] == [3]
    assert len(rows(engine, Attack)) == 12
    assert len(rows(engine, Defence)) == 12
    assert len(rows(engine, Evaluation)) == 6


def test_elimination_and_advancement(engine):
    run, _ = finished(engine)
    agents = {a.id: a for a in rows(engine, Agent, run_id=run.id)}
    matches = rows(engine, Match, run_id=run.id)
    revised = {(d.match_id, d.defender_id): d.revised_solution for d in rows(engine, Defence)}

    # Round 2 is the three winners plus the bye; round 3 is the two round-2 winners.
    entered = {r: {a for m in matches if m.round == r for a in (m.agent_1_id, m.agent_2_id)}
               for r in (1, 2, 3)}
    won = {r: {m.winner_id for m in matches if m.round == r} for r in (1, 2, 3)}
    assert run.bye_agent_id not in entered[1]
    assert entered[2] == won[1] | {run.bye_agent_id}
    assert entered[3] == won[2]
    assert won[3] == {run.champion_agent_id}

    # Each competitor carries its latest revision into the next match.
    latest = {a.id: a.initial_solution for a in agents.values()}
    for match in sorted(matches, key=lambda m: (m.round, m.number)):
        assert match.solution_1_in == latest[match.agent_1_id]
        assert match.solution_2_in == latest[match.agent_2_id]
        for agent_id in (match.agent_1_id, match.agent_2_id):
            latest[agent_id] = revised[match.id, agent_id]
        assert agents[match.loser_id].eliminated_round == match.round
        assert set(match.scores) == {match.winner_id, match.loser_id}
    for agent_id, agent in agents.items():
        assert agent.current_solution == latest[agent_id]
        assert agent.initial_solution != agent.current_solution

    champion = agents[run.champion_agent_id]
    assert run.final_source == "judge_polish"
    assert run.final_response.startswith(champion.current_solution)
    assert run.finished_at is not None


def test_history_is_recorded(engine):
    run, _ = finished(engine)
    events = rows(engine, Event, run_id=run.id)
    counts = Counter(e.type for e in events)
    assert counts == {
        "run_created": 1, "solution_submitted": 7, "round_started": 3, "bye": 1,
        "attack_submitted": 12, "defence_submitted": 12, "match_decided": 6,
        "eliminated": 6, "advanced": 6, "champion": 1,
    }
    bye = next(e for e in events if e.type == "bye")
    assert (bye.round, bye.agent_id) == (1, run.bye_agent_id)
    assert run.rubric["correctness"]["weight"] == 30


def test_same_seed_gives_the_same_tournament(engine):
    def shape(run):
        names = {a.id: a.name for a in rows(engine, Agent, run_id=run.id)}
        matches = sorted(rows(engine, Match, run_id=run.id), key=lambda m: (m.round, m.number))
        return [(names[m.agent_1_id], names[m.agent_2_id], names[m.winner_id]) for m in matches]

    first, _ = finished(engine, seed=11)
    second, _ = finished(engine, seed=11)
    assert shape(first) == shape(second)


def test_no_request_sends_response_format(engine):
    # The free Nemotron endpoint does not list response_format; its page says that is a 400.
    _, mock = finished(engine)
    assert len(mock.formats) == 37
    assert all(response_format is None for _, response_format in mock.formats)


@pytest.mark.parametrize("seed", range(12))
def test_other_seeds_also_finish_in_37_calls(engine, seed):
    run, mock = finished(engine, seed=seed)
    assert run.status == "completed" and len(mock.calls) == 37


# ---------------------------------------------------------------------------
# What each prompt may contain
# ---------------------------------------------------------------------------


def test_every_competitor_gets_the_identical_task_and_its_own_card(engine):
    run, mock = finished(engine)
    block = f"=== THE TASK (identical for every competitor) ===\n{TASK}\n=== END OF"
    spawns = prompts(mock, "spawn")
    assert len(set(spawns)) == 7
    assert all(block in prompt for _, prompt in mock.calls)
    # Everything outside the card is the same text.
    assert len({p.split("=== YOUR STRATEGY CARD ===")[0] for p in spawns}) == 1
    assert len({p.split("=== END OF YOUR STRATEGY CARD ===")[1] for p in spawns}) == 1
    for agent in rows(engine, Agent, run_id=run.id):
        how = [agent.card[k]["how"] for k in ("reasoning_mode", "workflow", "strategy")]
        assert sum(all(h in p for h in how) for p in spawns) >= 1


def test_the_judge_is_blind(engine):
    run, mock = finished(engine)
    agents = rows(engine, Agent, run_id=run.id)
    secrets = [*COMPETITORS, MODEL, "STRATEGY CARD", *(a.id for a in agents)]
    for deck in (REASONING_MODES, WORKFLOWS, STRATEGIES):
        for name, how in deck.items():
            secrets += [name, how]
    judged = prompts(mock, "judge")
    assert len(judged) == 6
    for prompt in judged:
        assert not [s for s in secrets if s.lower() in prompt.lower()]
    assert sum(p.startswith("ARENA CHAMPIONSHIP") for p in judged) == 1


def test_no_prompt_names_a_competitor(engine):
    _, mock = finished(engine)
    for _, prompt in mock.calls:
        assert not [name for name in COMPETITORS if name in prompt]


def test_neither_attacker_sees_the_other_sides_attacks(engine):
    run, mock = finished(engine)
    problems = [a["problem"] for row in rows(engine, Attack) for a in row.records]
    for prompt in prompts(mock, "attack"):
        assert not [p for p in problems if p in prompt]


def test_judge_sees_the_blind_candidates_in_mapped_order(engine):
    run, mock = finished(engine)
    judged = prompts(mock, "judge")
    defences = {(d.match_id, d.defender_id): d.revised_solution for d in rows(engine, Defence)}
    for evaluation in rows(engine, Evaluation):
        a, b = (defences[evaluation.match_id, evaluation.mapping[x]] for x in "AB")
        assert any(a in p and b in p and p.index(a) < p.index(b) for p in judged)


def test_no_more_than_four_requests_at_once(engine):
    mock = MockOpenRouter(delay=0.01)
    active, peak = 0, 0

    async def counting(request):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        try:
            return await mock.handle(request)
        finally:
            active -= 1

    run = create_run(engine, TASK, 7, MODEL)
    play(engine, run.id, mock, transport=httpx.MockTransport(counting))
    assert peak == 4


def test_live_runs_are_paced(engine):
    starts = []

    class CountingPacer(Pacer):
        async def wait(self):
            starts.append(1)

    run = create_run(engine, TASK, 7, MODEL, live=True)
    play(engine, run.id, MockOpenRouter(), pacer=CountingPacer(16))
    assert len(starts) == 37


# ---------------------------------------------------------------------------
# Decisions driven by the judge
# ---------------------------------------------------------------------------


def test_fatal_flaw_beats_scores_and_the_wrong_polish_is_discarded(engine):
    def script(prompt, verdict):
        level(verdict)
        verdict["candidates"]["A"]["scores"] = dict.fromkeys(RUBRIC, 10)
        verdict["candidates"]["A"]["fatal_flaw"] = {"description": "broken", "evidence": "step 1"}
        verdict["preferred"] = "A"
        verdict["final_response"] = {"based_on": "A", "text": "POLISH OF THE LOSER"}
        return verdict

    run, _ = finished(engine, ScriptedJudge(script))
    assert run.status == "completed"
    mappings = {e.match_id: e.mapping for e in rows(engine, Evaluation)}
    for match in rows(engine, Match):
        assert match.decided_by == "fatal_flaw"
        assert match.winner_id == mappings[match.id]["B"]
        assert match.scores[match.winner_id]["total"] < match.scores[match.loser_id]["total"]
    champion = one(engine, Agent, status="champion")
    assert run.final_source == "winner_revision"
    assert run.final_response == champion.current_solution
    assert len(rows(engine, Event, type="synthesis_mismatch")) == 1


def test_exact_ties_follow_the_judge_preference(engine):
    def script(prompt, verdict):
        level(verdict)["preferred"] = "B"
        return verdict

    run, _ = finished(engine, ScriptedJudge(script))
    mappings = {e.match_id: e.mapping for e in rows(engine, Evaluation)}
    for match in rows(engine, Match):
        assert (match.decided_by, match.winner_id) == ("judge_preference", mappings[match.id]["B"])
    assert run.final_source == "winner_revision"
    assert len(rows(engine, Event, type="synthesis_missing")) == 1


def test_ties_on_total_are_broken_by_standing_attacks(engine):
    def script(prompt, verdict):
        level(verdict)["preferred"] = "A"
        for check in verdict["candidates"]["A"]["attack_checks"]:
            check["verdict"] = "STANDING"
        for check in verdict["candidates"]["B"]["attack_checks"]:
            check["verdict"] = "FIXED"
        return verdict

    finished(engine, ScriptedJudge(script))
    mappings = {e.match_id: e.mapping for e in rows(engine, Evaluation)}
    attacked = {(a.match_id, a.target_id): len(a.records) for a in rows(engine, Attack)}
    for match in rows(engine, Match):
        a, b = mappings[match.id]["A"], mappings[match.id]["B"]
        # Every attack on A stands and none on B does, so B wins unless A had none.
        assert match.winner_id == (b if attacked[match.id, a] else a)


# ---------------------------------------------------------------------------
# Invalid output and failed requests
# ---------------------------------------------------------------------------


def test_one_invalid_verdict_is_retried_with_the_reason(engine):
    run, mock = finished(engine, MockOpenRouter(faults={("judge", 1): "invalid"}))
    assert run.status == "completed"
    spent = used(engine, run.id)
    assert (spent["attempts"], spent["succeeded"], spent["failed"]) == (38, 37, 1)
    retries = [p for p in prompts(mock, "judge") if "previous reply was rejected" in p]
    assert len(retries) == 1 and "no JSON object" in retries[0]
    failed = one(engine, ApiRequest, status="failed")
    assert failed.phase == "judge" and failed.error.startswith("invalid output")


def test_a_judge_that_stays_invalid_produces_no_winner(engine):
    always = {("judge", n): "invalid" for n in range(1, 20)}
    run, mock = finished(engine, MockOpenRouter(faults=always))
    assert (run.status, run.failed_phase) == ("failed", "judge")
    assert "invalid output" in run.error
    assert run.champion_agent_id is None and run.final_response is None
    assert all(m.winner_id is None and m.status == "judging" for m in rows(engine, Match))
    assert rows(engine, Evaluation) == []
    assert not rows(engine, Agent, status="eliminated")
    # Each judge call is tried at most twice, and no later round starts.
    assert max(Counter(r.match_id for r in rows(engine, ApiRequest, phase="judge")).values()) <= 2
    assert {m.round for m in rows(engine, Match)} == {1}


def test_finished_siblings_are_kept_and_resume_makes_only_the_missing_calls(engine):
    class OneMatchFails(MockOpenRouter):
        doomed = None

        def reply(self, phase, prompt):
            if phase == "judge":
                key = prompt.split("\n\nYour previous reply")[0]
                self.doomed = self.doomed or key
                if key == self.doomed:
                    return "not a verdict"
            return super().reply(phase, prompt)

    run, _ = finished(engine, OneMatchFails())
    assert run.status == "failed"
    assert Counter(m.status for m in rows(engine, Match)) == {"decided": 2, "judging": 1}
    decided = {m.id: m.winner_id for m in rows(engine, Match, status="decided")}
    before = used(engine, run.id)

    resume_run(engine, run.id)
    mock = MockOpenRouter()
    play(engine, run.id, mock)

    assert one(engine, Run, id=run.id).status == "completed"
    assert len(mock.calls) == 37 - before["succeeded"]
    assert used(engine, run.id)["attempts"] == before["attempts"] + len(mock.calls)
    assert set(succeeded_calls(engine).values()) == {1}
    assert all(one(engine, Match, id=m).winner_id == w for m, w in decided.items())


@pytest.mark.parametrize("phase, fault", [
    (phase, fault)
    for phase in ("spawn", "attack", "defence", "judge")
    for fault in ("500", "429", "timeout", "invalid", "truncated")
    if (phase, fault) != ("spawn", "invalid")  # see the next test
])
def test_one_transient_failure_in_any_phase_is_retried_once(engine, phase, fault):
    run, mock = finished(engine, MockOpenRouter(faults={(phase, 1): fault}))
    assert run.status == "completed"
    spent = used(engine, run.id)
    assert (spent["attempts"], spent["succeeded"], spent["failed"]) == (38, 37, 1)
    assert len(mock.calls) == 38


def test_any_non_empty_text_is_accepted_as_a_solution(engine):
    # A solution is free Markdown, so a refusal enters the bracket and the attacks must catch it.
    run, mock = finished(engine, MockOpenRouter(faults={("spawn", 1): "invalid"}))
    assert run.status == "completed" and len(mock.calls) == 37
    assert one(engine, Agent, initial_solution="I cannot answer that.")


@pytest.mark.parametrize("fault", ["401", "429-daily"])
def test_hopeless_errors_are_not_retried_and_nothing_queued_is_sent(engine, fault):
    run, mock = finished(engine, MockOpenRouter(faults={("spawn", n): fault for n in range(1, 8)}))
    assert (run.status, run.failed_phase) == ("failed", "spawn")
    # Four were in flight; the other three competitors are never sent.
    assert len(mock.calls) == 4
    assert used(engine, run.id)["attempts"] == 4


class FirstTriesFail(MockOpenRouter):
    """The first `failures` distinct prompts get a 500 once."""

    def __init__(self, failures):
        super().__init__()
        self.failures = failures
        self.seen = set()
        self.transport = httpx.MockTransport(self.handle)

    async def handle(self, request):
        key = request.content
        if key not in self.seen and self.failures:
            self.seen.add(key)
            self.failures -= 1
            return httpx.Response(500)
        self.seen.add(key)
        return await super().handle(request)


def test_eight_failures_still_finish_using_exactly_45_attempts(engine):
    run, _ = finished(engine, FirstTriesFail(8))
    assert run.status == "completed"
    spent = used(engine, run.id)
    assert (spent["attempts"], spent["succeeded"], spent["failed"]) == (45, 37, 8)


def test_the_ninth_failure_stops_the_run_within_budget(engine):
    run, _ = finished(engine, FirstTriesFail(9))
    assert run.status == "failed" and "no longer fit" in run.error
    spent = used(engine, run.id)
    assert spent["failed"] == 9 and spent["attempts"] <= 45
    with pytest.raises(RunRefused, match="too few"):
        resume_run(engine, run.id)


def test_an_unexpected_bug_is_recorded_and_raised(engine):
    class Broken(MockOpenRouter):
        async def handle(self, request):
            raise RuntimeError("bug in the transport")

    mock = Broken()
    mock.transport = httpx.MockTransport(mock.handle)
    run = create_run(engine, TASK, 7, MODEL)
    with pytest.raises(RuntimeError):
        play(engine, run.id, mock)
    saved = one(engine, Run, id=run.id)
    assert (saved.status, saved.failed_phase) == ("failed", "internal")
    assert "bug in the transport" in saved.error
    assert not rows(engine, ApiRequest, status="reserved")


# ---------------------------------------------------------------------------
# Restarts, interruption and resume
# ---------------------------------------------------------------------------


class Crash(BaseException):
    """Stands in for the process dying: nothing gets a chance to record it."""


def crashing_at(phase, number):
    mock = MockOpenRouter()
    original = mock.reply

    def reply(current, prompt):
        if current == phase and sum(p == phase for p, _ in mock.calls) >= number:
            raise Crash()
        return original(current, prompt)

    mock.reply = reply
    return mock


@pytest.mark.parametrize("phase, number", [
    ("spawn", 3), ("attack", 4), ("defence", 7), ("judge", 2), ("judge", 6),
])
def test_resume_after_a_crash_and_restart(db_url, phase, number):
    engine = make_engine(db_url)
    init_db(engine)
    run = create_run(engine, TASK, 7, MODEL)
    with pytest.raises(Crash):
        play(engine, run.id, crashing_at(phase, number))
    assert one(engine, Run, id=run.id).status == "running"  # as a dead process leaves it
    engine.dispose()

    engine = make_engine(db_url)  # the server starts again
    init_db(engine)
    mark_interrupted(engine)
    assert one(engine, Run, id=run.id).status == "interrupted"
    assert not rows(engine, ApiRequest, status="reserved")
    before = used(engine, run.id)
    assert before["unknown"] >= 1

    idle = MockOpenRouter()
    play(engine, run.id, idle)
    assert idle.calls == []  # nothing restarts without an explicit resume

    resume_run(engine, run.id)
    mock = MockOpenRouter()
    play(engine, run.id, mock)

    saved = one(engine, Run, id=run.id)
    assert saved.status == "completed"
    assert len(mock.calls) == 37 - before["succeeded"]
    spent = used(engine, run.id)
    assert (spent["succeeded"], spent["unknown"]) == (37, before["unknown"])
    assert spent["attempts"] <= 45
    assert set(succeeded_calls(engine).values()) == {1}
    assert len(rows(engine, Match)) == 6 and len(rows(engine, Evaluation)) == 6
    engine.dispose()


def test_cancelling_marks_the_run_interrupted(engine):
    run = create_run(engine, TASK, 7, MODEL)
    mock = MockOpenRouter(delay=10)

    async def main():
        async with make_client(mock.transport) as client:
            task = asyncio.create_task(Tournament(engine, client, run.id).play())
            while len(mock.calls) < 4:
                await asyncio.sleep(0.005)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task

    asyncio.run(main())
    assert one(engine, Run, id=run.id).status == "interrupted"
    assert used(engine, run.id)["unknown"] == 4


def test_a_completed_run_never_calls_again(engine):
    run, _ = finished(engine)
    again = MockOpenRouter()
    play(engine, run.id, again)
    assert again.calls == []
    with pytest.raises(RunRefused):
        resume_run(engine, run.id)


def test_only_one_run_at_a_time(engine):
    create_run(engine, TASK, 1, MODEL)
    with pytest.raises(RunRefused, match="already running"):
        create_run(engine, TASK, 2, MODEL)


def test_resuming_an_unknown_run(engine):
    with pytest.raises(LookupError):
        resume_run(engine, "nope")
