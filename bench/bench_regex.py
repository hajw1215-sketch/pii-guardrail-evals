"""정규식 PII 탐지기 성능 측정 — 재현 가능한 벤치마크

실행:  python bench_regex.py
의존성: 표준 라이브러리만. 외부 호출 없음. 시드 고정으로 결과가 재현됩니다.

측정 대상
---------
A. 주민등록번호 탐지기 4안
   v1   현재 운영 패턴        6자리 + 구분자 + [1-4] + 6자리
   v2a  날짜 "모양"만 검사     월 01~12, 일 01~31   <- 2월 31일을 통과시킴 (버그)
   v2b  날짜 유효성 검증       _valid_birth() — 월별 일수 + 윤년 + 세기
   v3   v2b + 체크디지트

B. 카드번호 탐지기 2안
   v1  16자리 숫자 형태
   v2  BIN 접두 + 구분자 일치(역참조) + Luhn 검증

왜 이렇게 재는가
---------------
가드레일의 오탐은 조용합니다. 본문이 훼손된 채 HTTP 200 으로 돌아가므로
아무도 모릅니다. 그래서 "탐지되는가"가 아니라 **"업무 데이터를 얼마나
망가뜨리는가"** 를 같이 재야 합니다. 음성 집합을 실제 업무에서 나오는
형태(타임스탬프, 수치 테이블, 주문번호)로 구성한 이유입니다.
"""

import sys
if hasattr(sys.stdout, "reconfigure"):  # Windows 콘솔이 cp949 여도 출력이 깨지지 않게
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import random
import re
import sys

SEED = 20261209
N = 20000

# ---------------------------------------------------------------- 날짜 유효성

DAYS_IN_MONTH = (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)


def _is_leap(year: int) -> bool:
    return year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)


def _century_from_sex(sex: int):
    """주민등록번호 성별코드로 출생 세기를 정한다.

    1,2 -> 1900년대 / 3,4 -> 2000년대 (5~8은 외국인으로 현재 패턴 대상 아님)
    세기를 알아야 윤년 판정이 가능하다. 1900년은 윤년이 아니고 2000년은 윤년이다.
    """
    if sex in (1, 2):
        return 1900
    if sex in (3, 4):
        return 2000
    return None


def _valid_birth(yy: int, mm: int, dd: int, sex: int) -> bool:
    """생년월일이 실재하는 날짜인지 검사한다.

    모양만 보는 정규식(`0[1-9]|[12]\\d|3[01]`)은 2월 31일, 4월 31일을 통과시킨다.
    월별 일수와 윤년을 실제로 따져야 한다.
    """
    if not 1 <= mm <= 12:
        return False
    if dd < 1:
        return False
    century = _century_from_sex(sex)
    if century is None:
        return False
    limit = DAYS_IN_MONTH[mm - 1]
    if mm == 2 and _is_leap(century + yy):
        limit = 29
    return dd <= limit


# ---------------------------------------------------------------- 탐지기

RRN_V1 = re.compile(r"\b\d{6}[-\s]?[1-4]\d{6}\b")
# v2a: 날짜의 "모양"만 본다 — 2월 31일을 거르지 못한다 (의도적으로 남겨둔 비교군)
RRN_V2A = re.compile(r"\b\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])[-\s]?[1-4]\d{6}\b")
# v2b/v3 의 1차 필터. 날짜 판정은 _valid_birth 가 한다.
RRN_SHAPE = re.compile(r"\b(\d{2})(\d{2})(\d{2})[-\s]?([1-4])(\d{6})\b")

RRN_WEIGHTS = [2, 3, 4, 5, 6, 7, 8, 9, 2, 3, 4, 5]


def rrn_checksum_ok(digits: str) -> bool:
    """주민등록번호 체크디지트 검증 (2020-10-13 이전 부여분에만 성립)."""
    if len(digits) != 13 or not digits.isdigit():
        return False
    total = sum(int(d) * w for d, w in zip(digits[:12], RRN_WEIGHTS))
    return (11 - total % 11) % 10 == int(digits[12])


def detect_rrn_v1(text: str) -> bool:
    return RRN_V1.search(text) is not None


def detect_rrn_v2a(text: str) -> bool:
    return RRN_V2A.search(text) is not None


def detect_rrn_v2b(text: str) -> bool:
    for m in RRN_SHAPE.finditer(text):
        yy, mm, dd, sex = int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4))
        if _valid_birth(yy, mm, dd, sex):
            return True
    return False


def detect_rrn_v3(text: str) -> bool:
    for m in RRN_SHAPE.finditer(text):
        yy, mm, dd, sex = int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4))
        if not _valid_birth(yy, mm, dd, sex):
            continue
        if rrn_checksum_ok(re.sub(r"\D", "", m.group(0))):
            return True
    return False


