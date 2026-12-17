"""두 가드레일이 공유하는 텍스트 탐색 도구.

`pii_masking` 과 `secret_blocking` 은 **같은 두 가지 구멍**을 갖고 있었다.
어느 한쪽에서만 고치면 다른 쪽은 조용히 통과시키므로, 여기 한 번만 둔다.

  ① Anthropic `/v1/messages` 의 최상위 `system` 필드를 검사하지 않았다.
  ② `type == "text"` 블록만 검사해서 `tool_result`·`document` 안의 텍스트가
     그대로 지나갔다. 에이전트 작업에서 도구 결과는 가장 숫자가 빽빽한 텍스트다.

`stream_split` 은 원래 `pii_masking` 안에 있던 함수를 패턴·치환함수만 바꿔 쓸 수
있게 일반화한 것이다. 스트리밍 응답에서 비밀값을 치환하려면 같은 알고리즘이
필요한데, 보안에 직결되는 로직을 두 벌로 두면 한쪽만 고쳐지는 날이 온다.
"""

from __future__ import annotations

import re
from typing import Any, Callable, Iterator, Pattern

# 공백 없이 이어지는 토큰 중간에서 자르지 않도록 뒤로 물러나는 한계(문자).
# 무한히 보류하지 않기 위한 상한이다.
MAX_WALK_BACK = 256

# 중첩 한계. tool_result 안에 tool_result 가 들어오는 입력으로 재귀가 폭주하지
# 않게 막는다. 실제 형식에서 2단계를 넘을 일이 없다.
MAX_DEPTH = 6


def text_slots(owner: Any, key: Any, _depth: int = 0) -> Iterator[tuple[Any, Any]]:
    """`owner[key]` 아래에서 검사 대상 텍스트가 든 (컨테이너, 키) 쌍을 모두 낸다.

    읽기는 `c[k]`, 쓰기는 `c[k] = new` 로 한다. 제자리 치환이 가능해야 하므로
    문자열 자체가 아니라 그걸 담고 있는 자리를 돌려준다.

    처리하는 형식:
      * 문자열                          → 그 자리
      * 블록 리스트의 `type == "text"`   → 블록의 `text`
      * `type == "tool_result"`         → 그 `content` 로 재귀(문자열·리스트 모두)
      * `type == "document"` 의 평문 소스 → `source.data`

    **일부러 건드리지 않는 것**: `image` 와 base64 `document` 의 `source.data`.
    base64 바이트열에 정규식을 돌리면 비용만 들고 의미 있는 탐지가 되지 않는다.
    첨부 안의 PII 는 이 가드레일의 범위 밖이고, README 에 그렇게 적어 둔다.
    """
    if _depth > MAX_DEPTH:
        return

    try:
        value = owner[key] if isinstance(owner, dict) else None
    except (TypeError, KeyError):
        return
    if value is None:
        return

    if isinstance(value, str):
        yield owner, key
        return

    if not isinstance(value, list):
        return

    for block in value:
        if not isinstance(block, dict):
            continue
        btype = block.get("type")
        if btype == "text":
            if isinstance(block.get("text"), str):
                yield block, "text"
        elif btype == "tool_result":
            yield from text_slots(block, "content", _depth + 1)
        elif btype == "document":
            source = block.get("source")
            if isinstance(source, dict) and source.get("type") == "text":
                if isinstance(source.get("data"), str):
                    yield source, "data"
        # image / base64 document: 위 docstring 참조 — 의도적으로 건너뛴다


def collect_texts(owner: Any, key: Any) -> list[str]:
    """`owner[key]` 아래의 검사 대상 텍스트를 읽기 전용으로 모은다."""
    return [c[k] for c, k in text_slots(owner, key)]


def transform_texts(owner: Any, key: Any,
                    transform: Callable[[str], tuple[str, Any]]) -> list[Any]:
    """`owner[key]` 아래의 텍스트를 제자리에서 치환하고, 변경분의 정보를 모은다.

    `transform` 은 `(새 텍스트, 정보)` 를 돌려줘야 한다 — `mask_text` 와
    `redact_secrets` 가 둘 다 그 모양이다. 정보가 비어 있으면(=탐지 없음)
    원본에 쓰지 않는다.
    """
    info: list[Any] = []
    for container, k in text_slots(owner, key):
        new, found = transform(container[k])
        if found:
            container[k] = new
            info.append(found)
    return info


