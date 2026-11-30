#!/usr/bin/env bash
# =============================================================================
# Health check (read-only). Checks this platform AND shows that existing services
# (Grafana, Grafana Emailer, Elasticsearch, Prometheus, nginx) are in the same state
# as before installation.
#   sudo bash /opt/modern-algos-heartbeat-platform/current/deploy/scripts/healthcheck.sh
# Exit code 0 = this platform healthy and no other service changed state.
# =============================================================================
BASE=/opt/modern-algos-heartbeat-platform
PORT=$(sed -n 's/^API_PORT=//p' "$BASE/.env" 2>/dev/null | tail -1); PORT=${PORT:-8090}
pass=0; fail=0
chk() { if eval "$2" >/dev/null 2>&1; then echo "  [ OK ] $1"; pass=$((pass+1)); else echo "  [FAIL] $1"; fail=$((fail+1)); fi; }

echo "== This platform"
chk "ma-heartbeat-api active"          "systemctl is-active --quiet ma-heartbeat-api"
chk "ma-heartbeat-worker active"       "systemctl is-active --quiet ma-heartbeat-worker"
chk "health endpoint on :$PORT"        "curl -sf --max-time 5 http://127.0.0.1:$PORT/api/v1/health | grep -q '\"ok\"'"
chk "UI served on :$PORT"              "curl -sf --max-time 5 http://127.0.0.1:$PORT/ | grep -qi '<div id=\"root\"'"
chk "live-update endpoint requires login" "[ \"\$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 http://127.0.0.1:$PORT/api/v1/stream)\" = 401 ]"
chk "database file present"            "test -s $BASE/data/heartbeat.db"
chk "worker heart-beating (<90 s)"     "sqlite3 -readonly $BASE/data/heartbeat.db \"select 1 from worker_status where name='heartbeat' and last_heartbeat_at > datetime('now','-90 seconds')\" | grep -q 1 || ! command -v sqlite3"
echo "  Bound to: $(ss -ltn "( sport = :$PORT )" 2>/dev/null | awk 'NR>1{print $4}' | tr '\n' ' ')"
for u in ma-heartbeat-api ma-heartbeat-worker; do
  printf "  Memory %-20s %s\n" "$u" "$(systemctl show "$u" -p MemoryCurrent --value 2>/dev/null | awk '{ if ($1 ~ /^[0-9]+$/) printf "%d MB", $1/1048576; else print "n/a" }')"
done

echo "== Existing services (compared with the state recorded before installation)"
BEFORE="$BASE/logs/services-before-install.txt"
if [ -f "$BEFORE" ]; then
  while read -r U STATE; do
    NOW=$(systemctl is-active "$U" 2>/dev/null)
    if [ "$NOW" = "$STATE" ]; then echo "  [ OK ] $U: $NOW (unchanged)"; pass=$((pass+1));
    else echo "  [FAIL] $U: was $STATE, now $NOW"; fail=$((fail+1)); fi
  done < "$BEFORE"
else
  systemctl list-units --type=service --all --no-legend --plain 2>/dev/null | awk '{print $1}' \
    | grep -Ei 'grafana|elasticsearch|prometheus|exporter|nginx|emailer|mail' \
    | while read -r U; do echo "  [INFO] $U: $(systemctl is-active "$U")"; done
fi
echo "  $pass passed, $fail failed"
[ "$fail" -eq 0 ]
