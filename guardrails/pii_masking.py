"""
PII 마스킹 가드레일 (LiteLLM Custom Guardrail)

- pre_call  : 사용자 요청이 LLM(외부 API)으로 나가기 전에 PII를 마스킹
- post_call : LLM 응답이 사용자에게 돌아가기 전에 PII를 마스킹

한국어 환경에서 흔한 PII 패턴(주민등록번호, 휴대폰번호, 이메일, 신용카드번호)을
정규식으로 탐지합니다. 초안 단계에서는 정규식으로 충분하며, 이후 Presidio 등
NER 기반 탐지기로 교체할 수 있습니다.
"""

import copy
import re
from typing import Any, AsyncGenerator, Literal, Optional, Union

from litellm._logging import verbose_proxy_logger
from litellm.caching.caching import DualCache
from litellm.integrations.custom_guardrail import CustomGuardrail
from litellm.proxy._types import UserAPIKeyAuth

# 순서 중요: 자릿수가 긴 패턴(주민번호 13자리)을 카드번호(16자리)보다 먼저 검사
PII_PATTERNS = [
    # 카드번호: BIN 접두(Visa/Master/Amex/Discover) + 구분자 일치(역참조) + 개행 제외.
    # [-\s] 는 개행을 포함하므로 "1000\n1001\n1002\n1003" 같은 숫자 나열이
    # 전부 카드번호로 오탐됐다(1~2000 출력에서 250건). Luhn 검증은 mask_text 에서 한다.
    ("신용카드번호", re.compile(
        r"\b(?:4\d{3}|5[1-5]\d{2}|3[47]\d{2}|6(?:011|5\d{2}))([- ]?)\d{4}\1\d{4}\1\d{4}\b")),
    # 주민번호: 구분자에서 개행 제외([-\s] 는 \n 을 포함해 6/7자리 수치 테이블이
    # 줄을 넘어 이어붙어 오탐됐다). 날짜 유효성은 _valid_rrn 이 검증한다.
    ("주민등록번호", re.compile(r"\b\d{6}[- ]?[1-4]\d{6}\b")),
    ("휴대폰번호", re.compile(r"\b01[016789][-.\s]?\d{3,4}[-.\s]?\d{4}\b")),
    ("이메일", re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}")),
]


# --- 스트리밍 마스킹용 상수 ---
# 스트리밍은 응답이 조각(chunk)으로 나뉘어 오므로, PII가 조각 경계에 걸리면
# ("010-1234-" + "5678") 각 조각만 봐서는 탐지되지 않는다. 그래서 버퍼에 모아
# 마스킹하고, "아직 완성되지 않은 패턴일 수 있는 꼬리"는 내보내지 않고 보류한다.
#
# TAIL_HOLD: 보류할 꼬리 길이(문자).
#   숫자 패턴 최대 길이 = 카드번호 19자(4+1+4+1+4+1+4)이므로 19보다 충분히 커야 한다.
#   너무 크면 화면에 글자가 늦게 나타나므로(체감 지연) 48로 둔다.
TAIL_HOLD = 48
# 이메일은 길이 상한이 없어 48자를 넘을 수 있다. 그래서 자를 위치가 공백 없는
# 토큰(=이메일일 수 있는 문자열) 중간이면 토큰 시작까지 뒤로 물러난다.
# 더 뒤로 보류하는 것은 항상 안전하다(내보내지 않으므로 유출되지 않음).
EMAIL_CHARS = re.compile(r"[A-Za-z0-9._%+\-@]")
# 공백이 없는 긴 문자열(코드·base64 등)에서 무한히 보류하지 않도록 한계를 둔다.
MAX_WALK_BACK = 256


