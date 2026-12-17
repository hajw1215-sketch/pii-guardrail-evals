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

## 알려진 미처리 경로

- Anthropic `/v1/messages` 의 최상위 `system` 필드는 검사하지 않습니다.
- `image`·`document`·`tool_result` 블록은 검사하지 않습니다(`type == "text"` 만).
- 응답은 검사하지 않습니다(`pre_call` 전용).

(보안요건_테스트리포트.md 9.10절에 잔여 항목으로 기록)
"""

import re
from typing import Literal, Optional, Union

from fastapi import HTTPException

from litellm._logging import verbose_proxy_logger
from litellm.caching.caching import DualCache
from litellm.integrations.custom_guardrail import CustomGuardrail
from litellm.proxy._types import UserAPIKeyAuth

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
    """한 메시지에서 검사 대상 텍스트를 뽑는다."""
    texts: list[str] = []
    content = message.get("content")
    if isinstance(content, str):
        texts.append(content)
    elif isinstance(content, list):
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text":
                texts.append(block.get("text", ""))
    return texts


def _redact_message(message: dict) -> list[str]:
    """메시지 내용을 제자리에서 치환하고 탐지 라벨을 반환."""
    found: list[str] = []
    content = message.get("content")
    if isinstance(content, str):
        new, labels = redact_secrets(content)
        if labels:
            message["content"] = new
            found.extend(labels)
    elif isinstance(content, list):
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text":
                new, labels = redact_secrets(block.get("text", ""))
                if labels:
                    block["text"] = new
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