def stream_split(buf: str,
                 patterns: list[Pattern],
                 transform: Callable[[str], str],
                 tail_hold: int,
                 token_chars: Pattern) -> tuple[str, str]:
    """스트리밍 버퍼를 (지금 내보낼 치환된 텍스트, 계속 보류할 원문)으로 나눈다.

    규칙 두 가지만 지키면 유출도, 조각남도 없다.

    ① **꼬리 근처에서 끝나는 매치는 미룬다.** "manager@company.co" 는 그 자체로
       완성돼 보이지만 다음 조각에 ".kr" 이 더 붙을 수 있다. 여기서 치환하면
       "[마스킹:이메일].kr" 이 되어 꼬리가 노출된다(실제 발생). 끝에서
       `tail_hold` 안에 끝나는 매치는 아직 자라는 중일 수 있으므로 보류한다.
    ② **매치를 가로지르는 위치에서는 자르지 않는다.** 자를 위치가 어떤 매치의
       중간이면 그 매치 시작 전으로 물러난다. 안 그러면 앞부분만 치환 없이
       나가서 유출된다. 뒤로 물러나는 것은 항상 안전하다(내보내지 않으므로).

    자른 뒤에는 비스트리밍과 **같은 함수**를 그대로 적용한다. 그래서
    "스트리밍 결과 == 비스트리밍 결과" 불변식이 성립한다.

    남는 한계: 길이 상한이 없는 매치(이메일, JWT)가 `MAX_WALK_BACK` 을 넘는
    공백 없는 토큰 안에서 조각 경계에 걸리면 앞부분이 먼저 나갈 수 있다.
    """
    limit = len(buf) - tail_hold          # 이 위치 이후에 끝나는 매치는 미룸(①)
    if limit <= 0:
        return "", buf

    spans = [(m.start(), m.end()) for pattern in patterns for m in pattern.finditer(buf)]

    cut = limit
    for st, en in spans:
        if en > limit:
            cut = min(cut, st)            # ①

    # ② 매치를 가로지르면 그 앞으로 물러난다 (물러난 뒤 또 걸릴 수 있어 반복)
    changed = True
    while changed and cut > 0:
        changed = False
        for st, en in spans:
            if st < cut < en:
                cut = st
                changed = True
    if cut <= 0:
        return "", buf

    # 공백 없이 이어지는 토큰 중간에서 자르지 않도록 추가로 물러남
    walked = 0
    while cut > 0 and walked < MAX_WALK_BACK and token_chars.match(buf[cut - 1]):
        cut -= 1
        walked += 1
    if cut <= 0:
        return "", buf

    return transform(buf[:cut]), buf[cut:]


# --------------------------------------------------------------------------
# LiteLLM 응답·스트리밍 조각 접근자
#
# LiteLLM 은 경로에 따라 pydantic 객체를 주기도 하고 dict 를 주기도 한다.
# 한쪽만 처리하면 다른 경로에서 조용히 통과된다(실제로 그랬다). 응답 형식도
# 두 가지다 — OpenAI `choices[].message.content` 와 Anthropic `content[].text`.
# 처음에는 OpenAI 형식만 처리해서 **실사용 경로(Claude Code 는 전부
# /v1/messages)에서 응답 검사가 전혀 동작하지 않았다**(2026-10-27 발견).
# --------------------------------------------------------------------------


def get(obj: Any, name: str) -> Any:
    """객체 속성과 딕셔너리 키를 같은 방식으로 읽는다."""
    if obj is None:
        return None
    if isinstance(obj, dict):
        return obj.get(name)
    return getattr(obj, name, None)


def set_(obj: Any, name: str, value: Any) -> bool:
    """객체 속성 / 딕셔너리 키에 값을 쓴다. 성공하면 True."""
    if obj is None:
        return False
    try:
        if isinstance(obj, dict):
            obj[name] = value
        else:
            setattr(obj, name, value)
        return True
    except Exception:
        return False


def has_field(obj: Any, name: str) -> bool:
    """값이 None 이어도 '그 자리가 있는지'를 본다."""
    if obj is None:
        return False
    if isinstance(obj, dict):
        return name in obj
    return hasattr(obj, name)


def chunk_text(chunk: Any) -> str:
    """스트리밍 조각에서 텍스트를 꺼낸다(없으면 빈 문자열)."""
    try:
        for choice in get(chunk, "choices") or []:
            content = get(get(choice, "delta"), "content")
            if isinstance(content, str):
                return content
        text = get(get(chunk, "delta"), "text")
        if isinstance(text, str):
            return text
    except Exception:
        pass
    return ""


def can_carry_text(chunk: Any) -> bool:
    """이 조각에 텍스트를 실을 수 있는가.

    Anthropic 스트림의 message_start·message_stop·ping 같은 이벤트는 텍스트
    자리가 없다. 거기에 보류분을 쓰려 하면 조용히 버려져서 **응답 끝부분이
    사라진다.**
    """
    for choice in get(chunk, "choices") or []:
        if has_field(get(choice, "delta"), "content"):
            return True
    return has_field(get(chunk, "delta"), "text")


def set_chunk_text(chunk: Any, text: str) -> None:
    """스트리밍 조각의 텍스트를 교체한다."""
    try:
        for choice in get(chunk, "choices") or []:
            delta = get(choice, "delta")
            if has_field(delta, "content"):
                set_(delta, "content", text)
                return
        delta = get(chunk, "delta")
        if has_field(delta, "text"):
            set_(delta, "text", text)
    except Exception:
        pass


def is_final(chunk: Any) -> bool:
    """이 조각이 마지막인지 판단.

    OpenAI    : choices[].finish_reason
    Anthropic : type == "message_stop", 또는 message_delta 의 stop_reason
    """
    try:
        for choice in get(chunk, "choices") or []:
            if get(choice, "finish_reason"):
                return True
        if get(chunk, "type") == "message_stop":
            return True
        if get(get(chunk, "delta"), "stop_reason"):
            return True
    except Exception:
        pass
    return False


def transform_response(response: Any,
                       transform: Callable[[str], tuple[str, Any]]) -> list[Any]:
    """비스트리밍 응답의 텍스트를 제자리에서 치환하고 변경분 정보를 모은다.

    OpenAI 형식과 Anthropic 형식을 모두 처리한다. 둘 중 하나만 처리하면 실사용
    경로에서 아무 일도 일어나지 않는다 — 위 주석의 2026-10-27 건이 그것이다.
    """
    info: list[Any] = []

    for choice in get(response, "choices") or []:
        message = get(choice, "message")
        content = get(message, "content") if message is not None else None
        if isinstance(content, str):
            new, found = transform(content)
            if found:
                set_(message, "content", new)
                info.append(found)

    blocks = get(response, "content")
    if isinstance(blocks, list):
        for block in blocks:
            text = get(block, "text")
            if isinstance(text, str):
                new, found = transform(text)
                if found:
                    set_(block, "text", new)
                    info.append(found)

    return info
