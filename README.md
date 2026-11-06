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

<!-- MEDIA: hero GIF -->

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

<!-- MEDIA: screenshots go here once captured:
| | |
|---|---|
| ![Home: the task and the seven dealt cards](docs/media/home.png) | ![Live arena: the bracket filling in](docs/media/live.png) |
| ![A match: attacks, defences and the judge's scores](docs/media/match.png) | ![The champion's final answer](docs/media/champion.png) |
-->

- **Home:** write a task and get seven competitors dealt as collectible trading cards, each with its own colour and glyph. They tilt under your mouse and float while they wait.
- **Live arena:** the bracket fills in as matches finish, with a running history of every attack, concession and verdict.
- **Match detail:** both solutions, every attack, how each was answered, and the judge's scores for each criterion.
- **Champion:** the final answer, plus where it came from (the judge's polish or the winner's own revision).
- **History:** every past tournament, its status and its champion.
