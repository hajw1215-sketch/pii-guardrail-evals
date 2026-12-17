# Contributing to RedactDiff

**[Tell us about your first run](https://github.com/hajw1215-sketch/pii-guardrail-evals/issues/3)** · [한국어 안내](#한국어-안내)

Start with an [open beginner task](https://github.com/hajw1215-sketch/pii-guardrail-evals/issues?q=is%3Aissue%20is%3Aopen%20label%3A%22good%20first%20issue%22). Each task lists a small change and how to check it. Ask setup questions on the issue in English or Korean. In your PR, link the issue and include the command you ran and the result.

The easiest first contribution is a small example that shows a detector making the wrong decision. Use the [synthetic case form](https://github.com/hajw1215-sketch/pii-guardrail-evals/issues/new?template=case.yml) or open a pull request.

1. Invent one input with a clear expected decision. Pick an opaque ID and a descriptive group. A counterexample is especially useful, such as a date that resembles a ticket.
2. Include the old and proposed decisions and why the change matters. Keep examples synthetic. Exclude customer data, credentials, production logs and internal configuration.
3. Add a focused test. Keep the published eight-case example stable. For new formats, add a separate fixture or test.

## Check a change

From a checkout with Python 3.10+ and Node 20+ installed, run

```bash
python -m pip install -e ".[dev]"
python -m pytest -q
python -m examples.build_demo
node --test web/engine.test.cjs
```

The playground is built from `web/` and `brand/mark.svg`. Commit the rebuilt `docs/index.html` alongside changes to those sources. Verify that the ticket example starts with three fixes and one miss and that the suggested rule fixes the miss. For a CLI change, check both exit codes with the commands in the [README](README.md). The optional [Presidio example](REDACTDIFF.md#try-microsoft-presidio) uses a separate dependency.

## 한국어 안내

- 처음 사용하며 막힌 점은 [한·영 피드백 이슈](https://github.com/hajw1215-sketch/pii-guardrail-evals/issues/3)에 적어 주세요.
- 새 오탐이나 미탐 사례는 [가상 사례 양식](https://github.com/hajw1215-sketch/pii-guardrail-evals/issues/new?template=case.yml)에 예문 하나, 기대한 결과, 실제 결과를 남겨 주세요. 실제 로그나 개인정보는 올리지 마세요.
- 코드를 수정할 때는 위 명령을 실행하고 웹 변경 사항과 함께 다시 생성한 `docs/index.html`을 포함하세요. 첫 예제의 8건은 그대로 유지하고 새 사례는 별도 테스트에 추가해 주세요.
