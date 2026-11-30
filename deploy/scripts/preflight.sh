#!/usr/bin/env bash
# =============================================================================
# Modern Algos Heartbeat Platform - server pre-flight checks (READ-ONLY)
#
# Changes NOTHING on the server: no installs, no restarts, no file writes outside /tmp.
# Run it before installation and paste the output back for review:
#
#   sudo bash deploy/scripts/preflight.sh [PORT] [ES_URL]
#   e.g. sudo bash deploy/scripts/preflight.sh 8090 http://127.0.0.1:9200
#
# sudo is only needed so `ss -p` can show which process owns each port.
# If Elasticsearch requires credentials, export ES_USERNAME / ES_PASSWORD first
# (used only for read-only GET requests, never printed).
# =============================================================================
set -u
PORT="${1:-8090}"
ES_URL="${2:-http://127.0.0.1:9200}"
TARGET=/opt/modern-algos-heartbeat-platform
WARN=0
ok()   { printf "  [ OK ] %s\n" "$*"; }
warn() { printf "  [WARN] %s\n" "$*"; WARN=$((WARN+1)); }
info() { printf "  [INFO] %s\n" "$*"; }
hdr()  { printf "\n== %s\n" "$*"; }

hdr "1. Operating system"
. /etc/os-release 2>/dev/null && info "$PRETTY_NAME (kernel $(uname -r))"
[ "${VERSION_ID:-}" = "24.04" ] && ok "Ubuntu 24.04 as expected" || warn "Expected Ubuntu 24.04, found ${VERSION_ID:-unknown}"
info "Hostname: $(hostname)   Uptime: $(uptime -p 2>/dev/null)"

hdr "2. CPU / memory"
info "vCPU: $(nproc)"
free -m | sed 's/^/        /'
AVAIL=$(free -m | awk '/^Mem:/ {print $7}')
[ "${AVAIL:-0}" -ge 500 ] && ok "Available memory ${AVAIL} MB (platform uses ~200-300 MB, capped at 768 MB)" \
  || warn "Only ${AVAIL} MB available. Review Elasticsearch heap before installing."
info "Load average: $(cut -d' ' -f1-3 /proc/loadavg)"
info "Top memory consumers:"
ps -eo pid,user,rss,comm --sort=-rss | head -8 | awk 'NR==1{print "        "$0; next}{printf "        %s %s %d MB %s\n",$1,$2,$3/1024,$4}'

hdr "3. Disk"
df -h / /opt 2>/dev/null | sed 's/^/        /'
FREE_GB=$(df -BG --output=avail /opt 2>/dev/null | tail -1 | tr -dc '0-9')
[ "${FREE_GB:-0}" -ge 3 ] && ok "${FREE_GB} GB free on /opt" || warn "Less than 3 GB free on /opt (${FREE_GB} GB)"

hdr "4. Port $PORT"
ss -ltnp 2>/dev/null | awk 'NR==1 || /LISTEN/' | sed 's/^/        /'
if ss -ltn "( sport = :$PORT )" 2>/dev/null | grep -q LISTEN; then
  warn "Port $PORT is ALREADY IN USE by: $(ss -ltnp "( sport = :$PORT )" 2>/dev/null | grep -o 'users:(([^)]*' | head -1)"
  warn "Choose another port (API_PORT in .env) - e.g. the first free one below:"
  for P in 8091 8092 8095 8190 8290; do ss -ltn "( sport = :$P )" | grep -q LISTEN || { info "  $P is free"; break; }; done
else
  ok "Port $PORT is free"
fi

hdr "5. Existing services (status only - nothing is changed)"
UNITS=$(systemctl list-units --type=service --all --no-legend --plain 2>/dev/null | awk '{print $1}')
for PAT in grafana elasticsearch prometheus node_exporter alertmanager nginx apache2 emailer mail heartbeat docker; do
  echo "$UNITS" | grep -i "$PAT" | while read -r U; do
    info "$U: $(systemctl is-active "$U" 2>/dev/null) / $(systemctl is-enabled "$U" 2>/dev/null)"
  done
