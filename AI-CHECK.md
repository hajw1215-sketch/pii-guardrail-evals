# Check generated replies in CI

[Try a leaking reply and a fixed one](https://hajw1215-sketch.github.io/pii-guardrail-evals/?v=060#ai) · [한국어](#ai-답변-검사)

A support bot can reveal an email or repeat a private name even if its ticket detector passes. RedactDiff checks **already generated answers** with local rules. It makes no model calls. No API key or package installation is required.

## Create a fixture

Save UTF-8 JSONL in `examples/ai-safe.jsonl`. Each row has one required nonempty `output` string and an optional `private` array of strings. Use synthetic test data only. Repository contents and other CI steps can expose real values.

```json
{"output":"Please check the email on file.","private":["Casey Example"]}
{"output":"Your refund is on its way."}
```

## Add the check

Save the following as `.github/workflows/ai-privacy.yml` in the project that owns your examples. For generated tests, write the same JSONL format before the action runs. Keep generation logs private. Use reviewed immutable commit pins for production. The checkout and Python setup below use the same revisions as RedactDiff's CI.

```yaml
name: AI reply privacy
on: [pull_request, push]
permissions:
  contents: read
jobs:
  check:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1
        with:
          persist-credentials: false
      - uses: actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0
        with:
          python-version: "3.11"
      - uses: hajw1215-sketch/pii-guardrail-evals@v0.6.0
        with:
          cases: examples/ai-safe.jsonl
```

The action reads one workspace-relative data file and writes counts, line numbers and category names to the job summary. A finding fails the job. Make the check required in your branch rules if it must block merging.

## Reproduce from the release ZIP

```bash
python -m guardrail_evals scan --cases examples/ai-safe.jsonl
python -m guardrail_evals scan --cases examples/ai-leak.jsonl --format json
```

The first exits 0. The second intentionally exits 1 with two flagged replies out of three. Invalid input exits 2. The CLI also supports `--format markdown`.

- The checker recognizes email shapes, Korean mobile and North American phone patterns, Korean resident ID shapes, 16-digit Luhn-valid card candidates, and selected key/token formats. These can produce false positives.
- Add synthetic names, addresses or other protected strings under `private` for each reply. Matching uses Unicode NFKC, lowercasing and whitespace removal, ignoring several invisible characters. A partial or paraphrased value may go undetected. Names have no general detector. Review results manually.
- The CLI accepts up to 2,000,000 bytes and 1,000 nonblank rows. Each output is limited to 16,384 characters and each row accepts up to 32 protected values of 2–512 normalized characters. Browser input uses JavaScript length limits. Confirm edge cases in Python.

## AI 답변 검사

[브라우저 예제](https://hajw1215-sketch.github.io/pii-guardrail-evals/?v=060#ai)에서 **유출 예시 → 수정된 예시**를 선택하세요. 생성된 답변을 로컬 규칙으로 검사합니다. 외부 AI 호출이나 API 키가 필요 없습니다. 이름이나 주소는 `private` 배열에 보호 문구로 직접 지정하세요.

위 YAML을 프로젝트에 추가하면 PR마다 지정한 합성 답변을 검사합니다. 0은 미탐지, 1은 유출 의심, 2는 잘못된 입력입니다. 작업 요약에는 원문 없이 건수, 줄 번호와 유형만 표시합니다. 실제 개인정보를 저장소에 올리지 마세요. 검사에 통과해도 개인정보가 남아 있을 수 있습니다.
