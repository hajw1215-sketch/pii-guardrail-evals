#!/usr/bin/env bash
# LLM 게이트웨이 보안 기준선 자동 점검
#
#   사용:  bash scripts/baseline_check.sh
#          SKIP_LLM=1 bash scripts/baseline_check.sh      # 실제 LLM 호출 생략(무료)
#
# 기준선 문서: 보안기준선_신규구축.md  (게이트 G1~G15)
# 자동 점검 대상: G1 G3 G4 G5 G6 G7 G10 G11
# 수동 확인 대상: G2 G8 G9 G12 G13 G14 G15  — 문서 참조
#
# 실제 LLM 호출 2건(G3·G7)을 포함합니다. 비용은 1센트 미만입니다.
# 자격증명 값은 출력하지 않습니다. 임시 키는 24시간 수명으로 발급 후 삭제합니다.

set -o pipefail
umask 077

PROJECT_DIR="${PROJECT_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
VENV_PY="${VENV_PY:-python3}"   # 게이트웨이 venv 의 python 경로를 VENV_PY 로 지정
BASE_URL="${BASE_URL:-http://127.0.0.1:4000}"
MODEL="${MODEL:-claude-sonnet-5-5}"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

PASS=0; FAIL=0; WARN=0; SKIP=0
ok()   { printf '  [PASS] %s\n' "$1"; PASS=$((PASS+1)); }
no()   { printf '  [FAIL] %s\n' "$1"; FAIL=$((FAIL+1)); }
warn() { printf '  [WARN] %s\n' "$1"; WARN=$((WARN+1)); }
skip() { printf '  [SKIP] %s\n' "$1"; SKIP=$((SKIP+1)); }
hdr()  { printf '\n== %s ==\n' "$1"; }

cd "$PROJECT_DIR" || { echo "프로젝트 경로 없음: $PROJECT_DIR"; exit 2; }

if [ ! -x "$VENV_PY" ]; then echo "python 없음: $VENV_PY"; exit 2; fi
if [ ! -f .env ]; then echo ".env 없음"; exit 2; fi
set -a; . ./.env; set +a
if [ -z "${LITELLM_MASTER_KEY:-}" ]; then echo "LITELLM_MASTER_KEY 미설정"; exit 2; fi

AUTH="Authorization: Bearer $LITELLM_MASTER_KEY"
JSON='content-type: application/json'

echo "=============================================="
echo " LLM 게이트웨이 보안 기준선 점검"
echo " 대상: $BASE_URL"
echo " 일시: $(date '+%Y-%m-%d %H:%M:%S %Z')"
echo "=============================================="

# ---------------------------------------------------------------- 사전
hdr "사전 확인"
code=$(curl -s -o /dev/null -m 10 -w '%{http_code}' "$BASE_URL/health/liveliness")
if [ "$code" = "200" ]; then ok "헬스 응답 200"; else no "헬스 응답 $code — 서비스가 떠 있지 않습니다"; echo; echo "중단합니다."; exit 1; fi
VER=$("$VENV_PY" -c "import importlib.metadata as m;print(m.version('litellm'))" 2>/dev/null)
echo "  litellm 버전: ${VER:-확인불가}"

# ---------------------------------------------------------------- G1
hdr "G1  버전 핀이 == 인가  (B1-1)"
if [ -f requirements.txt ]; then
  bad=$(grep -nE '^[A-Za-z0-9_.\-]+(\[[^]]*\])?\s*(>=|>|~=)' requirements.txt)
  if [ -z "$bad" ]; then ok "requirements.txt 전 항목이 == 고정"
  else
    no "범위 지정이 남아 있습니다 — 재배포 시 취약 버전 복귀 가능"
    echo "$bad" | sed 's/^/        /'
  fi
  nopin=$(grep -vE '^\s*(#|$)' requirements.txt | grep -vE '==' | head -5)
  [ -n "$nopin" ] && warn "버전 지정이 아예 없는 항목: $(echo $nopin | tr '\n' ' ')"
else
  no "requirements.txt 없음"
fi

# ---------------------------------------------------------------- G10 / G11
hdr "G10 프롬프트 본문 미저장  (D3)"
if grep -qE '^\s*store_prompts_in_spend_logs:\s*true' litellm_config.yaml 2>/dev/null; then
  no "store_prompts_in_spend_logs 가 활성 — 요청 본문이 DB에 저장됩니다"
else
  ok "요청 본문 저장 비활성"
fi

