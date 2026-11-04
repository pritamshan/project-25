"""The pure rules: cards, pairing, scoring, decide() and parsing of model replies."""

from __future__ import annotations

import json
from collections import Counter

import pytest

from backend.config import PLANNED_CALLS, REASONING_MODES, RUBRIC
from backend.engine import (blind_mapping, build_deck, deal_cards, decide, final_answer,
                            pair_round, weighted_total)
from backend.schemas import (REVISION_MARKER, Scores, Verdict, parse_attacks, parse_defence,
                             parse_solution, parse_verdict)


def card_key(card):
    return tuple(card[part]["name"] for part in ("reasoning_mode", "workflow", "strategy"))


def candidate(score=7, fatal=False, standing=0, **scores):
    flaw = {"description": "cannot work", "evidence": "step 2 calls a missing thing"}
    return {
        "scores": {**dict.fromkeys(RUBRIC, score), **scores},
        "fatal_flaw": flaw if fatal else None,
        "attack_checks": [{"id": n, "verdict": "STANDING"} for n in range(1, standing + 1)],
    }


def verdict(a, b, preferred="A", **extra):
    return Verdict.model_validate(
        {"candidates": {"A": a, "B": b}, "preferred": preferred, "reason": "because", **extra}
    )


# ---------------------------------------------------------------------------
# Cards and bracket
# ---------------------------------------------------------------------------


def test_planned_calls():
    assert PLANNED_CALLS == 37


def test_rubric_weights_and_score_fields_agree():
    assert sum(weight for weight, _ in RUBRIC.values()) == 100
    assert set(Scores.model_fields) == set(RUBRIC)


def test_deck_has_96_unique_cards():
    assert len({card_key(c) for c in build_deck()}) == 96


def test_deal_is_unique_and_seeded():
    for seed in range(200):
        dealt = [card_key(c) for c in deal_cards(seed, 7)]
        assert len(set(dealt)) == 7
        assert dealt == [card_key(c) for c in deal_cards(seed, 7)]
    assert deal_cards(1, 7) != deal_cards(2, 7)


def test_deal_spreads_every_part():
    # 6 modes, 4 workflows, 4 strategies and 7 competitors: all 6 modes with one twice, all 4
    # workflows and strategies with three twice, and no two competitors share two parts.
    for seed in range(2000):
        dealt = [card_key(c) for c in deal_cards(seed, 7)]
        for part, kinds in enumerate((6, 4, 4)):
            counts = Counter(card[part] for card in dealt)
            assert len(counts) == kinds and max(counts.values()) == 2
        for i, a in enumerate(dealt):
            for b in dealt[i + 1:]:
                assert sum(x == y for x, y in zip(a, b)) <= 1


def entrants(modes):
    return [(f"agent-{n}", mode) for n, mode in enumerate(modes)]


@pytest.mark.parametrize("size, matches, has_bye", [(7, 3, True), (4, 2, False), (2, 1, False)])
def test_round_shapes(size, matches, has_bye):
    pairs, bye = pair_round(entrants(["x"] * size), seed=3, round_number=1)
    assert len(pairs) == matches
    assert (bye is not None) == has_bye
    seen = [a for pair in pairs for a in pair] + ([bye] if bye else [])
    assert sorted(seen) == sorted(a for a, _ in entrants(["x"] * size))


def test_bye_is_not_fixed_and_pairing_is_repeatable():
    field = entrants(list(REASONING_MODES) + ["Inversion"])
    byes = {pair_round(field, seed, 1)[1] for seed in range(100)}
    assert byes == {a for a, _ in field}
    assert pair_round(field, 5, 1) == pair_round(field, 5, 1)


@pytest.mark.parametrize("modes", [
    "aabbccd", "aaabbbc", "aaabcde", "aaaabcd", "aaaaabc", "aabb", "aaab", "abcd", "ab",
])
def test_same_mode_pairs_only_when_unavoidable(modes):
    field = entrants(list(modes))
    mode_of = dict(field)
    # The fewest same-mode pairs possible, given that a bye may be chosen freely when odd.
    playing = len(modes) - len(modes) % 2
    biggest = min(max(Counter(modes).values()), playing)
    unavoidable = max(0, biggest - playing // 2)
    if len(modes) % 2 and max(Counter(modes).values()) > len(modes) // 2:
        unavoidable = max(0, max(Counter(modes).values()) - 1 - playing // 2)
    for seed in range(50):
        pairs, _ = pair_round(field, seed, 1)
        assert sum(mode_of[a] == mode_of[b] for a, b in pairs) == unavoidable


def test_blind_mapping_varies_and_repeats():
    mappings = {tuple(blind_mapping("x", "y", seed, 1, 1).values()) for seed in range(40)}
    assert mappings == {("x", "y"), ("y", "x")}
    assert blind_mapping("x", "y", 9, 2, 1) == blind_mapping("x", "y", 9, 2, 1)


# ---------------------------------------------------------------------------
# Scoring and decide()
# ---------------------------------------------------------------------------


def test_weighted_total():
    assert weighted_total(Scores(**dict.fromkeys(RUBRIC, 10))) == 100
    assert weighted_total(Scores(**dict.fromkeys(RUBRIC, 0))) == 0
    scores = Scores(correctness=8, completeness=6, robustness=5, specificity=4, clarity=10)
    assert weighted_total(scores) == 24 + 15 + 10 + 6 + 10


def test_fatal_flaw_beats_a_higher_total():
    label, totals, rule = decide(verdict(candidate(9, fatal=True), candidate(3), preferred="A"))
    assert (label, rule) == ("B", "fatal_flaw")
    assert totals["A"] > totals["B"]


def test_two_fatal_flaws_fall_through_to_totals():
    label, _, rule = decide(verdict(candidate(4, fatal=True), candidate(6, fatal=True)))
    assert (label, rule) == ("B", "total")


def test_higher_total_overrides_the_judge_preference():
    label, _, rule = decide(verdict(candidate(5), candidate(8), preferred="A"))
    assert (label, rule) == ("B", "total")


def test_tie_goes_to_fewer_standing_attacks():
    label, _, rule = decide(verdict(candidate(standing=2), candidate(standing=1), preferred="A"))
    assert (label, rule) == ("B", "standing_attacks")


def test_next_tie_goes_to_correctness():
    # Both total 70: correctness +1 (3 points) offsets specificity -2 (3 points).
    higher = candidate(correctness=8, specificity=5)
    label, totals, rule = decide(verdict(candidate(), higher, preferred="A"))
    assert totals["A"] == totals["B"] == 70
    assert (label, rule) == ("B", "correctness")
