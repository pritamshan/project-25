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