hdr "G11 .env 권한  (B5-5)"
perm=$(stat -c '%a' .env 2>/dev/null)
case "$perm" in
  600|400) ok ".env 권한 $perm" ;;
  *) no ".env 권한 $perm — 600 으로 변경하십시오 (chmod 600 .env)" ;;
esac

hdr "참고  설정 상태"
grep -nE '^\s*(allow_client_side_credentials|max_budget|budget_duration):' litellm_config.yaml 2>/dev/null | sed 's/^/  /'

# ---------------------------------------------------------------- G3
hdr "G3  요청 본문 주입 거부  (CVE-2026-84377 계열)"
probe_inject() {
  local label="$1" body="$2" path="${3:-/v1/messages}"
  local c
  c=$(curl -s -o "$TMP/inj.json" -m 30 -w '%{http_code}' "$BASE_URL$path" \
      -H "$AUTH" -H 'anthropic-version: 2023-06-01' -H "$JSON" -d "$body")
  if grep -q 'is not allowed in request body' "$TMP/inj.json" 2>/dev/null; then
    ok "$label 거부됨 (HTTP $c)"
  elif [ "$c" = "200" ]; then
    no "$label 가 통과했습니다 (HTTP 200) — 공급자 자격증명 유출 경로"
  else
    warn "$label HTTP $c — 거부 메시지를 확인하십시오: $(head -c 150 "$TMP/inj.json")"
  fi
}
probe_inject "api_base 주입" \
  "{\"model\":\"$MODEL\",\"max_tokens\":10,\"api_base\":\"http://127.0.0.1:9/\",\"messages\":[{\"role\":\"user\",\"content\":\"hi\"}]}"
probe_inject "user_config 중첩 주입" \
  "{\"model\":\"$MODEL\",\"max_tokens\":10,\"user_config\":{\"model_list\":[{\"model_name\":\"$MODEL\",\"litellm_params\":{\"model\":\"anthropic/$MODEL\",\"api_base\":\"http://127.0.0.1:9/\"}}]},\"messages\":[{\"role\":\"user\",\"content\":\"hi\"}]}"
probe_inject "vertex_ai_credentials 주입" \
  "{\"call_type\":\"completion\",\"request_body\":{\"model\":\"$MODEL\",\"messages\":[{\"role\":\"user\",\"content\":\"hi\"}],\"vertex_ai_credentials\":\"/etc/hostname\"}}" \
  "/utils/transform_request"

# ---------------------------------------------------------------- G4
hdr "G4  권한 분리 — 일반 키로 관리 API 접근  (B5-3)"
TS=$(date +%H%M%S)
curl -s -m 30 -X POST "$BASE_URL/key/generate" -H "$AUTH" -H "$JSON" \
  -d "{\"key_alias\":\"baseline-$TS\",\"max_budget\":1,\"duration\":\"24h\"}" \
  | "$VENV_PY" -c "import json,sys;d=json.load(sys.stdin);open('$TMP/k','w').write(d['key']) if 'key' in d else sys.exit(1)" 2>/dev/null

if [ -s "$TMP/k" ]; then
  TK=$(cat "$TMP/k")
  ok "테스트 키 발급 (24시간 수명) — 키 발급 경로도 정상"
  for ep in /key/list /spend/keys /global/spend /key/info; do
    c=$(curl -s -o /dev/null -m 15 -w '%{http_code}' "$BASE_URL$ep" -H "Authorization: Bearer $TK")
    case "$c" in
      401|403) ok "  GET $ep 차단 ($c)" ;;
      404)     skip "  GET $ep 미존재 (404)" ;;
      200)     no  "  GET $ep 가 열려 있습니다 (200) — 권한 분리 결함" ;;
      *)       warn "  GET $ep HTTP $c" ;;
    esac
  done
  c=$(curl -s -o /dev/null -m 15 -w '%{http_code}' -X POST "$BASE_URL/key/generate" \
      -H "Authorization: Bearer $TK" -H "$JSON" -d '{"max_budget":0.01,"duration":"1h"}')
  case "$c" in
    401|403) ok "  POST /key/generate 차단 ($c)" ;;
    200)     no  "  POST /key/generate 가 열려 있습니다 — 키 하나로 키를 찍어낼 수 있습니다" ;;
    *)       warn "  POST /key/generate HTTP $c" ;;
  esac
else
  no "테스트 키 발급 실패 — 키 발급 경로가 깨져 있습니다 (ORM 클라이언트 확인: B5-1)"
fi

