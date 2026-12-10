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
python -m pytest -q                              # 18 tests
python -m guardrail_evals.mutate                 # prove the tests catch both failure directions
python -m guardrail_evals.llm_compare --model gpt-4o-mini --mode zero_shot       # needs OPENAI_API_KEY
python -m guardrail_evals.llm_compare --model gpt-4.1-mini --mode few_shot_json
```

## 1. Korean national ID (RRN) detector — choose the reversible error

Three variants, same positives, three work-shaped negative corpora (20,000 rows each):

| detector | random 13-digit | epoch ms (2026) | `6d 7d` table row | recall, issued < 2020-10 | recall, issued ≥ 2020-10 |
|---|---|---|---|---|---|
| v1 shape only (`\d{6}[- ]?[1-4]\d{6}`) | **39.8 %** | **39.7 %** | **44.6 %** | 100 % | 100 % |
| v2 + birth-date validity | 1.6 % | 0.0 % | 1.7 % | 100 % | 100 % |
| v3 + legacy check digit | 0.2 % | 0.0 % | 0.2 % | 100 % | **9.7 %** |

v1's 40 % is not a bug, it is arithmetic: the 7th digit must be 1–4, so 4/10 of random
numbers match (4/9 ≈ 44 % when the second token can't start with 0). Theory and
measurement agreeing is how you know the corpus is right.

**Decision: v2, not v3.** v3 has the best false-positive rate, but since 2020-10-13
the last six digits of new IDs are randomised, so the check digit only holds by
chance (≈10 %). A false block is an error the user can see and fix; a leaked ID is
not. I chose the reversible error. `tests/test_detectors.py::test_rrn_v3_recall_collapses_on_post_2020_issues`
pins this so nobody "optimises" it back.

## 2. Card-number detector — change the acceptance criterion, don't loosen it

| detector | years row | ports row | amounts row | 16-digit blob | recall on valid cards |
|---|---|---|---|---|---|
| v1 any 16 digits | 100 % | 48.6 % | 100 % | 100 % | 100 % |
| v2 BIN prefix + one separator + Luhn | 0.0 % | 1.0 % | 1.9 % | 1.8 % | 100 % |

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

My own run (gpt-4o-mini, zero-shot, 900 rows, $0.018, p50 +0.72 s):

| category | regex v2 | LLM zero-shot |
|---|---|---|
| true RRN / card (recall) | 100 % | 100 % |
| numeric table rows (FP) | 2.0 % | 16.0 % |
| card-like rows (FP) | 1.0 % | 25.0 % |
| order-number sentences (FP) | 3.0 % | **0.0 %** |
| latency per request | µs | +0.72 s (+50 % on a 1.4 s call) |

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
