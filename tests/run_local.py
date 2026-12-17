"""로컬 PC에서 가드레일 단위 시험을 돌린다.

실행:  python tests/run_local.py

litellm 이 설치돼 있으면 그대로 쓴다. 없으면 `tests/_localstub` 의 최소 스텁을
sys.path 에 끼워 넣고 돌린다 — 노트북에 litellm 전체(의존성 100개 이상)를
설치하지 않고도 탐지 로직을 검증할 수 있게 하기 위한 것이다.

스텁 실행의 한계 — 반드시 알고 쓸 것
-----------------------------------
스텁 모드는 **가드레일의 순수 로직만** 검증한다. 다음은 잡지 못한다.

  * litellm 내부 API 변경 (CustomGuardrail·UserAPIKeyAuth·DualCache 시그니처)
  * 훅이 실제 요청 경로에 등록되는지
  * DB·ORM 경로 (키 발급, 관리 UI 로그인)

2026-11-25 업그레이드에서 단위 시험 36건이 전부 통과했는데도 키 발급과 UI
로그인이 깨진 채 넘어간 적이 있다. 그 경로는 단위 시험이 지나지 않는다.
**업그레이드 검증은 서버의 실제 venv 로 돌려야 한다.**

  <게이트웨이 venv>/bin/python tests/run_local.py
"""

import sys
if hasattr(sys.stdout, "reconfigure"):  # Windows 콘솔이 cp949 여도 출력이 깨지지 않게
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import importlib.util
import pathlib
import sys
import traceback

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
STUB = HERE / "_localstub"


GUARDRAIL_TESTS = (
    "test_pii_masking.py",
    "test_pii_streaming.py",
    "test_pii_streaming_anthropic.py",
    "test_secret_blocking.py",
    "test_coverage_gaps.py",
)


def _have(mod: str) -> bool:
    try:
        return importlib.util.find_spec(mod) is not None
    except (ImportError, ValueError):
        return False


def main() -> int:
    sys.path.insert(0, str(ROOT))

    stubbed = not (_have("litellm") and _have("fastapi"))
    if stubbed:
        sys.path.insert(0, str(STUB))
        print("=" * 78)
        print(" 스텁 모드 — litellm 이 설치되지 않아 최소 스텁으로 돌립니다.")
        print(" 탐지 로직만 검증합니다. litellm 내부 API 변경·훅 등록·DB 경로는")
        print(" 검증되지 않습니다. 업그레이드 검증은 서버 venv 로 돌리십시오.")
        print("=" * 78)
    else:
        print("실제 litellm 환경으로 실행합니다.")
    print()

    passed = failed = 0
    fails = []
    # 가드레일 시험만 돈다. 이 러너의 용도는 "게이트웨이의 실제 venv 에서 훅이
    # 성립하는가" 이고, 같은 저장소의 평가 스위트(tests/test_detectors.py,
    # tests/test_history_guard.py)는 pytest 픽스처·parametrize 를 쓰므로 수제
    # 러너로는 돌릴 수 없다. 그쪽은 `python -m pytest` 로 돈다 (전체 78건).
    files = [HERE / n for n in GUARDRAIL_TESTS if (HERE / n).exists()]
    missing = [n for n in GUARDRAIL_TESTS if not (HERE / n).exists()]
    for n in missing:
        print("  경고: %s 가 없다 — 시험이 빠진 채로 돈다" % n)
    if not files:
        print("시험 파일을 찾지 못했습니다:", HERE)
        return 2

    for f in files:
        spec = importlib.util.spec_from_file_location(f.stem, f)
        mod = importlib.util.module_from_spec(spec)
        try:
            spec.loader.exec_module(mod)
        except Exception:
            print("IMPORT FAIL", f.name)
            traceback.print_exc()
            failed += 1
            continue
        n_before = passed
        for name in sorted(n for n in dir(mod) if n.startswith("test_")):
            fn = getattr(mod, name)
            if callable(fn) and fn.__code__.co_argcount:
                print("  건너뜀(pytest 전용, 인자 필요): %s::%s" % (f.name, name))
                continue
            fn = getattr(mod, name)
            if not callable(fn):
                continue
            try:
                fn()
                passed += 1
            except Exception as e:
                failed += 1
                fails.append("%s::%s -> %s: %s" % (f.name, name, type(e).__name__, str(e)[:70]))
        print("  %-38s %d건" % (f.name, passed - n_before))

    print()
    for x in fails:
        print("  FAIL", x)
    if fails:
        print()
    print("결과: %d passed, %d failed%s" % (passed, failed, "  (스텁 모드)" if stubbed else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
