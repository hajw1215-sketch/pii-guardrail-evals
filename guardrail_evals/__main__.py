"""Run with python -m guardrail_evals diff --help."""

from __future__ import annotations

import argparse
import os
import sys
from contextlib import redirect_stderr, redirect_stdout
from importlib import import_module
from pathlib import Path

from . import detectors
from .diff import Detector, DiffError, compare, demo_cases, read_cases
from .report import render


def _load(spec: str, side: str) -> Detector:
    module, sep, name = spec.partition(":")
    if not sep or not name.isidentifier() or not all(p.isidentifier() for p in module.split(".")):
        raise DiffError(f"{side}: use module:function")
    try:
        fn = getattr(import_module(module), name)
    except (Exception, SystemExit):  # noqa: BLE001 - plugins can include raw input in errors
        raise DiffError(f"{side}: cannot import detector, check module and function name") from None
    if not callable(fn):
        raise DiffError(f"{side}: detector must be callable")
    return fn


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m guardrail_evals", description="RedactDiff")
    commands = parser.add_subparsers(required=True, dest="command")
    diff = commands.add_parser(
        "diff", help="compare two PII detectors on labeled cases", allow_abbrev=False
    )
    diff.add_argument("--demo", choices=["card", "rrn"], help="run a built-in synthetic comparison")
    diff.add_argument("--before", metavar="MODULE:FUNCTION", help="trusted baseline detector")
    diff.add_argument("--after", metavar="MODULE:FUNCTION", help="trusted candidate detector")
    diff.add_argument("--cases", type=Path, help="UTF-8 JSONL fixture file")
    diff.add_argument("--format", choices=["text", "markdown", "json"], default="text")
    diff.add_argument(
        "--max-ids", type=int, default=5, help="examples per error category (default 5)"
    )
    diff.add_argument("--strict", action="store_true", help="fail on any newly incorrect case")
    scan = commands.add_parser("scan", help="check AI output JSONL for possible leaks", allow_abbrev=False)
    scan.add_argument("--cases", type=Path, required=True)
    scan.add_argument("--format", choices=["text", "markdown", "json"], default="text")
    args = parser.parse_args(argv)
    if args.command == "scan":
        from .leaks import run
        return run(args.cases, args.format)
    custom = (args.before, args.after, args.cases)
    if args.demo and any(v is not None for v in custom):
        diff.error("use --demo alone or supply --before, --after and --cases together")
    if not args.demo and not all(custom):
        diff.error("supply --demo or all of --before, --after and --cases")
    if args.max_ids < 0:
        diff.error("--max-ids must be nonnegative")

    try:
        # Keep ordinary print calls from imported detectors out of CI logs and JSON.
        with (
            open(os.devnull, "w", encoding="utf-8") as sink,
            redirect_stdout(sink),
            redirect_stderr(sink),
        ):
            if args.demo:
                before, after = {
                    "card": (detectors.card_v1, detectors.card_v2),
                    "rrn": (detectors.rrn_v2, detectors.rrn_v3),
                }[args.demo]
                cases = demo_cases(args.demo)
            else:
                before = _load(args.before, "before")
                after = _load(args.after, "after")
                cases = read_cases(args.cases)
            report = compare(cases, before, after, max_ids=args.max_ids)
    except DiffError as exc:
        print(f"RedactDiff: {exc}", file=sys.stderr)
        return 2
    print(render(report, args.format, strict=args.strict))
    return int(report.failed(args.strict))


if __name__ == "__main__":
    sys.exit(main())
