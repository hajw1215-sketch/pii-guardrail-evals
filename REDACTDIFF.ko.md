# RedactDiff 사용 가이드

[브라우저 데모](https://hajw1215-sketch.github.io/pii-guardrail-evals/) · [GitHub](https://github.com/hajw1215-sketch/pii-guardrail-evals)

개인정보 탐지 규칙 두 개에 같은 예제를 넣어 새로 놓친 개인정보와 잘못 가린 일반 데이터를 찾습니다. 합성 데이터로 만든 [결과 화면](docs/index.html)은 파일을 내려받아 브라우저에서 열 수 있습니다.

## 브라우저에서 비교하기

첫 예제에서 **새 오류**를 누르면 공백으로 구분된 티켓을 새 규칙이 놓친 이유를 볼 수 있습니다. **TKT 뒤 공백도 허용하기**를 누르거나 직접 정규식을 편집하세요. 문장 옆의 **정답**에 체크하면 탐지해야 할 문장으로 표시됩니다.

- 브라우저는 대소문자를 구분하는 JavaScript 정규식에 유니코드 플래그를 사용합니다. 앞뒤 슬래시를 빼고 입력하세요. Python과 문자 범위 등의 동작이 다를 수 있으므로 실제 Python 함수로도 확인하세요.
- **JSONL 가져오기**로 아래 형식의 UTF-8 파일이나 텍스트를 입력하세요. 기존 사례를 교체하고 규칙은 유지합니다. 최대 1,000행, 1MB, 문장당 4,096자, 정규식당 512자까지 지원합니다. 길이는 UTF-16 단위로 셉니다. 계산이 1.5초를 넘으면 중단합니다.
- 차트는 전체 입력을 집계하고 판정은 그룹별로 합니다. 필터는 표에만 적용됩니다. **벤치마크**에서는 기존 Python 실험 결과와 대표 그룹의 차트를 확인할 수 있습니다.
- **보고서 저장**으로 그룹 통계와 오류·해결 ID를 JSON 또는 Markdown으로 받습니다. 실험실은 해당 ID 전체를, 벤치마크는 유형별 최대 다섯 개를 담습니다. 원문과 정규식은 제외합니다. 입력은 브라우저에서 처리하고 새로고침하면 사라집니다.

### 공백 한 칸과 모든 공백 문자의 차이

규칙 실험실에서 **티켓 구분자**를 선택하세요. 구분자만 다른 합성 티켓 6건 중 하이픈과 일반 공백 한 칸만 유효합니다. 저장소 최상위 폴더에서 Python 3.10 이상으로 같은 검사를 실행할 수 있습니다.

```bash
python -m guardrail_evals diff --before examples.rules:fixed --after examples.rules:broad --cases examples/separators.jsonl --strict
```

`[- ]`를 `[-\s]`로 바꾸면 유효한 두 건은 모두 탐지하지만 `tab`과 `newline` 두 건을 잘못 탐지해 종료 코드 1을 반환합니다. 브라우저에서 **하이픈 또는 공백 한 칸만 허용하기**를 누르거나 `--after`를 `examples.rules:fixed`로 바꾸면 기존 규칙으로 돌아가 통과합니다.

## 선택 기능으로 Microsoft Presidio 사용하기

저장소 폴더에서 Python 3.11 환경으로 [Presidio 패턴 인식기 예제](examples/presidio_rules.py)를 실행합니다. 별도 언어 모델 없이 합성 티켓 5건을 비교하여 오탐 2건을 고칩니다. 이 예제는 Python에서만 실행하며 Presidio 전체 자연어 처리 과정은 사용하지 않습니다.

```bash
python -m pip install -e ".[presidio]"
python -m guardrail_evals diff --before examples.rules:old --after examples.presidio_rules:candidate --cases examples/cases.jsonl --strict
```

## 터미널에서 바로 실행하기

Python 3.10 이상에서 저장소 폴더를 열고 실행합니다. 기본 데모에는 외부 패키지나 API 키가 필요 없습니다.

```bash
python -m guardrail_evals diff --demo card
python -m guardrail_evals diff --demo rrn
```

- **카드번호 예제는 통과합니다.** 연도 네 개를 나열한 행에서 오탐률이 100%에서 0%로 내려가고, 합성 카드번호 탐지율은 100%를 유지합니다.
- **주민등록번호 예제는 의도적으로 실패합니다.** 예전 검증번호 검사를 추가한 뒤 무작위 13자리 숫자의 오탐은 감소하지만, 뒷자리가 무작위인 합성 번호를 18,057건 더 놓칩니다.

두 실험 모두 그룹별 2만 건, 시드 1로 생성한 합성 데이터 결과입니다. 실제 서비스에서의 성능은 별도로 측정해야 합니다.

## 내 함수 연결하기

먼저 [예제 함수](examples/rules.py) 두 개를 [테스트 데이터](examples/cases.jsonl) 다섯 건으로 비교해 보세요.

```bash
python -m guardrail_evals diff --before examples.rules:old --after examples.rules:new --cases examples/cases.jsonl --strict
```

기존 함수는 숫자 여섯 자리를 모두 티켓 번호로 인식합니다. 새 함수는 `TKT-` 접두사를 확인해 날짜와 가격 오탐 두 건을 고칩니다.

1. 현재 폴더의 `rules.py`에 `old(text)`와 `new(text)` 함수를 만듭니다. 각 함수는 참·거짓 값 또는 일치 목록을 반환합니다. 비어 있지 않은 목록은 탐지 성공으로 셉니다.
2. UTF-8 형식의 `cases.local.jsonl`에 아래처럼 한 줄에 하나씩 예제를 적습니다. `expected`는 탐지해야 할 때 `true`, 그대로 둘 때 `false`입니다.

```json
{"id":"date-01","group":"support","text":"빌드 날짜 240601","expected":false}
{"id":"ticket-01","group":"support","text":"TKT-123456 확인 요청","expected":true}
```

3. 아래 명령으로 두 함수를 비교합니다.

```bash
python -m guardrail_evals diff --before rules:old --after rules:new --cases cases.local.jsonl --format markdown
```

## 판정 읽기

기본 설정에서는 어느 한 그룹에서라도 오탐이 증가하거나 탐지율이 떨어지면 실패합니다. 반올림하기 전 건수로 비교합니다. 해당 유형의 표본이 없으면 `N/A`로 표시합니다.

| 항목 | 의미 |
| --- | --- |
| New errors | 변경 후 새로 틀린 사례 |
| Fixed | 변경 후 고친 사례 |
| Still wrong | 두 규칙 모두 틀린 사례 |
| `--strict` | 고친 사례와 새 오류가 상쇄돼도 새 오류가 하나라도 있으면 실패 |
| `--max-ids 0` | 보고서에서 예시 ID 생략 |
| `--format json` | 그룹별 전체 건수와 변경 전후 탐지 건수를 JSON으로 출력 |
| 종료 코드 | 0 통과, 1 성능 악화, 2 입력 또는 실행 오류 |

한 행에서 탐지 여부만 비교합니다. 여러 개인정보가 섞인 행은 사례를 나누세요. 탐지 위치나 일부만 가린 경우는 판정하지 않습니다.

보고서에는 원문을 넣지 않습니다. ID와 그룹 이름은 출력될 수 있으므로 개인을 식별할 수 없는 이름을 사용하세요. 한글을 포함한 문자, 숫자, 밑줄, 마침표, 하이픈으로 1~80자를 쓰고 ID는 중복 없이 지정합니다. 불러온 Python 함수는 독립적으로 로그를 남기거나 외부로 데이터를 전송할 수 있으므로 신뢰하는 코드만 실행하세요.

[영문 안내](REDACTDIFF.md) · [GitHub Actions 설정](.github/workflows/redactdiff.yml) · [기존 실험 기록](BENCHMARKS.md)