def _stream_split(buf: str) -> tuple[str, str]:
    """스트리밍 버퍼를 (지금 내보낼 마스킹된 텍스트, 계속 보류할 원문)으로 나눈다.

    규칙 두 가지만 지키면 유출도, 조각남도 없다.

    ① **꼬리 근처에서 끝나는 매치는 미룬다.**
       "manager@company.co" 는 그 자체로 이메일로 완성돼 보이지만 다음 조각에
       ".kr" 이 더 붙을 수 있다. 여기서 치환하면 "[마스킹:이메일].kr" 이 되어
       도메인 꼬리가 노출된다(실제 발생). 끝에서 TAIL_HOLD 안에 끝나는 매치는
       아직 자라는 중일 수 있으므로 보류한다.
    ② **매치를 가로지르는 위치에서는 자르지 않는다.**
       자를 위치가 어떤 매치의 중간이면 그 매치 시작 전으로 물러난다. 안 그러면
       앞부분("1234 5678 ")만 마스킹 없이 나가서 유출된다. 뒤로 물러나는 것은
       항상 안전하다(내보내지 않으므로).

    자른 뒤에는 비스트리밍과 **같은 함수** mask_text 를 그대로 적용한다.
    그래서 "스트리밍 결과 == 비스트리밍 결과" 불변식이 성립한다.
    """
    limit = len(buf) - TAIL_HOLD          # 이 위치 이후에 끝나는 매치는 미룸(①)
    if limit <= 0:
        return "", buf

    spans = [(m.start(), m.end())
             for _, pattern in PII_PATTERNS for m in pattern.finditer(buf)]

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

    # 이메일처럼 공백 없이 이어지는 토큰 중간에서 자르지 않도록 추가로 물러남
    walked = 0
    while cut > 0 and walked < MAX_WALK_BACK and EMAIL_CHARS.match(buf[cut - 1]):
        cut -= 1
        walked += 1
    if cut <= 0:
        return "", buf

    masked, _ = mask_text(buf[:cut])
    return masked, buf[cut:]


def _luhn16(value: str) -> bool:
    """16자리 카드번호의 Luhn 체크섬 검증.

    정규식만으로는 4자리 숫자 4개 나열(포트 목록, 금액 표 등)을 걸러내지 못한다.
    실제 카드번호는 예외 없이 Luhn 을 통과하므로, 통과하지 못하는 숫자열은
    카드번호가 아니라고 판정한다.
    """
    digits = [int(c) for c in re.sub(r"\D", "", value)]
    if len(digits) != 16:
        return False
    total = 0
    for i, n in enumerate(reversed(digits)):
        if i % 2:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0


# --- 주민등록번호 날짜 유효성 ---
# 정규식으로는 "모양"까지만 거를 수 있다. 월과 일을 따로 검사하므로
# 2월 31일·4월 31일·평년 2월 29일을 그대로 통과시킨다(측정: 오탐 100%).
# 월별 일수·윤년·세기를 실제로 따져야 한다.
_DAYS_IN_MONTH = (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)


def _is_leap(year: int) -> bool:
    return year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)


def _valid_rrn(value: str) -> bool:
    """주민등록번호의 생년월일이 실재하는 날짜인지 검사한다.

    연도가 2자리뿐이라 윤년 판정에 세기가 필요하고, 성별코드가 그것을 정한다.
    1,2 -> 1900년대 / 3,4 -> 2000년대. 1900년은 윤년이 아니고 2000년은 윤년이므로
    같은 '000229' 라도 성별코드에 따라 판정이 갈린다.
    """
    digits = re.sub(r"\D", "", value)
    if len(digits) != 13:
        return False
    yy, mm, dd = int(digits[0:2]), int(digits[2:4]), int(digits[4:6])
    sex = int(digits[6])
    if sex in (1, 2):
        century = 1900
    elif sex in (3, 4):
        century = 2000
    else:
        return False
    if not 1 <= mm <= 12 or dd < 1:
        return False
    limit = _DAYS_IN_MONTH[mm - 1]
    if mm == 2 and _is_leap(century + yy):
        limit = 29
    return dd <= limit


# 정규식 매치만으로 확정하지 않고 추가 검증을 거치는 항목
PII_VALIDATORS = {"신용카드번호": _luhn16, "주민등록번호": _valid_rrn}


def mask_text(text: str) -> tuple[str, dict]:
    """텍스트에서 PII를 마스킹하고 (마스킹된 텍스트, 항목별 개수)를 반환."""
    counts: dict = {}
    for label, pattern in PII_PATTERNS:
        validator = PII_VALIDATORS.get(label)
        if validator is None:
            text, n = pattern.subn(f"[마스킹:{label}]", text)
        else:
            hits = 0

            def _repl(m, _label=label, _validator=validator):
                nonlocal hits
                if _validator(m.group(0)):
                    hits += 1
                    return f"[마스킹:{_label}]"
                return m.group(0)

            text = pattern.sub(_repl, text)
            n = hits
        if n:
            counts[label] = counts.get(label, 0) + n
    return text, counts


def _mask_message_content(message: dict) -> dict:
    """메시지 content(문자열 또는 블록 리스트)를 마스킹."""
    content = message.get("content")
    total: dict = {}
    if isinstance(content, str):
        masked, counts = mask_text(content)
        message["content"] = masked
        total = counts
    elif isinstance(content, list):
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text":
                masked, counts = mask_text(block.get("text", ""))
                block["text"] = masked
                for k, v in counts.items():
                    total[k] = total.get(k, 0) + v
    return total


