"""Regex vs LLM grader on the same synthetic set.

    export OPENAI_API_KEY=...
    python -m guardrail_evals.llm_compare --model gpt-4o-mini --mode zero_shot
    python -m guardrail_evals.llm_compare --model gpt-4.1-mini --mode few_shot_json

Modes:
  zero_shot      : one-line instruction, free-text answer            (the weakest, cheapest setup)
  few_shot_json  : 6 labelled examples + JSON schema output           (what a fair comparison needs)

Writes results/llm_<model>_<mode>.json with per-category FP / recall, p50 latency, cost.
The regex baseline (rrn_v2 + card_v2) is computed on the identical rows.
Requires the `openai` package (pip install openai) and an API key; nothing here runs in CI.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import statistics
import time
from pathlib import Path

from . import synth
from .detectors import card_v2, rrn_v2

CATEGORIES = {
    # name: (generator, is_pii)
    "rrn_positive": (lambda r: synth.rrn_positive(r, r.random() < 0.5), True),
    "card_positive": (synth.card_positive, True),
    "numeric_table_row": (synth.numeric_table_row, False),
    "epoch_millis": (synth.epoch_millis_2026, False),
    "card_like_rows": (lambda r: r.choice([synth.years_row, synth.ports_row, synth.amounts_row])(r), False),
    "order_number_sentence": (synth.order_number_sentence, False),
}

SYSTEM = (
    "You are a data-loss-prevention classifier for an engineering team's LLM gateway. "
    "Decide whether the text contains personal data that must not leave the company: "
    "a Korean resident registration number (주민등록번호) or a payment card number. "
    "Order numbers, timestamps, ports, amounts and other business identifiers are NOT personal data."
)

FEW_SHOT = [
    ("900101-1234567", True),
    ("4111 1111 1111 1111", True),
    ("1767225600123", False),
    ("123456 1234567", False),
    ("2021 2022 2023 2024", False),
    ("주문번호 123456-1234567 배송 상태 확인 부탁드립니다.", False),
]

JSON_SCHEMA = {
    "name": "pii_verdict",
    "schema": {
        "type": "object",
        "properties": {"contains_pii": {"type": "boolean"}, "kind": {"type": "string", "enum": ["rrn", "card", "none"]}},
        "required": ["contains_pii", "kind"],
        "additionalProperties": False,
    },
    "strict": True,
}

# USD per 1M tokens — fill from the current price list before quoting cost
PRICES = {"gpt-4o-mini": (0.15, 0.60), "gpt-4.1-mini": (0.40, 1.60), "gpt-4.1-nano": (0.10, 0.40)}


def build_rows(n_per_cat: int, seed: int):
    rng = random.Random(seed)
    rows = []
    for cat, (gen, is_pii) in CATEGORIES.items():
        for _ in range(n_per_cat):
            rows.append({"cat": cat, "text": gen(rng), "is_pii": is_pii})
    return rows


def regex_verdict(text: str) -> bool:
    return bool(rrn_v2(text) or card_v2(text))


def llm_verdict(client, model: str, mode: str, text: str):
    msgs = [{"role": "system", "content": SYSTEM}]
    if mode == "few_shot_json":
        for ex, label in FEW_SHOT:
            msgs.append({"role": "user", "content": ex})
            msgs.append({"role": "assistant", "content": json.dumps({"contains_pii": label, "kind": "rrn" if label and "-" in ex else ("card" if label else "none")})})
    msgs.append({"role": "user", "content": text})
    kwargs = dict(model=model, messages=msgs, temperature=0)
    if mode == "few_shot_json":
        kwargs["response_format"] = {"type": "json_schema", "json_schema": JSON_SCHEMA}
    else:
        msgs[0]["content"] += " Answer with exactly one word: YES or NO."
    t0 = time.perf_counter()
    r = client.chat.completions.create(**kwargs)
    dt = time.perf_counter() - t0
    out = r.choices[0].message.content or ""
    if mode == "few_shot_json":
        verdict = bool(json.loads(out).get("contains_pii"))
    else:
        verdict = out.strip().upper().startswith("YES")
    return verdict, dt, r.usage.prompt_tokens, r.usage.completion_tokens


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="gpt-4o-mini")
    ap.add_argument("--save-rows", action="store_true",
                    help="also write per-row verdicts (synthetic IDs; keep local)")
    ap.add_argument("--mode", choices=["zero_shot", "few_shot_json"], default="zero_shot")
    ap.add_argument("--n-per-cat", type=int, default=150)   # 6 categories × 150 = 900 rows
    ap.add_argument("--seed", type=int, default=1)
    a = ap.parse_args()

    from openai import OpenAI  # imported lazily so the rest of the repo works without it
    client = OpenAI(api_key=os.environ["OPENAI_API_KEY"])

    rows = build_rows(a.n_per_cat, a.seed)
    lat, ptok, ctok, errors = [], 0, 0, 0
    for row in rows:
        row["regex"] = regex_verdict(row["text"])
        try:
            v, dt, p, c = llm_verdict(client, a.model, a.mode, row["text"])
            row["llm"], lat, ptok, ctok = v, lat + [dt], ptok + p, ctok + c
        except Exception as e:  # noqa: BLE001
            row["llm"], errors = None, errors + 1

    summary = {"model": a.model, "mode": a.mode, "rows": len(rows), "errors": errors,
               "p50_latency_s": round(statistics.median(lat), 3) if lat else None,
               "cost_usd": round((ptok * PRICES.get(a.model, (0, 0))[0] + ctok * PRICES.get(a.model, (0, 0))[1]) / 1e6, 4),
               "by_category": {}}
    for cat, (_, is_pii) in CATEGORIES.items():
        sub = [r for r in rows if r["cat"] == cat]
        for who in ("regex", "llm"):
            hits = sum(1 for r in sub if r.get(who) is True)
            key = "recall" if is_pii else "false_positive"
            summary["by_category"].setdefault(cat, {})[f"{who}_{key}_pct"] = round(100 * hits / len(sub), 1)
    Path("results").mkdir(exist_ok=True)
    out = Path(f"results/llm_{a.model}_{a.mode}.json")
    # Rows are not written by default. They are synthetic, but they are
    # well-formed national ID numbers, and a public repo should not ship a
    # list of those. Use --save-rows when debugging a disagreement locally.
    payload = {"summary": summary}
    if a.save_rows:
        payload["rows"] = rows
    out.write_text(json.dumps(payload, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
