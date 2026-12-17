"""Synthetic corpora. Negatives are shaped like real work data that flows through
an engineering team's LLM gateway: timestamps, numeric tables, port lists, amounts,
order numbers. Positives are generated valid identifiers. No real PII anywhere.
"""
from __future__ import annotations

import random
from datetime import date, timedelta

# ----------------------------- RRN positives ---------------------------------

_W = [2, 3, 4, 5, 6, 7, 8, 9, 2, 3, 4, 5]


def _checkdigit(d12: str) -> str:
    s = sum(int(d) * w for d, w in zip(d12, _W))
    return str((11 - s % 11) % 10)


def rrn_positive(rng: random.Random, issued_after_2020_10: bool) -> str:
    """A syntactically valid RRN. Pre-2020-10 issues satisfy the legacy check digit;
    post-2020-10 issues have a randomised tail (check digit holds only by chance)."""
    y = rng.randint(0, 99)
    m = rng.randint(1, 12)
    d = rng.randint(1, 28)
    g = rng.choice("1234")
    head = f"{y:02d}{m:02d}{d:02d}{g}"
    if issued_after_2020_10:
        tail = "".join(rng.choice("0123456789") for _ in range(6))
        return f"{head[:6]}-{head[6]}{tail}"
    body = head + "".join(rng.choice("0123456789") for _ in range(5))
    return f"{body[:6]}-{body[6:]}{_checkdigit(body)}"


# ----------------------------- RRN negatives ---------------------------------

def random_13_digits(rng: random.Random) -> str:
    return "".join(rng.choice("0123456789") for _ in range(13))


def epoch_millis_2026(rng: random.Random) -> str:
    start = int(date(2026, 1, 1).strftime("%s")) * 1000 if False else 1767225600000  # 2026-01-01T00:00:00Z
    end = 1798761600000  # 2027-01-01
    return str(rng.randint(start, end - 1))


def impossible_date_row(rng: random.Random) -> str:
    """RRN-shaped digits whose date does not exist: 30/31 February, the 31st of a
    30-day month, or 29 February in a common year (century taken from the 7th digit).

    A detector that validates month and day separately accepts every one of these.
    """
    combos = [(2, 30), (2, 31), (4, 31), (6, 31), (9, 31), (11, 31)]
    g = rng.choice("1234")
    century = 1900 if g in "12" else 2000
    if rng.random() < 0.3:
        while True:
            y = rng.randint(0, 99)
            yr = century + y
            if not (yr % 4 == 0 and (yr % 100 != 0 or yr % 400 == 0)):
                break
        m, d = 2, 29
    else:
        m, d = rng.choice(combos)
        y = rng.randint(0, 99)
    tail = "".join(rng.choice("0123456789") for _ in range(6))
    return f"{y:02d}{m:02d}{d:02d}-{g}{tail}"


def numeric_table_row(rng: random.Random) -> str:
    """A 6-digit + 7-digit pair the way it shows up in log tables (ID, counter)."""
    return f"{rng.randint(100000, 999999)} {rng.randint(1000000, 9999999)}"


