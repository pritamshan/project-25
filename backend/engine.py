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
