"""PII 마스킹 로직 단위 테스트 (프록시 없이 순수 함수 검증)

실행: python -m pytest tests/ -v   또는   python tests/test_pii_masking.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[0].parent))

from guardrails.pii_masking import mask_text


def test_주민등록번호():
    masked, counts = mask_text("제 주민번호는 900101-1234567 입니다")
    assert "900101" not in masked
    assert counts == {"주민등록번호": 1}


def test_휴대폰번호():
    masked, counts = mask_text("연락처: 010-1234-5678")
    assert "010-1234-5678" not in masked
    assert counts == {"휴대폰번호": 1}


def test_이메일():
    masked, counts = mask_text("메일은 hong.gildong@example.co.kr 로 주세요")
    assert "@" not in masked
    assert counts == {"이메일": 1}


def test_신용카드번호():
    # 인수 기준: "16자리 숫자 형식"이 아니라 "유효한 카드번호"를 마스킹한다.
    # (BIN 접두 + Luhn 체크섬). 2026-11-16 변경 — 그 전에는 1234-5678-9012-3456
    # 같은 임의의 숫자열도 마스킹했고, 그 때문에 연도·포트·금액 나열이
    # 대량 오탐됐다. test_오탐_* 들이 그 회귀를 막는다.
    masked, counts = mask_text("카드번호 4111-1111-1111-1111 결제")
    assert "4111-1111-1111-1111" not in masked
    assert counts == {"신용카드번호": 1}


def test_신용카드번호_구분자_없는_형식():
    masked, counts = mask_text("카드 5500000000000004 결제")
    assert "5500000000000004" not in masked
    assert counts == {"신용카드번호": 1}


def test_오탐_체크섬_틀린_번호():
    """BIN 접두는 맞지만 Luhn 체크섬이 틀린 숫자열은 카드번호가 아니다.

    실제 카드번호는 예외 없이 Luhn 을 통과한다. 이 테스트가 깨지면
    PII_VALIDATORS 의 Luhn 검증이 빠진 것이다.
    """
    text = "참조번호 4111 1111 1111 1112 입니다"
    masked, counts = mask_text(text)
    assert masked == text
    assert counts == {}


def test_오탐_연도_나열():
    text = "연도별 실적: 2021 2022 2023 2024"
    masked, counts = mask_text(text)
    assert masked == text
    assert counts == {}


def test_오탐_포트_목록():
    text = "개방 포트 8080 8443 9090 3000 확인"
    masked, counts = mask_text(text)
    assert masked == text
    assert counts == {}


def test_오탐_금액_표():
    text = "매출 1250 1380 1420 1590 원"
    masked, counts = mask_text(text)
    assert masked == text
    assert counts == {}


def test_오탐_숫자_나열_개행():
    """실제로 터졌던 사례(2026-11-16).

    1~2000 을 한 줄에 하나씩 출력시키면, 구 패턴의 문자클래스에 들어 있던
    공백 메타문자가 개행까지 포함하는 바람에 4자리 숫자 4개가 카드번호로
    판정돼 250건이 마스킹됐다. 게이트웨이 로그의 경고와 건수가 일치했다.
    """
    text = chr(10).join(str(i) for i in range(1, 2001))
    masked, counts = mask_text(text)
    assert masked == text
    assert counts == {}


def test_복합():
    text = "홍길동(900101-1234567, 010-1234-5678, hong@test.com)이 문의함"
    masked, counts = mask_text(text)
    assert counts == {"주민등록번호": 1, "휴대폰번호": 1, "이메일": 1}


def test_일반_텍스트는_그대로():
    text = "오늘 회의는 2026년 7월 14일 14시입니다"
    masked, counts = mask_text(text)
    assert masked == text
    assert counts == {}


# --- 주민등록번호 날짜 유효성 (2026-12-13 추가) ---
# 정규식은 월과 일을 따로 검사하므로 2월 31일을 통과시킨다. _valid_rrn 이 막는다.


def test_주민번호_2월_31일은_마스킹하지_않는다():
    text = "값 900231-1234567 확인"
    masked, counts = mask_text(text)
    assert masked == text
    assert counts == {}


def test_주민번호_31일_없는_달():
    for mm in ("04", "06", "09", "11"):
        text = "값 90%s31-1234567 확인" % mm
        masked, counts = mask_text(text)
        assert masked == text, "%s월 31일이 마스킹됨" % mm


def test_주민번호_평년_2월_29일은_마스킹하지_않는다():
    # 성별코드 1 -> 1900년대. 1991년은 평년
    text = "값 910229-1234567 확인"
    masked, counts = mask_text(text)
    assert masked == text


def test_주민번호_윤년_2월_29일은_마스킹한다():
    masked, counts = mask_text("값 920229-1234567 확인")
    assert counts == {"주민등록번호": 1}


def test_주민번호_세기에_따라_윤년_판정이_갈린다():
    # 성별코드가 세기를 정한다. 1900년은 평년, 2000년은 윤년
    m1, c1 = mask_text("값 000229-1234567 확인")   # 1900-02-29 -> 없음
    m3, c3 = mask_text("값 000229-3234567 확인")   # 2000-02-29 -> 있음
    assert c1 == {}
    assert c3 == {"주민등록번호": 1}


def test_주민번호_타임스탬프_오탐하지_않는다():
    # 2026 epoch ms. 7번째 자리가 1이라 구 패턴은 오탐했다
    text = "요청 시각 1767221600000 기준"
    masked, counts = mask_text(text)
    assert masked == text


def test_주민번호_개행으로_이어진_숫자는_오탐하지_않는다():
    # 6자리/7자리 수치 테이블이 줄을 넘어 이어붙던 오탐.
    # 날짜가 유효한 조합이라야 구분자(개행 제외)만을 시험할 수 있다.
    # 900101 은 1990-01-01 로 유효하므로, 개행을 구분자로 허용하면 마스킹된다.
    text = "900101\n1234567"
    masked, counts = mask_text(text)
    assert masked == text, "개행이 구분자로 쓰여 수치 테이블이 훼손됨"
    assert counts == {}


def test_주민번호_유효한_날짜는_계속_마스킹한다():
    for v in ("900101-1234567", "900101 1234567", "9001011234567",
              "001231-3234567", "991231-2234567"):
        masked, counts = mask_text("값 %s 확인" % v)
        assert counts == {"주민등록번호": 1}, v


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"PASS  {name}")
    print("모든 단위 테스트 통과")
