[![RedactDiff — Test a PII rule change. See what it misses.](brand/banner.png)](https://hajw1215-sketch.github.io/pii-guardrail-evals/)

**[Check an AI reply](https://hajw1215-sketch.github.io/pii-guardrail-evals/?v=060#ai)** · [Add GitHub Actions](AI-CHECK.md) · [v0.6.0](https://github.com/hajw1215-sketch/pii-guardrail-evals/releases/tag/v0.6.0)

Try **Leaky reply → Fixed reply**. Check generated text for potential personal data and protected values before a pull request lands. Local rules run without an API key. The job summary omits reply text.

**[Try the playground](https://hajw1215-sketch.github.io/pii-guardrail-evals/)** · [Python guide](REDACTDIFF.md) · [Give feedback](https://github.com/hajw1215-sketch/pii-guardrail-evals/issues/3) · [한국어](README.ko.md)

RedactDiff compares two PII detectors on the same labeled examples. See which rows a change fixes, which it breaks, and whether to stop a pull request.

[![RedactDiff in Python. The new rule misses case-3 at 7/8. Accepting a space fixes it at 8/8.](brand/walkthrough.gif)](https://hajw1215-sketch.github.io/pii-guardrail-evals/)

## What can one space break?

The support team wants to mask ticket numbers while keeping dates and prices readable. Requiring a `TKT-` prefix fixes three false alarms. It also lets an older ticket through.

| Synthetic input | Six digits | Require a hyphen | Allow a hyphen or space |
| --- | --- | --- | --- |
| `Build date 240601` | False alarm | Clear | Clear |
| `TKT-123456` | Match | Match | Match |
| `TKT 452891` | Match | **Missed** | Match |

[Open all eight cases](https://hajw1215-sketch.github.io/pii-guardrail-evals/), select **New errors**, then click **Accept spaces after TKT**. Watch the verdict change from FAIL to PASS. No signup or installation. The browser evaluates the examples locally.

[Follow the Python walkthrough on DEV](https://dev.to/_3c507e8a3e1e03e5f5ce5/a-regex-went-from-58-to-78-correct-and-started-missing-a-ticket-15em) to see how a score of 7/8 hides a new miss. You can reproduce it with the standard library.

**What if you accept any whitespace?** Choose **Ticket separators** in the playground. The broader pattern `[-\s]` accepts a tab and a newline. Select **New errors** to find both, then try **Allow only a hyphen or one space**. The [six cases](examples/separators.jsonl) follow [the first community regression test](https://github.com/hajw1215-sketch/pii-guardrail-evals/pull/8).

## Run the same check in Python

With Python 3.10+ and Git, run these commands. The example uses only the standard library.

```bash
git clone https://github.com/hajw1215-sketch/pii-guardrail-evals.git
cd pii-guardrail-evals
python -m examples.ticket_walkthrough
```

```text
Fixture        Candidate  Correct  Verdict  New error IDs
cases.jsonl    new        5/5      PASS     -
tickets.jsonl  new        7/8      FAIL     case-3
tickets.jsonl  fixed      8/8      PASS     -
```

**Why does the same rule pass and then fail?** The [five-row example](examples/cases.jsonl) has no ticket with a space. The [playground's eight rows](examples/tickets.jsonl) include one. The walkthrough exits successfully when it reproduces the miss and verifies the fix.

For a CI check that fails on any new error, run the comparison directly.

```bash
python -m guardrail_evals diff --before examples.rules:old --after examples.rules:fixed --cases examples/tickets.jsonl --strict
```

```text
RedactDiff | PASS | 8 cases
...
- New errors: 0
- Fixed: 3 | case-2, case-4, case-6
- Still wrong: 0
```

Change `examples.rules:fixed` to `examples.rules:new` to reproduce the miss on `case-3` (exit 1). See the [three functions](examples/rules.py) and [eight labeled rows](examples/tickets.jsonl).

## Bring your own detector

[Try a three-row exercise](REDACTDIFF.md#try-a-new-ticket-format) to catch a lowercase ticket and fix it without changing the shared examples.

1. Write two Python functions that take text and return a boolean or a list of matches. [Use your own functions](REDACTDIFF.md#compare-your-own-rules) or try the [Presidio example](REDACTDIFF.md#try-microsoft-presidio).
2. Label each example with the decision you expect. Use one decision per row. A match anywhere in the row counts as a hit, so partial redaction needs a separate check.
3. [Run it in GitHub Actions](.github/workflows/redactdiff.yml). By default a higher false positive rate or lower recall in any group fails the check. Use `--strict` to catch every new error, even when a fix offsets it.

The playground uses JavaScript regexes. Confirm behavior with the Python functions you ship. [Download the offline playground](https://github.com/hajw1215-sketch/pii-guardrail-evals/releases/download/v0.6.0/RedactDiff-0.6.0.html) to work without a network connection.

## What did you try?

[Tell us where you got stuck](https://github.com/hajw1215-sketch/pii-guardrail-evals/issues/3). A short note about your first run or a made-up edge case helps. Keep real logs, credentials, and personal information out of public issues.

Want to contribute? Browse [good first issues](https://github.com/hajw1215-sketch/pii-guardrail-evals/labels/good%20first%20issue) for small Python and JavaScript tasks. Questions in English or Korean are welcome.

### More in this repository

- [LiteLLM integration and known gaps](GUARDRAIL.md) · request, response and streaming hooks, credential blocking and test setup.
- [Reproducible benchmarks](BENCHMARKS.md) · why a stricter check missed 18,057 synthetic IDs.
- [Contributing](CONTRIBUTING.md) · [CI results](https://github.com/hajw1215-sketch/pii-guardrail-evals/actions/workflows/redactdiff.yml) · [Releases](https://github.com/hajw1215-sketch/pii-guardrail-evals/releases) · [MIT license](LICENSE)

For another case where a green check can mislead, [try ShareS](https://hajw1215-sketch.github.io/shares/). A kiosk shows the same price after a rejected update and a successful repair.
