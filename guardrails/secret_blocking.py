"""
인증정보(시크릿) 입력 차단 가드레일

보안 요구사항 4번: "인증정보, API Key, Token ... 입력 금지" 대응.

## 새 입력은 차단, 이력은 마스킹

클라이언트는 턴마다 **메시지 배열 전체를 다시 보냅니다.** 따라서 배열 전체를
검사해 차단하면, 비밀값이 한 번 들어간 대화는 **사용자가 복구할 수 없습니다** —
첨부를 지우려 해도 클라이언트가 이력을 자동으로 다시 실어 보내므로 모든 후속
메시지가 400 이 됩니다. (2026-12-02 실제 발생: 빌드 로그 첨부 후 그 대화 전체가
사용 불가)

그래서 두 경우를 나눕니다.

- **새 입력(가장 마지막 user 메시지)** 에 비밀값이 있으면 → **400 차단**.
  사용자가 자기 입력을 고칠 수 있으므로 즉시 인지시키는 것이 맞습니다.
- **이력**에만 있으면 → **마스킹 후 통과**. 사용자가 지울 수 없는 내용이므로
  차단해도 고칠 방법이 없습니다. 마스킹하면 공급자로는 나가지 않으면서
  대화는 이어집니다.

중간 위치에 비밀값을 넣고 마지막 메시지만 멀쩡하게 만드는 우회 시도 역시
마스킹 대상이므로, **어떤 경우에도 원문이 외부로 나가지 않습니다.**

기밀 키워드(대외비 등)도 같은 규칙을 따릅니다.
키워드 목록은 아래 CONFIDENTIAL_KEYWORDS를 편집하면 됩니다.

## 최상위 system 필드는 차단이 아니라 치환

Anthropic `/v1/messages` 의 `system` 은 `messages` 밖에 있고, **사용자가 턴마다
고칠 수 있는 입력이 아닙니다** — 클라이언트(IDE 확장·CLI)가 매 요청 실어 보냅니다.
그래서 여기서 400 을 내면 이력 차단과 똑같이 복구 불가능한 대화가 됩니다.
위와 같은 이유로 **치환 후 통과**시킵니다.

## 응답도 검사합니다

모델이 인증정보를 되풀이해 내보낼 수 있고(입력 에코, 학습된 형태 생성), 도구
결과가 응답에 섞여 나올 수도 있습니다. 비스트리밍·스트리밍 모두 **치환**합니다.
응답은 이미 생성된 뒤이므로 차단해 봐야 사용자가 고칠 것이 없습니다.

## 남은 미처리 경로

- `image` 와 base64 `document` 의 첨부 바이트열은 검사하지 않습니다.
- 스트리밍에서 길이 상한이 없는 JWT 가 조각 경계에 걸리면 앞부분이 먼저 나갈 수
  있습니다(`_textscan.stream_split` 의 보류 한계).
"""

import copy
import re
from typing import Any, AsyncGenerator, Literal, Optional, Union

from fastapi import HTTPException

from litellm._logging import verbose_proxy_logger
from litellm.caching.caching import DualCache
from litellm.integrations.custom_guardrail import CustomGuardrail
from litellm.proxy._types import UserAPIKeyAuth

from ._textscan import (
    can_carry_text,
    chunk_text,
    collect_texts,
    is_final,
    set_chunk_text,
    stream_split,
    transform_response,
    transform_texts,
)

