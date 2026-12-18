"""Check the first-run command and its expected failure without logging input text."""

import subprocess
import sys
from pathlib import Path

from examples import ticket_walkthrough


def test_walkthrough_from_checkout():
    run = subprocess.run(
        [sys.executable, "-m", "examples.ticket_walkthrough"],
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        text=True,
        check=True,
    )
    assert [line.split() for line in run.stdout.splitlines()[1:4]] == [
        ["cases.jsonl", "new", "5/5", "PASS", "-"],
        ["tickets.jsonl", "new", "7/8", "FAIL", "case-3"],
        ["tickets.jsonl", "fixed", "8/8", "PASS", "-"],
    ]
    assert "intentional" in run.stdout
    assert "452891" not in run.stdout


def test_walkthrough_does_not_claim_success_when_the_fix_fails(monkeypatch, capsys):
    monkeypatch.setattr(ticket_walkthrough.rules, "fixed", ticket_walkthrough.rules.new)
    assert ticket_walkthrough.main() == 1
    assert "Unexpected result" in capsys.readouterr().out
