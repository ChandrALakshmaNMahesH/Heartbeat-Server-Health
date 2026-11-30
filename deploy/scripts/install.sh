#!/usr/bin/env bash
# =============================================================================
# Modern Algos Heartbeat Platform - install / upgrade (standalone, no nginx change)
#
#   cd <extracted package>
#   sudo bash deploy/scripts/install.sh [--port 8090] [--start]
#
# What it does (and nothing else):
#   * archives /opt/modern-algos-heartbeat-platform first if it already exists
#     (and, on upgrade, takes a verified database backup)
#   * creates system user/group ma-heartbeat (no login shell)
#   * copies this release to /opt/modern-algos-heartbeat-platform/releases/<version>-<time>
#   * builds a Python venv from the bundled offline wheels
#   * creates .env (random JWT secret) if missing - an existing .env is kept
#   * applies database migrations to the platform's own SQLite file
#   * points /opt/modern-algos-heartbeat-platform/current at the new release
#   * installs ma-heartbeat-api / ma-heartbeat-worker systemd units + daemon-reload
#   * --start: enables and starts ONLY those two units
#
# It never stops, restarts, reloads or edits nginx, Grafana, the Grafana Emailer,
# Elasticsearch, Prometheus or any other existing service, and never touches AWS.
# =============================================================================
set -euo pipefail
BASE=/opt/modern-algos-heartbeat-platform
SRC="$(cd "$(dirname "$0")/../.." && pwd)"
PORT=""
START=0
while [ $# -gt 0 ]; do
  case "$1" in
    --port) PORT="$2"; shift 2;;
    --start) START=1; shift;;
    *) echo "Unknown option $1"; exit 2;;
  esac
done
[ "$(id -u)" -eq 0 ] || { echo "Run with sudo"; exit 1; }
command -v python3.12 >/dev/null || { echo "python3.12 not found"; exit 1; }
python3.12 -c "import venv, ensurepip" 2>/dev/null || { echo "Install python3.12-venv first: sudo apt-get install -y python3.12-venv"; exit 1; }
VERSION=$(sed -n 's/^__version__ = "\(.*\)"/\1/p' "$SRC/backend/app/__init__.py")
TS=$(date -u +%Y%m%dT%H%M%SZ)
REL="$BASE/releases/${VERSION}-${TS}"
log() { printf '\n==> %s\n' "$*"; }

# Snapshot of other services, so healthcheck.sh can prove they were not affected.
snapshot_services() {
  systemctl list-units --type=service --all --no-legend --plain 2>/dev/null | awk '{print $1}' \
    | grep -Ei 'grafana|elasticsearch|prometheus|exporter|alertmanager|nginx|emailer|mail|heartbeat' \
    | grep -v '^ma-heartbeat-' | while read -r U; do echo "$U $(systemctl is-active "$U" 2>/dev/null)"; done
}

UPGRADE=0
if [ -e "$BASE" ]; then
  if [ -f "$BASE/.ma-heartbeat-install" ]; then
    UPGRADE=1
    log "Existing installation of this platform found - taking a backup before upgrading"
    if [ -f "$BASE/data/heartbeat.db" ] && [ -L "$BASE/current" ]; then
      bash "$BASE/current/deploy/scripts/backup.sh" pre-upgrade
    fi
  else
    ARCHIVE="/opt/modern-algos-heartbeat-platform.preinstall-${TS}.tar.gz"
    log "$BASE exists but was not created by this installer - archiving it to $ARCHIVE"
    tar -C /opt -czf "$ARCHIVE" "$(basename "$BASE")"
    chmod 600 "$ARCHIVE"
    echo "    Archived. Its files are left in place; nothing in it is deleted."
    if [ -f "$BASE/.env" ]; then
      mv "$BASE/.env" "$BASE/.env.preinstall-${TS}"   # foreign config is not reused (kept, renamed)
      echo "    Existing .env kept as $BASE/.env.preinstall-${TS}; a new .env will be created."
    fi
  fi
fi

log "Recording the state of existing services (read-only)"
install -d -m 755 "$BASE" "$BASE/logs"
snapshot_services > "$BASE/logs/services-before-${TS}.txt"
# The very first snapshot is the reference used by healthcheck.sh
[ -f "$BASE/logs/services-before-install.txt" ] || cp "$BASE/logs/services-before-${TS}.txt" "$BASE/logs/services-before-install.txt"
sed 's/^/    /' "$BASE/logs/services-before-${TS}.txt"

log "System user ma-heartbeat"
getent group ma-heartbeat >/dev/null || groupadd --system ma-heartbeat
id ma-heartbeat >/dev/null 2>&1 || useradd --system --gid ma-heartbeat --home-dir "$BASE" --no-create-home \
  --shell /usr/sbin/nologin ma-heartbeat

