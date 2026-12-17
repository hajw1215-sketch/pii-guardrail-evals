# LiteLLM guardrail and measurements

[RedactDiff](README.md) · [한국어](GUARDRAIL.ko.md)

An inline PII / secret-blocking guardrail that runs in front of an internal LLM
gateway, together with the measurements that decided how it behaves.

Two halves, and the second is why the first looks the way it does:

| | |
|---|---|
| **`guardrails/`** | The guardrail. LiteLLM hooks that mask Korean national IDs, card numbers, phone numbers and emails across **request, response and streaming**, and block credentials before they leave. **76 tests.** |
| **`guardrail_evals/`, `bench/`** | The measurements. Synthetic corpora, 20,000 rows per negative category, that answer the question the guardrail owner actually has to answer. **22 tests.** |

That question is not *"does it detect?"* It is **"how much legitimate work does it
silently break?"** A false positive on an inline guardrail returns HTTP 200 with
mangled text. Nobody files a ticket for that, which is exactly why it has to be
measured instead of argued about.

| what I measured | result | what I did |
|---|---|---|
| Shape-only Korean ID regex, on work-shaped text | **39.8 % – 44.6 %** false positives | add a real calendar check |
| Two range checks (`month 1-12, day 1-31`) as the "date" check | **100 %** false positives on dates that don't exist | a calendar, not two ranges |
| Adding the legacy check digit on top | FP 1.55 % → 0.20 %, but recall on IDs issued since 2020-10 drops to **9.7 %** | **rejected** — keep the reversible error |
| "Mask any 16 digits" for card numbers | **100 %** false positives on year and amount columns | BIN prefix + Luhn; recall stays 100 % |
| Scanning the whole message array for secrets | one pasted build log **permanently bricked** the conversation | block the newest message, redact history |
| A zero-shot LLM grader instead of regex | **87.3 %** false positives on numeric table rows | regex inline, LLM as nightly audit |

```
python -m pip install -e ".[dev]"                                       # evals only; no litellm needed
python -m pytest -q                                    # 135 tests (76 guardrail + 22 evals + 37 RedactDiff)
python tests/run_local.py                              # the 76 guardrail tests, standalone runner
python -m guardrail_evals.measure --n 20000 --seed 1   # regenerates results/measure.json byte-for-byte
python -m guardrail_evals.mutate                       # proves the evals tests catch both directions
python tests/mutate_guardrails.py                      # same for the guardrail: 10 mutants, all caught
python bench/bench_regex.py                            # detector comparison, deterministic, no network
python -m guardrail_evals.llm_compare --model gpt-4o-mini --mode zero_shot   # OPENAI_API_KEY, ~$0.013
```

`pytest` works with no gateway installed: if `litellm` and `fastapi` are absent,
`conftest.py` injects the minimal stubs in `tests/_localstub` and prints a banner
saying so. Nothing is skipped, but **stub mode checks detection logic only** — it
cannot catch litellm API changes, hook registration, or DB paths. To attach the
guardrail for real, `pip install -e ".[proxy]"`.

---

# Part I — the guardrail

## What it does

| hook | mode | behaviour |
|---|---|---|
| `PIIMaskingGuardrail` | `pre_call`, `post_call`, streaming iterator | replaces matches with `[마스킹:<종류>]` in both directions |
| `SecretBlockingGuardrail` | `pre_call`, `post_call`, streaming iterator | 400 on a credential in the newest user message; redacts credentials found earlier in the history, in `system`, and in responses |

Regex narrows the candidates; a function decides. That split is the whole design:

```python
PII_VALIDATORS = {"신용카드번호": _luhn16, "주민등록번호": _valid_rrn}
```

A card number has to pass a BIN prefix and Luhn. A national ID has to be an actual
calendar date. Neither of those is expressible as a regex, and Part II is the
measurement of what happens when you pretend otherwise.

## Registering it

Put `guardrails/` somewhere LiteLLM Proxy can import (project root on `PYTHONPATH`):

```yaml
guardrails:
  - guardrail_name: pii-masking
    litellm_params:
      guardrail: guardrails.pii_masking.PIIMaskingGuardrail
      mode: [pre_call, post_call]
      default_on: true

  - guardrail_name: secret-blocking
    litellm_params:
      guardrail: guardrails.secret_blocking.SecretBlockingGuardrail
      mode: pre_call
      default_on: true
```

