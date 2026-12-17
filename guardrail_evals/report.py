"""Format a RedactDiff report without re-running the detectors."""

from __future__ import annotations

import json
from dataclasses import asdict

from .diff import Metric, Report


def _rate(hits: int, total: int) -> str:
    return f"{100 * hits / total:.2f}%" if total else "N/A"


def _change(metric: Metric) -> str:
    if not metric.total:
        return "N/A"
    return f"{_rate(metric.before, metric.total)} -> {_rate(metric.after, metric.total)}"


def render(report: Report, fmt: str = "text", *, strict: bool = False) -> str:
    status = "FAIL" if report.failed(strict) else "PASS"
    policy = "any new error" if strict else "worse group rates"
    if fmt == "json":
        return json.dumps(
            {"status": status, "fail_on": policy, "total": report.total, **asdict(report)}, indent=2
        )

    md = fmt == "markdown"
    heading = f"RedactDiff | {status} | {report.total:,} cases"
    lines = [
        ("## " if md else "") + heading,
        "",
        f"Fail on {policy}. Rates show before -> after.",
        "",
    ]
    rows = [("Group", "Neg.", "False positive rate", "Pos.", "Recall", "Rates")]
    for label, group in report.groups.items():
        fp, rec = group.false_positives, group.recall
        rows.append(
            (
                f"`{label}`" if md else label,
                str(fp.total),
                _change(fp),
                str(rec.total),
                _change(rec),
                "WORSE" if group.worse else "OK",
            )
        )
    if md:
        lines.append("| " + " | ".join(rows[0]) + " |")
        lines.append("| --- | ---: | --- | ---: | --- | --- |")
        lines.extend("| " + " | ".join(row) + " |" for row in rows[1:])
    else:
        widths = [max(map(len, column)) for column in zip(*rows)]
        for row in rows:
            lines.append("  ".join(value.ljust(w) for value, w in zip(row, widths)).rstrip())
    lines.append("")
    for label, errors in (
        ("New errors", report.new),
        ("Fixed", report.fixed),
        ("Still wrong", report.persistent),
    ):
        detail = ""
        if errors.ids:
            ids = ", ".join(f"`{i}`" if md else i for i in errors.ids)
            hidden = errors.count - len(errors.ids)
            detail = " | " + ids + (f" (+{hidden:,} more)" if hidden else "")
        lines.append(f"- {label}: {errors.count:,}{detail}")
    return "\n".join(lines)
