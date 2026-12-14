"""벤치마크 탐지기 단위 시험

실행:  python test_bench.py
외부 호출 없음. 실제 인물의 번호를 쓰지 않습니다.

이 시험이 지키는 것
------------------
1. _valid_birth 가 실재하지 않는 날짜를 거부한다 (2월 31일 버그 회귀 방지)
2. 윤년·세기 판정이 성별코드에 따라 달라진다 (1900년은 평년, 2000년은 윤년)
3. v2b 가 v2a 보다 좁다 — 날짜 유효성이 실제로 작동한다
4. 유효한 주민등록번호를 놓치지 않는다 (오탐을 줄이다 미탐을 만들지 않았는가)
"""

import sys
if hasattr(sys.stdout, "reconfigure"):  # Windows 콘솔이 cp949 여도 출력이 깨지지 않게
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from bench_regex import (  # noqa: E402
    _is_leap,
    _valid_birth,
    detect_card_v1,
    detect_card_v2,
    detect_rrn_v1,
    detect_rrn_v2a,
    detect_rrn_v2b,
    detect_rrn_v3,
    luhn_ok,
    rrn_checksum_ok,
)

# ---------------------------------------------------------------- _valid_birth


def test_2월_31일은_날짜가_아니다():
    assert _valid_birth(90, 2, 31, 1) is False
    assert _valid_birth(90, 2, 30, 1) is False


def test_31일이_없는_달():
    for mm in (4, 6, 9, 11):
        assert _valid_birth(90, mm, 31, 1) is False, "%d월 31일" % mm


def test_31일이_있는_달():
    for mm in (1, 3, 5, 7, 8, 10, 12):
        assert _valid_birth(90, mm, 31, 1) is True, "%d월 31일" % mm


def test_평년_2월_29일은_거부():
    # 성별코드 1 -> 1900년대. 1991년은 평년
    assert _valid_birth(91, 2, 29, 1) is False


def test_윤년_2월_29일은_허용():
    # 1992년은 윤년
    assert _valid_birth(92, 2, 29, 1) is True


def test_1900년은_윤년이_아니다():
    # 성별코드 1,2 -> 1900년대. 00 = 1900년, 400으로 안 나뉘는 100의 배수
    assert _is_leap(1900) is False
    assert _valid_birth(0, 2, 29, 1) is False


def test_2000년은_윤년이다():
    # 성별코드 3,4 -> 2000년대. 00 = 2000년
    assert _is_leap(2000) is True
    assert _valid_birth(0, 2, 29, 3) is True


def test_같은_날짜도_세기에_따라_판정이_갈린다():
    """성별코드가 세기를 정하므로 윤년 판정이 달라진다."""
    assert _valid_birth(0, 2, 29, 1) is False  # 1900-02-29 없음
    assert _valid_birth(0, 2, 29, 3) is True   # 2000-02-29 있음


def test_월_범위():
    assert _valid_birth(90, 0, 15, 1) is False
    assert _valid_birth(90, 13, 15, 1) is False


def test_일_범위():
    assert _valid_birth(90, 1, 0, 1) is False


def test_성별코드_범위():
    assert _valid_birth(90, 1, 15, 5) is False
    assert _valid_birth(90, 1, 15, 0) is False


# ---------------------------------------------------------------- 탐지기


def test_v2a_는_2월_31일을_통과시킨다():
    """v2a 는 날짜 '모양'만 보는 비교군이다. 이 성질이 유지돼야 비교가 성립한다."""
    assert detect_rrn_v2a("900231-1234567") is True


def test_v2b_는_2월_31일을_거부한다():
    assert detect_rrn_v2b("900231-1234567") is False


def test_v2b_는_유효한_주민번호를_잡는다():
    assert detect_rrn_v2b("900315-1234567") is True
    assert detect_rrn_v2b("900315 1234567") is True
    assert detect_rrn_v2b("9003151234567") is True


def test_v1_은_타임스탬프를_오탐한다():
    """v1 의 오탐을 보여주는 비교군. 2026 epoch ms 의 7번째 자리가 1~4면 걸린다."""
    assert detect_rrn_v1("1767225600000") is False  # 7번째 자리 5
    assert detect_rrn_v1("1767221600000") is True   # 7번째 자리 1 -> 오탐


def test_v2b_는_타임스탬프를_거르다():
    assert detect_rrn_v2b("1767221600000") is False


def test_v3_는_구번호만_잡는다():
    """체크디지트는 2020-10-13 이전 부여분에만 성립한다."""
    base = "9003151"  # 900315 + 성별 1
    valid = None
    for tail in range(100000):
        body = base + "%05d" % tail
        chk = (11 - sum(int(d) * w for d, w in
                        zip(body, [2, 3, 4, 5, 6, 7, 8, 9, 2, 3, 4, 5])) % 11) % 10
        cand = body + str(chk)
        if rrn_checksum_ok(cand):
            valid = cand
            break
    assert valid is not None
    assert detect_rrn_v3(valid) is True
    # 체크디지트를 1 틀리게 만들면 v3 는 놓친다 (v2b 는 잡는다)
    broken = valid[:12] + str((int(valid[12]) + 1) % 10)
    assert detect_rrn_v2b(broken) is True
    assert detect_rrn_v3(broken) is False


# ---------------------------------------------------------------- 카드


def test_luhn():
    assert luhn_ok("4111111111111111") is True
    assert luhn_ok("4111111111111112") is False


def test_카드_v1은_숫자나열을_오탐한다():
    assert detect_card_v1("2021 2022 2023 2024") is True


def test_카드_v2는_숫자나열을_거른다():
    assert detect_card_v2("2021 2022 2023 2024") is False
    assert detect_card_v2("8080 8443 9090 3000") is False


def test_카드_v2는_유효카드를_잡는다():
    assert detect_card_v2("4111 1111 1111 1111") is True
    assert detect_card_v2("4111-1111-1111-1111") is True
    assert detect_card_v2("4111111111111111") is True


def test_카드_v2는_구분자_혼용을_거부한다():
    assert detect_card_v2("4111-1111 1111-1111") is False


def test_카드_v2는_개행을_잇지_않는다():
    assert detect_card_v2("4111 1111\n1111 1111") is False


if __name__ == "__main__":
    passed = failed = 0
    fails = []
    for name in sorted(n for n in dir() if n.startswith("test_")):
        fn = globals()[name]
        try:
            fn()
            passed += 1
        except Exception as e:
            failed += 1
            fails.append("%s -> %s: %s" % (name, type(e).__name__, str(e)[:70]))
    for f in fails:
        print("  FAIL", f)
    print()
    print("결과: %d passed, %d failed" % (passed, failed))
    sys.exit(1 if failed else 0)
