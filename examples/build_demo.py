"""Refresh the embedded data in the offline demo with python -m examples.build_demo."""
from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import quote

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
    encoded = json.dumps(data, separators=(",", ":")).replace("<", r"\u003c")
    web = ROOT / "web"
    html = (web / "template.html").read_text(encoding="utf-8")
    mark = (ROOT / "brand/mark.svg").read_text(encoding="utf-8").strip()
    html = html.replace("{{icon}}", quote(mark)).replace("{{mark}}", mark)
    html = html.replace("{{privacy}}", (ROOT / "guardrail_evals/leaks.json").read_text(encoding="utf-8"))
    for name in ("leaks.html", "leaks.js", "style.css", "engine.js", "data.js", "app.js"):
        html = html.replace("{{" + name + "}}", (web / name).read_text(encoding="utf-8"))
    page.write_text(html.replace("{{reports}}", encoded), encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
