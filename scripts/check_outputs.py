"""Run only the action's own code, with a data-only path inside GITHUB_WORKSPACE."""
import contextlib
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from guardrail_evals.leaks import run


def main():
    try:
        workspace = Path(os.environ["GITHUB_WORKSPACE"]).resolve(strict=True)
        relative = Path(os.environ["REDACTDIFF_CASES"])
        path = (workspace / relative).resolve(strict=True)
        if relative.is_absolute() or not path.is_relative_to(workspace):
            raise ValueError
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as file:
            with contextlib.redirect_stdout(file):
                code = run(path, "markdown")
    except (KeyError, OSError, RuntimeError, ValueError):
        code = 2
    print(("RedactDiff passed.", "Potential AI output leak. Review the job summary.",
           "Invalid AI output fixture or action configuration.")[code])
    return code


if __name__ == "__main__":
    sys.exit(main())
