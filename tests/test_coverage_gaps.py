"""검사 범위 구멍 3건에 대한 시험 (2026-12-17 막음)

README 에 "알려진 미처리 경로"로 적혀 있던 세 가지다. 소스를 읽으면 보이는
것들이라 공개 저장소에 적어 뒀고, 그 다음에 막았다.

  ① Anthropic `/v1/messages` 의 최상위 `system` 필드 미검사
  ② `type == "text"` 블록만 검사 — `tool_result`·`document` 안의 텍스트 통과
  ③ 인증정보 차단이 `pre_call` 전용 — 응답 미검사

①②는 두 가드레일이 공유하던 구멍이라 양쪽 모두 시험한다. 탐색 로직은
`guardrails/_textscan.py` 에 한 번만 있다.

실행: python -m pytest tests/test_coverage_gaps.py -v
      python tests/test_coverage_gaps.py
"""

import asyncio
import copy
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[0].parent))

from guardrails.pii_masking import PIIMaskingGuardrail
from guardrails.secret_blocking import SecretBlockingGuardrail, process_messages

# 테스트용 가짜 값 — 실제 자격증명이 아님
FAKE_KEY = "sk-ant-api03-FAKEFAKEFAKEFAKE1234567890"
RRN = "900101-1234567"


def _pre_call(guard, data):
    """pre_call 훅을 돌리고 (반환 데이터, 발생한 예외)를 준다."""
    try:
        return asyncio.run(guard.async_pre_call_hook(
            user_api_key_dict=None, cache=None, data=data, call_type="completion",
        )), None
    except Exception as exc:
        return None, exc


def _blob(obj) -> str:
    """중첩 구조 전체를 한 문자열로 눌러서 원문이 남았는지 본다."""
    return repr(obj)


# ===========================================================================
# ① 최상위 system 필드
# ===========================================================================


def test_system_문자열의_PII가_마스킹된다():
    data = {"system": f"담당자 주민번호는 {RRN} 입니다", "messages": []}
    out, exc = _pre_call(PIIMaskingGuardrail(), data)
    assert exc is None
    assert "900101" not in _blob(out)
    assert "[마스킹:주민등록번호]" in out["system"]


def test_system_블록리스트의_PII가_마스킹된다():
    data = {"system": [{"type": "text", "text": f"기준 {RRN}"}], "messages": []}
    out, exc = _pre_call(PIIMaskingGuardrail(), data)
    assert exc is None
    assert "900101" not in _blob(out)


def test_system_의_인증정보는_차단이_아니라_치환된다():
    """system 은 사용자가 턴마다 고칠 수 없다. 400 을 내면 복구 불가능한 대화가 된다."""
    data = {
        "system": f"내부 도구 키: {FAKE_KEY}",
        "messages": [{"role": "user", "content": "안녕"}],
    }
    out, exc = _pre_call(SecretBlockingGuardrail(), data)
    assert exc is None, f"system 때문에 차단되면 안 된다: {exc}"
    assert FAKE_KEY not in _blob(out)
    assert "[차단:" in out["system"]


def test_system_이_없어도_깨지지_않는다():
    data = {"messages": [{"role": "user", "content": "안녕"}]}
    for guard in (PIIMaskingGuardrail(), SecretBlockingGuardrail()):
        out, exc = _pre_call(guard, copy.deepcopy(data))
        assert exc is None


# ===========================================================================
# ② tool_result / document 안의 텍스트
# ===========================================================================


def _tool_result_message(text, role="user"):
    return {
        "role": role,
        "content": [{
            "type": "tool_result",
            "tool_use_id": "toolu_01",
            "content": [{"type": "text", "text": text}],
        }],
    }


def test_tool_result_안의_PII가_마스킹된다():
    data = {"messages": [_tool_result_message(f"조회 결과: {RRN}")]}
    out, exc = _pre_call(PIIMaskingGuardrail(), data)
    assert exc is None
    assert "900101" not in _blob(out)


def test_tool_result_가_문자열이어도_마스킹된다():
    msg = {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": "t", "content": f"출력: {RRN}"},
    ]}
    out, exc = _pre_call(PIIMaskingGuardrail(), {"messages": [msg]})
    assert exc is None
    assert "900101" not in _blob(out)


def test_document_평문_소스의_PII가_마스킹된다():
    msg = {"role": "user", "content": [{
        "type": "document",
        "source": {"type": "text", "media_type": "text/plain", "data": f"명부 {RRN}"},
    }]}
    out, exc = _pre_call(PIIMaskingGuardrail(), {"messages": [msg]})
    assert exc is None
    assert "900101" not in _blob(out)


