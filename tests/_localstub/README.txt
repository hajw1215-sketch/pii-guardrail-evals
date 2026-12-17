로컬 전용 최소 스텁 — litellm 이 설치되지 않은 PC에서 가드레일 순수 로직만
시험하기 위한 것이다. tests/run_local.py 가 litellm 부재를 감지했을 때만
sys.path 에 끼워 넣는다.

주의: 스텁 실행은 litellm 내부 API 변경을 잡지 못한다.
업그레이드 검증은 반드시 서버의 실제 venv 로 돌려야 한다.
