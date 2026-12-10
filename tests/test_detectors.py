import random

from guardrail_evals import synth
from guardrail_evals.detectors import card_v1, card_v2, rrn_v1, rrn_v2, rrn_v3

rng = random.Random(7)


def test_rrn_v2_rejects_impossible_dates():
    assert rrn_v1("991399-1234567")           # month 13: v1 does not care
    assert not rrn_v2("991399-1234567")       # v2 does
    assert rrn_v2("990101-1234567")


def test_rrn_v3_recall_collapses_on_post_2020_issues():
    post = [synth.rrn_positive(rng, True) for _ in range(500)]
    pre = [synth.rrn_positive(rng, False) for _ in range(500)]
    assert all(rrn_v2(x) for x in post + pre)
    assert all(rrn_v3(x) for x in pre)
    assert sum(1 for x in post if rrn_v3(x)) < 100  # ~10% by chance


def test_card_v2_passes_work_rows_and_catches_cards():
    assert card_v1("2021 2022 2023 2024") and not card_v2("2021 2022 2023 2024")
    assert card_v1("8080 8443 9090 3000") and not card_v2("8080 8443 9090 3000")
    assert card_v2("4111 1111 1111 1111")
    assert card_v2("4111-1111-1111-1111")
    assert not card_v2("4111 1111-1111 1111")   # mixed separators


def test_card_v2_rejects_bad_luhn():
    assert not card_v2("4111 1111 1111 1112")


def test_card_v2_recall_on_generated_cards():
    cards = [synth.card_positive(rng) for _ in range(500)]
    assert all(card_v2(c) for c in cards)
