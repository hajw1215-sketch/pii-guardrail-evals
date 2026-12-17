"""Refresh the embedded data in the offline demo with python -m examples.build_demo."""
from __future__ import annotations

import json
from pathlib import Path

from guardrail_evals import detectors
from guardrail_evals.diff import compare, demo_cases, read_cases
from guardrail_evals.report import render

from . import rules

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    reports = [
        compare(demo_cases("card"), detectors.card_v1, detectors.card_v2),
        compare(demo_cases("rrn"), detectors.rrn_v2, detectors.rrn_v3),
        compare(read_cases(ROOT / "examples/cases.jsonl"), rules.old, rules.new),
    ]
    data = [json.loads(render(report, "json")) for report in reports]
    page = ROOT / "docs/index.html"
    start, end = '<script id="reports" type="application/json">', "</script>"
    head, rest = page.read_text(encoding="utf-8").split(start, 1)
    _, tail = rest.split(end, 1)
    encoded = json.dumps(data, separators=(",", ":")).replace("<", r"\u003c")
    page.write_text(head + start + encoded + end + tail, encoding="utf-8")


if __name__ == "__main__":
    main()
