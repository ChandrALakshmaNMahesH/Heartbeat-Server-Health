#!/usr/bin/env bash
# =============================================================================
# Undo the last ZIP install (2.9.0 or 3.0.0): go back to the release that was running before.
#   sudo bash /opt/modern-algos-heartbeat-platform/current/deploy/scripts/undo.sh
# * Database: goes back to the schema of the previous release (only tables added since are removed:
#   email history, alert state, client codes, versions, requests). Brokers, applications, users, settings and history stay as they are.
# * .env and the data folder are not deleted. Restarts ONLY ma-heartbeat-api / -worker.
# =============================================================================
set -euo pipefail
BASE=/opt/modern-algos-heartbeat-platform
[ "$(id -u)" -eq 0 ] || { echo "Run with sudo"; exit 1; }
NEW=$(readlink -f "$BASE/current")
PREV=$(cat "$BASE/previous-release" 2>/dev/null || true)
[ -n "$PREV" ] && [ -d "$PREV" ] && [ "$PREV" != "$NEW" ] || { echo "No previous release recorded - nothing changed"; exit 1; }
OLDHEAD=$(ls "$PREV/backend/migrations/versions/" | grep -oE '^[0-9]{4}' | sort | tail -1)
NEWHEAD=$(ls "$NEW/backend/migrations/versions/" | grep -oE '^[0-9]{4}' | sort | tail -1)
echo "Going back from $NEW to $PREV"
systemctl stop ma-heartbeat-api ma-heartbeat-worker
bash "$NEW/deploy/scripts/backup.sh" before-undo || true
if [ -n "$OLDHEAD" ] && [ "$OLDHEAD" != "$NEWHEAD" ]; then
  ( cd "$NEW/backend" && sudo -u ma-heartbeat env ENV_FILE="$BASE/.env" "$NEW/venv/bin/alembic" downgrade "$OLDHEAD" )
fi
ln -sfn "$PREV" "$BASE/current.new" && mv -T "$BASE/current.new" "$BASE/current"
echo "$NEW" > "$BASE/previous-release"
systemctl start ma-heartbeat-worker ma-heartbeat-api
sleep 5; curl -s --max-time 5 http://127.0.0.1:8090/api/v1/health; echo
echo "Done. To install the new version again later, re-run install.sh from the unzipped folder."