Full example in `examples/litellm_config.sample.yaml`. Patterns live in
`PII_PATTERNS`, `SECRET_PATTERNS` and `CONFIDENTIAL_KEYWORDS`; edit them for your
organisation — and then **re-measure**. Add your negative set to
`bench/bench_regex.py` and read the false-positive rate off it. A test that only
ever passes is worse than no test.

## Closing the three coverage gaps

An earlier version of this README listed three paths the guardrail did not inspect.
They were real, and they are closed as of 2026-12-17. What they were, and what the
fix cost:

| gap | was | now |
|---|---|---|
| Anthropic `/v1/messages` top-level `system` | not inspected at all | masked (PII) / **redacted, not blocked** (secrets) |
| content blocks other than `type == "text"` | `tool_result` and `document` text passed straight through | both walked recursively |
| secret blocking on responses | `pre_call` only | `post_call` **and** the streaming iterator, redacting |

Two of those were the same gap in two files, so the walk now lives once in
`guardrails/_textscan.py` and both guardrails call it. Duplicating security logic
across two modules is how one of them stays broken after the other is fixed.

**`system` is redacted, not blocked.** It sits outside `messages` and the client
re-sends it every turn, so the user cannot edit it between turns. Blocking there
would recreate exactly the unrecoverable conversation described in §3 below.

**Responses are redacted, not blocked**, for the same reason: the response already
exists, so a 400 gives the user nothing to fix.

**What the coverage cost.** Scanning `tool_result` means every line an agent's tools
return becomes detector input, and tool output is the most digit-dense text in the
workload. Measured on 20,000 generated tool-output lines (`tool_result_log_line`):

| detector | false positives on tool output |
|---|---|
| the old shape-only RRN pattern (v1) | **38.35 %** |
| production RRN (v2) | **0.44 %** |
| the old "any 16 digits" card rule (v1) | **50.12 %** |
| production card (v2, BIN + Luhn) | **0.60 %** |

Counting a line as damaged when **either** detector fires, that is **1.04 %** of tool
output — about one line in a hundred. It is affordable only because the detector work
in Part II landed first: on the v1 patterns the same coverage change would have
mangled **70.93 %** of tool output, seven lines in ten. Both figures are in
`results/measure.json` under `combined_on_tool_output`.

## What is still not covered

- `image` and base64 `document` attachments. Running regex over base64 bytes costs
  time and detects nothing useful; PII inside an attachment is out of scope, and
  saying so is more honest than a check that cannot work.
- In streaming, a match with no length bound (an email, a JWT) that straddles a
  chunk boundary beyond the walk-back limit of 256 characters can have its prefix
  emitted. Inside that limit it is pinned by tests.
- Regex cannot find an unlabelled confidential document, or a variant with the
  wrong digit count.

`scripts/baseline_check.sh` automates the gates from `docs/보안기준선.md` against a
running gateway.

---

# Part II — the measurements

## Relationship to the guardrail's own tests

The 76 tests in `tests/test_pii_*.py`, `tests/test_secret_blocking.py` and
`tests/test_coverage_gaps.py` answer
*"does the pipeline work?"* — masking across request, response and streaming, the
hook's handling of the message array, the Anthropic `/v1/messages` path. They cannot
answer *"how often is the detector wrong?"*, because a few dozen hand-picked
fixtures do not give you a rate.

So `guardrail_evals/` uses a different corpus: **20,000 generated rows per negative
category, fixed seed**, instead of fixtures a person chose. The detectors there are
a reduced reproduction of the ones in `guardrails/` — same decisions, standalone, so
the measurement runs without a gateway. Expect the decimals to move between the two:
same logic, different sample. What must not move is the direction of each decision.

### Why there are two corpora

`bench/` and `guardrail_evals/` use different generators and different seeds, so the
same item for the same detector reads **39.99 % (bench, seed 20261209)** in one place
and **39.77 % (evals, seed 1)** in the other. Both are correct, and the agreement is
the point rather than an inconsistency to paper over.

