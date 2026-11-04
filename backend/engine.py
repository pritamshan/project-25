"""Pure tournament rules: cards, pairing, scoring and decisions. No I/O."""

from __future__ import annotations

import random
from collections import Counter
from itertools import product

from .config import REASONING_MODES, RUBRIC, STRATEGIES, WORKFLOWS
from .schemas import CandidateVerdict, Scores, Verdict


def build_deck() -> list[dict]:
    """Every (reasoning mode, workflow, strategy) combination."""
    return [
        {
            "reasoning_mode": {"name": mode, "how": REASONING_MODES[mode]},
            "workflow": {"name": workflow, "how": WORKFLOWS[workflow]},
            "strategy": {"name": strategy, "how": STRATEGIES[strategy]},
        }
        for mode, workflow, strategy in product(REASONING_MODES, WORKFLOWS, STRATEGIES)
    ]


CARD_PARTS = ("reasoning_mode", "workflow", "strategy")


def deal_cards(seed: int, count: int) -> list[dict]:
    """Shuffle the deck with the run's seed and deal `count` cards that are spread out.

    Spread out means: each reasoning mode, workflow and strategy goes to as even a share of
    the competitors as possible (for 7: all 6 modes with one twice, all 4 workflows and all 4
    strategies with three of each twice), and no two competitors share two of their three parts.
    The first hand in shuffled-deck order that meets this is dealt, backing up when stuck.
    """
    deck = build_deck()
    random.Random(f"deal:{seed}").shuffle(deck)
    names = [tuple(card[part]["name"] for part in CARD_PARTS) for card in deck]
    kinds = [sorted({card[p] for card in names}) for p in range(len(CARD_PARTS))]
    fewest = [count // len(k) for k in kinds]
    most = [-(-count // len(k)) for k in kinds]
    used = [Counter() for _ in CARD_PARTS]
    hand: list[int] = []

    def search(start: int) -> bool:
        if len(hand) == count:
            return True
        for i in range(start, len(deck)):
            card = names[i]
            if any(used[p][card[p]] == most[p] for p in range(len(card))):
                continue
            if any(sum(a == b for a, b in zip(card, names[j])) >= 2 for j in hand):
                continue
            hand.append(i)
            for p, name in enumerate(card):
                used[p][name] += 1
            # Stop early if the cards still to come can no longer reach the even share.
            left = count - len(hand)
            short = [sum(max(0, fewest[p] - used[p][k]) for k in kinds[p]) for p in range(len(card))]
            if max(short) <= left and search(i + 1):
                return True
            hand.pop()
            for p, name in enumerate(card):
                used[p][name] -= 1
        return False

    if not search(0):
        raise ValueError(f"seed {seed} cannot deal {count} spread-out cards")
    return [deck[i] for i in hand]


def pair_round(
    entrants: list[tuple[str, str]], seed: int, round_number: int
) -> tuple[list[tuple[str, str]], str | None]:
    """Pair the survivors of a round.

    Args:
        entrants: (agent id, reasoning mode) in a stable order
        seed: the run's seed
        round_number: 1, 2, 3...

    Returns:
        (matches as pairs of agent ids, the agent with a bye or None)
    """
    rng = random.Random(f"pair:{seed}:{round_number}")
    pool = list(entrants)
    rng.shuffle(pool)

    bye = None
    if len(pool) % 2:
        # Random, except that a mode holding a majority gives one up so it need not meet itself.
        common, size = Counter(mode for _, mode in pool).most_common(1)[0]
        sitting_out = next(e for e in pool if size <= len(pool) // 2 or e[1] == common)
        pool.remove(sitting_out)
        bye = sitting_out[0]

    matches = []
    while pool:
        # Take the most crowded mode first; that keeps same-mode pairs to the unavoidable ones.
        counts = Counter(mode for _, mode in pool)
        first = max(pool, key=lambda e: counts[e[1]])
        pool.remove(first)
        others = [e for e in pool if e[1] != first[1]] or pool
        second = max(others, key=lambda e: counts[e[1]])
        pool.remove(second)
        matches.append((first[0], second[0]))
    return matches, bye


def blind_mapping(
    first_id: str, second_id: str, seed: int, round_number: int, match_number: int
) -> dict[str, str]:
    """Which competitor the judge sees as A and which as B."""
    pair = [first_id, second_id]
    random.Random(f"blind:{seed}:{round_number}:{match_number}").shuffle(pair)
    return {"A": pair[0], "B": pair[1]}


def weighted_total(scores: Scores) -> float:
    """sum((score / 10) * weight) over the rubric: 0 to 100."""
    values = scores.model_dump()
    return round(sum(values[name] / 10 * weight for name, (weight, _) in RUBRIC.items()), 2)


def standing_attacks(candidate: CandidateVerdict) -> int:
    return sum(check.verdict == "STANDING" for check in candidate.attack_checks)


def decide(verdict: Verdict) -> tuple[str, dict[str, float], str]:
    """Choose the winner from a validated verdict.

    Returns:
        (winning label, {label: weighted total}, the rule that decided it)
    """
    a, b = verdict.candidates.A, verdict.candidates.B
    totals = {"A": weighted_total(a.scores), "B": weighted_total(b.scores)}

    # A candidate with a verified fatal flaw cannot beat one without.
    if (a.fatal_flaw is None) != (b.fatal_flaw is None):
        return ("A" if a.fatal_flaw is None else "B"), totals, "fatal_flaw"

    # Otherwise the first of these that differs decides; higher is better for A and B alike.
    for rule, value_a, value_b in (
        ("total", totals["A"], totals["B"]),
        ("standing_attacks", -standing_attacks(a), -standing_attacks(b)),
        ("correctness", a.scores.correctness, b.scores.correctness),
    ):
        if value_a != value_b:
            return ("A" if value_a > value_b else "B"), totals, rule

    return verdict.preferred, totals, "judge_preference"


def final_answer(verdict: Verdict, winner_label: str, revised_solution: str) -> tuple[str, str]:
    """The response to show the user, and where it came from.

    The judge polishes blind, so its text counts only if it polished the candidate Python chose.
    """
    polish = verdict.final_response
    if polish and polish.based_on == winner_label:
        return polish.text, "judge_polish"
    return revised_solution, "winner_revision"