def test_image_블록은_건드리지_않고_통과한다():
    """base64 바이트열에 정규식을 돌리지 않는다. 깨지지도 않아야 한다."""
    payload = "iVBORw0KGgoAAAANSUhEUg" * 4
    msg = {"role": "user", "content": [
        {"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                     "data": payload}},
        {"type": "text", "text": f"이 사진 속 번호 {RRN}"},
    ]}
    out, exc = _pre_call(PIIMaskingGuardrail(), {"messages": [msg]})
    assert exc is None
    assert out["messages"][0]["content"][0]["source"]["data"] == payload
    assert "900101" not in out["messages"][0]["content"][1]["text"]


def test_새_입력의_tool_result_인증정보는_차단된다():
    blocked, redacted = process_messages([_tool_result_message(f"빌드 로그: {FAKE_KEY}")])
    assert blocked, "tool_result 안의 키가 새 입력에서 탐지돼야 한다"


def test_이력의_tool_result_인증정보는_치환된다():
    messages = [
        _tool_result_message(f"빌드 로그: {FAKE_KEY}"),
        {"role": "assistant", "content": "확인했습니다"},
        {"role": "user", "content": "그래서 왜 실패했어?"},
    ]
    blocked, redacted = process_messages(messages)
    assert not blocked
    assert redacted
    assert FAKE_KEY not in _blob(messages)


def test_중첩이_깊어도_멈춘다():
    """tool_result 가 서로를 품는 입력으로 재귀가 폭주하지 않아야 한다."""
    block = {"type": "tool_result", "content": [{"type": "text", "text": "끝"}]}
    for _ in range(40):
        block = {"type": "tool_result", "content": [block]}
    out, exc = _pre_call(PIIMaskingGuardrail(), {"messages": [
        {"role": "user", "content": [block]},
    ]})
    assert exc is None


# ===========================================================================
# ③ 응답의 인증정보
# ===========================================================================


class _Msg:
    def __init__(self, content):
        self.content = content


class _Choice:
    def __init__(self, content, finish_reason=None):
        self.message = _Msg(content)
        self.finish_reason = finish_reason


class _OpenAIResponse:
    def __init__(self, content):
        self.choices = [_Choice(content)]


class _AnthropicBlock:
    def __init__(self, text):
        self.type = "text"
        self.text = text


class _AnthropicResponse:
    def __init__(self, text):
        self.content = [_AnthropicBlock(text)]


def _post_call(response):
    return asyncio.run(SecretBlockingGuardrail().async_post_call_success_hook(
        data={}, user_api_key_dict=None, response=response,
    ))


def test_응답_openai형식의_인증정보가_치환된다():
    r = _post_call(_OpenAIResponse(f"설정값은 {FAKE_KEY} 입니다"))
    assert FAKE_KEY not in r.choices[0].message.content
    assert "[차단:" in r.choices[0].message.content


def test_응답_anthropic형식의_인증정보가_치환된다():
    """Claude Code 는 전부 /v1/messages 다. 이쪽이 실사용 경로."""
    r = _post_call(_AnthropicResponse(f"키: {FAKE_KEY}"))
    assert FAKE_KEY not in r.content[0].text
    assert "[차단:" in r.content[0].text


def test_깨끗한_응답은_그대로_둔다():
    original = "다음 분기 계획을 정리했습니다."
    r = _post_call(_AnthropicResponse(original))
    assert r.content[0].text == original


# --- 스트리밍 ---------------------------------------------------------------


class _SDelta:
    def __init__(self, content):
        self.content = content


class _SChoice:
    def __init__(self, content, finish_reason=None):
        self.delta = _SDelta(content)
        self.finish_reason = finish_reason


class _SChunk:
    def __init__(self, content, finish_reason=None):
        self.choices = [_SChoice(content, finish_reason)]


async def _agen(chunks):
    for c in chunks:
        yield c


def _run_stream(pieces):
    """조각들을 흘려보내고 클라이언트가 받는 전체 문자열을 돌려준다."""
    chunks = [_SChunk(p) for p in pieces] + [_SChunk("", finish_reason="stop")]
    guard = SecretBlockingGuardrail()

    async def go():
        out = []
        async for c in guard.async_post_call_streaming_iterator_hook(
            user_api_key_dict=None, response=_agen(chunks), request_data={},
        ):
            for ch in c.choices:
                if isinstance(ch.delta.content, str):
                    out.append(ch.delta.content)
        return "".join(out)

    return asyncio.run(go())


def _run_pii_stream(pieces):
    """PII 마스킹 스트리밍 훅을 통과시킨 전체 문자열."""
    chunks = [_SChunk(p) for p in pieces] + [_SChunk("", finish_reason="stop")]
    guard = PIIMaskingGuardrail()

    async def go():
        out = []
        async for c in guard.async_post_call_streaming_iterator_hook(
            user_api_key_dict=None, response=_agen(chunks), request_data={},
        ):
            for ch in c.choices:
                if isinstance(ch.delta.content, str):
                    out.append(ch.delta.content)
        return "".join(out)

    return asyncio.run(go())


def test_스트리밍_응답의_인증정보가_치환된다():
    got = _run_stream(["키는 ", FAKE_KEY, " 입니다"])
    assert FAKE_KEY not in got
    assert "[차단:" in got


def test_스트리밍_조각_경계에_걸친_키도_치환된다():
    """조각 단위로 검사하면 못 잡는 경로. 이것 때문에 꼬리를 보류한다."""
    half = len(FAKE_KEY) // 2
    got = _run_stream(["설정: ", FAKE_KEY[:half], FAKE_KEY[half:], " 끝"])
    assert FAKE_KEY not in got
    assert "[차단:" in got


def test_스트리밍_본문이_사라지지_않는다():
    got = _run_stream(["안녕하세요. ", "오늘 일정은 ", "오후 3시입니다."])
    assert got == "안녕하세요. 오늘 일정은 오후 3시입니다."


# ===========================================================================
# 꼬리 보류보다 긴 매치 — walk-back 이 지키는 경로
#
# 보류 길이(PII 48자 / 비밀값 64자)는 길이 상한이 있는 패턴을 기준으로 정했다.
# 이메일과 JWT 는 상한이 없어서 보류만으로는 부족하고, "공백 없는 토큰 중간에서
# 자르지 않는다"는 두 번째 규칙이 막는다. 변이 시험에서 그 규칙을 없애도
# 아무것도 실패하지 않아서(2026-12-17) 아래 두 건을 추가했다.
# ===========================================================================

LONG_EMAIL = "site.reliability.engineering.oncall.rotation@subdomain.example.co.kr"
LONG_JWT = (
    "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9"
    ".eyJzdWIiOiIxMjM0NTY3ODkwIiwibmFtZSI6IkZBS0UgVE9LRU4iLCJpYXQiOjE1MTYyMzkwMjJ9"
    ".FAKEfakeFAKEfakeFAKEfakeFAKEfakeFAKEfake1234"
)


def test_보류보다_긴_이메일이_조각경계에서_새지_않는다():
    from guardrails.pii_masking import TAIL_HOLD
    assert len(LONG_EMAIL) > TAIL_HOLD, "이 시험의 전제가 깨졌다"
    half = len(LONG_EMAIL) // 2
    got = _run_pii_stream(["연락처 ", LONG_EMAIL[:half], LONG_EMAIL[half:], " 입니다"])
    assert LONG_EMAIL not in got
    # 앞부분만 먼저 나가는 것도 유출이다
    assert LONG_EMAIL[:half] not in got


def test_보류보다_긴_JWT가_조각경계에서_새지_않는다():
    from guardrails.secret_blocking import TAIL_HOLD
    assert len(LONG_JWT) > TAIL_HOLD, "이 시험의 전제가 깨졌다"
    half = len(LONG_JWT) // 2
    got = _run_stream(["토큰: ", LONG_JWT[:half], LONG_JWT[half:], " 끝"])
    assert LONG_JWT not in got
    assert LONG_JWT[:half] not in got


def test_매치를_가로지르는_위치에서_자르지_않는다():
    """이메일 매치가 카드번호 **안에서** 시작하면, 자를 위치가 카드 한가운데가 된다.

    "4111 1111 1111 1111.oncall@..." 에서 이메일의 앞부분(`[A-Za-z0-9._%+-]+`)은
    공백 앞까지만 거슬러 올라가므로 매치가 카드 마지막 묶음에서 시작한다. 꼬리
    보류는 이메일 때문에 자를 위치를 그 시작점으로 당기는데, 그 지점은 카드
    매치의 한가운데다. 가로지르기 방지가 없으면 `'...4111 1111 1111 '` 이
    마스킹 없이 먼저 나간다 — 카드 15자리 유출이다(2026-12-17 실측).
    """
    card = "4111 1111 1111 1111"
    pieces = ["...", card, ".oncall@subdomain.example.co.kr", " " * 18]
    got = _run_pii_stream(pieces)
    assert "4111 1111 1111" not in got, f"카드 앞자리가 샜다: {got!r}"
    # 스트리밍 결과 == 비스트리밍 결과 불변식
    from guardrails.pii_masking import mask_text
    assert got == mask_text("".join(pieces))[0]


if __name__ == "__main__":
    import traceback
    passed = failed = 0
    for name, fn in sorted(globals().items()):
        if not name.startswith("test_") or not callable(fn):
            continue
        try:
            fn()
            passed += 1
        except Exception:
            failed += 1
            print(f"FAIL {name}")
            traceback.print_exc()
    print(f"결과: {passed} passed, {failed} failed")
    sys.exit(1 if failed else 0)
