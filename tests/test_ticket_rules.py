"""Pin the two supported separators for synthetic ticket IDs."""

from pathlib import Path

import pytest

from examples.rules import broad, fixed
from guardrail_evals.diff import compare, read_cases


@pytest.mark.parametrize(
    ("separator", "expected"),
    [
        ("-", True),
        (" ", True),
        ("\t", False),
        ("\n", False),
        ("  ", False),
        ("", False),
    ],
)
def test_ticket_separator(separator, expected):
    assert fixed(f"TKT{separator}452891") is expected


def test_separator_sample_matches_playground():
    source = Path(__file__).resolve().parents[1] / "examples" / "separators.jsonl"
    report = compare(read_cases(source), fixed, broad)
    assert report.total == 6
    assert report.failed(strict=False)
    assert report.new.ids == ["tab", "newline"]
    assert report.fixed.count == report.persistent.count == 0
