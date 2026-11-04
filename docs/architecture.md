# Project 25 — Architecture Proposal (Stage 1)

**Status:** Stage 4 code written (live OpenRouter path), tested offline against the mock only. The user runs the first real tournament. No real model call has been made by the developer. Start both servers with `./start.sh`; with an empty key in `.env` the app stays in mock mode.

## 1. Locked decisions (from the build directive)

Seven competitors, fixed. Six matches, three rounds, one champion. 37 planned calls, 45-attempt cap. OpenRouter free model over raw `httpx`. FastAPI, SQLite, Pydantic, pytest. Next.js, React, TypeScript, Tailwind. Frontend polls; backend is the source of truth. Concurrency 4. No agent frameworks, no other providers, no real calls before Stage 4.

Superseded from earlier planning: Streamlit, concurrency 8, Groq fallback, baseline comparison, public deployment.

## 2. Project tree

```
25-arena/
├── README.md                 not written yet (deferred by the user)
├── .gitignore                .env, data/, .venv, node_modules, .next
├── .env                      OPENROUTER_API_KEY, OPENROUTER_MODEL (local only, gitignored, mode 600)
├── .env.example              same keys, key empty
├── pyproject.toml            Python 3.12; deps and pytest config
├── start.sh                  backend and frontend together
├── docs/                     reference_analysis.md, architecture.md
├── backend/
│   ├── __init__.py
│   ├── config.py             competitors, deck, rubric, caps, ports
│   ├── models.py             SQLModel tables
│   ├── db.py                 engine, init_db, sessions, write lock
│   ├── schemas.py            LLM output + API schemas
│   ├── engine.py             pure logic: deal, pair, score, decide
│   ├── prompts.py            spawn, attack, defend, judge builders
│   ├── budget.py             reservation, caps, pacing
│   ├── openrouter.py         the only module that sends requests
│   ├── mock.py               fixture transport and fault scripting
│   ├── tournament.py         async orchestration + persistence
│   └── main.py               FastAPI routes, background task
├── tests/
│   ├── conftest.py           temporary database, real-network block
│   ├── test_engine.py
│   ├── test_budget.py
│   ├── test_tournament.py
│   └── test_api.py
└── frontend/
    ├── package.json, tsconfig.json, next.config.ts
    ├── app/
    │   ├── layout.tsx, globals.css
    │   ├── page.tsx                           A. new arena
    │   ├── runs/page.tsx                      E. history
    │   ├── runs/[id]/page.tsx                 B. live bracket
    │   ├── runs/[id]/matches/[matchId]/page.tsx   C. match detail
    │   └── runs/[id]/champion/page.tsx        D. champion
    ├── components/           Header, Bracket, CompetitorCard, SolutionTabs,
    │                         AttackPanel (attacks, answers, checks), JudgePanel, UsageMeter
    └── lib/api.ts            fetch client, types, polling hook
```

**Deliberately not created:** `utils.py`, service or repository layers, agent classes, provider abstraction, CLI, Dockerfile, CI, migrations, state library, UI kit or chart library, SSE or websockets, `create-next-app` boilerplate.

## 3. Components and flow

```mermaid
flowchart LR
  UI[Next.js :3000] -->|POST run, poll state| API[main.py :8025]
  API --> T[tournament.py]
  T --> E[engine.py - pure]
  T --> P[prompts.py]
  T --> O[openrouter.py]
  O --> B[budget.py]
  O -->|Stages 1-3| M[mock.py transport]
  O -.->|Stage 4 only| R[OpenRouter]
  T --> DB[(SQLite)]
  B --> DB
  API --> DB
```

```mermaid
flowchart TD
  A[Create run: seed, deal 7 cards] --> B[Spawn: 7 calls]
  B --> C[Open round: pair, record bye]
  C --> D[Attack: 2 calls per match]
  D --> E[Defend and revise: 2 calls per match]
  E --> F[Blind judge: 1 call per match]
  F --> G[decide in Python, persist, eliminate]
  G --> H{Agents left > 1?}
  H -->|yes| C
  H -->|no| I[Champion + final response]
```

Matches in a round run concurrently under the shared limit of 4. Both attack prompts are built before either result returns, so neither side sees the other's attack. A round opens only after every match in the previous one is persisted.