SECRET_PATTERNS = [
    # sk- 로 시작하는 API 키 (Anthropic, OpenAI, 그리고 우리 게이트웨이 가상 키 포함 —
    # 회사 키라도 프롬프트 본문에 붙여넣는 것 자체가 금지 대상)
    ("API 키(sk-...)", re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}")),
    ("AWS Access Key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("GitHub 토큰", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}\b")),
    ("Slack 토큰", re.compile(r"\bxox[baprs]-[A-Za-z0-9\-]{10,}")),
    ("개인키(PEM)", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("JWT 토큰", re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{5,}")),
]

# 이 단어가 포함된 문서/텍스트는 기밀로 간주하고 차단. 회사 표기 규칙에 맞게 편집.
CONFIDENTIAL_KEYWORDS = [
    "대외비",
    "사내기밀",
    "COMPANY CONFIDENTIAL",
]


# 스트리밍에서 보류할 꼬리 길이(문자). 가장 긴 고정 길이 패턴은 PEM 머리말
# "-----BEGIN ENCRYPTED PRIVATE KEY-----"(37자)이므로 그보다 충분히 커야 한다.
TAIL_HOLD = 64
# 공백 없이 이어지는 토큰(키·토큰 형태) 중간에서 자르지 않도록 뒤로 물러날 때
# 쓰는 문자 집합.
SECRET_CHARS = re.compile(r"[A-Za-z0-9._\-]")


def _stream_split(buf: str) -> tuple[str, str]:
    """스트리밍 버퍼를 (내보낼 치환된 텍스트, 보류할 원문)으로 나눈다."""
    return stream_split(
        buf,
        [pattern for _, pattern in SECRET_PATTERNS],
        lambda t: redact_secrets(t)[0],
        TAIL_HOLD,
        SECRET_CHARS,
    )


def detect_secrets(text: str) -> list[str]:
    """텍스트에서 발견된 시크릿/기밀 항목 라벨 목록을 반환 (없으면 빈 리스트)."""
    found: list[str] = []
    for label, pattern in SECRET_PATTERNS:
        if pattern.search(text):
            found.append(label)
    for keyword in CONFIDENTIAL_KEYWORDS:
        if keyword.lower() in text.lower():
            found.append(f"기밀 키워드({keyword})")
    return found


def redact_secrets(text: str) -> tuple[str, list[str]]:
    """텍스트에서 시크릿/기밀 표기를 치환한 결과와 탐지 라벨 목록을 반환.

    원문은 보존하지 않는다 — 치환된 문자열만 외부로 나간다.
    """
    found: list[str] = []
    out = text
    for label, pattern in SECRET_PATTERNS:
        if pattern.search(out):
            found.append(label)
            out = pattern.sub(f"[차단:{label}]", out)
    for keyword in CONFIDENTIAL_KEYWORDS:
        if keyword.lower() in out.lower():
            found.append(f"기밀 키워드({keyword})")
            out = re.sub(re.escape(keyword), "[차단:기밀표기]", out, flags=re.IGNORECASE)
    return out, found


def _message_texts(message: dict) -> list[str]:
    """한 메시지에서 검사 대상 텍스트를 뽑는다.

    예전에는 `type == "text"` 블록만 봤다. 그래서 `tool_result` 안의 텍스트가
    검사 없이 지나갔다 — 빌드 로그를 도구로 읽어 오면 정확히 그 경로다.
    탐색은 `_textscan.text_slots` 가 한다.
    """
    return collect_texts(message, "content")


def _redact_message(message: dict) -> list[str]:
    """메시지 내용을 제자리에서 치환하고 탐지 라벨을 반환."""
    found: list[str] = []
    for labels in transform_texts(message, "content", redact_secrets):
        found.extend(labels)
    return found


def _newest_user_index(messages: list) -> int:
    """새 입력으로 간주할 메시지의 인덱스. 없으면 -1.

    일반적인 대화 흐름에서는 마지막 user 메시지가 방금 보낸 입력이다.
    user 역할이 하나도 없으면(도구 응답만 있는 등) 새 입력이 없는 것으로 본다.
    """
    for i in range(len(messages) - 1, -1, -1):
        m = messages[i]
        if isinstance(m, dict) and m.get("role") == "user":
            return i
    return -1


def process_messages(messages: list) -> tuple[list[str], list[str]]:
    """메시지 배열을 검사·치환한다.

    반환: (차단 사유 라벨, 이력에서 마스킹한 라벨)

    - 새 입력에서 탐지된 것은 **치환하지 않고** 라벨만 돌려준다 (호출자가 차단).
    - 이력에서 탐지된 것은 **제자리에서 치환**한다.
    """
    if not isinstance(messages, list) or not messages:
        return [], []

    newest = _newest_user_index(messages)

    blocked: list[str] = []
    if newest >= 0 and isinstance(messages[newest], dict):
        for text in _message_texts(messages[newest]):
            blocked.extend(detect_secrets(text))

    redacted: list[str] = []
    for i, message in enumerate(messages):
        if i == newest or not isinstance(message, dict):
            continue
        redacted.extend(_redact_message(message))

    return blocked, redacted


class SecretBlockingGuardrail(CustomGuardrail):
    async def async_pre_call_hook(
        self,
        user_api_key_dict: UserAPIKeyAuth,
        cache: DualCache,
        data: dict,
        call_type: Literal[
            "completion",
            "text_completion",
            "embeddings",
            "image_generation",
            "moderation",
            "audio_transcription",
            "pass_through_endpoint",
            "rerank",
        ],
    ) -> Optional[Union[Exception, str, dict]]:
        """새 입력의 인증정보/기밀 키워드는 차단하고, 이력의 것은 마스킹한다."""
        blocked, redacted = process_messages(data.get("messages", []))

        # 최상위 `system` 은 사용자가 턴마다 고칠 수 없으므로 차단이 아니라 치환.
        for labels in transform_texts(data, "system", redact_secrets):
            redacted.extend(labels)

        if redacted:
            verbose_proxy_logger.warning(
                "[Secret-Guardrail] 이력에서 마스킹: %s (대화는 계속 진행)",
                ", ".join(sorted(set(redacted))),
            )

        if blocked:
            unique = sorted(set(blocked))
            verbose_proxy_logger.warning(
                f"[Secret-Guardrail] 요청 차단: {', '.join(unique)} 탐지"
            )
            raise HTTPException(
                status_code=400,
                detail={
                    "error": (
                        "보안 정책에 따라 요청이 차단되었습니다. "
                        f"탐지 항목: {', '.join(unique)}. "
                        "인증정보(API 키·토큰)와 기밀 표기 문서는 AI에 입력할 수 없습니다. "
                        "방금 보낸 메시지(또는 첨부)에서 해당 내용을 제거한 뒤 다시 시도하세요."
                    )
                },
            )
        return data

    async def async_post_call_success_hook(
        self,
        data: dict,
        user_api_key_dict: UserAPIKeyAuth,
        response,
    ):
        """응답에 섞인 인증정보를 치환한다(차단하지 않는다).

        응답은 이미 생성된 뒤라 400 을 내도 사용자가 고칠 것이 없다. 그래서
        차단이 아니라 치환이다. OpenAI 형식과 Anthropic 형식을 모두 본다 —
        Claude Code 는 전부 `/v1/messages` 라, 한쪽만 처리하면 실사용 경로에서
        아무 일도 일어나지 않는다.
        """
        try:
            found: list[str] = []
            for labels in transform_response(response, redact_secrets):
                found.extend(labels)
            if found:
                verbose_proxy_logger.warning(
                    "[Secret-Guardrail][post_call] 응답에서 치환: %s",
                    ", ".join(sorted(set(found))),
                )
        except Exception as exc:   # 응답 경로에서 예외로 호출을 깨뜨리지 않는다
            verbose_proxy_logger.warning(
                "[Secret-Guardrail][post_call] 치환 중 예외: %s", exc
            )
        return response

    async def async_post_call_streaming_iterator_hook(
        self,
        user_api_key_dict: UserAPIKeyAuth,
        response: Any,
        request_data: dict,
    ) -> AsyncGenerator[Any, None]:
        """스트리밍 응답에서 인증정보를 치환한다.

        PII 마스킹과 같은 보류 방식이다(`_textscan.stream_split`). 조각 경계에
        걸친 키가 앞부분만 먼저 나가지 않도록 꼬리를 보류했다가, 패턴이 완성될
        수 없게 된 만큼만 내보낸다.
        """
        buffer = ""      # 아직 내보내지 않은 꼬리
        emitted = ""     # 로그 집계용
        last = None
        carrier = None   # 텍스트를 실을 수 있었던 마지막 조각(복제용 틀)
        try:
            async for chunk in response:
                last = chunk
                text = chunk_text(chunk)
                carries = can_carry_text(chunk)
                if carries:
                    carrier = chunk
                if text:
                    buffer += text

                if is_final(chunk):
                    out, buffer = redact_secrets(buffer)[0], ""
                else:
                    out, buffer = _stream_split(buffer)

                if carries:
                    set_chunk_text(chunk, out)
                    emitted += out
                    yield chunk
                else:
                    # 텍스트를 못 싣는 조각인데 내보낼 글이 남았다면 앞서 본
                    # 텍스트 조각을 복제해 **먼저** 흘려보낸다. 안 그러면 응답
                    # 끝부분이 조용히 사라진다.
                    if out and carrier is not None:
                        extra = copy.deepcopy(carrier)
                        set_chunk_text(extra, out)
                        emitted += out
                        yield extra
                    yield chunk

            if buffer:
                src = carrier if carrier is not None else last
                if src is not None:
                    tail_text, _ = redact_secrets(buffer)
                    tail = copy.deepcopy(src)
                    set_chunk_text(tail, tail_text)
                    emitted += tail_text
                    yield tail
        finally:
            labels = sorted({
                label for label, _ in SECRET_PATTERNS
                if f"[차단:{label}]" in emitted
            })
            if labels:
                verbose_proxy_logger.warning(
                    "[Secret-Guardrail][stream] 스트리밍 응답에서 치환: %s",
                    ", ".join(labels),
                )
