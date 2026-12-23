[![RedactDiff — 개인정보 탐지 규칙을 바꾸면 어떤 사례를 놓칠까요?](brand/banner.png)](https://hajw1215-sketch.github.io/pii-guardrail-evals/)

**[AI 답변 유출 검사](https://hajw1215-sketch.github.io/pii-guardrail-evals/?v=060#ai)** · [GitHub Actions 설정](AI-CHECK.md#ai-답변-검사) · [v0.6.0](https://github.com/hajw1215-sketch/pii-guardrail-evals/releases/tag/v0.6.0)

**유출 예시 → 수정된 예시**를 눌러 결과를 비교하세요. 생성된 답변에 개인정보나 지정한 문구가 있는지 외부 AI 호출 없이 검사합니다. GitHub 작업 요약에서 원문을 제외합니다.

**[규칙 실험실 열기](https://hajw1215-sketch.github.io/pii-guardrail-evals/)** · [Python 사용법](REDACTDIFF.ko.md) · [의견 남기기](https://github.com/hajw1215-sketch/pii-guardrail-evals/issues/3) · [English](README.md)

RedactDiff는 두 개인정보 탐지 함수에 같은 예문을 넣고 결과를 비교합니다. 규칙을 바꾸면서 어떤 오탐을 고쳤고, 어떤 개인정보를 새로 놓쳤는지 코드 리뷰에서 확인할 수 있습니다.

[![RedactDiff Python 실행 예시. 8건 중 7건을 맞힌 규칙이 case-3을 놓칩니다. 공백을 허용하면 8건 모두 통과합니다.](brand/walkthrough.gif)](https://hajw1215-sketch.github.io/pii-guardrail-evals/)

## 공백 하나가 결과를 바꿉니다

고객지원 티켓 번호를 가리면서 날짜와 금액은 그대로 남기고 싶습니다. 여섯 자리 숫자 앞에 `TKT-`가 있는지 확인하니 오탐 세 건이 사라졌습니다. 대신 예전 양식의 티켓 한 건을 놓쳤습니다.

| 합성 예문 | 숫자 여섯 자리 | 하이픈 필수 | 하이픈 또는 공백 허용 |
| --- | --- | --- | --- |
| `Build date 240601` | 오탐 | 통과 | 통과 |
| `TKT-123456` | 탐지 | 탐지 | 탐지 |
| `TKT 452891` | 탐지 | **미탐** | 탐지 |

[예제 8건 열기](https://hajw1215-sketch.github.io/pii-guardrail-evals/) → **새 오류** → **TKT 뒤 공백도 허용하기**를 누르면 실패가 통과로 바뀝니다. 가입이나 설치 없이 브라우저에서 바로 비교할 수 있습니다.

**모든 공백 문자를 허용하면 어떻게 될까요?** 규칙 실험실에서 **티켓 구분자**를 선택하세요. `[-\s]`는 탭과 줄바꿈까지 허용합니다. **새 오류**에서 두 건을 확인한 뒤 **하이픈 또는 공백 한 칸만 허용하기**를 눌러 보세요. [첫 외부 기여 테스트](https://github.com/hajw1215-sketch/pii-guardrail-evals/pull/8)를 [합성 예문 6건](examples/separators.jsonl)으로 옮겼습니다.

## Python으로 같은 예제 실행하기

Git과 Python 3.10 이상이 있으면 추가 패키지 없이 실행됩니다.

```bash
git clone https://github.com/hajw1215-sketch/pii-guardrail-evals.git
cd pii-guardrail-evals
python -m examples.ticket_walkthrough
```

같은 규칙이 [기본 5건](examples/cases.jsonl)에서는 모두 맞지만 [웹 예제 8건](examples/tickets.jsonl)에서는 공백이 들어간 `case-3`을 놓칩니다. 수정 후에는 8건 모두 맞습니다. 중간 실패를 재현하고 수정까지 확인하면 실습은 종료 코드 0으로 끝납니다.

CI에서 새 오류가 하나라도 생기면 실패하도록 하려면 아래 명령을 사용하세요.

```bash
python -m guardrail_evals diff --before examples.rules:old --after examples.rules:fixed --cases examples/tickets.jsonl --strict
```

```text
RedactDiff | PASS | 8 cases
...
- New errors: 0
- Fixed: 3 | case-2, case-4, case-6
- Still wrong: 0
```

`examples.rules:fixed`를 `examples.rules:new`로 바꾸면 세 번째 사례를 놓치며 종료 코드 1을 반환합니다. [함수 세 개](examples/rules.py)와 [정답을 표시한 예제 8건](examples/tickets.jsonl)을 직접 수정해 보세요.

## 내 규칙 연결하기

[예문 3개로 소문자 티켓을 검사하는 실습](REDACTDIFF.md#try-a-new-ticket-format)에서 원본 예제를 바꾸지 않고 내 규칙을 시험할 수 있습니다. 안내는 영어로 작성했습니다.

1. 문자열을 받아 참·거짓 또는 일치 목록을 반환하는 [Python 함수 두 개](REDACTDIFF.ko.md#내-함수-연결하기)를 준비합니다. [Presidio 예제](examples/presidio_rules.py)도 있습니다.
2. 예문마다 탐지 여부를 표시합니다. 한 행에서 하나라도 찾으면 탐지로 처리하므로 일부만 가려지는 문제는 따로 검사하세요.
3. [GitHub Actions](.github/workflows/redactdiff.yml)에 연결합니다. 기본값은 어느 한 그룹이라도 오탐률이 오르거나 탐지율이 내려가면 실패합니다. `--strict`는 고친 사례가 새 오류를 상쇄해도 실패합니다.

웹 실험실은 JavaScript 정규식을 사용합니다. 실제 배포할 Python 함수로도 결과를 확인하세요. [오프라인 HTML 다운로드](https://github.com/hajw1215-sketch/pii-guardrail-evals/releases/download/v0.6.0/RedactDiff-0.6.0.html)도 가능합니다.

## 어디에서 막히셨나요?

[첫 사용 경험을 알려 주세요](https://github.com/hajw1215-sketch/pii-guardrail-evals/issues/3). 예제 실행이나 함수 연결 중 어려웠던 점을 한 줄만 적어 주셔도 좋습니다. 공개 이슈에는 실제 로그, 인증정보, 개인정보를 올리지 마세요.

### 관련 자료

- [LiteLLM 연결 방법과 알려진 한계](GUARDRAIL.ko.md) · 요청, 응답, 스트리밍 처리와 인증정보 차단
- [실험 기록](BENCHMARKS.md) · 더 엄격한 검사로 합성 번호 18,057건을 놓친 이유
- [기여 방법](CONTRIBUTING.md) · [자동 검사 결과](https://github.com/hajw1215-sketch/pii-guardrail-evals/actions/workflows/redactdiff.yml) · [릴리스](https://github.com/hajw1215-sketch/pii-guardrail-evals/releases) · [MIT 라이선스](LICENSE)