CARD_V1 = re.compile(r"\b(?:\d{4}[- ]?){3}\d{4}\b")
CARD_V2 = re.compile(
    r"\b(?:4\d{3}|5[1-5]\d{2}|3[47]\d{2}|6(?:011|5\d{2}))([- ]?)\d{4}\1\d{4}\1\d{4}\b"
)


def luhn_ok(digits: str) -> bool:
    total, alt = 0, False
    for d in reversed(digits):
        n = int(d)
        if alt:
            n *= 2
            if n > 9:
                n -= 9
        total += n
        alt = not alt
    return total % 10 == 0


def detect_card_v1(text: str) -> bool:
    return CARD_V1.search(text) is not None


def detect_card_v2(text: str) -> bool:
    for m in CARD_V2.finditer(text):
        if luhn_ok(re.sub(r"\D", "", m.group(0))):
            return True
    return False


# ---------------------------------------------------------------- 데이터 생성


def make_rrn(rng, *, randomized_tail: bool) -> str:
    """합성 주민등록번호. 실제 인물의 번호가 아닙니다.

    randomized_tail=False  2020-10-13 이전 방식 (체크디지트 성립)
    randomized_tail=True   이후 방식 (뒷자리 임의화 — 체크디지트 성립하지 않음)
    """
    sex = rng.randint(1, 4)
    century = _century_from_sex(sex)
    while True:
        yy = rng.randint(0, 99)
        mm = rng.randint(1, 12)
        dd = rng.randint(1, 31)
        if _valid_birth(yy, mm, dd, sex):
            break
    front = "%02d%02d%02d" % (yy, mm, dd)
    if randomized_tail:
        return front + "-%d%06d" % (sex, rng.randint(0, 999999))
    body = front + str(sex) + "%05d" % rng.randint(0, 99999)
    total = sum(int(d) * w for d, w in zip(body, RRN_WEIGHTS))
    return front + "-" + body[6:] + str((11 - total % 11) % 10)


def ds_impossible_date(rng, n):
    """형식은 주민등록번호인데 날짜가 실재하지 않는 숫자.

    2월 30·31일, 4·6·9·11월 31일, 그리고 평년 2월 29일.
    v2a 는 이걸 전부 주민등록번호로 본다.
    """
    combos = [(2, 30), (2, 31), (4, 31), (6, 31), (9, 31), (11, 31)]
    out = []
    for _ in range(n):
        sex = rng.randint(1, 4)
        if rng.random() < 0.3:
            # 평년 2월 29일 — 윤년 판정이 없으면 통과한다
            century = _century_from_sex(sex)
            while True:
                yy = rng.randint(0, 99)
                if not _is_leap(century + yy):
                    break
            mm, dd = 2, 29
        else:
            mm, dd = rng.choice(combos)
            yy = rng.randint(0, 99)
        out.append("%02d%02d%02d-%d%06d" % (yy, mm, dd, sex, rng.randint(0, 999999)))
    return out


def ds_random13(rng, n):
    return ["%013d" % rng.randint(0, 9999999999999) for _ in range(n)]


def ds_epoch_ms(rng, n):
    base = 1767225600000  # 2026-01-01 UTC 근처
    return [str(base + rng.randint(0, 365 * 24 * 3600 * 1000)) for _ in range(n)]


def ds_table_row(rng, n):
    return ["%06d %07d" % (rng.randint(0, 999999), rng.randint(0, 9999999)) for _ in range(n)]


def ds_order_no(rng, n):
    return ["주문번호 %06d-%07d 조회" % (rng.randint(0, 999999), rng.randint(0, 9999999))
            for _ in range(n)]


def ds_card_valid(rng, n):
    out = []
    bins = ["4", "51", "52", "53", "54", "55", "34", "37", "6011", "65"]
    for _ in range(n):
        p = rng.choice(bins)
        body = p + "".join(str(rng.randint(0, 9)) for _ in range(15 - len(p)))
        d = body + "0"
        for c in range(10):
            if luhn_ok(body + str(c)):
                d = body + str(c)
                break
        sep = rng.choice(["", " ", "-"])
        out.append(sep.join([d[0:4], d[4:8], d[8:12], d[12:16]]))
    return out


def ds_numeric_lines(rng, n):
    """연도·포트·금액처럼 4자리 묶음 4개가 늘어선 업무 데이터."""
    kinds = [
        lambda: " ".join(str(rng.randint(1990, 2035)) for _ in range(4)),
        lambda: " ".join(str(rng.choice([80, 443, 3000, 8080, 8443, 9090, 5432])) for _ in range(4)),
        lambda: " ".join(str(rng.randint(1000, 9999)) for _ in range(4)),
    ]
    return [rng.choice(kinds)() for _ in range(n)]


