"""Anthropic 형식(/v1/messages) 응답 PII 마스킹 단위 테스트

왜 필요한가: Claude Code(CLI·VS Code·데스크톱 앱)는 전부 /v1/messages 를 쓴다.
가드레일이 OpenAI 형식(choices[].message.content)만 보던 동안 **실사용 경로에서
응답 마스킹이 전혀 동작하지 않았다**(2026-10-27 실측 확인). 훅은 호출되고 있었지만
형태가 달라 조용히 통과시켰다.

실행: python tests/test_pii_streaming_anthropic.py
"""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[0].parent))

from guardrails.pii_masking import PIIMaskingGuardrail


# --- Anthropic 응답/이벤트를 흉내내는 최소 구조 (dict 형태) ------------------
def block(text):
    return {"type": "text", "text": text}


def msg(blocks):
    return {"type": "message", "role": "assistant", "content": blocks}


def ev_delta(text):
    return {"type": "content_block_delta", "index": 0,
            "delta": {"type": "text_delta", "text": text}}


def ev_start():
    return {"type": "message_start", "message": {"id": "msg_x"}}


def ev_block_stop():
    return {"type": "content_block_stop", "index": 0}


def ev_stop():
    return {"type": "message_stop"}


async def _agen(items):
    for i in items:
        yield i


def run_stream(events):
    """이벤트를 흘려보내고 클라이언트가 조립하게 될 텍스트를 반환."""
    g = PIIMaskingGuardrail()

    async def go():
        out = []
        async for e in g.async_post_call_streaming_iterator_hook(
            user_api_key_dict=None, response=_agen(events), request_data={}
        ):
            if e.get("type") == "content_block_delta":
                t = (e.get("delta") or {}).get("text")
                if isinstance(t, str):
                    out.append(t)
        return "".join(out)

    return asyncio.run(go())


# --- 비스트리밍 --------------------------------------------------------------
def test_비스트리밍_Anthropic_형식_마스킹():
    g = PIIMaskingGuardrail()
    r = msg([block("담당자 010-9999-8888, 메일 manager@company.co.kr 입니다")])
    out = asyncio.run(g.async_post_call_success_hook(
        data={}, user_api_key_dict=None, response=r))
    text = out["content"][0]["text"]
    assert "010-9999-8888" not in text and "@" not in text, text
    assert "[마스킹:휴대폰번호]" in text and "[마스킹:이메일]" in text, text


def test_비스트리밍_OpenAI_형식도_계속_동작():
    """한쪽을 고치다 다른 쪽을 깨뜨리지 않았는지."""
    class M:
        content = "연락처 010-1234-5678"
    class C:
        message = M()
    class R:
        choices = [C()]
    r = R()
    g = PIIMaskingGuardrail()
    asyncio.run(g.async_post_call_success_hook(
        data={}, user_api_key_dict=None, response=r))
    assert "010-1234-5678" not in r.choices[0].message.content
    assert "[마스킹:휴대폰번호]" in r.choices[0].message.content


# --- 스트리밍 ----------------------------------------------------------------
def test_스트리밍_조각경계에_걸친_번호():
    got = run_stream([ev_start(), ev_delta("연락처는 010-9999-"),
                      ev_delta("8888 입니다"), ev_block_stop(), ev_stop()])
    assert "010-9999-8888" not in got, got
    assert "[마스킹:휴대폰번호]" in got, got


def test_스트리밍_마지막_글자가_사라지지_않는다():
    """message_stop 은 텍스트를 실을 수 없다. 거기에 보류분을 쓰려 하면
    응답 끝부분이 조용히 사라진다(발견·수정한 결함)."""
    got = run_stream([ev_start(), ev_delta("짧은답변"), ev_block_stop(), ev_stop()])
    assert got == "짧은답변", repr(got)


def test_스트리밍_PII_없으면_원문_그대로():
    pieces = ["오늘 회의는 ", "2026년 10월 27일 ", "14시입니다"]
    got = run_stream([ev_start()] + [ev_delta(p) for p in pieces] + [ev_block_stop(), ev_stop()])
    assert got == "".join(pieces), repr(got)


def test_스트리밍_한글자씩_쪼개진_주민등록번호():
    text = "주민번호 900101-1234567 확인"
    got = run_stream([ev_start()] + [ev_delta(c) for c in text] + [ev_block_stop(), ev_stop()])
    assert "900101" not in got, got
    assert "[마스킹:주민등록번호]" in got, got


def test_스트리밍_종료이벤트_없이_끝나도_전달():
    got = run_stream([ev_start(), ev_delta("종료신호 없이 끝남")])
    assert got == "종료신호 없이 끝남", repr(got)


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"PASS  {name}")
    print("Anthropic 형식 마스킹 테스트 전원 통과")
