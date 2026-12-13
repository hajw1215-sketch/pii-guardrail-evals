"""Mutation check: prove the history-guard tests fail when the implementation is
broken in *either* direction.

    python -m guardrail_evals.mutate

A test suite that only catches "too weak" (secrets leak) but not "too strict"
(over-blocking) will let the next person re-introduce the availability bug.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "guardrail_evals" / "history_guard.py"

MUTANTS = {
    "scan_everything (the original bug: history blocks too)": (
        "def process_messages(messages",
        "def _process_messages_real(messages",
        "\n\ndef process_messages(messages):\n    return process_messages_scan_everything(messages)\n",
    ),
    "no_redaction (history secrets leave for the provider)": (
        "                clean = redact_secrets(text)",
        "                clean = text",
        "",
    ),
}


def run_tests() -> tuple[int, str]:
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "tests/test_history_guard.py"], cwd=ROOT, capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


def main() -> None:
    original = TARGET.read_text(encoding="utf-8")
    rc, out = run_tests()
    print(f"baseline: {'PASS' if rc == 0 else 'FAIL'}")
    assert rc == 0, out
    try:
        for name, (old, new, append) in MUTANTS.items():
            assert old in original, old
            TARGET.write_text(original.replace(old, new) + append, encoding="utf-8")
            rc, out = run_tests()
            failed = [l for l in out.splitlines() if l.startswith("FAILED")]
            print(f"mutant [{name}]: {'CAUGHT' if rc != 0 else 'NOT CAUGHT'} - {len(failed)} test(s) failed")
            for l in failed:
                print("   ", l.split("::")[-1].split(" - ")[0])
    finally:
        TARGET.write_text(original, encoding="utf-8")
    rc, _ = run_tests()
    print(f"restored: {'PASS' if rc == 0 else 'FAIL'}")


if __name__ == "__main__":
    main()