def _get(obj, name):
    """객체 속성과 딕셔너리 키를 같은 방식으로 읽는다.

    LiteLLM 은 경로에 따라 pydantic 객체를 주기도 하고 dict 를 주기도 한다.
    한쪽만 처리하면 다른 경로에서 조용히 통과된다(실제로 그랬다).
    """
    if obj is None:
        return None
    if isinstance(obj, dict):
        return obj.get(name)
    return getattr(obj, name, None)


def _set(obj, name, value) -> bool:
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


class PIIMaskingGuardrail(CustomGuardrail):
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
        """요청 프롬프트가 외부 LLM API로 나가기 전에 PII 마스킹."""
        total: dict = {}
        for message in data.get("messages", []):
            counts = _mask_message_content(message)
            for k, v in counts.items():
                total[k] = total.get(k, 0) + v

        if total:
            summary = ", ".join(f"{k} {v}건" for k, v in total.items())
            verbose_proxy_logger.warning(
                f"[PII-Guardrail][pre_call] 요청에서 PII 마스킹: {summary}"
            )
        return data

    async def async_post_call_success_hook(
        self,
        data: dict,
        user_api_key_dict: UserAPIKeyAuth,
        response,
    ):
        """LLM 응답이 사용자에게 반환되기 전에 PII 마스킹.

        두 가지 응답 형식을 모두 처리한다.
          - OpenAI 형식   : choices[].message.content      (/v1/chat/completions)
          - Anthropic 형식: content[].text                 (/v1/messages)

        Claude Code(CLI·VS Code·데스크톱 앱)는 전부 /v1/messages 를 쓴다.
        처음에는 OpenAI 형식만 처리해서 **실사용 경로에서 응답 마스킹이 전혀
        동작하지 않았다**(2026-10-27 발견·수정). 훅은 호출되고 있었지만
        choices 가 없어 조용히 통과시키고 있었다.
        """
        try:
            total: dict = {}

            # --- OpenAI 형식 ---
            choices = _get(response, "choices") or []
            for choice in choices:
                message = _get(choice, "message")
                content = _get(message, "content") if message is not None else None
                if isinstance(content, str):
                    masked, counts = mask_text(content)
                    _set(message, "content", masked)
                    for k, v in counts.items():
                        total[k] = total.get(k, 0) + v

            # --- Anthropic 형식 ---
            blocks = _get(response, "content")
            if isinstance(blocks, list):
                for blk in blocks:
                    text = _get(blk, "text")
                    if isinstance(text, str):
                        masked, counts = mask_text(text)
                        _set(blk, "text", masked)
                        for k, v in counts.items():
                            total[k] = total.get(k, 0) + v

            if total:
                summary = ", ".join(f"{k} {v}건" for k, v in total.items())
                verbose_proxy_logger.warning(
                    f"[PII-Guardrail][post_call] 응답에서 PII 마스킹: {summary}"
                )
        except Exception as e:  # 가드레일 오류가 응답 자체를 막지 않도록
            verbose_proxy_logger.error(f"[PII-Guardrail][post_call] 오류: {e}")
        return response

    # ------------------------------------------------------------------
    # 스트리밍 응답 마스킹
    # ------------------------------------------------------------------
    # 왜 별도 훅이 필요한가:
    #   async_post_call_success_hook 은 완성된 응답(choices[].message.content)만 본다.
    #   스트리밍은 조각으로 흘러오므로 그 훅이 호출되지 않아 응답 마스킹이
    #   적용되지 않았다(2026-09-29 발견·수정).
    #   Claude Code 등 대부분의 클라이언트는 기본이 스트리밍이므로 이 훅이 실제 경로다.
    #   조각 형식은 /v1/chat/completions 와 /v1/messages 가 서로 다르므로
    #   아래 헬퍼가 두 형식을 모두 처리한다(2026-10-27 추가).
    # 조각의 형식도 경로마다 다르다.
    #   OpenAI    : choices[].delta.content
    #   Anthropic : {"type":"content_block_delta","delta":{"type":"text_delta","text":...}}
    @staticmethod
    def _chunk_text(chunk) -> str:
        """스트리밍 조각에서 텍스트를 꺼낸다(없으면 빈 문자열)."""
        try:
            # OpenAI 형식
            for choice in _get(chunk, "choices") or []:
                content = _get(_get(choice, "delta"), "content")
                if isinstance(content, str):
                    return content
            # Anthropic 형식
            text = _get(_get(chunk, "delta"), "text")
            if isinstance(text, str):
                return text
        except Exception:
            pass
        return ""

    @staticmethod
    def _has_field(obj, name: str) -> bool:
        """값이 None 이어도 '그 자리가 있는지'를 본다."""
        if obj is None:
            return False
        if isinstance(obj, dict):
            return name in obj
        return hasattr(obj, name)

    @classmethod
    def _can_carry_text(cls, chunk) -> bool:
        """이 조각에 텍스트를 실을 수 있는가.

        Anthropic 스트림의 message_start·message_stop·ping 같은 이벤트는 텍스트
        자리가 없다. 거기에 보류분을 쓰려 하면 조용히 버려져서 **응답 끝부분이
        사라진다.**
        """
        for choice in _get(chunk, "choices") or []:
            if cls._has_field(_get(choice, "delta"), "content"):
                return True
        return cls._has_field(_get(chunk, "delta"), "text")

    @classmethod
    def _set_chunk_text(cls, chunk, text: str) -> None:
        """스트리밍 조각의 텍스트를 교체한다."""
        try:
            for choice in _get(chunk, "choices") or []:
                delta = _get(choice, "delta")
                if cls._has_field(delta, "content"):
                    _set(delta, "content", text)
                    return
            delta = _get(chunk, "delta")
            if cls._has_field(delta, "text"):
                _set(delta, "text", text)
        except Exception:
            pass

    @staticmethod
    def _is_final(chunk) -> bool:
        """이 조각이 마지막인지 판단.

        OpenAI    : choices[].finish_reason
        Anthropic : type == "message_stop", 또는 message_delta 의 stop_reason
        """
        try:
            for choice in _get(chunk, "choices") or []:
                if _get(choice, "finish_reason"):
                    return True
            if _get(chunk, "type") == "message_stop":
                return True
            if _get(_get(chunk, "delta"), "stop_reason"):
                return True
        except Exception:
            pass
        return False

    async def async_post_call_streaming_iterator_hook(
        self,
        user_api_key_dict: UserAPIKeyAuth,
        response: Any,
        request_data: dict,
    ) -> AsyncGenerator[Any, None]:
        buffer = ""      # 아직 내보내지 않은(= 패턴이 완성될 수 있는) 꼬리
        emitted = ""     # 로그 집계용: 실제로 내보낸 전체 텍스트
        last = None      # 마지막으로 본 조각
        carrier = None   # 텍스트를 실을 수 있었던 마지막 조각(복제용 틀)
        try:
            async for chunk in response:
                last = chunk
                text = self._chunk_text(chunk)
                carries = self._can_carry_text(chunk)
                if carries:
                    carrier = chunk
                if text:
                    buffer += text
                if self._is_final(chunk):
                    # 마지막 조각에는 보류분을 전부 실어 보낸다(뒤에 텍스트를 더
                    # 흘리면 finish_reason 이후가 되어 클라이언트가 무시할 수 있음)
                    out, buffer = mask_text(buffer)[0], ""   # 마지막: 전부 확정
                else:
                    out, buffer = _stream_split(buffer)

                if carries:
                    self._set_chunk_text(chunk, out)
                    emitted += out
                    yield chunk
                else:
                    # 텍스트를 못 싣는 조각(Anthropic 의 message_stop 등)인데 내보낼
                    # 글이 남았다면, 앞서 본 텍스트 조각을 복제해 **먼저** 흘려보낸다.
                    # 안 그러면 응답 끝부분이 조용히 사라진다.
                    if out and carrier is not None:
                        extra = copy.deepcopy(carrier)
                        self._set_chunk_text(extra, out)
                        emitted += out
                        yield extra
                    yield chunk

            # 스트림이 finish_reason 없이 끝난 경우 남은 보류분을 마지막에 흘림
            if buffer:
                src = carrier if carrier is not None else last
                if src is not None:
                    tail_text, _ = mask_text(buffer)
                    tail = copy.deepcopy(src)
                    self._set_chunk_text(tail, tail_text)
                    emitted += tail_text
                    yield tail
        finally:
            counts = {
                label: emitted.count(f"[마스킹:{label}]")
                for label, _ in PII_PATTERNS
            }
            counts = {k: v for k, v in counts.items() if v}
            if counts:
                summary = ", ".join(f"{k} {v}건" for k, v in counts.items())
                verbose_proxy_logger.warning(
                    f"[PII-Guardrail][stream] 스트리밍 응답에서 PII 마스킹: {summary}"
                )