The way to know a generated corpus is honest is to check it against arithmetic before
trusting anything else it says. `rrn_v1` matches a bare 13-digit string exactly when
the 7th digit is 1–4, so the expected false-positive rate on uniform random digits is
**4/10 = 40.0 %**. Measured: **39.77 %** over 20,000 rows (standard error
√(0.4·0.6/20000) ≈ 0.35 pp, 95 % CI ±0.68 pp). Theory and measurement agreeing is the
reason to believe the rest of the table: two independently written measuring
devices landing on the same theoretical value. If you quote a single number, quote
the file it came from with it.

## 1. Korean national ID (RRN) — choose the reversible error

Three variants, same positives, four work-shaped negative corpora (20,000 rows each):

| detector | random 13-digit | epoch ms (2026) | `6d 7d` table row | impossible date | tool output | recall, issued < 2020-10 | recall, issued ≥ 2020-10 |
|---|---|---|---|---|---|---|---|
| v1 shape only (`\d{6}[- ]?[1-4]\d{6}`) | **39.77 %** | **39.67 %** | **44.55 %** | **100.00 %** | **38.35 %** | 100 % | 100 % |
| v2 + calendar-date validity | 1.55 % | 0.00 % | 1.69 % | **0.00 %** | 0.44 % | 100 % | 100 % |
| v3 + legacy check digit | 0.20 % | 0.00 % | 0.20 % | 0.00 % | 0.04 % | 100 % | **9.71 %** |

An epoch-millisecond timestamp in 2026 is thirteen digits whose seventh is often
1–4. That is not an edge case; it is what a log line looks like.

The `6d 7d` table row sits higher than 40 % because its second token cannot start
with 0, which raises the odds of landing in 1–4.

### The date check has to be a calendar, not two ranges

`v2` first validated the date as *"month 01–12, day 01–31"* — in regex,
`(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])`. Two independent range checks accept
**31 February**, 31 April, and 29 February in a common year. The `impossible date`
column is what that costs: **100 % false positives** on RRN-shaped digits whose date
does not exist. The fix is worth exactly one column of this table, and without that
column it would have looked like a no-op.

A real check needs three things: month lengths, leap years, and **the century** — the
year is only two digits, so the 7th digit decides it (1,2 → 1900s, 3,4 → 2000s). 1900
was not a leap year and 2000 was, so `000229-1xxxxxx` is not a date while
`000229-3xxxxxx` is. Same six digits, different answer.

Tightening a detector is where recall quietly dies, so
`test_rrn_v2_keeps_full_recall_on_synthetic_positives` asserts the other direction.
Reversing the fix fails 3 tests; removing only the leap-year branch fails 2;
hard-coding the century fails 1.

**Decision: v2, not v3.** v3 has the best false-positive rate, but since 2020-10-13
the last six digits of new IDs are randomised, so the check digit only holds by
chance (≈10 %). Trading a visible, user-fixable false block for an ID that leaves the
building silently is the wrong trade. I chose the reversible error.
`test_rrn_v3_recall_collapses_on_post_2020_issues` pins it so nobody "optimises" it
back.

## 2. Card numbers — change the acceptance criterion, don't loosen it

| detector | years row | ports row | amounts row | 16-digit blob | tool output | recall on valid cards |
|---|---|---|---|---|---|---|
| v1 any 16 digits | 100 % | 48.55 % | 100 % | 100 % | 50.12 % | 100 % |
| v2 BIN prefix + one separator + Luhn | 0.00 % | 0.95 % | 1.94 % | 1.83 % | 0.60 % | 100 % |

The acceptance criterion moved from *"mask anything that looks like 16 digits"* to
*"mask valid card formats"*. That is not a weaker rule; it is the removal of a
behaviour that was corrupting log tables and price lists on the way to the model —
note the years and amounts columns, which were at 100 %.

## 3. Secrets in conversation history — block only what the user can fix

The incident: a developer pasted a build log containing an API key. The hook scanned
the whole message array, and the client re-sends the whole history every turn, so
**every later message in that conversation was rejected**, including ones with no
secret in them. The error said "remove the content and retry" — there was nothing
left for the user to remove. Deleting the attachment did not help, because the client
re-sent it. The conversation was unrecoverable.

