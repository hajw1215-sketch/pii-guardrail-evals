# RedactDiff benchmark notes

[Back to RedactDiff](README.md)

Reproducible measurements behind four decisions I made while running an inline
PII/secret guardrail in front of an internal LLM gateway. Everything here is
synthetic and self-contained — no production code, no real data — but the
detectors and the decisions are the ones that shipped.

The question a guardrail owner actually has to answer is not *"does it detect?"*
It is **"how much legitimate work does it silently break?"** A false positive on
an inline guardrail returns HTTP 200 with mangled text. Nobody files a ticket for
that, which is exactly why it has to be measured instead of assumed.

| what I measured | result | decision |
|---|---|---|
| Shape-only Korean ID regex, on work-shaped text | **39.8 % – 44.6 %** false positives | add a real calendar check |
| Two range checks (`month 1-12, day 1-31`) as the "date" check | **100 %** false positives on dates that don't exist | a calendar, not two ranges |
| Adding the legacy check digit on top | FP 1.55 % → 0.20 %, but recall on IDs issued since 2020-10 falls to **9.7 %** | **rejected** — keep the reversible error |
| "Mask any 16 digits" for card numbers | **100 %** false positives on year and amount columns | BIN prefix + Luhn; recall stays 100 % |
| Scanning the whole message array for secrets | one pasted log **permanently bricked** the conversation | block the newest message, redact history |
| A zero-shot LLM grader instead of regex | **87.3 %** false positives on numeric table rows | regex inline, LLM as nightly audit |

Run the original experiments from the repository root. The optional LLM run uses a paid API.

```
python -m pip install -e ".[dev]"
python -m pytest -q
python -m guardrail_evals.measure --n 20000 --seed 1  # regenerates results/measure.json byte-for-byte
python -m guardrail_evals.mutate                      # proves the tests catch both failure directions
python -m pip install -e ".[llm]"
python -m guardrail_evals.llm_compare --model gpt-4o-mini --mode zero_shot   # needs OPENAI_API_KEY
```

## Relationship to the production suite

This repo is a **reduced, self-contained reproduction** of the guardrail's own
test suite (56 tests) that runs against the real implementation inside the
gateway. That suite answers *"does the pipeline work?"* — masking across request,
response and streaming; the hook's handling of the message array; the Anthropic
`/v1/messages` path. It cannot answer *"how often is the detector wrong?"*,
because a few dozen hand-picked fixtures do not give you a rate.

So the numbers here come from a different corpus: **20,000 generated rows per
negative category, fixed seed**, instead of fixtures a person chose. Expect the
decimals to move between the two — same detector, different sample. What must not
move is the direction of each decision.

The way to know a generated corpus is honest is to check it against arithmetic
before trusting anything else it says. `rrn_v1` matches a bare 13-digit string
exactly when the 7th digit is 1–4, so the expected false-positive rate on uniform
random digits is **4/10 = 40.0 %**. Measured: **39.77 %** over 20,000 rows
(standard error √(0.4·0.6/20000) ≈ 0.35 pp, 95 % CI ±0.68 pp). Theory and
measurement agreeing is the reason to believe the rest of the table.

## 1. Korean national ID (RRN) detector — choose the reversible error

Three variants, same positives, four work-shaped negative corpora (20,000 rows each):

| detector | random 13-digit | epoch ms (2026) | `6d 7d` table row | impossible date | recall, issued < 2020-10 | recall, issued ≥ 2020-10 |
|---|---|---|---|---|---|---|
| v1 shape only (`\d{6}[- ]?[1-4]\d{6}`) | **39.77 %** | **39.67 %** | **44.55 %** | **100.00 %** | 100 % | 100 % |
| v2 + calendar-date validity | 1.55 % | 0.00 % | 1.69 % | **0.00 %** | 100 % | 100 % |
| v3 + legacy check digit | 0.20 % | 0.00 % | 0.20 % | 0.00 % | 100 % | **9.71 %** |

The `6d 7d` table row sits higher than 40 % because its second token cannot start
with 0, which raises the odds of landing in 1–4.

### The date check has to be a calendar, not two ranges

`v2` first validated the date as *"month 01–12, day 01–31"*. Two independent range
checks accept **31 February**, 31 April, and 29 February in a common year — the
`impossible date` column above is what that costs: **100 % false positives** on
RRN-shaped digits whose date does not exist. The fix is worth exactly one column
of this table, and without that column it would have looked like a no-op.

A real check needs three things: month lengths, leap years, and **the century** —
the year is only two digits, so the 7th digit decides it (1,2 → 1900s, 3,4 → 2000s).
1900 was not a leap year and 2000 was, so `000229-1xxxxxx` is not a date while
`000229-3xxxxxx` is. Same six digits, different answer.

Tightening a detector is where recall quietly dies, so
`test_rrn_v2_keeps_full_recall_on_synthetic_positives` asserts the other direction.
Reversing the fix fails 3 tests; removing only the leap-year branch fails 2;
hard-coding the century fails 1.

**Decision: v2, not v3.** v3 has the best false-positive rate, but since 2020-10-13
the last six digits of new IDs are randomised, so the check digit only holds by
chance (≈10 %). A false block is an error the user can see and fix; a leaked ID is
not. I chose the reversible error. `test_rrn_v3_recall_collapses_on_post_2020_issues`
pins this so nobody "optimises" it back.

