"""스트리밍 응답 PII 마스킹 단위 테스트

왜 필요한가: 스트리밍은 응답이 조각(chunk)으로 오므로 PII가 조각 경계에 걸리면
조각 단위 검사로는 못 잡는다. Claude Code 등은 기본이 스트리밍이라 이 경로가 실제
사용 경로다. (비스트리밍 훅만 있던 상태를 2026-09-29에 발견·수정)

실행: python -m pytest tests/test_pii_streaming.py -v
      python tests/test_pii_streaming.py
"""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[0].parent))

from guardrails.pii_masking import PIIMaskingGuardrail, TAIL_HOLD, mask_text


# --- LiteLLM 스트리밍 조각을 흉내내는 최소 객체 -----------------------------
class _Delta:
    def __init__(self, content):
        self.content = content


class _Choice:
    def __init__(self, content, finish_reason=None):
        self.delta = _Delta(content)
        self.finish_reason = finish_reason


class _Chunk:
    def __init__(self, content, finish_reason=None):
        self.choices = [_Choice(content, finish_reason)]


async def _agen(chunks):
    for c in chunks:
        yield c


def run_stream(pieces, finish=True):
    """텍스트 조각 목록을 스트리밍으로 흘려보내고 클라이언트가 받는 전체 문자열 반환."""
    chunks = [_Chunk(p) for p in pieces]
    if finish:
        chunks.append(_Chunk("", finish_reason="stop"))
    g = PIIMaskingGuardrail()

    async def go():
        out = []
        async for c in g.async_post_call_streaming_iterator_hook(
            user_api_key_dict=None, response=_agen(chunks), request_data={}
        ):
            for ch in c.choices:
                if isinstance(ch.delta.content, str):
                    out.append(ch.delta.content)
        return "".join(out)

    return asyncio.run(go())


# --- 테스트 -----------------------------------------------------------------
def test_조각경계에_걸친_휴대폰번호():
    """가장 중요한 케이스: 번호가 두 조각으로 쪼개져도 마스킹돼야 한다."""
    got = run_stream(["연락처는 010-1234-", "5678 입니다"])
    assert "010-1234-5678" not in got, got
    assert "[마스킹:휴대폰번호]" in got, got


def test_한글자씩_쪼개진_주민등록번호():
    """최악의 경우: 토큰이 한 글자씩 온다."""
    text = "주민번호 900101-1234567 확인"
    got = run_stream(list(text))
    assert "900101" not in got, got
    assert "[마스킹:주민등록번호]" in got, got


def test_조각경계에_걸친_카드번호():
    got = run_stream(["카드 4111-1111-", "1111-1111 결제"])
    assert "1111-1111" not in got, got
    assert "[마스킹:신용카드번호]" in got, got


def test_긴_이메일도_쪼개지지_않는다():
    """이메일은 길이 상한이 없어 TAIL_HOLD를 넘을 수 있다."""
    long_mail = "a" * (TAIL_HOLD + 20) + "@example.co.kr"
    got = run_stream([long_mail[:30], long_mail[30:], " 로 보내주세요"])
    assert "@" not in got, got
    assert "[마스킹:이메일]" in got, got


def test_PII_없는_응답은_원문_그대로():
    pieces = ["오늘 회의는 ", "2026년 7월 14일 ", "14시입니다"]
    got = run_stream(pieces)
    assert got == "".join(pieces), repr(got)


def test_보류분이_끝까지_반드시_전달된다():
    """꼬리를 보류했다가 안 흘려보내면 응답이 잘린다 — 유출보다 눈에 안 띄는 버그."""
    text = "짧은답변"                      # TAIL_HOLD보다 짧아 전부 보류됐다가 flush됨
    got = run_stream([text])
    assert got == text, repr(got)


def test_finish_reason_없이_끝나도_전달된다():
    text = "종료신호없이 끝나는 스트림"
    got = run_stream([text], finish=False)
    assert got == text, repr(got)


def test_여러_PII_혼합():
    got = run_stream(["담당자 010-9999-", "8888, 메일 ", "man@company.co.kr 입니다"])
    assert "010-9999-8888" not in got and "@" not in got, got
    assert "[마스킹:휴대폰번호]" in got and "[마스킹:이메일]" in got, got


def test_도메인_꼬리가_새지_않는다():
    """회귀 방지: manager@company.co 까지 왔을 때 즉시 치환하면
    다음 조각의 '.kr' 이 붙어 '[마스킹:이메일].kr' 이 된다(실제 발생·수정함)."""
    got = run_stream(["메일은 manager@company.co", ".kr 입니다"])
    assert ".kr" not in got, got
    assert "[마스킹:이메일]" in got, got


def test_스트리밍_결과는_비스트리밍과_동일하다():
    """가장 강한 불변식: 어디서 조각이 쪼개져도 최종 텍스트는
    비스트리밍 마스킹 결과와 글자 단위로 같아야 한다.

    조각 분할 위치를 무작위로 200회 바꿔 확인한다. 스트리밍 전용 로직
    (꼬리 보류·미룬 마스킹·flush) 중 하나라도 어긋나면 여기서 잡힌다.
    """
    import random
    random.seed(20260929)          # 실패를 재현할 수 있게 고정
    texts = [
        "담당자 010-9999-8888, 메일 manager@company.co.kr 로 연락주세요",
        "주민번호 900101-1234567 과 카드 4111-1111-1111-1111 확인 부탁드립니다",
        "PII 없는 평범한 문장입니다. 2026년 9월 29일 회의록.",
        "여러 건: a@b.co.kr, 010 1234 5678, 850505-2345678 끝",
    ]
    for text in texts:
        expect, _ = mask_text(text)
        for _ in range(50):
            n = random.randint(1, max(1, len(text) // 3))
            cuts = sorted(random.sample(range(1, len(text)), min(n, len(text) - 1)))
            pieces, prev = [], 0
            for c in cuts:
                pieces.append(text[prev:c]); prev = c
            pieces.append(text[prev:])
            got = run_stream(pieces)
            assert got == expect, (
                "분할 %s / 기대 %r / 실제 %r" % (cuts, expect, got)
            )


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"PASS  {name}")
    print("스트리밍 마스킹 테스트 전원 통과")