**Cards.** Deck = 6 reasoning modes (first principles, constraint-first, adversarial, inversion, evidence-driven, systems-oriented) × 4 workflows (draft-critique-rewrite, test-first, three drafts, decompose-solve-verify) × 4 strategies (simplest, maximum rigour, edge cases first, practical first). Seeded shuffle; agent *i* gets card *i*.

**Bracket.** 7 → 4 → 2 → 1. Seeded random bye in round 1; pairing prefers different reasoning modes.

**Cards.** The deck is shuffled with the seed and the first hand in that order that is spread out is dealt (a short search that backs up when stuck). Spread out: every reasoning mode, workflow and strategy is used, none more than twice, and no two competitors share two of their three parts. With 6 modes and 4 of each other part, 7 competitors cannot all differ: one mode, three workflows and three strategies appear twice. Checked for every seed from 0 to 999,999. Cards are stored on the run, so older runs keep the cards they were dealt.

**Seeds.** `deal:{seed}`, `pair:{seed}:{round}`, `blind:{seed}:{round}:{match}`.

## 4. Model output contracts

| Phase | Format | Validation |
|---|---|---|
| Spawn | Markdown | non-empty only, so a refusal would enter the bracket |
| Attack | JSON `{attacks: [{category: WRONG\|MISSING\|BREAKS\|VAGUE, severity: FATAL\|MAJOR\|MINOR, where, problem}]}` | `where` and `problem` required; first 7 kept; empty list allowed |
| Defence | JSON `{responses:[{id, decision: CONCEDE\|REBUT, reason}]}`, a delimiter line, then the full revised solution | every attack id answered once; a concession requires a changed solution |
| Judge | JSON `{candidates:{A,B}, preferred, reason}`; each candidate has `scores` (numbers 0–10), `fatal_flaw` (null or `{description, evidence}`), `attack_checks:[{id, verdict: FIXED\|REBUTTED\|STANDING, note}]` | every received attack checked once; fatal needs evidence |
| Championship | judge JSON plus `final_response:{based_on: A\|B, text}` as the last field | missing text does not invalidate the verdict |

The revised solution sits outside the JSON so that long Markdown cannot break parsing. Parsing takes the first JSON object in the reply, ignoring code fences and any text after it, then Pydantic validates. The first live run (2026-12-03) lost 7 of 10 judge calls to one fault: a quoted phrase inside a note left unescaped, so the JSON broke ("Expecting ',' delimiter"). Two changes answer it: the attack and judge prompts state how strings must be escaped, and when a reply still fails, one repair escapes a double quote whose next character cannot end a string, after which the strict schemas check everything as before. A reply the repair cannot fix is rejected, and the retry message quotes where it broke. `response_format` is not sent: the free Nemotron endpoint does not list it, and its page says an unsupported parameter returns a 400. The judge prompt contains no names, ids, cards or model id. Competitor display names go into **no** prompt. Solutions are delimited and declared to be data, not instructions.

## 5. `decide()`

Input: one validated verdict. Invalid verdicts never reach it.

1. Exactly one candidate has an evidenced fatal flaw → the other wins.
2. Higher `sum(score × weight) / 10` (rounded to 2 decimals). Weights: correctness 30, completeness 25, robustness 20, specificity 15, clarity 10.
3. Fewer `STANDING` checks.
4. Higher correctness.
5. `preferred`.

Returns winner, both totals and which rule decided. The A/B mapping is applied after.

## 6. Championship and final response

The final judge is blind, so it cannot know who Python will pick. It labels its polish with `based_on`. If `based_on` equals the Python-selected winner, that text is the final response (`judge_polish`). Otherwise the winner's revised solution is used unchanged (`winner_revision`), with a `synthesis_mismatch` event (`synthesis_missing` if there was no usable polish) shown in the UI. Code trusts the judge's `based_on` label; it cannot tell which text was actually polished. The champion page also shows the unpolished revision, because code cannot prove that polishing added no new claims.

## 7. Database

