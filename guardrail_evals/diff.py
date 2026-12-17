"""Compare binary detectors on paired cases. Reports retain labels, never case text."""

from __future__ import annotations

import json
import random
import re
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

from . import synth

Detector = Callable[[str], bool | list[str]]


class DiffError(ValueError):
    """A user-facing failure whose message can be printed without input data."""


@dataclass(frozen=True)
class Case:
    id: str
    group: str
    text: str = field(repr=False)
    expected: bool


def _unique_fields(pairs: list[tuple[str, object]]) -> dict:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("duplicate key")
    return fields


def read_cases(path: Path) -> Iterator[Case]:
    """Read UTF-8 JSON Lines. Labels also appear in terminal and Markdown reports."""
    seen = set()
    try:
        with path.open(encoding="utf-8-sig") as lines:
            for number, line in enumerate(lines, 1):
                if not line.strip():
                    continue
                try:
                    row = json.loads(line, object_pairs_hook=_unique_fields)
                except (ValueError, RecursionError):
                    raise DiffError(f"line {number}: invalid JSON") from None
                if not isinstance(row, dict) or row.keys() != {"id", "group", "text", "expected"}:
                    raise DiffError(f"line {number}: expected id, group, text, expected")
                for key in ("id", "group"):
                    if not isinstance(row[key], str) or not re.fullmatch(r"[\w.-]{1,80}", row[key]):
                        raise DiffError(f"line {number}: invalid {key} label")
                if not isinstance(row["text"], str) or not isinstance(row["expected"], bool):
                    raise DiffError(f"line {number}: text must be a string and expected a boolean")
                if row["id"] in seen:
                    raise DiffError(f"line {number}: duplicate id")
                seen.add(row["id"])
                yield Case(**row)
    except (OSError, UnicodeDecodeError):
        raise DiffError("cannot read cases file as UTF-8") from None


def demo_cases(name: str, n: int = 20_000, seed: int = 1) -> Iterator[Case]:
    """Reset the RNG per group to reproduce the original measure.py corpora."""
    if name == "card":
        negatives = synth.CARD_NEGATIVE_GENERATORS
        positives = {"valid_cards": synth.card_positive}
    elif name == "rrn":
        negatives = synth.RRN_NEGATIVE_GENERATORS
        positives = {
            "issued_before_2020_10": lambda rng: synth.rrn_positive(rng, False),
            "issued_after_2020_10": lambda rng: synth.rrn_positive(rng, True),
        }
    else:
        raise DiffError("unknown demo")
    for expected, generators in ((False, negatives), (True, positives)):
        for group, generate in generators.items():
            rng = random.Random(seed)
            for i in range(1, n + 1):
                yield Case(f"{group}-{i:05}", group, generate(rng), expected)


@dataclass
class Metric:
    total: int = 0
    before: int = 0
    after: int = 0


@dataclass
class Group:
    false_positives: Metric = field(default_factory=Metric)
    recall: Metric = field(default_factory=Metric)

    @property
    def worse(self) -> bool:
        # The denominators are identical for both detectors, even for tiny deltas.
        fp = self.false_positives
        return fp.after > fp.before or self.recall.after < self.recall.before


@dataclass
class Errors:
    count: int = 0
    ids: list[str] = field(default_factory=list)

    def record(self, case_id: str, limit: int) -> None:
        self.count += 1
        if len(self.ids) < limit:
            self.ids.append(case_id)


@dataclass
class Report:
    groups: dict[str, Group] = field(default_factory=dict)
    new: Errors = field(default_factory=Errors)
    fixed: Errors = field(default_factory=Errors)
    persistent: Errors = field(default_factory=Errors)

    @property
    def total(self) -> int:
        return sum(g.false_positives.total + g.recall.total for g in self.groups.values())

    def failed(self, strict: bool = False) -> bool:
        return (strict and self.new.count > 0) or any(g.worse for g in self.groups.values())


def _detect(fn: Detector, case: Case, side: str) -> bool:
    try:
        result = fn(case.text)
    except (Exception, SystemExit):  # noqa: BLE001 - detector exceptions can contain case text
        raise DiffError(f"{side} detector failed on case {case.id}") from None
    if not isinstance(result, (bool, list)):
        raise DiffError(f"{side} detector must return a bool or list on case {case.id}")
    return bool(result)


def compare(
    cases: Iterable[Case], before: Detector, after: Detector, *, max_ids: int = 5
) -> Report:
    report = Report()
    for case in cases:
        old = _detect(before, case, "before")
        new = _detect(after, case, "after")
        if case.group not in report.groups:
            report.groups[case.group] = Group()
        group = report.groups[case.group]
        metric = group.recall if case.expected else group.false_positives
        metric.total += 1
        metric.before += old
        metric.after += new
        if old != new:
            errors = report.fixed if new == case.expected else report.new
            errors.record(case.id, max_ids)
        elif new != case.expected:
            report.persistent.record(case.id, max_ids)
    if not report.groups:
        raise DiffError("no test cases found")
    return report
