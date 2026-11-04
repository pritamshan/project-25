# Project 25 — Reference Analysis

## 1. What was inspected

A shallow clone in a temporary scratch folder, outside this project. Nothing in it was executed or modified.

| Reference | Commit | Read | Licence |
|---|---|---|---|
| Jakeschincariol/arena-skill | `df07b8e` (2026-09-26) | `SKILL.md`, `bracket.py`, `rubric.md`, `strategies.json`, `test_bracket.py` | MIT |

**Licence consequence:** where Project 25 reuses arena-skill's prompt or rubric wording, the README carries its MIT notice.

## 2. Arena Skill — the mechanism

**Flow.** `spawn`, then per round `attack → defend → judge → collect → advance`. `bracket.py` holds state in one JSON file; sub-agents are stateless (card + latest solution).

| Function | Role |
|---|---|
| `deal(n, seed, data)` | unique cards, balanced by edge colouring |
| `bracket_sizes` | alive counts per round |
| `pair_round` | seeded pairing; prefers different reasoning modes; random side order |
| `weighted_total` | five 0–10 scores → 0–100 |
| `decide` | fatal rule → total → standing attacks → correctness → judge pick; scores override a contradictory pick |
| `fill` | single-pass substitution, so braces in the task survive |
| `next_action` / `missing_jobs` | "done" means the output file exists; this makes runs resumable |
| `collect` | unreadable verdict is set aside and the judge job re-run |
| `advance` | eliminate losers, carry winners' **revised** solutions, open next round |

**Prompt rules to carry over** (`SKILL.md`): identical task for every competitor; use the card for real; never mention the card or competitor number; attacks specific and checkable, strongest first, max 7, no style nitpicks, no invented requirements; conceding and fixing beats defending; a rebuttal that only insists counts as a concession; the judge reads both before scoring and checks every attack itself; length is not quality.

**Do not copy**
- Edge-colouring dealer, bye counters (7 entrants produce only one bye).
- File-path hand-offs, waves, one-line receipts, `Agent` tool plumbing.
- `decide()`'s fallback to the judge's pick when scores are incomplete: an incomplete verdict is rejected and retried instead.
- The baseline-versus-champion final check, replaced by a championship judge.
- A missing solution losing "by prose instruction": not enforced in code; Project 25 pauses the run.

## 3. Mapping to Project 25

| Need | arena-skill | Project 25 |
|---|---|---|
| Cards | `deal` | seeded shuffle of 96, then the first 7 in that order that are spread out (every part used, none more than twice, no two cards sharing two parts); a short search instead of edge colouring |
| Pairing, bracket | `pair_round`, `bracket_sizes` | `engine.py`, same behaviour |
| Verdict | `decide`, `weighted_total` | `engine.py`, stricter on invalid input |
| Resume | file exists = done | row exists = done |
| Model calls | the `Agent` tool | one shared OpenRouter client + budget + pacing |
| Orchestration | the skill's prose loop | `tournament.py`, one function per phase |
| State | one JSON file | 8 SQLite tables |

Everything around the mechanism (the web app, the database, the budget, the tests) is Project 25's own.
