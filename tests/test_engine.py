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


def test_full_tie_goes_to_the_judge_preference():
    for preferred in "AB":
        label, _, rule = decide(verdict(candidate(), candidate(), preferred=preferred))
        assert (label, rule) == (preferred, "judge_preference")


def test_totals_that_are_equal_on_paper_are_equal_in_code():
    a = candidate(correctness=7.3, completeness=6.1, robustness=5.7, specificity=4.9, clarity=3.3)
    b = candidate(correctness=7.3, completeness=6.1, robustness=5.7, specificity=5.1, clarity=3.0)
    totals = decide(verdict(a, b))[1]
    assert totals["A"] == totals["B"]


def test_final_answer_uses_the_polish_only_for_the_real_winner():
    polished = verdict(candidate(8), candidate(5),
                       final_response={"based_on": "A", "text": "polished A"})
    assert final_answer(polished, "A", "revised A") == ("polished A", "judge_polish")
    assert final_answer(polished, "B", "revised B") == ("revised B", "winner_revision")
    unpolished = verdict(candidate(8), candidate(5))
    assert final_answer(unpolished, "A", "revised A") == ("revised A", "winner_revision")


# ---------------------------------------------------------------------------
# Parsing model replies
# ---------------------------------------------------------------------------


ATTACK = {"category": "wrong", "severity": "Major", "where": "step 1", "problem": "off by one"}


def test_attacks_are_normalised_numbered_and_capped():
    text = "Here you go:\n```json\n" + json.dumps({"attacks": [ATTACK] * 9}) + "\n```"
    attacks = parse_attacks(text)
    assert [a["id"] for a in attacks] == [1, 2, 3, 4, 5, 6, 7]
    assert attacks[0]["category"] == "WRONG" and attacks[0]["severity"] == "MAJOR"
    assert parse_attacks('{"attacks": []}') == []


@pytest.mark.parametrize("change", [
    {"category": "STYLE"}, {"severity": "HUGE"}, {"where": "  "}, {"problem": ""},
])
def test_bad_attacks_are_rejected(change):
    with pytest.raises(ValueError):
        parse_attacks(json.dumps({"attacks": [{**ATTACK, **change}]}))


@pytest.mark.parametrize("text", ["", "no json here", "{broken", '{"other": 1}'])
def test_unusable_attack_replies_are_rejected(text):
    with pytest.raises(ValueError):
        parse_attacks(text)


def defence(responses, revised="new solution"):
    return f"{json.dumps({'responses': responses})}\n{REVISION_MARKER}\n{revised}"


def answer(number, decision="CONCEDE"):
    return {"id": number, "decision": decision, "reason": "checked"}


def test_defence_keeps_markdown_and_braces_in_the_revision():
    revised = '## Plan\n```json\n{"a": 1}\n```'
    records, solution = parse_defence(defence([answer(1), answer(2, "rebut")], revised),
                                      [1, 2], "old")
    assert solution == revised
    assert [r["decision"] for r in records] == ["CONCEDE", "REBUT"]


@pytest.mark.parametrize("text", [
    json.dumps({"responses": [answer(1), answer(2)]}),  # no revised solution
    defence([answer(1)]),  # one attack unanswered
    defence([answer(1), answer(1)]),  # answered twice
    defence([answer(1), answer(2), answer(3)]),  # an attack that does not exist
    defence([answer(1), answer(2)], "old"),  # conceded but unchanged
    defence([answer(1), answer(2)], "   "),
])
def test_incomplete_defences_are_rejected(text):
    with pytest.raises(ValueError):
        parse_defence(text, [1, 2], "old")


def test_an_all_rebuttal_defence_may_keep_the_solution():
    records, solution = parse_defence(defence([answer(1, "REBUT")], "old"), [1], "old")
    assert solution == "old"


def test_defence_with_no_attacks():
    assert parse_defence(defence([], "old"), [], "old") == ([], "old")


def test_empty_solution_is_rejected():
    with pytest.raises(ValueError):
        parse_solution("  \n ")


def raw_verdict(**changes_to_a):
    a = {**candidate(), "attack_checks": [{"id": 1, "verdict": "fixed"}], **changes_to_a}
    return {"candidates": {"A": a, "B": candidate()}, "preferred": "Candidate A", "reason": "x"}


def test_live_judge_faults_are_repaired():
    # The shape of the 2026-12-03 live failures: a quoted phrase inside a note, and chatter
    # with braces after the object ("Expecting ',' delimiter" and "Extra data").
    raw = json.dumps(raw_verdict(attack_checks=[{"id": 1, "verdict": "FIXED", "note": "QUOTE"}]))
    quoted = raw.replace("QUOTE", 'the bullet "Led a team of 5" now has a number')
    trailing = raw + "\nNote: scores follow the rubric {weights in brackets}."
    for text in (quoted, trailing, f"```json\n{quoted}\n```"):
        verdict = parse_verdict(text, {"A": [1], "B": []})
        assert verdict.preferred == "A"
    note = parse_verdict(quoted, {"A": [1], "B": []}).candidates.A.attack_checks[0].note
    assert note == 'the bullet "Led a team of 5" now has a number'


def test_unrepairable_json_says_where_it_broke():
    with pytest.raises(ValueError, match="near: .*use single quotes"):
        parse_verdict('{"candidates": {"A": oops}}', {"A": [], "B": []})


def test_verdict_is_normalised():
    parsed = parse_verdict(json.dumps(raw_verdict(fatal_flaw="none")), {"A": [1], "B": []})
    assert parsed.preferred == "A"
    assert parsed.candidates.A.fatal_flaw is None
    assert parsed.candidates.A.attack_checks[0].verdict == "FIXED"


@pytest.mark.parametrize("changes", [
    {"scores": dict.fromkeys(RUBRIC, 11)},
    {"scores": dict.fromkeys(RUBRIC, -1)},
    {"scores": dict.fromkeys(RUBRIC, True)},
    {"scores": {**dict.fromkeys(RUBRIC, 5), "clarity": None}},
    {"scores": {"correctness": 5}},
    {"scores": dict.fromkeys(RUBRIC, float("nan"))},
    {"fatal_flaw": {"description": "bad", "evidence": ""}},  # fatal without evidence
    {"fatal_flaw": True},
    {"attack_checks": []},  # attack 1 not verified
    {"attack_checks": [{"id": 2, "verdict": "FIXED"}]},
    {"attack_checks": [{"id": 1, "verdict": "MAYBE"}]},
])
def test_invalid_or_incomplete_verdicts_are_rejected(changes):
    with pytest.raises(ValueError):
        parse_verdict(json.dumps(raw_verdict(**changes)), {"A": [1], "B": []})


@pytest.mark.parametrize("missing", ["preferred", "reason", "candidates"])
def test_verdict_missing_a_field_is_rejected(missing):
    raw = raw_verdict()
    del raw[missing]
    with pytest.raises(ValueError):
        parse_verdict(json.dumps(raw), {"A": [1], "B": []})


def test_a_bad_polish_does_not_discard_the_verdict():
    for polish in ({"based_on": "C", "text": "x"}, {"based_on": "A"}, "just text", None):
        raw = {**raw_verdict(), "final_response": polish}
        assert parse_verdict(json.dumps(raw), {"A": [1], "B": []}).final_response is None
