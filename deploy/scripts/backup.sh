#!/usr/bin/env bash
# =============================================================================
# Backup the platform database and configuration (safe while services run).
#   sudo bash /opt/modern-algos-heartbeat-platform/current/deploy/scripts/backup.sh [label]
# Writes /opt/modern-algos-heartbeat-platform/backups/<UTC time>[-label]/
#   heartbeat.db   consistent copy made with SQLite's online backup API, integrity-checked
#   env.backup     copy of .env (mode 600; contains secrets)
#   release.txt    release path and schema revision
#   SHA256SUMS
# Keeps the 14 most recent backups. Touches only this platform's own files.
# Example cron (root, daily 02:15 IST = 20:45 UTC):
#   45 20 * * * bash /opt/modern-algos-heartbeat-platform/current/deploy/scripts/backup.sh daily >/dev/null
# =============================================================================
set -euo pipefail
BASE=/opt/modern-algos-heartbeat-platform
LABEL="${1:-}"
TS=$(date -u +%Y%m%dT%H%M%SZ)
DEST="$BASE/backups/${TS}${LABEL:+-$LABEL}"
[ "$(id -u)" -eq 0 ] || { echo "Run with sudo"; exit 1; }
install -d -m 750 -o root -g ma-heartbeat "$BASE/backups"
install -d -m 750 -o root -g ma-heartbeat "$DEST"
cd "$BASE/current/backend"
ENV_FILE="$BASE/.env" "$BASE/current/venv/bin/python" -m app.cli.backup create "$DEST/heartbeat.db"
install -m 600 "$BASE/.env" "$DEST/env.backup"
{
  echo "release=$(readlink -f "$BASE/current")"
  echo "created_utc=$TS"
  echo "schema_revision=$(ENV_FILE="$BASE/.env" "$BASE/current/venv/bin/python" -m app.cli.backup verify "$DEST/heartbeat.db" | sed -n 's/.*schema \([^,]*\),.*/\1/p')"
} > "$DEST/release.txt"
(cd "$DEST" && sha256sum heartbeat.db > SHA256SUMS)
echo "Backup written to $DEST ($(du -sh "$DEST" | cut -f1))"
ls -1dt "$BASE"/backups/*/ 2>/dev/null | tail -n +15 | xargs -r rm -rf
