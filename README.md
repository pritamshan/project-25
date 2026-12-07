<div align="center">

# 25

### I made seven AIs fight over one coding task. Only one answer walks out.

**Seven agents get the same task and a different strategy card each. They write a solution, rip into each other's code, defend it, and face a blind judge. Six knockout matches later, one answer is left standing.**

![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-async-009688?logo=fastapi&logoColor=white)
![Next.js](https://img.shields.io/badge/Next.js-16-000000?logo=nextdotjs&logoColor=white)
![TypeScript](https://img.shields.io/badge/TypeScript-5-3178C6?logo=typescript&logoColor=white)
![SQLite](https://img.shields.io/badge/SQLite-SQLModel-003B57?logo=sqlite&logoColor=white)
![Tests](https://img.shields.io/badge/tests-193%20passing-2ea44f)
![API calls in tests](https://img.shields.io/badge/API%20calls%20in%20tests-0-informational)

</div>

<p align="center">
  <img src="docs/media/pipeline.gif" width="900" alt="One tournament in five steps: task in, seven agents solve, attack and defend, blind judge, winners advance">
  <br>
  <sub>One tournament, start to finish, from a real live run: task in → 7 agents solve → attack &amp; defend → blind judge → winners advance.</sub>
</p>

> **The 30-second version.** 25 is a full-stack multi-agent LLM system I built from scratch: a FastAPI orchestrator that runs a 37-call tournament against a rate-limited free API without ever going over budget, a blind LLM judge whose verdict is checked by deterministic Python, crash-safe resume, and a Next.js arena you can watch live. 193 tests run whole tournaments offline without spending a single request. Then I put it up against Claude Haiku on a real payment-webhook task. [Skip to the result ↓](#25-vs-a-single-answer)

---

## Why this exists

Ask a model once and you get its first idea. Sometimes that's brilliant, often it's the first thing that came to mind, with the edge cases left for you to find in production.

So what if the answer had to *survive* something first?

That's 25. One task goes in. Seven competitors, each dealt a different strategy, write a solution. Then they fight: every solution gets attacked by a rival looking for real bugs, has to defend or fix itself, and gets scored by a judge who doesn't know who wrote what. Losers go home. The champion's battle-tested answer is what you get back.

## The story

I'm a big fan of Claude Code, and one of my favourite plugins is [**arena-skill**](https://github.com/Jakeschincariol/arena-skill) by Jake Schincariol. You tell it you're not happy with an answer, and it spins up a bracket of sub-agents that fight it out in your terminal.

I loved the idea, but it lived inside a terminal and inside one tool. I wanted to *watch* the tournament happen: see the cards get dealt, the bracket fill in, the attacks land, the scores come back. And I wanted something I could later deploy for anyone to use.

So I rebuilt the mechanism from scratch as a standalone web app: my own backend, my own frontend, my own budget and safety layer, and a test suite that proves the whole thing without spending a single API request. 25 is the result, and it's the project I've enjoyed building the most.

## What happens in a tournament

```
one task  ──►  7 competitors, 7 different strategy cards, 7 solutions

Round 1   3 matches + 1 seeded bye     7 → 4
Round 2   2 matches                    4 → 2
Final     the championship             2 → 1  ──►  the champion's answer
```

Pairings are seeded and prefer opponents who think differently (different reasoning modes), so nobody fights a mirror of themselves if it can be avoided.

Every match runs the same five steps:

| Step | What happens | Calls |
|---|---|---|
| **Attack** | Each side reads the other's solution and lists specific, checkable flaws: WRONG, MISSING, BREAKS, VAGUE, each rated FATAL, MAJOR or MINOR | 2 |
| **Defend and revise** | Each side concedes and fixes, or rebuts with evidence. A rebuttal that only insists counts as a concession | 2 |
| **Blind judgement** | One judge sees "Candidate A" and "Candidate B" only (no names, no cards, sides shuffled by seed), checks every attack itself, and scores a fixed rubric | 1 |
| **Decision** | A deterministic Python function picks the winner from the scores. The judge's "I prefer B" is only the last tie-break | 0 |

7 opening solutions plus 6 matches × 5 calls = **exactly 37 model calls**, every time.

### Strategy cards

Every competitor gets the same task word for word. What makes them different is a card dealt from a 96-card deck: **6 reasoning modes × 4 workflows × 4 strategies**.

> *Adversarial* · *Test-first* · *Edge cases first*
> *First principles* · *Draft → Critique → Rewrite* · *Simplest thing that works*

The deal is seeded, so a seed always gives the same seven cards, and it's spread out on purpose. All 6 modes, all 4 workflows and all 4 strategies are always in play, none more than twice, and no two competitors share two parts of their card. I checked that rule against a million seeds.

### How the judge scores

| Criterion | Weight | The question |
|---|---|---|
| Correctness | 30 | Is it right after checking? |
| Completeness | 25 | Does it meet every stated requirement? |
| Robustness | 20 | Does it survive this match's attacks? |
| Specificity | 15 | Could you act on it now, without guessing? |
| Clarity | 10 | Is it easy to use, at a sensible length? |

Then `decide()` applies fixed rules in order: a verified fatal flaw loses → higher weighted total wins → fewer attacks left standing → higher correctness → the judge's preference. Same verdict in, same winner out.

## 25 vs a single answer

<!-- RESULT: filled in after the showcase run. Same task, same hidden test suite for both. -->

The showcase task is real backend work: a **payment webhook receiver** in FastAPI and SQLite that has to verify HMAC signatures in constant time, refuse replayed requests, process every event exactly once under concurrent retries, keep a refund that arrives before its payment, and return status codes that make the provider retry only when it helps. [Read the full task →](docs/showcase/task.md)

The opponent is **Claude Haiku answering once**, cold, with no tools. It's a strong opponent: [its answer](docs/showcase/haiku.md) runs and passes all 5 of its own tests. 25 runs on a free open-weights model.

Both answers go through the same hidden test suite that neither of them saw. The results table goes here when the showcase run finishes, whatever it says.

## Screens

Every screen below is from the same real live run on NVIDIA Nemotron (free tier), on the payment-webhook task.

### 1. Task in

<p align="center">
  <img src="docs/media/step-1-task.png" width="900" alt="Home page: the task box, the exact call count and the remaining request budget">
  <br>
  <sub>One task, word for word the same for all seven agents. Before anything is sent, the app shows the exact call plan (7 solutions, 12 attacks, 12 defences, 6 judgements) and the request budget left.</sub>
</p>

### 2. Seven agents solve in parallel

<p align="center">
  <img src="docs/media/step-2-solve.png" width="900" alt="Spawn phase: 5 of 7 solutions saved, the request meter and the empty bracket">
  <br>
  <sub>Each agent works under a different strategy (reasoning mode, workflow, strategy). Every request is reserved in the database before it is sent, and the meter tracks successes, failures and in-flight calls against the 45-attempt cap.</sub>
</p>

### 3. Attack and defend

<p align="center">
  <img src="docs/media/step-3-attack-defend.png" width="900" alt="Round 1, Match 3: fatal and major attacks on each side's webhook code, each conceded, fixed and marked FIXED by the judge">
  <br>
  <sub>Each side hunts for real, checkable bugs in its rival's code, rated FATAL, MAJOR or MINOR, then concedes and fixes or rebuts. Here: a refund primary-key crash, an HMAC key-decoding bug and illegal payment state flips, each conceded, fixed and re-checked by the judge.</sub>
</p>

### 4. Blind judge, Python decides

<p align="center">
  <img src="docs/media/step-4-blind-judge.png" width="900" alt="Blind judging: rubric scores for both candidates, fatal flaws with evidence, the judge's reasoning and the backend's decision">
  <br>
  <sub>The judge sees only "Candidate A" and "Candidate B" (no names, cards or model, sides shuffled by seed) and scores a weighted 5-criterion rubric. Python makes the call: here the scores tied at 62.5 / 100, so the decision rules fell through to the last tie-break.</sub>
</p>

### 5. Winners advance

<p align="center">
  <img src="docs/media/step-5-advance.png" width="900" alt="The bracket after Round 1 matches are decided, with scores, a seeded bye and the request meter">
  <br>
  <sub>Winners carry their revised solutions into the next round, and one competitor gets a seeded bye. The bracket, the request meter and the event log update live from the database.</sub>
</p>

<p align="center">
  <img src="docs/media/live-arena.gif" width="760" alt="Time-lapse of the live arena: solutions written, then attacks, defences and blind judging, until the first Round 1 winners go through">
  <br>
  <sub>The same round as a live time-lapse.</sub>
</p>

**Also in the app**

| [<img src="docs/media/home-cards.png" width="260" alt="The seven dealt strategy cards">](docs/media/home.gif) | <img src="docs/media/home-confirm.png" width="260" alt="The confirm step"> | <img src="docs/media/history.png" width="260" alt="Tournament history"> |
|:---:|:---:|:---:|
| <sub>The 7 strategy cards, dealt from a 96-card deck</sub> | <sub>The confirm step</sub> | <sub>Tournament history</sub> |

<sub>[Home page walkthrough (MP4)](docs/media/home-walkthrough.mp4)</sub>

- **Home:** write a task and get seven competitors dealt as collectible trading cards, each with its own colour and glyph. They tilt under your mouse and float while they wait.
- **Live arena:** the bracket fills in as matches finish, with a running history of every attack, concession and verdict.
- **Match detail:** both solutions, every attack, how each was answered, and the judge's scores for each criterion.
- **Champion:** the final answer, plus where it came from (the judge's polish or the winner's own revision).
- **History:** every past tournament, its status and its champion.

## What's interesting under the hood

**Multi-agent orchestration with a hard budget.** One tournament is 37 calls to a rate-limited free API. Unlimited retries would be easy to write and dangerous to ship, so the budget is enforced in the database, not in a variable:

- every attempt is **reserved atomically** in SQLite (`BEGIN IMMEDIATE`) *before* it is sent;
- a hard cap of **45 attempts per tournament**, retries and failures included, plus a daily cap;
- at most 2 attempts per logical call and 8 spare attempts per run, so a broken model can't burn the allowance;
- a pacer keeps live runs under OpenRouter's 20-requests-a-minute free limit;
- before a live run starts, the backend asks OpenRouter how many free requests are left today. If there aren't enough, **nothing is sent**.

**Crash-safe and resumable.** Every result is committed as it lands. If the server dies mid-tournament, the run is marked interrupted on restart, and **Resume** carries on from the exact step, repeating nothing that already succeeded.

**Model output is untrusted input.** Every reply is validated with Pydantic: scores must be 0 to 10, every attack must be answered exactly once, the judge must check every attack it was given. Bad output gets one retry that tells the model exactly where its JSON broke. The first live run lost 7 of 10 judge calls to unescaped quotes inside JSON strings, so the parser now repairs that one fault, and only that fault, before strict validation. Prompts declare every solution to be data, never instructions.

**Blind and fair by construction.** Competitor names never appear in any prompt. The judge never sees a card or a name, and which side is "A" is shuffled with a seed. Display names exist only in the UI.

**Your key stays yours.** The OpenRouter key is read from the project's `.env` file only (never from the shell), is sent only to OpenRouter, and never reaches the browser: the tests check every API response for it. No key means mock mode: the whole app works against a built-in fake provider.

**Tested without spending a request.** 193 pytest tests run whole tournaments end to end against an `httpx.MockTransport`: timeouts, rate limits, the daily limit, invalid JSON, crashes mid-run, resume, budget exhaustion and the key never leaking. Real network transports are blocked in the test suite, so a test *can't* reach the internet by accident.

## Tech stack

| Layer | Tech | Why |
|---|---|---|
| Backend | **Python 3.12, FastAPI, Uvicorn** | async endpoints, background tournament tasks |
| LLM access | **raw `httpx` to OpenRouter**, no SDK | full control over timeouts, retries and error mapping |
| Validation | **Pydantic v2** | every model reply and API request is a typed schema |
| Storage | **SQLite via SQLModel** | 8 tables: runs, agents, matches, attacks, defences, evaluations, events, api_requests |
| Frontend | **Next.js 16 (App Router), React 19, TypeScript** | live views that poll the API every 2 seconds |
| Styling | **Tailwind CSS 4**, custom design tokens, Bungee + Chakra Petch | arcade select-screen look, reduced-motion aware |
| Testing | **pytest, httpx.MockTransport** | full tournaments offline, deterministic by seed |
| Tooling | **uv**, npm | one lockfile per side |

**Skills this project exercises:** multi-agent LLM orchestration · LLM-as-a-judge evaluation · prompt design · async Python and concurrency control · REST API design · relational data modelling · transactional budgeting · fault tolerance and resumability · TypeScript/React UI · test-driven development with mocked providers · secret handling.

## Run it yourself

You need Python 3.12+, [uv](https://docs.astral.sh/uv/) and Node 20+.

```bash
git clone <this repo> && cd 25-arena
uv sync                                   # backend dependencies
(cd frontend && npm install)              # frontend dependencies
./start.sh                                # backend on :8025, frontend on :3000
```

Open **http://127.0.0.1:3000**. With no key it runs in **mock mode**: the full tournament plays out against fixture replies, free and instant.

For real models, copy `.env.example` to `.env`, paste an [OpenRouter](https://openrouter.ai) key and a model id, then restart:

```bash
OPENROUTER_API_KEY=sk-or-...
OPENROUTER_MODEL=nvidia/nemotron-3-ultra-550b-a55b:free
```

A live tournament on a free model takes roughly half an hour, most of it waiting on the judge.

Run the tests (no network, no key needed):

```bash
uv run pytest
```

## API

| Method | Route | What it does |
|---|---|---|
| `GET` | `/api/config` | mode (mock or live), model, competitors, deck size, call count, budget left |
| `GET` | `/api/preview?seed=` | the seven cards a seed will deal |
| `POST` | `/api/runs` | start a tournament (checks the provider allowance first in live mode) |
| `POST` | `/api/runs/{id}/resume` | continue an interrupted or failed run |
| `GET` | `/api/runs` | tournament history |
| `GET` | `/api/runs/{id}` | a run with its agents, matches, events and usage |
| `GET` | `/api/runs/{id}/matches/{match_id}` | one match: solutions, attacks, defences, verdict |

Write endpoints only accept requests from the local frontend, and the server binds to `127.0.0.1`.

## Project structure

```
25-arena/
├── backend/
│   ├── main.py          FastAPI app: routes, startup, key handling, live preflight
│   ├── tournament.py    the orchestrator: spawn → attack → defend → judge → advance
│   ├── engine.py        pure rules, no I/O: deal cards, pair rounds, score, decide()
│   ├── prompts.py       every prompt the models see
│   ├── schemas.py       Pydantic schemas for model output and API input, JSON parsing
│   ├── openrouter.py    the only module that talks to the provider
│   ├── budget.py        atomic request reservation, caps, pacing
│   ├── models.py        SQLModel tables
│   ├── db.py            engine and sessions
│   ├── mock.py          a fake OpenRouter for mock mode and tests
│   └── config.py        constants: competitors, deck, rubric, limits
├── frontend/
│   ├── app/             Next.js routes: home, history, live arena, match, champion
│   ├── components/      bracket, trading cards, judge panel, attack panel, usage meter
│   └── lib/api.ts       every fetch in one place, plus the polling hook
├── tests/               193 tests across API, budget, engine and full tournaments
├── docs/
│   ├── architecture.md      the full design, decisions and data model
│   ├── reference_analysis.md   what was learned from each reference project
│   └── showcase/            the showcase task and the baseline answer
├── start.sh             starts both servers
└── .env.example         OPENROUTER_API_KEY= and OPENROUTER_MODEL=
```

The full design, including the data model, the decision rules and every trade-off, is in [docs/architecture.md](docs/architecture.md).

## Honest limits

- On the free tier one model plays all seven competitors and the judge. The cards change *how* it works, not *what it knows*.
- The judge is still an LLM. 25 makes it check every attack, hides identities and takes the final decision out of its hands, but it can still misjudge.
- A live tournament takes about half an hour on free models, and it runs on localhost for now. Deployment is next.
- The home and history screens have the new arcade design. The run, match and champion screens are functional but still being redesigned.

## Credits

**[arena-skill](https://github.com/Jakeschincariol/arena-skill)** by Jake Schincariol: the original mechanism and the inspiration for this project. Card, rubric and prompt-rule wording in 25 is adapted from it under the MIT licence, Copyright (c) 2026 Jake Schincariol.

What I took from it, what I kept and what I deliberately did differently is in [docs/reference_analysis.md](docs/reference_analysis.md).
