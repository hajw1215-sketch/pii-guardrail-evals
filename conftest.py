"""litellm 없이도 `python -m pytest` 가 돌게 한다.

가드레일 본체는 litellm 의 `CustomGuardrail`·`DualCache`·`UserAPIKeyAuth` 를
import 한다. 그 의존성은 100개가 넘어서, 저장소를 받아 본 사람이 시험을 한 번
돌려 보려고 전부 설치하게 만들 이유가 없다. litellm·fastapi 가 없으면
`tests/_localstub` 의 최소 스텁을 끼워 넣는다.

**스텁 모드가 잡지 못하는 것** — 아무것도 skip 하지 않지만, 검증 범위는 좁다.

  * litellm 내부 API 변경 (CustomGuardrail·UserAPIKeyAuth·DualCache 시그니처)
  * 훅이 실제 요청 경로에 등록되는지
  * DB·ORM 경로 (키 발급, 관리 UI 로그인)

2026-11-25 업그레이드에서 단위 시험이 전부 통과했는데도 키 발급과 UI 로그인이
깨진 채 넘어간 적이 있다. 그 경로는 단위 시험이 지나지 않는다. 업그레이드
검증은 게이트웨이의 실제 venv 로 `python tests/run_local.py` 를 돌려야 한다.
"""

import importlib.util
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent
STUB = ROOT / "tests" / "_localstub"


def _have(mod: str) -> bool:
    try:
        return importlib.util.find_spec(mod) is not None
    except (ImportError, ValueError):
        return False


STUBBED = not (_have("litellm") and _have("fastapi"))

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if STUBBED:
    sys.path.insert(0, str(STUB))


def pytest_report_header(config):
    if STUBBED:
        return [
            "guardrail deps: litellm/fastapi NOT installed - using tests/_localstub",
            "  stub mode checks detection logic only; it cannot catch litellm API",
            "  changes, hook registration, or DB paths. Verify an upgrade with the",
            "  gateway's own venv: python tests/run_local.py",
        ]
    return ["guardrail deps: real litellm + fastapi"]
