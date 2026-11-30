#!/usr/bin/env bash
# =============================================================================
# Restore the platform database from a backup directory made by backup.sh.
#   sudo bash /opt/modern-algos-heartbeat-platform/current/deploy/scripts/restore.sh <backup-dir> [--yes]
#
# 1. verifies the backup (checksum + SQLite integrity + schema)
# 2. takes a safety backup of the CURRENT database ("pre-restore")
# 3. stops ONLY ma-heartbeat-worker and ma-heartbeat-api
# 4. keeps the current file as data/heartbeat.db.replaced-<time>, puts the backup in place
# 5. starts the two services again and runs the health check
# .env is not overwritten; env.backup in the backup dir can be compared manually.
# =============================================================================
set -euo pipefail
BASE=/opt/modern-algos-heartbeat-platform
SRC="${1:?usage: restore.sh <backup-dir> [--yes]}"
YES="${2:-}"
TS=$(date -u +%Y%m%dT%H%M%SZ)
PY="$BASE/current/venv/bin/python"
[ "$(id -u)" -eq 0 ] || { echo "Run with sudo"; exit 1; }
[ -f "$SRC/heartbeat.db" ] || { echo "$SRC/heartbeat.db not found"; exit 1; }
(cd "$SRC" && sha256sum -c SHA256SUMS) || { echo "Checksum mismatch - not restoring"; exit 1; }
(cd "$BASE/current/backend" && ENV_FILE="$BASE/.env" "$PY" -m app.cli.backup verify "$SRC/heartbeat.db") \
  || { echo "Backup failed verification - not restoring"; exit 1; }
cat "$SRC/release.txt" 2>/dev/null | sed 's/^/    /'
if [ "$YES" != "--yes" ]; then
  read -r -p "Replace the current platform database with this backup? [y/N] " a
  [ "$a" = "y" ] || [ "$a" = "Y" ] || { echo "Cancelled"; exit 1; }
fi
if [ -f "$BASE/data/heartbeat.db" ]; then
  bash "$BASE/current/deploy/scripts/backup.sh" pre-restore
fi
echo "Stopping this platform's services only"
systemctl stop ma-heartbeat-api ma-heartbeat-worker
if [ -f "$BASE/data/heartbeat.db" ]; then
  mv "$BASE/data/heartbeat.db" "$BASE/data/heartbeat.db.replaced-$TS"
fi
rm -f "$BASE/data/heartbeat.db-wal" "$BASE/data/heartbeat.db-shm"
install -m 640 -o ma-heartbeat -g ma-heartbeat "$SRC/heartbeat.db" "$BASE/data/heartbeat.db"
# A backup from an older release is brought up to the current schema
(cd "$BASE/current/backend" && sudo -u ma-heartbeat env ENV_FILE="$BASE/.env" "$BASE/current/venv/bin/alembic" upgrade head)
systemctl start ma-heartbeat-worker ma-heartbeat-api
sleep 3
bash "$BASE/current/deploy/scripts/healthcheck.sh" || true
echo "Restored from $SRC. Previous database kept as $BASE/data/heartbeat.db.replaced-$TS"
