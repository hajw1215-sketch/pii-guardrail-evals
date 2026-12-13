"""Deterministic PII / secret detectors used by an inline LLM-gateway guardrail.

Everything here is a reconstruction for evaluation purposes: synthetic inputs,
no production code, no customer data. The point is to make the *trade-offs*
reproducible — false positives on work-shaped text versus recall on real PII.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Callable, Iterable

# ---------------------------------------------------------------------------
# Korean resident registration number (RRN, 주민등록번호)
# Format: YYMMDD-GNNNNNN  (13 digits, optional hyphen after the 6th)
#   G (7th digit) encodes century + sex: 1-4 for people born 1900-1999 / 2000-2099.
#   Since 2020-10-13 the last six digits are randomised; the old check digit no
#   longer holds for new issues.
# ---------------------------------------------------------------------------

_RRN_V1 = re.compile(r"(?<!\d)(\d{6})[- ]?([1-4]\d{6})(?!\d)")


_DAYS_IN_MONTH = (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)


def _is_leap(year: int) -> bool:
    return year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)


def _valid_birth(yymmdd: str, sex: str) -> bool:
    """Is this an actual calendar date?

    Checking month and day separately (``1 <= dd <= 31``) lets 31 February and
    31 April through. Month lengths, leap years and the century all matter.

    The year is only two digits, so the century has to come from the 7th digit:
    1,2 -> 1900s, 3,4 -> 2000s. 1900 was not a leap year and 2000 was, so
    ``000229-1xxxxxx`` is not a date while ``000229-3xxxxxx`` is.
    """
    yy, mm, dd = int(yymmdd[0:2]), int(yymmdd[2:4]), int(yymmdd[4:6])
    if not 1 <= mm <= 12 or dd < 1:
        return False
    if sex in ("1", "2"):
        century = 1900
    elif sex in ("3", "4"):
        century = 2000
    else:
        return False
    limit = _DAYS_IN_MONTH[mm - 1]
    if mm == 2 and _is_leap(century + yy):
        limit = 29
    return dd <= limit


def _rrn_checkdigit_ok(digits13: str) -> bool:
    weights = [2, 3, 4, 5, 6, 7, 8, 9, 2, 3, 4, 5]
    s = sum(int(d) * w for d, w in zip(digits13[:12], weights))
    return (11 - s % 11) % 10 == int(digits13[12])


def rrn_v1(text: str) -> list[str]:
    """Shape only: 6 digits, optional separator, [1-4] + 6 digits. Matches ~40% of random 13-digit numbers."""
    return [m.group(0) for m in _RRN_V1.finditer(text)]


def rrn_v2(text: str) -> list[str]:
    """v1 + birth-date validity: month lengths, leap years, century from the 7th digit."""
    return [m.group(0) for m in _RRN_V1.finditer(text)
            if _valid_birth(m.group(1), m.group(2)[0])]


def rrn_v3(text: str) -> list[str]:
    """v2 + legacy check digit. Lowest false positives, but check digit is
    meaningless for numbers issued after 2020-10-13 (randomised tail)."""
    out = []
    for m in _RRN_V1.finditer(text):
        if not _valid_birth(m.group(1), m.group(2)[0]):
            continue
        if _rrn_checkdigit_ok(m.group(1) + m.group(2)):
            out.append(m.group(0))
    return out


# ---------------------------------------------------------------------------
# Payment card numbers
# ---------------------------------------------------------------------------

_CARD_V1 = re.compile(r"(?<!\d)(?:\d[ -]?){15}\d(?!\d)")  # any 16 digits with optional separators
_CARD_V2 = re.compile(
    r"(?<!\d)"
    r"(?:4\d{3}|5[1-5]\d{2}|3[47]\d{2}|6011|65\d{2})"  # BIN prefixes: Visa, MC, Amex, Discover
    r"([ -]?)\d{4}\1\d{4}\1\d{4}"                       # same separator throughout (backreference)
    r"(?!\d)"
)


def _luhn_ok(digits: str) -> bool:
    total, parity = 0, len(digits) % 2
    for i, ch in enumerate(digits):
        d = int(ch)
        if i % 2 == parity:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def card_v1(text: str) -> list[str]:
    """Any 16-digit run with optional separators. Fires on years, ports, amounts."""
    return [m.group(0) for m in _CARD_V1.finditer(text)]


def card_v2(text: str) -> list[str]:
    """BIN prefix + consistent separator + no newline + Luhn checksum."""
    out = []
    for m in _CARD_V2.finditer(text):
        digits = re.sub(r"\D", "", m.group(0))
        if len(digits) == 16 and _luhn_ok(digits):
            out.append(m.group(0))
    return out


# ---------------------------------------------------------------------------
# Secrets (API keys, tokens, private keys) — used by the history-vs-new-input logic
# ---------------------------------------------------------------------------

_SECRET_PATTERNS = {
    "api_key": re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}\b"),
    "aws_access_key": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "github_token": re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}\b"),
    "slack_token": re.compile(r"\bxox[baprs]-[A-Za-z0-9\-]{10,}\b"),
    "private_key": re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    "jwt": re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\b"),
}


def detect_secrets(text: str) -> list[str]:
    """Return the labels of secret patterns found in *text*."""
    return [label for label, rx in _SECRET_PATTERNS.items() if rx.search(text)]


def redact_secrets(text: str) -> str:
    for label, rx in _SECRET_PATTERNS.items():
        text = rx.sub(f"[REDACTED:{label}]", text)
    return text


DETECTORS: dict[str, Callable[[str], list[str]]] = {
    "rrn_v1": rrn_v1,
    "rrn_v2": rrn_v2,
    "rrn_v3": rrn_v3,
    "card_v1": card_v1,
    "card_v2": card_v2,
}
