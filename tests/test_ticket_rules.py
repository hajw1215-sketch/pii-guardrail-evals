"""Pin the two supported separators for synthetic ticket IDs."""

import pytest

from examples.rules import fixed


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
