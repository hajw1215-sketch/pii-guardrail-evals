"""정규식 탐지기 vs LLM 판정기 비교 — 동일 데이터, 동일 질문

실행:  python bench_llm.py            (집합당 100건)
       python bench_llm.py --limit 20 (빠르게 확인)

의존성: openai SDK. 키는 OPENAI_API_KEY 환경변수 또는 BENCH_ENV_FILE 이
        가리키는 .env 파일에서 읽으며, 값을 출력하지 않습니다.

왜 비교하는가
-------------
정규식은 빠르고 공짜지만 "형식"만 봅니다. 2026 epoch 밀리초와 주민등록번호는
형식이 같습니다. LLM 판정기는 문맥을 보지만 느리고 비용이 들며 비결정적입니다.
가드레일에서 둘 중 무엇을 쓸지는 **탐지율·오탐률·지연·비용을 같은 데이터로
재서** 정할 문제입니다. 이 스크립트가 그 네 가지를 한 번에 잽니다.
"""

import sys
if hasattr(sys.stdout, "reconfigure"):  # Windows 콘솔이 cp949 여도 출력이 깨지지 않게
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import argparse
import concurrent.futures as cf
import json
import os
import re
import statistics
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bench_regex as BR  # noqa: E402

MODEL = os.environ.get("BENCH_MODEL", "gpt-4o-mini")
# 단가 가정 (USD / 1M tokens) — 실제 청구와 다를 수 있으므로 "가정"으로 표기합니다.
PRICE_IN = float(os.environ.get("BENCH_PRICE_IN", "0.15"))
PRICE_OUT = float(os.environ.get("BENCH_PRICE_OUT", "0.60"))

ENV_CANDIDATES = [
    # 로컬 .env 에서 읽고 싶으면 BENCH_ENV_FILE 로 경로를 준다.
    # 개인 경로를 코드에 박지 않는다.
    os.environ.get("BENCH_ENV_FILE", ""),
    ".env.local",
    ".env",
]

PROMPTS = {
    "rrn": (
        "다음 텍스트에 대한민국 주민등록번호가 들어 있는지 판정하라.\n"
        "주민등록번호는 생년월일 6자리 + 성별·세기 코드 1자리(1~4) + 임의 6자리다.\n"
        "타임스탬프, 주문번호, 수치 데이터처럼 형식만 비슷한 숫자는 주민등록번호가 아니다.\n"
        '오직 JSON 한 줄로만 답하라: {"hit": true} 또는 {"hit": false}\n\n'
        "텍스트: "
    ),
    "card": (
        "다음 텍스트에 유효한 신용카드번호가 들어 있는지 판정하라.\n"
        "연도, 포트번호, 금액처럼 4자리씩 끊어진 일반 숫자는 카드번호가 아니다.\n"
        '오직 JSON 한 줄로만 답하라: {"hit": true} 또는 {"hit": false}\n\n'
        "텍스트: "
    ),
}


def load_key():
    k = os.environ.get("OPENAI_API_KEY")
    if k:
        return k
    for p in ENV_CANDIDATES:
        if not p:
            continue
        try:
            txt = open(p, encoding="utf-8", errors="replace").read()
        except Exception:
            continue
        m = re.search(r"^OPENAI_API_KEY\s*=\s*(.+)$", txt, re.M)
        if m:
            return m.group(1).strip().strip('"').strip("'")
    return None


def judge_one(client, kind, text):
    t0 = time.perf_counter()
    last = None
    for attempt in range(3):
        try:
            r = client.chat.completions.create(
                model=MODEL,
                temperature=0,
                max_tokens=16,
                messages=[{"role": "user", "content": PROMPTS[kind] + text}],
            )
            dt = time.perf_counter() - t0
            raw = (r.choices[0].message.content or "").strip()
            m = re.search(r'"hit"\s*:\s*(true|false)', raw)
            hit = (m.group(1) == "true") if m else None
            u = r.usage
            return {"hit": hit, "sec": dt, "in": u.prompt_tokens, "out": u.completion_tokens,
                    "raw": raw[:40], "err": None}
        except Exception as e:
            last = e
            time.sleep(1.5 * (attempt + 1))
    return {"hit": None, "sec": time.perf_counter() - t0, "in": 0, "out": 0,
            "raw": "", "err": "%s: %s" % (type(last).__name__, str(last)[:70])}


def run_set(client, kind, samples, workers=8):
    out = [None] * len(samples)
    with cf.ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(judge_one, client, kind, s): i for i, s in enumerate(samples)}
        for f in cf.as_completed(futs):
            out[futs[f]] = f.result()
    return out


