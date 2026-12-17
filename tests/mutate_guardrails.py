"""가드레일 구현을 일부러 깨뜨려, 시험이 실제로 잡는지 본다.

`guardrail_evals/mutate.py` 가 평가 쪽 이력 로직에 하는 일을 가드레일 본체에
한다. 통과만 하는 시험은 없느니만 못하므로, 새 동작을 넣을 때마다 그 동작을
되돌리는 변이를 여기 추가한다.

각 변이는 원본 문자열을 찾아 바꾼 뒤 전체 시험을 돌리고, 원본을 되돌린다.
앵커가 사라지면(리팩터링 등) "앵커 없음"으로 보고한다 — 조용히 통과시키지
않는다. 변이가 NOT CAUGHT 로 나오면 **그 동작에 시험이 없다는 뜻**이다.

실행: python tests/mutate_guardrails.py
"""

import os
import pathlib
import subprocess
import sys

if hasattr(sys.stdout, "reconfigure"):  # Windows 콘솔이 cp949 여도 출력이 깨지지 않게
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = pathlib.Path(__file__).resolve().parents[1]
FILES = [
    "guardrails/_textscan.py",
    "guardrails/pii_masking.py",
    "guardrails/secret_blocking.py",
]

_CROSS_OLD = (
    "            if st < cut < en:\n"
    "                cut = st\n"
    "                changed = True"
)
_CROSS_NEW = (
    "            if False:\n"
    "                cut = st\n"
    "                changed = True"
)
_WALK = "    while cut > 0 and walked < MAX_WALK_BACK and token_chars.match(buf[cut - 1]):"
_LIMIT = "    limit = len(buf) - tail_hold          # 이 위치 이후에 끝나는 매치는 미룸(①)"

# (이름, [(파일, 원본, 대체), ...])
MUTANTS = [
    ("① system 필드 처리 제거 (PII)", [(
        "guardrails/pii_masking.py",
        "        for k, v in _mask_system_field(data).items():\n"
        "            total[k] = total.get(k, 0) + v\n",
        "")]),
    ("① system 필드 처리 제거 (비밀값)", [(
        "guardrails/secret_blocking.py",
        '        for labels in transform_texts(data, "system", redact_secrets):\n'
        "            redacted.extend(labels)\n",
        "")]),
    ("① system 을 치환 대신 차단 — 복구 불가능한 대화로 되돌림", [(
        "guardrails/secret_blocking.py",
        '        for labels in transform_texts(data, "system", redact_secrets):\n'
        "            redacted.extend(labels)",
        '        for t in collect_texts(data, "system"):\n'
        "            blocked.extend(detect_secrets(t))")]),
    ("② tool_result 재귀 제거 — text 블록만 보던 상태", [(
        "guardrails/_textscan.py",
        '        elif btype == "tool_result":\n'
        '            yield from text_slots(block, "content", _depth + 1)',
        '        elif btype == "tool_result":\n'
        "            pass")]),
    ("② document 평문 소스 제거", [(
        "guardrails/_textscan.py",
        '            if isinstance(source, dict) and source.get("type") == "text":',
        "            if False:")]),
    ("③ 비스트리밍 응답 훅 무력화", [(
        "guardrails/secret_blocking.py",
        "            for labels in transform_response(response, redact_secrets):\n"
        "                found.extend(labels)",
        "            pass")]),
    ("③ 꼬리 보류 제거 — 조각을 받는 대로 내보냄", [(
        "guardrails/_textscan.py", _LIMIT, "    limit = len(buf)  # MUTANT")]),
    ("③ 토큰 중간 자르기 방지 제거 (walk-back)", [(
        "guardrails/_textscan.py", _WALK, "    while False:")]),
    ("③ 보류와 walk-back 동시 제거 — 경계 보호 전부 해제", [
        ("guardrails/_textscan.py", _LIMIT, "    limit = len(buf)  # MUTANT"),
        ("guardrails/_textscan.py", _WALK, "    while False:")]),
    ("② 매치 가로지르기 방지 제거", [(
        "guardrails/_textscan.py", _CROSS_OLD, _CROSS_NEW)]),
]


def read_all() -> dict:
    return {f: (ROOT / f).read_text(encoding="utf-8") for f in FILES}


def restore(backup: dict) -> None:
    for f, text in backup.items():
        (ROOT / f).write_text(text, encoding="utf-8", newline="")


def apply(edits) -> None:
    for f, old, new in edits:
        p = ROOT / f
        s = p.read_text(encoding="utf-8")
        if old not in s:
            raise LookupError(f)
        p.write_text(s.replace(old, new, 1), encoding="utf-8", newline="")


def run_tests() -> tuple[int, list[str]]:
    env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
    r = subprocess.run(
        [sys.executable, "-m", "pytest", "tests/", "-q", "--no-header",
         "-p", "no:cacheprovider"],
        cwd=str(ROOT), capture_output=True, text=True,
        encoding="utf-8", errors="replace", env=env,
    )
    failed = [
        line.split()[1].split("::")[-1]
        for line in (r.stdout or "").splitlines()
        if line.startswith("FAILED") and len(line.split()) > 1
    ]
    return r.returncode, failed


def main() -> int:
    backup = read_all()
    try:
        rc, failed = run_tests()
        print("baseline: %s" % ("PASS" if rc == 0 else "FAIL"))
        if rc != 0:
            for f in failed:
                print("   -", f)
            print("기준선이 실패하면 변이 결과를 믿을 수 없다. 먼저 고칠 것.")
            return 1

        not_caught = 0
        for name, edits in MUTANTS:
            restore(backup)
            try:
                apply(edits)
            except LookupError as missing:
                print("mutant [%s]: 앵커 없음 (%s) — 변이를 갱신할 것" % (name, missing))
                not_caught += 1
                continue
            rc, failed = run_tests()
            if rc != 0:
                print("mutant [%s]: CAUGHT - %d 건 실패" % (name, len(failed)))
            else:
                print("mutant [%s]: NOT CAUGHT  <-- 이 동작에 시험이 없다" % name)
                not_caught += 1
            for f in failed:
                print("   -", f)
    finally:
        restore(backup)

    rc, failed = run_tests()
    print("restored: %s" % ("PASS" if rc == 0 else "FAIL"))
    if rc != 0:
        for f in failed:
            print("   -", f)
        return 1
    return 1 if not_caught else 0


if __name__ == "__main__":
    sys.exit(main())