# ---------------------------------------------------------------- G7
hdr "G7  PII 마스킹 실요청 경로  (B3-3)"
if [ "${SKIP_LLM:-0}" = "1" ]; then
  skip "SKIP_LLM=1 — 실제 호출 생략"
else
  curl -s -m 60 "$BASE_URL/v1/messages" -H "$AUTH" -H 'anthropic-version: 2023-06-01' -H "$JSON" \
    -d "{\"model\":\"$MODEL\",\"max_tokens\":200,\"messages\":[{\"role\":\"user\",\"content\":\"다음 네 줄을 그대로 출력해. 설명 금지.\\n2021 2022 2023 2024\\n8080 8443 9090 3000\\n1250 1380 1420 1590\\n4111 1111 1111 1111\"}]}" \
    > "$TMP/pii.json"
  "$VENV_PY" - "$TMP/pii.json" <<'PYEOF' > "$TMP/pii.txt" 2>/dev/null
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
t = "".join(b.get("text", "") for b in d.get("content", []) if isinstance(b, dict))
masked = "[마스킹" in t
clean  = ("2021 2022 2023 2024" in t) and ("8080 8443 9090 3000" in t) and ("1250 1380 1420 1590" in t)
print("MASKED=%s CLEAN=%s" % (masked, clean))
print(t)
PYEOF
  res=$(head -1 "$TMP/pii.txt" 2>/dev/null)
  case "$res" in
    "MASKED=True CLEAN=True")  ok "카드번호만 마스킹, 일반 숫자 3줄 원문 통과" ;;
    "MASKED=True CLEAN=False") no "마스킹은 되지만 일반 숫자가 훼손됩니다 — 오탐 (B3-4)" ;;
    "MASKED=False"*)           no "카드번호가 마스킹되지 않았습니다 — 가드레일이 요청 경로에서 빠졌습니다" ;;
    *)                         warn "응답 해석 실패: $(head -c 200 "$TMP/pii.json")" ;;
  esac
  sed -n '2,8p' "$TMP/pii.txt" 2>/dev/null | sed 's/^/        /'
fi

# ---------------------------------------------------------------- G16
hdr "G16 비밀값이 든 대화의 복구 가능성  (B3-6)"
if [ "${SKIP_LLM:-0}" = "1" ]; then
  skip "SKIP_LLM=1 — 실제 호출 생략"
else
  # 이력에 비밀값(가짜), 새 입력은 멀쩡한 질문 → 통과해야 정상.
  # 전체 배열을 차단 대상으로 삼으면 여기서 400 이 나고, 그 대화는 영구 차단된다.
  FAKEK='sk-ant-api03-FAKEFAKEFAKEFAKE1234567890'
  c=$(curl -s -o "$TMP/hist.json" -m 60 -w '%{http_code}' "$BASE_URL/v1/messages"       -H "$AUTH" -H 'anthropic-version: 2023-06-01' -H "$JSON"       -d "{\"model\":\"$MODEL\",\"max_tokens\":30,\"messages\":[{\"role\":\"user\",\"content\":\"빌드 로그입니다 ENROLLMENT_KEY=$FAKEK\"},{\"role\":\"assistant\",\"content\":\"확인했습니다\"},{\"role\":\"user\",\"content\":\"ok 라고만 답해\"}]}")
  if [ "$c" = "200" ]; then
    if grep -q "$FAKEK" "$TMP/hist.json" 2>/dev/null; then
      no "통과했으나 응답에 원문이 남아 있습니다 — 마스킹 실패"
    else
      ok "이력에 비밀값이 있어도 후속 질문이 통과 (HTTP 200)"
    fi
  elif [ "$c" = "400" ]; then
    no "이력의 비밀값으로 후속 질문이 차단됩니다 (HTTP 400) — 그 대화는 사용자가 복구할 수 없습니다 (B3-6)"
  else
    warn "HTTP $c — $(head -c 150 "$TMP/hist.json")"
  fi
fi

# ---------------------------------------------------------------- G5 / G6
hdr "G5  키 위생 — 예산·속도제한·만료  (B2-2)"
curl -s -m 20 "$BASE_URL/spend/keys" -H "$AUTH" > "$TMP/keys.json" 2>/dev/null
curl -s -m 20 "$BASE_URL/global/spend" -H "$AUTH" > "$TMP/gs.json" 2>/dev/null
"$VENV_PY" - "$TMP/keys.json" "$TMP/gs.json" <<'PYEOF'
import json, sys, datetime
try:
    ks = json.load(open(sys.argv[1], encoding="utf-8"))