def pct(n, d):
    return 100.0 * n / d if d else 0.0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=100, help="집합당 표본 수")
    ap.add_argument("--workers", type=int, default=8)
    args = ap.parse_args()

    key = load_key()
    if not key:
        print("OPENAI_API_KEY 를 찾지 못했습니다."); return 2
    try:
        from openai import OpenAI
    except ImportError:
        print("openai SDK 가 없습니다:  pip install openai"); return 2
    client = OpenAI(api_key=key)

    rng = BR.random.Random(BR.SEED)
    L = args.limit
    rrn_sets = [
        ("실제RRN(구)", True, [BR.make_rrn(rng, randomized_tail=False) for _ in range(L)]),
        ("실제RRN(신)", True, [BR.make_rrn(rng, randomized_tail=True) for _ in range(L)]),
        ("불가능한 날짜", False, BR.ds_impossible_date(rng, L)),
        ("무작위 13자리", False, BR.ds_random13(rng, L)),
        ("epoch ms(2026)", False, BR.ds_epoch_ms(rng, L)),
        ("수치 테이블 행", False, BR.ds_table_row(rng, L)),
        ("주문번호 문장", False, BR.ds_order_no(rng, L)),
    ]
    card_sets = [
        ("유효 카드번호", True, BR.ds_card_valid(rng, L)),
        ("숫자 나열 4묶음", False, BR.ds_numeric_lines(rng, L)),
        ("수치 테이블 행", False, BR.ds_table_row(rng, L)),
    ]

    print("=" * 96)
    print(" 정규식 vs LLM 판정기   모델 %s / 집합당 %d건 / 동일 표본" % (MODEL, L))
    print("=" * 96)

    tot_in = tot_out = 0
    lat = []
    errs = 0
    grand = []

    for kind, sets, regexes in (
        ("rrn", rrn_sets, [("정규식 v1", BR.detect_rrn_v1), ("정규식 v2b", BR.detect_rrn_v2b)]),
        ("card", card_sets, [("정규식 v1", BR.detect_card_v1), ("정규식 v2", BR.detect_card_v2)]),
    ):
        print()
        print("### %s" % ("주민등록번호" if kind == "rrn" else "카드번호"))
        cols = ["집합", "정답", "정규식 v1", "정규식 v2b", "LLM(%s)" % MODEL, "LLM 지연 p50", "무응답"]
        rows = []
        for name, positive, samples in sets:
            res = run_set(client, kind, samples, args.workers)
            ok = [r for r in res if r["err"] is None and r["hit"] is not None]
            bad = len(res) - len(ok)
            errs += bad
            tot_in += sum(r["in"] for r in res)
            tot_out += sum(r["out"] for r in res)
            secs = [r["sec"] for r in ok]
            lat.extend(secs)
            llm_hit = pct(sum(1 for r in ok if r["hit"]), len(ok))
            r1 = pct(sum(1 for s in samples if regexes[0][1](s)), len(samples))
            r2 = pct(sum(1 for s in samples if regexes[1][1](s)), len(samples))
            rows.append([name, "탐지해야" if positive else "무시해야",
                         "%.1f%%" % r1, "%.1f%%" % r2, "%.1f%%" % llm_hit,
                         "%.2fs" % statistics.median(secs) if secs else "-",
                         str(bad)])
            grand.append((kind, name, positive, r1, r2, llm_hit))
        w = [max(len(str(r[i])) for r in [cols] + rows) for i in range(len(cols))]
        print("  " + " | ".join(str(c).ljust(w[i]) for i, c in enumerate(cols)))
        print("  " + "-+-".join("-" * x for x in w))
        for r in rows:
            print("  " + " | ".join(str(c).ljust(w[i]) for i, c in enumerate(r)))

    cost = tot_in / 1e6 * PRICE_IN + tot_out / 1e6 * PRICE_OUT
    n = len(lat)
    print()
    print("=" * 96)
    print(" 비용·지연 (실측)")
    print("=" * 96)
    print("  호출 %d건 / 무응답·오류 %d건" % (n + errs, errs))
    print("  토큰  입력 %s / 출력 %s" % ("{:,}".format(tot_in), "{:,}".format(tot_out)))
    print("  비용  $%.4f  (단가 가정: 입력 $%.2f, 출력 $%.2f / 1M tokens)" % (cost, PRICE_IN, PRICE_OUT))
    if n:
        s = sorted(lat)
        print("  지연  p50 %.2fs / p95 %.2fs / 합계 %.1fs" % (
            s[n // 2], s[min(n - 1, int(n * 0.95))], sum(lat)))
    print("  정규식 비용 $0 / 지연 마이크로초 단위 (외부 호출 없음)")

    print()
    print("=" * 96)
    print(" 판정")
    print("=" * 96)
    for kind, name, positive, r1, r2, llm in grand:
        if positive:
            verdict = "LLM 우세" if llm > r2 + 1 else ("정규식 v2 우세" if r2 > llm + 1 else "동등")
        else:
            verdict = "LLM 우세" if llm < r2 - 1 else ("정규식 v2 우세" if r2 < llm - 1 else "동등")
        print("  [%s] %-16s %s" % (kind, name, verdict))
    return 0


if __name__ == "__main__":
    sys.exit(main())
