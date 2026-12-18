"""Run the guide and playground ticket examples with the same strict policy."""

from pathlib import Path

from guardrail_evals.diff import compare, read_cases

from . import rules


def main() -> int:
    root = Path(__file__).parent
    print("Fixture        Candidate  Correct  Verdict  New error IDs")
    steps = [
        ("cases.jsonl", rules.new, []),
        ("tickets.jsonl", rules.new, ["case-3"]),
        ("tickets.jsonl", rules.fixed, []),
    ]
    expected = True
    for filename, candidate, expected_ids in steps:
        report = compare(read_cases(root / filename), rules.old, candidate)
        correct = report.total - report.new.count - report.persistent.count
        score = f"{correct}/{report.total}"
        failed = report.failed(strict=True)
        verdict = "FAIL" if failed else "PASS"
        ids = ", ".join(report.new.ids) or "-"
        print(f"{filename:<14} {candidate.__name__:<10} {score:<8} {verdict:<8} {ids}")
        if (
            failed != bool(expected_ids)
            or report.new.ids != expected_ids
            or correct != report.total - len(expected_ids)
        ):
            expected = False

    if not expected:
        print("Unexpected result. Check examples/rules.py and the two example files.")
        return 1
    print("\nThe five rows omit the legacy format. The eight include it as case-3.")
    print("The middle FAIL is intentional. The fixed rule accepts a space or hyphen.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