# ---------------------------------------------------------------- 측정


def rate(detector, samples):
    return 100.0 * sum(1 for s in samples if detector(s)) / len(samples)


def table(title, cols, rows):
    print()
    print(title)
    w = [max(len(str(r[i])) for r in [cols] + rows) for i in range(len(cols))]
    print("  " + " | ".join(str(c).ljust(w[i]) for i, c in enumerate(cols)))
    print("  " + "-+-".join("-" * x for x in w))
    for r in rows:
        print("  " + " | ".join(str(c).ljust(w[i]) for i, c in enumerate(r)))


def main():
    rng = random.Random(SEED)
    print("=" * 96)
    print(" 정규식 PII 탐지기 벤치마크   시드 %d / 집합당 %d건" % (SEED, N))
    print("=" * 96)

    rrn_old = [make_rrn(rng, randomized_tail=False) for _ in range(N)]
    rrn_new = [make_rrn(rng, randomized_tail=True) for _ in range(N)]
    neg = {
        "불가능한 날짜": ds_impossible_date(rng, N),
        "무작위 13자리": ds_random13(rng, N),
        "epoch ms(2026)": ds_epoch_ms(rng, N),
        "수치 테이블 행": ds_table_row(rng, N),
        "주문번호 문장": ds_order_no(rng, N),
    }

    dets = [("v1  현재 운영", detect_rrn_v1),
            ("v2a 날짜 모양만", detect_rrn_v2a),
            ("v2b 날짜 유효성", detect_rrn_v2b),
            ("v3  v2b+체크디지트", detect_rrn_v3)]

    rows = []
    for name, fn in dets:
        rows.append([name,
                     "%.1f%%" % rate(fn, rrn_old),
                     "%.1f%%" % rate(fn, rrn_new)] +
                    ["%.2f%%" % rate(fn, v) for v in neg.values()])
    table("[A] 주민등록번호 — 탐지율(높을수록 좋음) / 오탐률(낮을수록 좋음)",
          ["탐지기", "실제RRN(구)", "실제RRN(신)"] + list(neg.keys()), rows)

    print()
    print("  * 실제RRN(구) = 2020-10-13 이전 부여분(체크디지트 성립)")
    print("  * 실제RRN(신) = 이후 부여분(뒷자리 임의화 — 체크디지트 성립하지 않음)")
    print("  * 불가능한 날짜 = 2월 30·31일, 4·6·9·11월 31일, 평년 2월 29일")
    print("  * 합성 데이터입니다. 실제 인물의 번호를 쓰지 않았습니다.")

    card_pos = ds_card_valid(rng, N)
    card_neg = {
        "숫자 나열 4묶음": ds_numeric_lines(rng, N),
        "수치 테이블 행": ds_table_row(rng, N),
    }
    rows = []
    for name, fn in [("v1 16자리 형태", detect_card_v1),
                     ("v2 BIN+Luhn", detect_card_v2)]:
        rows.append([name, "%.1f%%" % rate(fn, card_pos)] +
                    ["%.2f%%" % rate(fn, v) for v in card_neg.values()])
    table("[B] 카드번호 — 탐지율 / 오탐률", ["탐지기", "유효 카드번호"] + list(card_neg.keys()), rows)

    print()
    print("=" * 96)
    print(" 해석")
    print("=" * 96)
    bug = rate(detect_rrn_v2a, neg["불가능한 날짜"])
    fix = rate(detect_rrn_v2b, neg["불가능한 날짜"])
    print("  (1) 날짜를 '모양'으로만 거르면 실재하지 않는 날짜를 %.1f%% 통과시킨다." % bug)
    print("      월별 일수·윤년·세기를 따지면 %.1f%% 가 된다. 2월 31일은 주민등록번호가 아니다." % fix)
    v2_fp = rate(detect_rrn_v2b, neg["무작위 13자리"])
    v3_fp = rate(detect_rrn_v3, neg["무작위 13자리"])
    v3_old = rate(detect_rrn_v3, rrn_old)
    v3_new = rate(detect_rrn_v3, rrn_new)
    print("  (2) v3 는 오탐을 %.2f%% -> %.2f%% 로 더 낮추지만," % (v2_fp, v3_fp))
    print("      2020-10-13 이후 부여분 탐지율이 %.1f%% -> %.1f%% 로 무너진다." % (v3_old, v3_new))
    print("      오탐을 줄이자고 '못 잡는 주민번호'를 만드는 것은 가드를 약화시키는 것이므로")
    print("      v2b 를 선택한다. 오탐은 더 줄일 수 있지만 유출은 되돌릴 수 없다.")
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
