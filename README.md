# pii-guardrail-evals

Reproducible measurements behind three decisions I made while running an inline
PII/secret guardrail in front of an enterprise LLM gateway. Everything here is
synthetic and self-contained — no production code, no real data — but the numbers
match what I measured on the real system to within the noise of the generator.

The question a guardrail owner actually has to answer is not *"does it detect?"*
It is **"how much legitimate work does it silently break?"** A false positive on an
inline guardrail returns HTTP 200 with mangled text; nobody files a ticket for that.

```
pip install -e .            # or just: pip install pytest
python -m guardrail_evals.measure --n 20000     # detector false-positive / recall table
python -m pytest -q                              # 22 tests
python -m guardrail_evals.mutate                 # prove the tests catch both failure directions
python -m guardrail_evals.llm_compare --model gpt-4o-mini --mode zero_shot       # needs OPENAI_API_KEY
python -m guardrail_evals.llm_compare --model gpt-4.1-mini --mode few_shot_json
```

## Relationship to the production suite

This repo is a **reduced, self-contained reproduction** of the guardrail's own test
suite (56 tests) that runs against the real implementation inside the gateway. That
suite answers *"does the pipeline work?"* — masking across request, response and
streaming; the hook's handling of the message array; the Anthropic `/v1/messages`
path. It cannot answer *"how often is the detector wrong?"*, because a few dozen
hand-picked fixtures do not give you a rate.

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

Three variants, same positives, three work-shaped negative corpora (20,000 rows each):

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
RRN-shaped digits whose date does not exist.

A real check needs three things: month lengths, leap years, and **the century** —
the year is only two digits, so the 7th digit decides it (1,2 → 1900s, 3,4 → 2000s).
1900 was not a leap year and 2000 was, so `000229-1xxxxxx` is not a date while
`000229-3xxxxxx` is. Same six digits, different answer.

Tightening a detector is where recall quietly dies, so
`test_rrn_v2_keeps_full_recall_on_synthetic_positives` asserts the other direction,
and `mutate.py`-style reversal confirms the new tests fail when the calendar logic
is removed (3 failures), when only the leap-year branch goes (2), and when the
century is hard-coded (1).

**Decision: v2, not v3.** v3 has the best false-positive rate, but since 2020-10-13
the last six digits of new IDs are randomised, so the check digit only holds by
chance (≈10 %). A false block is an error the user can see and fix; a leaked ID is
not. I chose the reversible error. `tests/test_detectors.py::test_rrn_v3_recall_collapses_on_post_2020_issues`
pins this so nobody "optimises" it back.

## 2. Card-number detector — change the acceptance criterion, don't loosen it

| detector | years row | ports row | amounts row | 16-digit blob | recall on valid cards |
|---|---|---|---|---|---|
| v1 any 16 digits | 100 % | 48.55 % | 100 % | 100 % | 100 % |
| v2 BIN prefix + one separator + Luhn | 0.00 % | 0.95 % | 1.94 % | 1.83 % | 100 % |

The acceptance criterion moved from *"mask anything that looks like 16 digits"* to
*"mask valid card formats (BIN + Luhn)"*. That is not a weaker rule; it is the removal
of a behaviour that was corrupting log tables and price lists on the way to the model.

## 3. Secrets in conversation history — block only what the user can fix

The incident: a developer pasted a build log containing an API key. The hook
scanned the whole message array, the client re-sends the whole history every turn,
so **every later message in that conversation was rejected**, including ones with
no secret in them. The error said "remove the content and retry" — there was nothing
the user could remove.

Fix (`history_guard.py`): secrets in the **newest user message** → 400 (the user can
edit it). Secrets anywhere **earlier** → redacted in place, request continues; nothing
leaves for the provider either way.

Why it wasn't caught: all seven existing tests exercised the pure function
`detect_secrets(text)`. None exercised the hook's handling of the array. So the array
logic is now a pure function (`process_messages`) with its own tests, and
`mutate.py` breaks the implementation in both directions to show the tests notice:

```
mutant [scan_everything (the original bug)] : CAUGHT — 4 tests failed
mutant [no_redaction (secrets would leak)]   : CAUGHT — 3 tests failed
```

A suite that catches only "too weak" lets the next person re-introduce "too strict".

## 4. Regex vs LLM grader — same rows, measured, not assumed

Six categories × 150 rows = 900. Regex baseline is v2 above. The LLM run needs a key.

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
| latency per request | µs | +0.645 s |

Both find every real ID and card. The difference is entirely in what they do to text
that merely *looks* like one: a zero-shot grader calls 87 % of plain numeric table
rows personal data, and half of 2026 epoch-millisecond timestamps. Those are the rows
an inline guardrail would silently mangle on the way to the model.

**Decision: regex inline, LLM as batch post-audit.** The LLM wins exactly where context
matters (an order number that *looks* like an ID) and loses where shape is everything.
Putting it inline adds half the call's latency and a non-deterministic security
control that is hard to explain to an auditor; running it nightly over what regex let
through, and feeding the patterns it finds back into regex, costs nothing on the user path.

Limits I know about: the zero-shot prompt is the weakest possible LLM setup —
`--mode few_shot_json` is there to run the fair version; the negatives are synthetic
because request bodies are not logged (metadata-only logging is itself a security
requirement), so the real traffic mix is unknown.

## Layout

```
guardrail_evals/detectors.py      rrn_v1..v3, card_v1..v2, detect_secrets / redact_secrets
guardrail_evals/history_guard.py  process_messages (+ the buggy original for the mutation test)
guardrail_evals/synth.py          generators: valid IDs / cards, work-shaped negatives, context cases
guardrail_evals/measure.py        FP / recall table
guardrail_evals/mutate.py         two-direction mutation check
guardrail_evals/llm_compare.py    regex vs LLM on identical rows
tests/                            18 tests
results/                          JSON outputs
```

MIT. Numbers in this README come from `results/measure.json` (seed 1) and my own
LLM runs; re-run and they should land within ±0.3 pp.
