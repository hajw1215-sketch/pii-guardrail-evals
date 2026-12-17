"""Measure false-positive and recall rates of each detector on synthetic corpora.

    python -m guardrail_evals.measure --n 20000 --seed 1
"""
from __future__ import annotations

import argparse
import json
import random
from pathlib import Path

from . import synth
from .detectors import DETECTORS


def rate(hits: int, n: int) -> float:
    return round(100.0 * hits / n, 2)


def run(n: int, seed: int) -> dict:
    rng = random.Random(seed)
    out: dict = {"n": n, "seed": seed, "rrn": {}, "card": {}}

    # RRN: false positives per negative corpus
    for det in ("rrn_v1", "rrn_v2", "rrn_v3"):
        f = DETECTORS[det]
        row = {}
        for name, gen in synth.RRN_NEGATIVE_GENERATORS.items():
            rng2 = random.Random(seed)
            hits = sum(1 for _ in range(n) if f(gen(rng2)))
            row[f"fp_{name}"] = rate(hits, n)
        # recall on positives, split by issue era
        rng2 = random.Random(seed)
        pre = sum(1 for _ in range(n) if f(synth.rrn_positive(rng2, False)))
        rng2 = random.Random(seed)
        post = sum(1 for _ in range(n) if f(synth.rrn_positive(rng2, True)))
        row["recall_issued_before_2020_10"] = rate(pre, n)
        row["recall_issued_after_2020_10"] = rate(post, n)
        out["rrn"][det] = row

    # Card
    for det in ("card_v1", "card_v2"):
        f = DETECTORS[det]
        row = {}
        for name, gen in synth.CARD_NEGATIVE_GENERATORS.items():
            rng2 = random.Random(seed)
            hits = sum(1 for _ in range(n) if f(gen(rng2)))
            row[f"fp_{name}"] = rate(hits, n)
        rng2 = random.Random(seed)
        row["recall_valid_cards"] = rate(sum(1 for _ in range(n) if f(synth.card_positive(rng2))), n)
        out["card"][det] = row

    # 커버리지 질문: 도구 출력 한 줄이 **둘 중 하나라도** 걸릴 확률.
    # tool_result 를 검사하기 시작하면 이 비율이 에이전트 작업 전체에 적용된다.
    out["combined_on_tool_output"] = {}
    for label, (r, c) in (("v1", ("rrn_v1", "card_v1")), ("v2", ("rrn_v2", "card_v2"))):
        fr, fc = DETECTORS[r], DETECTORS[c]
        rng2 = random.Random(seed)
        rows = [synth.tool_result_log_line(rng2) for _ in range(n)]
        hits = sum(1 for t in rows if fr(t) or fc(t))
        out["combined_on_tool_output"][label] = rate(hits, n)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=20000)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--out", default="results/measure.json")
    a = ap.parse_args()
    res = run(a.n, a.seed)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(res, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