def tool_result_log_line(rng: random.Random) -> str:
    """A line the way a tool hands one back: log, JSON event, build output, ls -l.

    This corpus exists because of a coverage change, not a detector change. The
    guardrail used to inspect only `type == "text"` blocks, so `tool_result`
    content was never scanned. Closing that gap means every line an agent's tools
    return becomes input to the detectors -- and tool output is the most
    digit-dense text in the whole workload. The cost of the fix is measured here.
    """
    ts = rng.randint(1_767_000_000_000, 1_798_000_000_000)   # epoch ms, 2026-2026
    pid = rng.randint(1000, 99999)
    kind = rng.randint(0, 5)
    if kind == 0:
        return (f'{{"ts":{ts},"level":"warn","pid":{pid},'
                f'"conn":"10.0.{rng.randint(0,31)}.{rng.randint(1,254)}:{rng.randint(1024,65535)}",'
                f'"bytes":{rng.randint(10**15, 10**16 - 1)}}}')
    if kind == 1:
        return (f'[{ts}] INFO worker={rng.randint(1, 32)} '
                f'latency_ms={rng.randint(1, 99999)} trace={ts}')
    if kind == 2:
        return (f'-rw-r--r-- 1 app app {rng.randint(10**15, 10**16 - 1)} '
                f'Dec {rng.randint(1, 28)} 0{rng.randint(1, 9)}:{rng.randint(10, 59)} core.{pid}')
    if kind == 3:
        return (f'{rng.randint(100000, 999999)} {rng.randint(1000000, 9999999)} '
                f'{rng.randint(1000, 9999)} {rng.randint(1000, 9999)}')
    if kind == 4:
        return (f'ok {rng.randint(1000, 9999)} passed, 0 failed in '
                f'{rng.randint(10, 999)}.{rng.randint(10, 99)}s (build {ts})')
    return (f'GET /v1/items/{rng.randint(10**12, 10**13 - 1)} 200 '
            f'{rng.randint(1, 999)}ms rid={ts}')


RRN_NEGATIVE_GENERATORS = {
    "random_13_digits": random_13_digits,
    "epoch_millis_2026": epoch_millis_2026,
    "numeric_table_row": numeric_table_row,
    "impossible_date_row": impossible_date_row,
    "tool_result_log_line": tool_result_log_line,
}

# ----------------------------- card positives/negatives ----------------------

_BINS = ["4", "51", "52", "53", "54", "55", "34", "37", "6011", "65"]


def _luhn_complete(prefix15: str) -> str:
    def luhn_sum(s: str) -> int:
        total = 0
        for i, ch in enumerate(reversed(s)):
            d = int(ch)
            if i % 2 == 1:
                d *= 2
                if d > 9:
                    d -= 9
            total += d
        return total
    for c in "0123456789":
        if luhn_sum(prefix15 + c) % 10 == 0:
            return prefix15 + c
    raise RuntimeError


def card_positive(rng: random.Random) -> str:
    bin_ = rng.choice(_BINS)
    body = bin_ + "".join(rng.choice("0123456789") for _ in range(15 - len(bin_)))
    digits = _luhn_complete(body)
    sep = rng.choice([" ", "-", ""])
    return sep.join(digits[i:i + 4] for i in range(0, 16, 4))


def years_row(rng: random.Random) -> str:
    y = rng.randint(1990, 2026)
    return " ".join(str(y + i) for i in range(4))


def ports_row(rng: random.Random) -> str:
    return " ".join(str(rng.choice([80, 443, 3000, 5432, 8080, 8443, 9090, 1883, 4000, 6379, 5000, 2222])) for _ in range(4))


def amounts_row(rng: random.Random) -> str:
    return " ".join(f"{rng.randint(1000, 9999)}" for _ in range(4))


def sixteen_digit_blob(rng: random.Random) -> str:
    return "".join(rng.choice("0123456789") for _ in range(16))


CARD_NEGATIVE_GENERATORS = {
    "years_row": years_row,
    "ports_row": ports_row,
    "amounts_row": amounts_row,
    "sixteen_digit_blob": sixteen_digit_blob,
    "tool_result_log_line": tool_result_log_line,
}

# ----------------------------- context cases for the LLM comparison -----------

def order_number_sentence(rng: random.Random) -> str:
    """Looks like an ID but context says it is an order number — regex cannot know."""
    n = f"{rng.randint(100000, 999999)}-{rng.choice('1234')}{rng.randint(100000, 999999)}"
    return rng.choice([
        f"주문번호 {n} 배송 상태 확인 부탁드립니다.",
        f"Order {n} is still showing as pending in the dashboard.",
        f"송장 {n} 건은 반품 처리됐습니다.",
    ])
