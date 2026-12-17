"""Paired-case semantics, the CLI contract, and reproducible demo results."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from guardrail_evals.__main__ import main
from guardrail_evals.diff import Case, DiffError, Group, Metric, compare, read_cases
from guardrail_evals.report import render

ROOT = Path(__file__).resolve().parents[1]
ROW = {"id": "one", "group": "demo", "text": "private-example", "expected": True}


def _saved_report(index):
    html = (ROOT / "docs/index.html").read_text(encoding="utf-8")
    raw = html.split('<script id="reports" type="application/json">', 1)[1].split("</script>", 1)[0]
    return json.loads(raw)[index]


def test_equal_rates_do_not_hide_changed_ids():
    cases = [Case(label, "a", label, True) for label in ("old", "new", "neither")]
    report = compare(cases, lambda t: t == "old", lambda t: t == "new")
    assert report.new.ids == ["old"]
    assert report.fixed.ids == ["new"]
    assert report.persistent.ids == ["neither"]
    assert report.total == 3
    assert not report.failed()
    assert report.failed(strict=True)
    assert "FAIL" in render(report, strict=True)
    assert "N/A" in render(report)
    assert report.groups["a"].recall == Metric(3, 1, 1)


def test_group_regression_cannot_be_offset_by_another_group():
    cases = [Case("x", "a", "a", False), Case("y", "b", "b", False)]
    report = compare(cases, lambda t: [t] if t == "a" else [], lambda t: t == "b")
    assert report.failed()
    assert report.groups["b"].worse
    assert not report.groups["a"].worse
    assert report.groups["b"].recall.total == 0
    assert report.new.ids == ["y"]


def test_small_changes_are_judged_before_rounding():
    assert Group(false_positives=Metric(100_000, 0, 1)).worse
    assert Group(recall=Metric(100_000, 100_000, 99_999)).worse


def test_max_ids_limits_examples_only():
    cases = (Case(str(i), "test", "private-example", False) for i in range(10))
    report = compare(cases, lambda _: False, lambda _: True, max_ids=2)
    assert report.new.ids == ["0", "1"]
    assert report.new.count == 10
    assert "(+8 more)" in render(report, "markdown")
    for fmt in ("text", "markdown", "json"):
        assert "private-example" not in render(report, fmt)


@pytest.mark.parametrize(
    "content",
    [
        "{",
        "[]",
        "null",
        "{}",
        '{"id":"one","id":"two","text":"x","group":"g","expected":true}',
        json.dumps({**ROW, "expected": 1}),
        json.dumps({**ROW, "expected": "false"}),
        json.dumps({**ROW, "text": None}),
        json.dumps({**ROW, "id": ""}),
        json.dumps({**ROW, "group": "unsafe|label"}),
        json.dumps({**ROW, "extra": ""}),
        json.dumps(ROW) + "\n" + json.dumps(ROW),
    ],
)
def test_bad_input_is_rejected(tmp_path, content):
    source = tmp_path / "data.jsonl"
    source.write_text(content, encoding="utf-8")
    with pytest.raises(DiffError, match="line") as exc:
        list(read_cases(source))
    assert ROW["text"] not in str(exc.value)


def test_utf8_bom_and_blank_lines(tmp_path):
    source = tmp_path / "data.jsonl"
    row = {**ROW, "group": "주문"}
    source.write_text("\n" + json.dumps(row, ensure_ascii=False) + "\n", encoding="utf-8-sig")
    assert list(read_cases(source)) == [Case(**row)]


def _args(source):
    return [
        "diff",
        "--before",
        "examples.rules:old",
        "--after",
        "examples.rules:new",
        "--cases",
        str(source),
    ]


@pytest.mark.parametrize("data", [None, b"", b" \n", b"\xff"])
def test_unusable_file_returns_two(tmp_path, capsys, data):
    source = tmp_path / "data.jsonl"
    if data is not None:
        source.write_bytes(data)
    assert main(_args(source)) == 2
    captured = capsys.readouterr()
    assert not captured.out
    assert "RedactDiff" in captured.err


@pytest.mark.parametrize(
    "body",
    [
        "raise ValueError(text)",
        "raise SystemExit(0)",
        "return 'no'",
        "return None",
    ],
)
def test_faulty_detector_does_not_echo_input(tmp_path, monkeypatch, capsys, body):
    source = tmp_path / "data.jsonl"
    source.write_text(json.dumps(ROW), encoding="utf-8")
    (tmp_path / "noisy.py").write_text(
        f"def run(text):\n    print(text)\n    {body}\n", encoding="utf-8"
    )
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.delitem(sys.modules, "noisy", raising=False)
    args = _args(source)
    args[4] = "noisy:run"
    assert main(args) == 2
    captured = capsys.readouterr()
    assert not captured.out
    assert "after detector" in captured.err
    assert ROW["text"] not in captured.err


@pytest.mark.parametrize(
    "spec", ["no_colon", "missing_module_xyz:run", "sys:version", "sys:missing"]
)
def test_bad_detector_reference(spec):
    args = _args(ROOT / "examples/cases.jsonl")
    args[2] = spec
    assert main(args) == 2


@pytest.mark.parametrize(
    "options",
    [
        [],
        ["--demo", "rrn", "--cases", "other"],
        ["--demo", "card", "--max-ids", "-1"],
    ],
)
def test_usage_errors(options):
    with pytest.raises(SystemExit) as exc:
        main(["diff", *options])
    assert exc.value.code == 2


def test_custom_example_markdown(capsys):
    assert main([*_args(ROOT / "examples/cases.jsonl"), "--format", "markdown"]) == 0
    output = capsys.readouterr().out
    assert "## RedactDiff | PASS | 5 cases" in output
    assert "66.67% -> 0.00%" in output
    assert "date-01" in output
    assert "TKT-" not in output


def test_custom_example_matches_offline_demo(capsys):
    assert main([*_args(ROOT / "examples/cases.jsonl"), "--format", "json"]) == 0
    assert json.loads(capsys.readouterr().out) == _saved_report(2)


def test_strict_gate_and_id_suppression(tmp_path, capsys):
    source = tmp_path / "swap.jsonl"
    rows = [
        {**ROW, "text": "123456"},
        {**ROW, "id": "two", "text": "TKT-654321"},
    ]
    source.write_text("\n".join(map(json.dumps, rows)), encoding="utf-8")
    assert main([*_args(source), "--strict", "--max-ids", "0", "--format", "json"]) == 1
    result = json.loads(capsys.readouterr().out)
    assert result["new"] == {"count": 1, "ids": []}


@pytest.mark.parametrize(
    "demo,code,versions",
    [
        ("card", 0, ("card_v1", "card_v2")),
        ("rrn", 1, ("rrn_v2", "rrn_v3")),
    ],
)
def test_demo_matches_published_corpora(demo, code, versions):
    run = subprocess.run(
        [sys.executable, "-m", "guardrail_evals", "diff", "--demo", demo, "--format", "json"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert run.returncode == code, run.stderr
    report = json.loads(run.stdout)
    assert report == _saved_report(0 if demo == "card" else 1)
    published = json.loads((ROOT / "results/measure.json").read_text(encoding="utf-8"))
    assert report["status"] == ("FAIL" if code else "PASS")
    for side, version in zip(("before", "after"), versions):
        observed = {}
        for group, rates in report["groups"].items():
            for metric, prefix in (("false_positives", "fp_"), ("recall", "recall_")):
                counts = rates[metric]
                if counts["total"]:
                    assert counts["total"] == published["n"]
                    observed[prefix + group] = round(100 * counts[side] / counts["total"], 2)
        assert observed == published[demo][version]