done
info "Processes that look like an emailer or heartbeat job (not systemd-managed ones included):"
ps -eo pid,user,etime,args | grep -Ei 'emailer|heartbeat|grafana.*mail' | grep -v grep | cut -c1-160 | sed 's/^/        /' || true
info "Cron entries mentioning email/heartbeat (read-only):"
{ crontab -l 2>/dev/null; cat /etc/crontab /etc/cron.d/* 2>/dev/null; } | grep -Ei 'emailer|mail|heartbeat' | sed 's/^/        /' || true
for U in ma-heartbeat-api ma-heartbeat-worker; do
  if systemctl list-unit-files "$U.service" 2>/dev/null | grep -q "$U"; then
    info "$U already installed: $(systemctl is-active "$U" 2>/dev/null) (an earlier install of THIS platform)"
  else
    ok "Unit name $U.service is not in use"
  fi
done

hdr "6. Installed software"
for C in python3.12 python3 sqlite3 curl unzip openssl nginx; do
  if command -v "$C" >/dev/null 2>&1; then
    case "$C" in
      nginx) info "nginx: $(nginx -v 2>&1) (left untouched)";;
      unzip) info "unzip: $(unzip -v 2>&1 | head -1)";;
      openssl) info "openssl: $(openssl version)";;
      *) info "$C: $($C --version 2>&1 | head -1)";;
    esac
  else
    info "$C: not installed"
  fi
done
if python3.12 -c "import venv, ensurepip, sqlite3; print(sqlite3.sqlite_version)" >/tmp/.ma_sqlite 2>/dev/null; then
  ok "python3.12 with venv/ensurepip; SQLite library $(cat /tmp/.ma_sqlite)"
else
  warn "python3.12-venv is missing: install with  sudo apt-get install -y python3.12-venv  (adds a package only)"
fi
rm -f /tmp/.ma_sqlite

hdr "7. Elasticsearch (read-only GET requests)"
AUTH=()
[ -n "${ES_USERNAME:-}" ] && AUTH=(-u "${ES_USERNAME}:${ES_PASSWORD:-}")
if command -v curl >/dev/null; then
  CODE=$(curl -s -o /tmp/.ma_es_info -w "%{http_code}" "${AUTH[@]}" --max-time 5 "$ES_URL/")
  if [ "$CODE" = "200" ]; then
    ok "Elasticsearch reachable at $ES_URL"
    grep -E '"(cluster_name|number)"' /tmp/.ma_es_info | sed 's/^/        /'
    curl -s "${AUTH[@]}" --max-time 5 "$ES_URL/_cluster/health?pretty" | grep -E '"(status|number_of_nodes)"' | sed 's/^/        /'
    info "Indices (excluding hidden), newest names:"
    curl -s "${AUTH[@]}" --max-time 10 "$ES_URL/_cat/indices?h=index,docs.count,store.size&s=index:desc" | grep -v '^\.' | head -15 | sed 's/^/        /'
    info "Documents with 'HeartBeat : OK' in the last 15 minutes:"
    curl -s "${AUTH[@]}" --max-time 10 -H 'Content-Type: application/json' "$ES_URL/*/_count" \
      -d '{"query":{"bool":{"filter":[{"range":{"@timestamp":{"gte":"now-15m"}}},{"multi_match":{"query":"HeartBeat : OK","type":"phrase","fields":["message","*Message*"]}}]}}}' \
      | sed 's/^/        /'; echo
  elif [ "$CODE" = "401" ]; then
    warn "Elasticsearch at $ES_URL requires authentication (export ES_USERNAME/ES_PASSWORD and re-run)"
  else
    warn "Elasticsearch not reachable at $ES_URL (HTTP $CODE). Try the private IP, e.g. http://10.200.1.20:9200"
  fi
  rm -f /tmp/.ma_es_info
fi

hdr "8. Target directory $TARGET"
if [ -e "$TARGET" ]; then
  warn "$TARGET already exists - install.sh will archive it before changing anything:"
  ls -la "$TARGET" | sed 's/^/        /'
  du -sh "$TARGET" 2>/dev/null | sed 's/^/        size: /'
else
  ok "$TARGET does not exist yet"
fi
id ma-heartbeat >/dev/null 2>&1 && info "System user 'ma-heartbeat' already exists" || info "System user 'ma-heartbeat' will be created by install.sh"

hdr "Summary"
[ "$WARN" -eq 0 ] && echo "  No warnings." || echo "  $WARN warning(s) above. Review them before installing."
echo "  This script changed nothing."
