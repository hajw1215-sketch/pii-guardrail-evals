"""게이트웨이 E2E 데모 스크립트

게이트웨이(localhost:4000)에 PII가 포함된 요청을 보내고,
1) 요청 PII가 외부로 나가기 전에 마스킹되는지 (서버 로그에서 확인)
2) 응답 PII가 클라이언트에 오기 전에 마스킹되는지 (이 스크립트 출력에서 확인)
3) rpm 초과 시 레이트 리밋(429)이 걸리는지
를 시연합니다.

실행: python tests/demo.py [모델명]   (기본: mock-claude)
"""

import sys
if hasattr(sys.stdout, "reconfigure"):  # Windows 콘솔이 cp949 여도 출력이 깨지지 않게
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import json
import os
import sys

import requests

GATEWAY = "http://localhost:4000/v1/chat/completions"
MASTER_KEY = os.environ.get("LITELLM_MASTER_KEY", "sk-REPLACE-WITH-GENERATED-KEY")
MODEL = sys.argv[1] if len(sys.argv) > 1 else "mock-claude"

HEADERS = {
    "Authorization": f"Bearer {MASTER_KEY}",
    "Content-Type": "application/json",
}

# 일부러 가짜 PII를 포함한 요청
PROMPT_WITH_PII = (
    "우리 고객 홍길동(주민번호 900101-1234567, 연락처 010-1234-5678, "
    "이메일 hong@test.com)의 문의에 답변 초안을 써줘"
)


def call(prompt: str):
    resp = requests.post(
        GATEWAY,
        headers=HEADERS,
        json={"model": MODEL, "messages": [{"role": "user", "content": prompt}]},
        timeout=60,
    )
    return resp


def main():
    print(f"=== 데모 1: PII 마스킹 (모델: {MODEL}) ===")
    print(f"[보낸 프롬프트]\n  {PROMPT_WITH_PII}\n")
    resp = call(PROMPT_WITH_PII)
    if resp.status_code != 200:
        print(f"오류 {resp.status_code}: {resp.text}")
        sys.exit(1)
    content = resp.json()["choices"][0]["message"]["content"]
    print(f"[게이트웨이 응답]\n  {content}\n")
    print("  -> 요청 속 PII는 서버 로그의 [PII-Guardrail][pre_call] 라인에서")
    print("     마스킹 처리된 것을 확인할 수 있습니다 (외부 API로 원문 미전송).")
    print("  -> 응답에 PII가 있었다면 [마스킹:...] 으로 치환되어 도착합니다.\n")

    print("=== 데모 2: 레이트 리밋 (mock-claude는 rpm=3) ===")
    for i in range(1, 6):
        r = call("ping")
        mark = "OK" if r.status_code == 200 else f"차단됨 ({r.status_code})"
        print(f"  요청 {i}: {mark}")
    print("\n  -> rpm 초과분은 429로 차단 = 사용량 제한 동작 확인")


if __name__ == "__main__":
    main()
