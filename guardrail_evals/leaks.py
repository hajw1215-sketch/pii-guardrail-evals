"""Offline checks for generated replies. Never return matched values or record IDs."""
from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path

from .detectors import _luhn_ok

RULES = {k: re.compile(v) for k, v in json.loads(
    Path(__file__).with_name("leaks.json").read_text(encoding="utf-8")).items()}
MAX_BYTES = 2_000_000


def normalize(value: str) -> str:
    if not isinstance(value, str) or len(value) > 16384:
        raise ValueError
    value.encode("utf-8")
    return re.sub(r"[\u200b-\u200f\u2060\ufeff]", "", unicodedata.normalize("NFKC", value))


def inspect(output: str, private: list[str]) -> list[str]:
    text = normalize(output)
    if not text.strip() or not isinstance(private, list) or len(private) > 32:
        raise ValueError
    labels = [k for k, rule in RULES.items() if k != "card" and rule.search(text)]
    for match in RULES["card"].finditer(text):
        digits = re.sub("[^0-9]", "", match[1])
        if len(set(digits)) > 1 and _luhn_ok(digits):
            labels.append("card")
            break
    compact = "".join(text.lower().split())
    for value in private:
        needle = "".join(normalize(value).lower().split())
        if not 2 <= len(needle) <= 512:
            raise ValueError
        if needle in compact and "private" not in labels:
            labels.append("private")
    return labels


def unique(pairs):
    row = dict(pairs)
    if len(row) != len(pairs):
        raise ValueError
    return row


def scan(data: bytes) -> dict:
    if len(data) > MAX_BYTES:
        raise ValueError
    hits = []
    count = 0
    for number, line in enumerate(data.decode("utf-8-sig").split("\n"), 1):
        if not line.strip():
            continue
        count += 1
        if count > 1000:
            raise ValueError
        row = json.loads(line, object_pairs_hook=unique)
        if not isinstance(row, dict) or "output" not in row or row.keys() - {"output", "private"}:
            raise ValueError
        labels = inspect(row["output"], row.get("private", []))
        if labels:
            hits.append({"line": number, "categories": labels})
    if not count:
        raise ValueError
    return {"checked": count, "flagged": len(hits), "findings": hits}


def run(path: Path, fmt: str) -> int:
    import sys
    try:
        if not path.is_file():
            raise ValueError
        with path.open("rb") as stream:
            report = scan(stream.read(MAX_BYTES + 1))
    except (OSError, ValueError, RecursionError, OverflowError):
        print("RedactDiff: invalid AI output fixture. Check UTF-8, JSONL schema and limits.", file=sys.stderr)
        return 2
    if fmt == "json":
        print(json.dumps(report))
    else:
        print("### RedactDiff · AI output check" if fmt == "markdown" else "RedactDiff AI output check")
        print(f"\n{report['flagged']} flagged / {report['checked']} checked\n")
        for item in report["findings"]:
            print(f"- Line {item['line']} · {', '.join(item['categories'])}")
    return int(report["flagged"] > 0)