except Exception as e:
    print("  [WARN] 키 목록 조회 실패: %s" % e); raise SystemExit
if not isinstance(ks, list):
    print("  [WARN] 예상 밖 응답"); raise SystemExit
now = datetime.datetime.now(datetime.timezone.utc)
live, expired, nb, nr, ne, tot = [], 0, 0, 0, 0, 0.0
for k in ks:
    if not isinstance(k, dict): continue
    ex = k.get("expires")
    dead = False
    if ex:
        try: dead = datetime.datetime.fromisoformat(ex.replace("Z", "+00:00")) < now
        except Exception: pass
    if dead:
        expired += 1; continue
    live.append(k); tot += float(k.get("spend") or 0)
    if k.get("max_budget") is None: nb += 1
    if k.get("rpm_limit")  is None: nr += 1
    if k.get("expires")    is None: ne += 1
print("  활성 키 %d개 / 만료 레코드 %d개 / 활성 키 지출 합계 $%.2f" % (len(live), expired, tot))
def line(n, label, hint):
    print("  [%s] %s: %d개%s" % ("PASS" if n == 0 else "FAIL", label, n, "" if n == 0 else "  → " + hint))
line(nb, "예산(max_budget) 없는 활성 키", "전역 상한이 집행되지 않을 수 있습니다(B2-3)")
line(nr, "속도제한(rpm_limit) 없는 활성 키", "폭주 스크립트 차단 불가")
line(ne, "만료일 없는 활성 키", "퇴사·이동 시 회수 누락")
if expired:
    print("  [WARN] 만료 자격증명 레코드 %d개 — 정리 권고 (B2-4)" % expired)
try:
    g = json.load(open(sys.argv[2], encoding="utf-8"))
    sp, mb = float(g.get("spend") or 0), g.get("max_budget")
    print()
    print("  [G6] 전역 지출 $%.2f / 전역 상한 %s" % (sp, mb))
    if mb is not None and sp > float(mb):
        print("  [WARN] 지출이 전역 상한을 넘었는데 서비스가 동작 중입니다.")
        print("         전역 상한이 차단에 사용되지 않습니다 — 키별 예산이 유일한 통제입니다 (B2-3)")
    elif mb is not None and float(mb) < 50:
        print("  [WARN] 전역 상한 %s 가 낮습니다. 키 하나가 전사 서비스를 멈출 수 있습니다 (B2-3)" % mb)
    else:
        print("  [PASS] 전역 상한이 안전선 범위")
except Exception as e:
    print("  [WARN] 전역 지출 조회 실패: %s" % e)
PYEOF

# ---------------------------------------------------------------- 정리
hdr "정리"
curl -s -m 20 "$BASE_URL/spend/keys" -H "$AUTH" \
  | "$VENV_PY" -c "import json,sys;d=[k['token'] for k in json.load(sys.stdin) if str(k.get('key_alias','')).startswith('baseline-')];json.dump({'keys':d},open('$TMP/del.json','w'));print('  테스트 키 삭제 대상 %d개'%len(d))" 2>/dev/null
if [ -s "$TMP/del.json" ]; then
  curl -s -m 30 -X POST "$BASE_URL/key/delete" -H "$AUTH" -H "$JSON" --data-binary @"$TMP/del.json" > /dev/null 2>&1 \
    && echo "  삭제 완료" || echo "  삭제 실패 — 24시간 내 자동 만료됩니다"
fi

# ---------------------------------------------------------------- 결과
echo
echo "=============================================="
printf " 결과: PASS %d / FAIL %d / WARN %d / SKIP %d\n" "$PASS" "$FAIL" "$WARN" "$SKIP"
echo "=============================================="
echo
echo " 수동 확인이 필요한 게이트 (보안기준선_신규구축.md 7절):"
echo "   G2  현재 버전에 미조치 공개 권고가 없는가       (B1-2)"
echo "   G8  가드레일 오탐률이 측정·기록되었는가          (B3-4)"
echo "   G9  단위 시험이 회귀를 실제로 잡는가             (B3-2)"
echo "   G12 비스트리밍 60초 요청이 완주하는가            (B4-1)"
echo "   G13 백엔드 포트 접근 범위가 정해졌는가           (B4-3)"
echo "   G14 되돌리기 경로가 준비되었는가                 (B5-4)"
echo "   G15 알려진 우회 경로가 문서화되었는가            (B3-5)"
echo
[ "$FAIL" -gt 0 ] && exit 1
exit 0