log "Directories"
install -d -m 755 -o root -g root "$BASE/releases"
install -d -m 750 -o ma-heartbeat -g ma-heartbeat "$BASE/data"
install -d -m 750 -o ma-heartbeat -g ma-heartbeat "$BASE/logs"
install -d -m 750 -o root -g ma-heartbeat "$BASE/backups"
touch "$BASE/.ma-heartbeat-install"

log "Copying release to $REL"
install -d -m 755 "$REL"
tar -C "$SRC" --exclude='./.git' --exclude='./frontend/node_modules' --exclude='*/__pycache__' \
  --exclude='./backend/.venv' -cf - . | tar -C "$REL" -xf -
chown -R root:root "$REL"

log "Python environment (offline wheels)"
python3.12 -m venv "$REL/venv"
"$REL/venv/bin/pip" install --quiet --no-index --find-links "$SRC/vendor/wheels" -r "$REL/backend/requirements.txt"
"$REL/venv/bin/python" -c "import fastapi, sqlalchemy, elasticsearch; print('    packages OK')"

if [ ! -f "$BASE/.env" ]; then
  log "Creating $BASE/.env (random JWT secret)"
  SECRET=$(openssl rand -base64 48 | tr -d '\n/+=')
  sed -e "s#^JWT_SECRET=.*#JWT_SECRET=${SECRET}#" "$SRC/.env.example" > "$BASE/.env"
  [ -n "$PORT" ] && sed -i "s#^API_PORT=.*#API_PORT=${PORT}#" "$BASE/.env"
  echo "    Review ES_URL / ES credentials and API_HOST in $BASE/.env before starting."
else
  log "Keeping existing $BASE/.env"
  grep -q '^DATABASE_URL=sqlite:' "$BASE/.env" || { echo "    $BASE/.env has no sqlite DATABASE_URL - fix it (see .env.example) and re-run"; exit 1; }
  [ -n "$PORT" ] && sed -i "s#^API_PORT=.*#API_PORT=${PORT}#" "$BASE/.env" && echo "    API_PORT set to $PORT"
fi
chown root:ma-heartbeat "$BASE/.env"
chmod 640 "$BASE/.env"

log "Database migrations (SQLite: $BASE/data/heartbeat.db)"
( cd "$REL/backend" && sudo -u ma-heartbeat env ENV_FILE="$BASE/.env" "$REL/venv/bin/alembic" upgrade head )
chmod 640 "$BASE/data/heartbeat.db"

log "Mail setup (logo, SMTP from grafana.ini, recipients) - only fills what is missing"
bash "$REL/deploy/scripts/mail-setup.sh" "$REL" || true
chown root:ma-heartbeat "$BASE/.env"; chmod 640 "$BASE/.env"

PREV=""
[ -L "$BASE/current" ] && PREV=$(readlink -f "$BASE/current")
log "Activating release (previous: ${PREV:-none})"
ln -sfn "$REL" "$BASE/current.new" && mv -T "$BASE/current.new" "$BASE/current"
[ -n "$PREV" ] && [ "$UPGRADE" -eq 1 ] && echo "$PREV" > "$BASE/previous-release"

log "systemd units (ma-heartbeat-api, ma-heartbeat-worker)"
install -m 644 "$REL/deploy/systemd/ma-heartbeat-api.service" /etc/systemd/system/
install -m 644 "$REL/deploy/systemd/ma-heartbeat-worker.service" /etc/systemd/system/
systemctl daemon-reload   # re-reads unit files; does not restart any running service

if [ "$UPGRADE" -eq 1 ] && systemctl is-active --quiet ma-heartbeat-api; then
  log "Restarting this platform's own services on the new release"
  systemctl restart ma-heartbeat-worker ma-heartbeat-api
elif [ "$START" -eq 1 ]; then
  log "Starting this platform's services"
  systemctl enable --now ma-heartbeat-worker ma-heartbeat-api
fi

# keep the 3 newest releases, and never remove the new one or the one it replaced (the undo target)
ls -1dt "$BASE"/releases/*/ | sed 's#/$##' | { grep -vxF -e "$REL" -e "${PREV:-$REL}" || true; } | tail -n +2 | xargs -r rm -rf

log "Done: release $VERSION installed at $REL"
if [ "$START" -eq 0 ] && [ "$UPGRADE" -eq 0 ]; then
  cat <<EOM
Next steps:
  1. Edit $BASE/.env (ES_URL, ES credentials, API_HOST / API_ALLOW_NON_LOCAL_BIND)
  2. Create the first administrator:
       cd $BASE/current/backend && sudo -u ma-heartbeat env ENV_FILE=$BASE/.env ../venv/bin/python -m app.cli.bootstrap --username admin
  3. Start:   sudo systemctl enable --now ma-heartbeat-worker ma-heartbeat-api
  4. Check:   sudo bash $BASE/current/deploy/scripts/healthcheck.sh
EOM
else
  sleep 3
  bash "$BASE/current/deploy/scripts/healthcheck.sh" || true
fi