| Table | Fields |
|---|---|
| `runs` | id, task, seed, model, live, status (`running/completed/failed/interrupted`), current_round, bye_agent_id, champion_agent_id, final_response, final_source, rubric_snapshot, planned_calls, failed_phase, error, timestamps |
| `agents` | id, run_id, slot, name, card, model, initial_solution, current_solution, status, eliminated_round |
| `matches` | id, run_id, round, number, agent_1_id, agent_2_id, solution_1_in, solution_2_in, status, winner_id, loser_id, decided_by, judge_reason, scores, is_championship |
| `attacks` | id, match_id, attacker_id, target_id, records — unique (match, attacker) |
| `defences` | id, match_id, defender_id, records, revised_solution — unique (match, defender) |
| `evaluations` | id, match_id (unique), mapping, verdict, preferred |
| `events` | id, run_id, type, round, match_id, agent_id, payload, created_at |
| `api_requests` | id, run_id, phase, match_id, agent_id, model, attempt, live, status (`reserved/succeeded/failed/unknown`), error, tokens, cost, timestamps |

Attempts, successes, failures, tokens and cost are **computed from `api_requests`**, not duplicated on `runs`. The bye is an event plus `bye_agent_id`, so `matches` holds exactly six rows. `current_solution` changes only in the same transaction that records the decision. Database file: `data/25.db` (`ARENA_DB_URL` overrides it). Timestamps are UTC. Bracket sides are numbered 1 and 2 so they are never confused with the judge's blind A and B.

## 8. API

| Route | Purpose |
|---|---|
| `GET /api/config` | mode (live if `.env` has a key, else mock), competitors, deck, the one model, 37, 45, local budget |
| `GET /api/preview?seed=` | seed and the 7 cards that seed will deal |
| `POST /api/runs` | `{task, seed, model, confirmed:true}`; 409 if a run is active or budget is insufficient |
| `GET /api/runs` | history |
| `GET /api/runs/{id}` | run, agents, matches, events, usage (polled every 2 s while running) |
| `GET /api/runs/{id}/matches/{match_id}` | full match evidence and decision |
| `POST /api/runs/{id}/resume` | explicit `{confirmed:true}` only |

Binds `127.0.0.1:8025` (8001 was already taken on this machine). The frontend must call `127.0.0.1`, not `localhost`, which may resolve to IPv6. CORS and an `Origin` check on POSTs allow only the app on port 3000; the `Host` header must be local. FastAPI's built-in telemetry is switched off. The key never reaches the frontend.

## 9. Request budget

**Reservation** happens in one SQLite write transaction before every send. It inserts a `reserved` row or refuses. A run that is not `running` is always refused.

- Per run: fewer than 45 attempts, **and** failed + unknown ≤ 8. Because 37 successes are required, a ninth failure means the run cannot finish, so it stops spending.
- Per UTC day (live runs only): live attempts today plus calls this run still needs ≤ 45. Mock runs never consume it.
- Failed attempts and retries count.

**Retry:** at most one per logical call. None on 401, 402, 403 or a daily-limit 429. A per-minute 429 waits for `Retry-After`.

**Pacing (live runs only; mock runs are not slowed):** concurrency 4 **and** at most 16 request starts per rolling 60 s. Concurrency alone can exceed the 20/min free-model limit, and rejected requests still count.

