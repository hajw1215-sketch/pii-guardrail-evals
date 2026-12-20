# RedactDiff

[Live demo](https://hajw1215-sketch.github.io/pii-guardrail-evals/) · [GitHub](https://github.com/hajw1215-sketch/pii-guardrail-evals)

**See what a PII detector change misses and what it masks by mistake.**

`2023 2024 2025 2026` looks like four years. A 16-digit card rule flags the whole row.
RedactDiff runs two Python detectors against the same labeled examples and reports which cases changed.

[한국어 가이드](REDACTDIFF.ko.md) · [Original experiments](BENCHMARKS.md) · [Example workflow](.github/workflows/redactdiff.yml)

## Try the browser playground

Open the [playground](https://hajw1215-sketch.github.io/pii-guardrail-evals/) or download [the standalone page](docs/index.html) for offline use. Edit either rule, change the test inputs, or tick **Expected** for a row that should match. Each edit updates both false positives and missed matches. Filter the table to **New errors** to see why the ticket example fails. Click **Accept spaces after TKT** to recover the missed case.

- The browser runs case-sensitive JavaScript regular expressions with the Unicode flag. Enter the pattern without slashes. JavaScript and Python differ on some patterns and character classes. Recheck your actual Python detector in CI.
- **Import JSONL** accepts the four fields below. It replaces the current cases and preserves the rules. Use up to 1,000 rows, 1 MB, 4,096 UTF-16 units per input and 512 per rule. Evaluation stops after 1.5 seconds. Simplify slow patterns or reduce the sample size.
- The charts aggregate the loaded cases. Table filters only change the visible rows. The verdict checks each group. The **Benchmarks** tab displays saved Python results and charts for selected groups.
- **Export report** saves counts and non-identifying labels as JSON or Markdown. Live reports include every affected ID. Benchmark reports retain up to five per category. Text and rules stay out of the reports. The page processes examples locally and clears edits on reload.

### When a space becomes any whitespace

Select **Ticket separators** in the playground. The six synthetic tickets differ only in the separator. A hyphen and a single ordinary space are valid. Run the same example from the repository root with Python 3.10+.

```bash
python -m guardrail_evals diff --before examples.rules:fixed --after examples.rules:broad --cases examples/separators.jsonl --strict
```

Expect exit code 1. Replacing `[- ]` with `[-\s]` adds two false positives, `tab` and `newline`. Both valid tickets still match. Choose **Allow only a hyphen or one space** in the browser or change `--after` to `examples.rules:fixed` to restore the baseline and get PASS.

## Try Microsoft Presidio

From the checkout in a Python 3.11 environment, try the [optional adapter](examples/presidio_rules.py) using a [Presidio PatternRecognizer](https://microsoft.github.io/presidio/analyzer/) without an NLP model.

```bash
python -m pip install -e ".[presidio]"
python -m guardrail_evals diff --before examples.rules:old --after examples.presidio_rules:candidate --cases examples/cases.jsonl --strict
```

This Python-only example fixes two false positives on five synthetic ticket cases. It tests the custom pattern, without running Presidio's full NLP pipeline.

## Try it in a terminal

From a checkout, use Python 3.10 or newer. Both demos run offline with the standard library.

```bash
python -m guardrail_evals diff --demo card
python -m guardrail_evals diff --demo rrn
```

| Synthetic comparison | What changed | Verdict |
| --- | --- | --- |
| 16-digit card rules | False positives on rows of four years fell from 100% to 0%. Card recall stayed at 100%. | PASS · exit 0 |
| Korean ID rules | False positives on random 13-digit strings fell from 1.55% to 0.20%. Recall on IDs with randomized tails fell from 100% to 9.71%. | FAIL · exit 1 |

The second command **intentionally fails**. It catches 18,057 new misses. Open [docs/index.html](docs/index.html) locally to explore the saved reports, including group results and sample case IDs.

Each demo uses 20,000 synthetic examples per group with seed 1. These rates describe the [fixture generators](guardrail_evals/synth.py). Passing a comparison says nothing about formats missing from the data.

## Compare your own rules

If you came from the playground, run `python -m examples.ticket_walkthrough` from the repository root first. The playground uses [tickets.jsonl](examples/tickets.jsonl), which includes a ticket with a space. The five cases below cover a smaller set of formats. This is why the same candidate can fail in the playground and pass here.

Start with a [five-row fixture](examples/cases.jsonl) and [two tiny functions](examples/rules.py). Both receive the same string. The candidate requires a ticket prefix, which keeps a date and a price visible.

```bash
python -m guardrail_evals diff --before examples.rules:old --after examples.rules:new --cases examples/cases.jsonl --strict
```

```text
RedactDiff | PASS | 5 cases
...
- New errors: 0
- Fixed: 2 | date-01, price-01
- Still wrong: 0
```

1. Put your functions in an importable module. For `rules.py` in the current directory, use `--before rules:old --after rules:new`. Each synchronous function returns a boolean or a list of matches. A nonempty list counts as a hit.
2. Supply one labeled example per line in a UTF-8 JSONL file. Use exactly these four fields.

```json
{"id":"date-01","group":"support","text":"Build date 240601","expected":false}
{"id":"ticket-01","group":"support","text":"Please check TKT-123456.","expected":true}
```

3. Use a unique ID for each case. Use 1–80 letters, digits, underscores, periods or hyphens in IDs and group names. Keep both labels free of identifying information. Set `expected` to `true` when the detector should flag that row.

Each row tests one yes/no decision. A hit anywhere on a positive row counts as success, so split multiple entities into separate cases. The comparison does not check matched spans, partial masking or replacement output.

## Try a new ticket format

Suppose the support team starts accepting lowercase ticket prefixes. Can you catch those tickets without flagging an ordinary invoice number?

From the repository root, save these three synthetic lines as `cases.local.jsonl` in UTF-8. Git ignores this filename. Keep the original example files unchanged.

```jsonl
{"id":"upper","group":"desk","text":"Check TKT-123456","expected":true}
{"id":"lower","group":"desk","text":"Reopen tkt 452891","expected":true}
{"id":"invoice","group":"desk","text":"Invoice 305199","expected":false}
```

Use the same two functions as the playground's final comparison.

```bash
python -m guardrail_evals diff --before examples.rules:old --after examples.rules:fixed --cases cases.local.jsonl --strict
```

Expect **FAIL** (exit 1). The prefix check fixes `invoice` but misses `lower`. The eight original cases never asked the detector to handle lowercase.

Create `my_rules.py` next to the JSONL file. This adapter reuses the existing detector.

```python
from examples.rules import fixed


def candidate(text: str) -> bool:
    return fixed(text.upper())
```

Keep the original baseline and change only the candidate.

```bash
python -m guardrail_evals diff --before examples.rules:old --after my_rules:candidate --cases cases.local.jsonl --strict
```

Expect **PASS** (exit 0), zero new errors, one fix (`invoice`) and zero remaining errors. Try replacing `candidate` with a trusted function of your own. If the import fails, check that you are in the repository root and use `my_rules:candidate` without the `.py` suffix.

This exercise accepts mixed case too. If your format allows only all-uppercase or all-lowercase prefixes, add a negative row for `Tkt-123456` and narrow the rule. Look at **Still wrong** as well as the verdict. Both detectors flag that row, so a strict run can pass while an existing error remains. Use only synthetic text and review local files before sharing.

## Read the report

- **False positive rate** counts hits among negative cases. **Recall** counts hits among positive cases. A group with no applicable cases displays `N/A`.
- **New errors** were correct before the change. **Fixed** cases became correct. **Still wrong** cases failed both times.
- By default, any group with more false positives or fewer true positives fails the run. The comparison uses integer counts before rounding. **`--strict`** fails on any new error, even if another fix offsets it in the same group.
- Exit codes are `0` for pass, `1` for regression and `2` for invalid input or detector failure.
- Use `--format markdown` for code review or `--format json` for raw counts. Each JSON metric contains a shared denominator (`total`) and hit counts (`before`, `after`). Use `--max-ids 0` to omit sample IDs from successful report generation. The default is five per category.

## Run in GitHub Actions

The [included workflow](.github/workflows/redactdiff.yml) runs tests and writes a comparison to the job summary. Replace the example modules and fixture path with your own. Keep the comparison as the last command so a regression fails the step.

```yaml
- name: Check PII rules
  run: |
    python -m guardrail_evals diff --before examples.rules:old --after examples.rules:new --cases examples/cases.jsonl --strict --format markdown >> "$GITHUB_STEP_SUMMARY"
```

Reports omit the input text. Errors can include a case ID. Only load trusted detector modules, since they execute Python in your process and can log or transmit data independently. Use synthetic examples in public workflows.

## Develop and contribute

```bash
python -m pip install -e ".[dev]"
python -m pytest -q
python -m examples.build_demo
node --test web/engine.test.cjs
```

Edit the sources in `web/` and regenerate `docs/index.html` with the build command above. Node.js 20+ is only needed to run the JavaScript tests.

To contribute a regression case, include a made-up example, its expected decision and a short explanation. Please leave production logs and personal data out of issues and pull requests.

The [original benchmark notes](BENCHMARKS.md) include measurement commands, mutation tests and an optional paid LLM comparison. The Python package retains the original `guardrail_evals` name.

[MIT license](LICENSE)