## 2. Card-number detector — change the acceptance criterion, don't loosen it

| detector | years row | ports row | amounts row | 16-digit blob | recall on valid cards |
|---|---|---|---|---|---|
| v1 any 16 digits | 100 % | 48.55 % | 100 % | 100 % | 100 % |
| v2 BIN prefix + one separator + Luhn | 0.00 % | 0.95 % | 1.94 % | 1.83 % | 100 % |

The acceptance criterion moved from *"mask anything that looks like 16 digits"* to
*"mask valid card formats (BIN + Luhn)"*. That is not a weaker rule; it is the
removal of a behaviour that was corrupting log tables and price lists on the way to
the model — note the years and amounts columns, which were at 100 %.

## 3. Secrets in conversation history — block only what the user can fix

The incident: a developer pasted a build log containing an API key. The hook
scanned the whole message array, and the client re-sends the whole history every
turn, so **every later message in that conversation was rejected**, including ones
with no secret in them. The error said "remove the content and retry" — there was
nothing left for the user to remove. The conversation was unrecoverable.

Fix (`history_guard.py`): secrets in the **newest user message** → 400, because
that is the one the user can still edit. Secrets anywhere **earlier** → redacted in
place and the request continues. Nothing leaves for the provider either way; the
difference is only in what the user is asked to do about it.

Why it wasn't caught: all seven existing tests exercised the pure function
`detect_secrets(text)`. None exercised the hook's handling of the array — the bug
lived in untested glue between two tested pieces. So the array logic is now a pure
function (`process_messages`) with its own tests, and `mutate.py` breaks the
implementation in **both** directions to show the tests notice:

```
mutant [scan_everything (the original bug)] : CAUGHT - 4 tests failed
mutant [no_redaction (secrets would leak)]  : CAUGHT - 3 tests failed
```

A suite that catches only "too weak" lets the next person re-introduce "too strict",
which is the failure that actually happened.

## 4. Regex vs LLM grader — same rows, measured, not assumed

Six categories × 150 rows = 900. Regex baseline is v2 above.

Committed run — `results/llm_gpt-4o-mini_zero_shot.json`
(gpt-4o-mini, zero-shot, 900 rows, 0 errors, **$0.0132**, p50 **0.645 s** per request):

| category | regex v2 | LLM zero-shot |
|---|---|---|
| true RRN (recall) | 100.0 % | 100.0 % |
| true card (recall) | 100.0 % | 100.0 % |
| `6d 7d` table rows (FP) | **1.3 %** | **87.3 %** |
| epoch-millis rows (FP) | **0.0 %** | **51.3 %** |
| card-like rows (FP) | **1.3 %** | 35.3 % |
| order-number sentences (FP) | 2.7 % | **0.0 %** |
| added latency per request | µs | **+0.645 s** |

Both find every real ID and card. The difference is entirely in what they do to text
that merely *looks* like one: a zero-shot grader calls 87 % of plain numeric table
rows personal data, and half of 2026 epoch-millisecond timestamps. Those are the
rows an inline guardrail would silently mangle on the way to the model.

**Decision: regex inline, LLM as batch post-audit.** The LLM wins exactly where
context matters — an order number that *looks* like an ID is the one column where
regex is worse — and loses where shape is everything. Putting it inline adds half a
second to every call and makes a security control non-deterministic, which is hard
to explain to an auditor. Running it nightly over what regex let through, and
feeding the patterns it finds back into regex, costs nothing on the user path.

## What this does not show

- The zero-shot prompt is the **weakest possible LLM setup**. `--mode few_shot_json`
  runs the fair version; I have not committed that run, so §4 is a floor for the
  LLM, not a verdict on LLMs.
- The negatives are **synthetic**, because request bodies are not logged —
  metadata-only logging is itself a security requirement on the real system. So the
  category mix here is my model of the traffic, not the traffic.
- Recall is measured against **generated** IDs and cards. Generated positives cannot
  tell you about formats I failed to imagine.
- `results/` holds summaries only. `llm_compare --save-rows` writes per-row verdicts
  for local debugging; those rows are synthetic but well-formed national ID numbers,
  and a public repo should not ship a list of those.

## Layout

```
guardrail_evals/detectors.py      rrn_v1..v3, card_v1..v2, detect_secrets / redact_secrets
guardrail_evals/history_guard.py  process_messages (+ the buggy original, for the mutation test)
guardrail_evals/synth.py          generators: valid IDs / cards, work-shaped negatives, context cases
guardrail_evals/measure.py        FP / recall table
guardrail_evals/mutate.py         two-direction mutation check
guardrail_evals/llm_compare.py    regex vs LLM on identical rows
tests/test_detectors.py           9 tests
tests/test_history_guard.py       13 tests
results/                          committed summaries for the runs quoted above
```

## Reproducibility

`measure.py` is seeded, so `--seed 1` regenerates `results/measure.json`
byte-for-byte. Across seeds 1–5 the columns move by 0.06–1.04 pp: the wide one is
the `6d 7d` table row (43.51 %–44.55 %), the narrow ones are the already-low
post-fix rates. Treat the table as two-significant-figure, and re-derive it rather
than quoting it if you need more than that.

The LLM figures are a single run of a non-deterministic model at temperature 0 and
will not reproduce exactly.

MIT.
