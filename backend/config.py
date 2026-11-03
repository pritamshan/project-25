"""Configuration for Project 25."""

from __future__ import annotations

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATABASE_URL = os.getenv("ARENA_DB_URL", f"sqlite:///{PROJECT_ROOT / 'data' / '25.db'}")

HOST = "127.0.0.1"
PORT = 8025
ALLOWED_ORIGINS = ["http://localhost:3000", "http://127.0.0.1:3000"]

# OPENROUTER_API_KEY and OPENROUTER_MODEL come from this file only, never from the shell.
# With no key the app runs on the mock.
ENV_FILE = PROJECT_ROOT / ".env"
OPENROUTER_API_URL = "https://openrouter.ai/api/v1/chat/completions"
OPENROUTER_KEY_URL = "https://openrouter.ai/api/v1/key"
REQUEST_TIMEOUT = 300.0  # nothing arrives until a non-streamed reply is complete
MOCK_MODEL = "mock/fixture-model"
MOCK_DELAY = float(os.getenv("ARENA_MOCK_DELAY", "2.0"))  # slow enough to watch

COMPETITORS = [
    "Direct Solver",
    "Deep Planner",
    "Critical Reviewer",
    "Evidence First",
    "Creative Strategist",
    "Systems Thinker",
    "Optimizer",
]

# N spawns, then two attacks, two defences and one judge for each of N - 1 matches.
PLANNED_CALLS = len(COMPETITORS) + 5 * (len(COMPETITORS) - 1)
ATTEMPT_CAP = 45
MAX_FAILED_ATTEMPTS = ATTEMPT_CAP - PLANNED_CALLS
MAX_ATTEMPTS_PER_CALL = 2
MAX_CONCURRENCY = 4
MAX_STARTS_PER_MINUTE = 16  # live runs only; OpenRouter's free limit is 20 a minute
MAX_ATTACKS = 7

# Strategy-card deck: 6 x 4 x 4 = 96 cards.
# Card and rubric wording is adapted from arena-skill (MIT, Copyright (c) 2026 Jake Schincariol).
REASONING_MODES = {
    "First principles": "Strip the task down to the facts and requirements nobody can argue with, "
    "and rebuild the answer from those alone.",
    "Constraint-first": "List every hard constraint, stated and implied, solve strictly inside "
    "that box and let the tightest constraint drive the design.",
    "Adversarial": "Picture the harshest expert reviewer, write their attacks down first and "
    "build the answer backwards from them.",
    "Inversion": "Ask what would make this answer fail, list every way it could, then build the "
    "answer that makes each of those failures impossible.",
    "Evidence-driven": "Ground every claim in something checkable, and label anything you cannot "
    "check as an assumption.",
    "Systems-oriented": "Map the moving parts, how they affect each other and what happens next, "
    "then optimise the whole rather than one part.",
}
WORKFLOWS = {
    "Draft → Critique → Rewrite": "Write a complete draft, critique it line by line against the "
    "task as if someone else wrote it, then rewrite it using the critique.",
    "Test-first": "Before writing, write the checks the answer must pass. Then write it and run "
    "every check against it.",
    "Three drafts → Compare → Select": "Sketch three genuinely different approaches, pick the "
    "strongest on the task's own terms and develop only that one.",
    "Decompose → Solve → Verify": "Break the task into sub-problems, solve each completely, then "
    "integrate them and check the seams where they meet.",
}
STRATEGIES = {
    "Simplest thing that works": "Pick the least complicated answer that fully does the job. "
    "Every extra part has to justify itself.",
    "Maximum rigour": "Be exhaustive and exact. Check every step and leave no hand-waving.",
    "Edge cases first": "Hunt the edge cases, failure modes and odd inputs first, and design the "
    "answer around surviving them.",
    "Practical implementation first": "Give exact steps, values, names and commands that the user "
    "can act on today.",
}

# criterion: (weight out of 100, what the judge is told). Each is scored 0 to 10.
RUBRIC = {
    "correctness": (30, "Is it right? No false claims, logic errors or bugs. 10: nothing wrong "
                        "after checking; 7: minor slips; 4: a real error the user would hit; "
                        "0-2: wrong at the core."),
    "completeness": (25, "Does it meet every requirement the task states? 10: all met fully; "
                         "7: one is thin; 4: one is missing; 0-2: answers a different question."),
    "robustness": (20, "Does it hold up against this match's attacks? 10: all fixed or correctly "
                       "rebutted; 7: one MINOR standing; 4: a MAJOR standing or a fix broke "
                       "something; 0-2: a FATAL standing."),
    "specificity": (15, "Could the user act on it now without guessing? 10: immediately; "
                        "7: one or two guesses; 4: mostly vague; 0-2: generic advice."),
    "clarity": (10, "Is it easy to read and use, at a length that fits? 10: obvious structure, "
                    "no padding; 7: some padding; 4: the user has to dig; 0-2: hard to follow."),
}