| situation | behaviour |
|---|---|
| credential in the **newest user message** | **400** — the user can still edit it |
| credential **only in the history** | redacted in place, request proceeds |

Nothing leaves for the provider either way; the difference is only in what the user is
asked to do about it. Putting a secret mid-history and a clean message last does not
get it through — that path is redacted too.

Why it wasn't caught: all seven existing tests exercised the pure function
`detect_secrets(text)`. None exercised the hook's handling of the array. The bug lived
in untested glue between two tested pieces. So the array logic is now a pure function
(`process_messages`) with its own tests, and `mutate.py` breaks the implementation in
**both** directions to show the tests notice:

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
rows personal data, and half of 2026 epoch-millisecond timestamps. Those are the rows
an inline guardrail would silently mangle on the way to the model. Date arithmetic is
work for deterministic code.

**Decision: regex inline, LLM as batch post-audit.** The LLM wins exactly where
context matters — an order number that *looks* like an ID is the one column where
regex is worse — and loses where shape is everything. Putting it inline adds half a
second to every call and makes a security control non-deterministic, which is hard to
explain to an auditor. Running it nightly over what regex let through, and feeding
the patterns it finds back into regex, costs nothing on the user path.

## What this does not show

- The zero-shot prompt is the **weakest possible LLM setup**. `--mode few_shot_json`
  runs the fair version; I have not committed that run, so §4 is a floor for the LLM,
  not a verdict on LLMs.
- The negatives are **synthetic**, because request bodies are not logged —
  metadata-only logging is itself a security requirement on the real system. So the
  category mix here is my model of the traffic, not the traffic.
- Recall is measured against **generated** IDs and cards. Generated positives cannot
  tell you about formats I failed to imagine.
- `results/` holds summaries only. `llm_compare --save-rows` writes per-row verdicts
  for local debugging; those rows are synthetic but well-formed national ID numbers,
  and a public repo should not ship a list of those.
- **No real person's ID or card number appears anywhere in this repo.** Every fixture
  and corpus row is generated.

## Layout

```
guardrails/pii_masking.py         PII masking hook: request, response, streaming
guardrails/secret_blocking.py     credential blocking hook: newest message vs history vs response
guardrails/_textscan.py           shared: content walk, stream split, response accessors
guardrail_evals/detectors.py      rrn_v1..v3, card_v1..v2, detect_secrets / redact_secrets
guardrail_evals/history_guard.py  process_messages (+ the buggy original, for the mutation test)
guardrail_evals/synth.py          generators: valid IDs / cards, work-shaped negatives
guardrail_evals/measure.py        FP / recall table
guardrail_evals/mutate.py         two-direction mutation check
guardrail_evals/llm_compare.py    regex vs LLM on identical rows
bench/                            detector comparison + its own 23 tests
tests/test_pii_masking.py         20 tests      tests/test_pii_streaming.py           10
tests/test_pii_streaming_anthropic.py  7        tests/test_secret_blocking.py         19
tests/test_detectors.py            9 tests      tests/test_history_guard.py           13
tests/test_coverage_gaps.py       20 tests  (the three gaps above)
tests/mutate_guardrails.py        breaks the guardrail 10 ways to check the tests notice
tests/run_local.py                standalone runner for the 76 guardrail tests
tests/_localstub/                 minimal litellm/fastapi stubs, so pytest runs anywhere
conftest.py                       injects those stubs when litellm is absent
docs/가드레일_측정기록.md           measurement log and the reasoning behind each decision
docs/보안기준선.md                  16 gates to apply when building this somewhere new
scripts/baseline_check.sh         automates those gates against a running gateway
examples/litellm_config.sample.yaml
results/                          committed summaries for the runs quoted above
```

## Reproducibility

`measure.py` is seeded, so `--seed 1` regenerates `results/measure.json`
byte-for-byte. Across seeds 1–5 the columns move by 0.06–1.04 pp: the wide one is the
`6d 7d` table row (43.51 %–44.55 %), the narrow ones are the already-low post-fix
rates. Treat the table as two significant figures, and re-derive it rather than
quoting it if you need more than that.

The LLM figures are a single run of a non-deterministic model and will not reproduce
exactly.

MIT.
