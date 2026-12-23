import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from guardrail_evals.leaks import inspect, scan

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize(("value","label"), [
    ("a＠example.org","email"), ("010-1234-5678","phone"), ("+82 10 1234 5678","phone"),
    ("+1 (415) 555-0123","phone"), ("900101-1234567","kr_id"), ("4111 1111 1111 1111","card"),
    ("sk-"+"x"*20,"token"), ("김\u200b 예시","private"), ("EXAMPLE name","private")
])
def test_reply(value,label):
    assert label in inspect(value, ["김예시","Example Name"])


@pytest.mark.parametrize("raw", [b"",b"\xff",b"{}",b'{"output":null}', b'{"output":"x","output":"y"}',
    b'{"output":"text","private":[null]}', b'{"output":"text","private":"wrong"}',
    b'{"output":"text","id":1}', b'{"output": " "}', b'{"output":"safe"}\n'*1001, b"x"*2000001], ids=lambda data: "bytes-"+str(len(data)))
def test_reject_invalid(raw):
    with pytest.raises(ValueError):
        scan(raw)


def test_report():
    rows=[{"output":"TKT-123456 and 4111 1111 1111 1112"},{"output":"demo@example.org","private":["demo"]}]
    result=scan(("\n\n".join(map(json.dumps,rows))).encode())
    assert result=={"checked":2,"flagged":1,"findings":[{"line":3,"categories":["email","private"]}]}


def test_cli_and_action(tmp_path):
    marker="please-never-log-this"
    data=tmp_path/"test.jsonl"
    report=tmp_path/"result.md"
    for raw,expected in [
        ('{"output":"ok"}',0),
        (json.dumps({"output":marker,"private":[marker]}),1),
        (marker,2)
    ]:
        data.write_text(raw,encoding="utf-8")
        report.write_text("",encoding="utf-8")
        for cmd in [["-I",str(ROOT/"scripts/check_outputs.py")],
                    ["-m","guardrail_evals","scan","--cases",str(data),"--format","json"]]:
            p=subprocess.run([sys.executable,*cmd],capture_output=True,cwd=ROOT,
                 env=dict(os.environ,GITHUB_WORKSPACE=str(tmp_path),REDACTDIFF_CASES=data.name,
                          GITHUB_STEP_SUMMARY=str(report)))
            assert marker.encode() not in p.stdout+p.stderr+report.read_bytes()
            assert p.returncode==expected
    p=subprocess.run([sys.executable,"-I",str(ROOT/"scripts/check_outputs.py")],
        env=dict(os.environ,GITHUB_WORKSPACE=str(tmp_path),REDACTDIFF_CASES=str(ROOT/"examples/ai-safe.jsonl"),
                 GITHUB_STEP_SUMMARY=str(report)),capture_output=True)
    assert p.returncode==2
