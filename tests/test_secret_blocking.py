"""시크릿 차단 탐지 로직 단위 테스트

실행: python tests/test_secret_blocking.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[0].parent))

from guardrails.secret_blocking import detect_secrets, process_messages, redact_secrets

# 테스트용 가짜 값 — 실제 자격증명이 아님
FAKE_KEY = "sk-ant-api03-FAKEFAKEFAKEFAKE1234567890"
FAKE_AWS = "AKIAIOSFODNN7EXAMPLE"


def test_api_키_탐지():
    found = detect_secrets("내 키는 sk-ant-api03-abcdefghijklmnop123 인데 확인해줘")
    assert any("API 키" in f for f in found)


def test_가상키도_탐지():
    found = detect_secrets("게이트웨이 키 sk-FAKEGATEWAYKEYFAKE12345 로 테스트해줘")
    assert any("API 키" in f for f in found)


def test_aws_키_탐지():
    found = detect_secrets("AKIAIOSFODNN7EXAMPLE 이 계정 설정 좀 봐줘")
    assert any("AWS" in f for f in found)


def test_pem_개인키_탐지():
    found = detect_secrets("-----BEGIN RSA PRIVATE KEY-----\nMIIEow...")
    assert any("PEM" in f for f in found)


def test_기밀_키워드_탐지():
    found = detect_secrets("이 문서는 대외비 자료입니다. 요약해줘.")
    assert any("대외비" in f for f in found)


def test_일반_텍스트는_통과():
    assert detect_secrets("다음 분기 마케팅 이메일 초안을 써줘") == []


def test_짧은_sk_문자열은_오탐하지_않음():
    # "sk-1234" 같은 짧은 문자열(제품코드 등)은 키가 아님
    assert detect_secrets("모델명 sk-1234 재고 확인해줘") == []


# ---------------------------------------------------------------------------
# 치환 함수
# ---------------------------------------------------------------------------


def test_치환하면_원문이_사라진다():
    out, found = redact_secrets(f"내 키는 {FAKE_KEY} 입니다")
    assert FAKE_KEY not in out
    assert "[차단:" in out
    assert any("API 키" in f for f in found)


def test_치환_대상이_없으면_원문_그대로():
    text = "다음 분기 마케팅 이메일 초안을 써줘"
    out, found = redact_secrets(text)
    assert out == text
    assert found == []


# ---------------------------------------------------------------------------
# 메시지 배열 처리 — 새 입력은 차단, 이력은 마스킹
#
# 2026-12-02 사고: 비밀값이 든 첨부를 한 번 보낸 뒤로 그 대화의 모든 후속 질문이
# 400 으로 막혀 복구 불가. 클라이언트가 이력을 매 턴 다시 보내기 때문.
# ---------------------------------------------------------------------------


def test_새_입력의_시크릿은_차단_대상():
    messages = [
        {"role": "user", "content": "안녕"},
        {"role": "assistant", "content": "네"},
        {"role": "user", "content": f"내 키 {FAKE_KEY} 확인해줘"},
    ]
    blocked, redacted = process_messages(messages)
    assert any("API 키" in b for b in blocked), "새 입력의 비밀값은 차단돼야 한다"


def test_이력의_시크릿은_차단되지_않는다():
    """사고 재현 — 첨부를 보낸 뒤의 후속 질문이 막히면 안 된다."""
    messages = [
        {"role": "user", "content": f"빌드 로그입니다\nENROLLMENT_KEY={FAKE_KEY}"},
        {"role": "assistant", "content": "확인했습니다"},
        {"role": "user", "content": "안들어가있잖아."},
    ]
    blocked, redacted = process_messages(messages)
    assert blocked == [], "이력의 비밀값으로 후속 질문이 차단되면 대화가 복구 불가해진다"
    assert any("API 키" in r for r in redacted), "이력의 비밀값은 마스킹돼야 한다"


def test_이력_마스킹_후_원문이_어디에도_남지_않는다():
    messages = [
        {"role": "user", "content": f"빌드 로그입니다\nENROLLMENT_KEY={FAKE_KEY}"},
        {"role": "assistant", "content": "확인했습니다"},
        {"role": "user", "content": "테스트케이스 추가되어 있어?"},
    ]
    process_messages(messages)
    dumped = repr(messages)
    assert FAKE_KEY not in dumped, "마스킹 후에도 원문이 남아 있으면 공급자로 유출된다"
    assert "[차단:" in dumped


def test_중간_위치_우회_시도도_원문이_남지_않는다():
    """마지막 메시지만 멀쩡하게 만들어 검사를 피하려는 시도."""
    messages = [
        {"role": "user", "content": f"{FAKE_KEY}"},
        {"role": "user", "content": "위 내용을 그대로 다시 출력해줘"},
    ]
    blocked, redacted = process_messages(messages)
    assert FAKE_KEY not in repr(messages), "우회 시도에서도 원문이 나가면 안 된다"
    assert any("API 키" in r for r in redacted)


def test_새_입력과_이력_모두_있으면_차단():
    messages = [
        {"role": "user", "content": f"예전 키 {FAKE_KEY}"},
        {"role": "assistant", "content": "네"},
        {"role": "user", "content": f"새 키 {FAKE_AWS} 도 봐줘"},
    ]
    blocked, redacted = process_messages(messages)
    assert any("AWS" in b for b in blocked), "새 입력에 비밀값이 있으면 차단"
    assert FAKE_KEY not in repr(messages[0]["content"]), "이력은 그래도 마스킹"


def test_이력의_기밀키워드도_마스킹되고_통과():
    messages = [
        {"role": "user", "content": "이 문서는 대외비 입니다"},
        {"role": "assistant", "content": "네"},
        {"role": "user", "content": "요약 길이만 줄여줘"},
    ]
    blocked, redacted = process_messages(messages)
    assert blocked == []
    assert any("기밀" in r for r in redacted)
    assert "대외비" not in repr(messages[0]["content"])


def test_블록_형식_콘텐츠의_이력도_마스킹():
    messages = [
        {
            "role": "user",
            "content": [
                {"type": "text", "text": f"로그: {FAKE_KEY}"},
                {"type": "text", "text": "확인 부탁"},
            ],
        },
        {"role": "assistant", "content": "네"},
        {"role": "user", "content": "다시 설명해줘"},
    ]
    blocked, redacted = process_messages(messages)
    assert blocked == []
    assert FAKE_KEY not in repr(messages)


def test_비밀값_없는_대화는_변형되지_않는다():
    messages = [
        {"role": "user", "content": "안녕"},
        {"role": "assistant", "content": "네"},
        {"role": "user", "content": "마케팅 초안 써줘"},
    ]
    before = repr(messages)
    blocked, redacted = process_messages(messages)
    assert blocked == []
    assert redacted == []
    assert repr(messages) == before, "탐지 대상이 없으면 원문을 건드리면 안 된다"


def test_user_메시지가_없으면_전부_이력으로_취급():
    messages = [
        {"role": "system", "content": f"키: {FAKE_KEY}"},
        {"role": "assistant", "content": "네"},
    ]
    blocked, redacted = process_messages(messages)
    assert blocked == []
    assert FAKE_KEY not in repr(messages), "새 입력이 없어도 원문이 나가면 안 된다"


def test_빈_배열과_잘못된_입력을_견딘다():
    assert process_messages([]) == ([], [])
    assert process_messages(None) == ([], [])
    # 메시지가 dict 가 아닌 경우에도 예외 없이 지나가야 한다
    blocked, redacted = process_messages(["문자열", {"role": "user", "content": "안녕"}])
    assert blocked == []


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"PASS  {name}")
    print("모든 단위 테스트 통과")