**Live preflight:** before a live start or resume, `GET /api/v1/key` → `data.free_model_daily_requests.remaining` ("free-model requests left in the current UTC day", verified in OpenRouter's docs on 2026-12-03). A start needs ≥ 45; a resume needs ≥ 45 minus the run's attempts so far. A refused key, an unreachable provider or a missing field means refuse, with nothing sent. The number is saved in the `run_created` / `run_resumed` event. Per the docs this check does not count against request limits.

**Key handling:** `OPENROUTER_API_KEY` and `OPENROUTER_MODEL` are read once at startup from the project `.env` (python-dotenv, no interpolation), never from the shell. Only a live client carries the `Authorization` header; a mock run resumed while a key is set still uses the mock without it. A live run cannot be resumed without the key. A key without a model stops the backend at startup. The key appears in no API response, event or log.

## 10. Failure and resume

- Each phase skips work whose row already exists; resume never repeats a saved call.
- An artifact and its request status are saved in one transaction.
- If a call fails after its retry, sibling calls in flight still finish and are saved, then the run becomes `failed` with the phase and error. No forfeits, no invented winner.
- On startup, `running` becomes `interrupted` and `reserved` becomes `unknown`. Nothing restarts by itself.
- A resumed run keeps its attempt count.

## 11. Mock testing

The seam is `httpx.MockTransport`, so the real client, parsing, budget and error paths run unchanged. Tests use the mock for live mode too (key header, allowance check, refusals). `conftest.py` makes the real transports raise and points every test at its own temporary `.env`, so the real key is never read. `mock.py` returns deterministic fixtures and can script 429, 500, timeout, truncated and invalid JSON. The UI shows a permanent **MOCK MODE** banner.

| Stage 2 acceptance | Test |
|---|---|
| 7 spawns, 12 attacks, 12 defences, 6 judges, 37 requests, 3 rounds, 1 champion | full run; transport counts requests independently of the ledger |
| elimination, advancement, evidence persisted | row and field assertions |
| invalid judge output | one retry, then failed, no winner |
| fatal flaws, ties | `decide` table tests, every rule |
| failed requests, budget exhaustion | fault script; ninth failure stops; concurrent reservations |
| database restart, interrupted match, resume | stop mid-match, reopen file DB, resume, no duplicate calls |
| blindness | judge prompts contain no names, cards or ids |
| identical task | byte-equal task block, including `{braces}` |

Async tests use `asyncio.run`, so no extra pytest plugin.

## 12. Frontend

One panel per phase, tabs for raw outputs, `.markdown`-wrapped `react-markdown` (no raw HTML), light theme, blue accent, green final panel. One `lib/api.ts`. State is replaced by each polled snapshot. Every progress indicator comes from persisted state. Scores are Tailwind bars, no chart library. The pre-start screen shows the required confirmation sentence.

Next.js 16, React 19, TypeScript 7 and Tailwind 4 (through `@tailwindcss/turbopack`, as the Next.js docs now describe). Pages are client components that load through one hook, `usePolled`, which also retries while the backend is starting. `next.config.ts` turns off the Next.js defaults that write `AGENTS.md` files and check for upgrades online. Images in model output are not rendered, so a reply cannot make the browser fetch a remote address. Stopped runs show as stopped, never as in progress. The mock waits 2 s per call so progress is watchable (`ARENA_MOCK_DELAY`).

## 13. Environment and safety

- Present: Python 3.12.16, Node 24, npm 11, uv 0.13. No global installs or system changes needed.
- Backend deps (project `.venv`, versions pinned in `uv.lock`): fastapi, uvicorn, httpx, sqlmodel, pydantic; dev pytest. FastAPI brings `opentelemetry-api`; no exporter is installed. `python-dotenv` reads the project `.env` file only.
- Frontend deps (`frontend/node_modules`, pinned in `package-lock.json`): next, react, react-dom, react-markdown, tailwindcss, @tailwindcss/turbopack, typescript and types. Next.js telemetry is disabled in the npm scripts. Both servers listen on `127.0.0.1` only.
- Package downloads also land in the normal uv and npm caches in the home folder.
- Dev servers run only during sessions. Nothing persistent.

## 14. Interpretations (accepted with the Stage 2 approval)

1. The 45 cap applies per run **and** per UTC day for live runs.
2. The 16-per-minute pacing limit is an addition to the directive.
3. A championship polish for the wrong candidate is discarded, not rewritten.
4. Names are labels only: a "Systems Thinker" may be dealt an Inversion card. The UI shows the card beside the name.
5. "Required retry reserve" (Stage 4) means 8, so 45 remaining.

## 15. Main risks

- **Eight spare attempts is thin for a free model.** Upstream throttling or poor JSON could end the first real run. Pick a model with reliable JSON output; Stage 2 tests messy outputs.
- Free-model output limits could truncate the championship verdict.
- Free-model providers may log prompts. Do not submit sensitive tasks.
- One model competes and judges, so self-preference bias remains.
- Code can check that a conceded attack changed the solution and that an attack names a place and a problem, not that either is meaningful. The judge's verification carries that.
- A solution could reveal its own approach in its wording; prompts forbid it, code cannot guarantee it.

## 16. Stages

| Stage | Content | Gate |
|---|---|---|
| 1 | analysis, this document | approved |
| 2 | backend and engine, mocked | approved |
| 3 | frontend, full mock run in the browser | built; UI corrections deferred by the user |
| 4 | live integration and one demonstration run | code done and tested offline; **the user runs the real test** |
