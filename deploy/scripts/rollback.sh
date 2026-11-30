#!/usr/bin/env bash
# =============================================================================
# Roll back this platform to the previous release (or a named one).
#   sudo bash /opt/modern-algos-heartbeat-platform/current/deploy/scripts/rollback.sh [release-dir] [--with-db <backup-dir>]
#
# * Code: switches the `current` symlink back and restarts ONLY ma-heartbeat-* units.
# * Data: by default the database is kept. If the newer release changed the schema,
#   pass --with-db with the "pre-upgrade" backup that install.sh took.
# * Complete removal (back to the state before the first install) is in docs/ROLLBACK.md.
# =============================================================================
set -euo pipefail
BASE=/opt/modern-algos-heartbeat-platform
TARGET=""
DB=""
while [ $# -gt 0 ]; do
  case "$1" in
    --with-db) DB="$2"; shift 2;;
    *) TARGET="$1"; shift;;
  esac
done
[ "$(id -u)" -eq 0 ] || { echo "Run with sudo"; exit 1; }
CUR=$(readlink -f "$BASE/current")
if [ -z "$TARGET" ]; then
  if [ -f "$BASE/previous-release" ]; then TARGET=$(cat "$BASE/previous-release")
  else TARGET=$(ls -1dt "$BASE"/releases/*/ | sed 's#/$##' | grep -v "^$CUR$" | head -1); fi
fi
[ -n "$TARGET" ] && [ -d "$TARGET" ] || { echo "No earlier release found"; exit 1; }
echo "Current : $CUR"
echo "Rollback: $TARGET"
systemctl stop ma-heartbeat-api ma-heartbeat-worker
ln -sfn "$TARGET" "$BASE/current.new" && mv -T "$BASE/current.new" "$BASE/current"
echo "$CUR" > "$BASE/previous-release"
install -m 644 "$TARGET/deploy/systemd/ma-heartbeat-api.service" /etc/systemd/system/
install -m 644 "$TARGET/deploy/systemd/ma-heartbeat-worker.service" /etc/systemd/system/
systemctl daemon-reload
if [ -n "$DB" ]; then
  systemctl start ma-heartbeat-worker  # restore.sh stops/starts both again
  bash "$TARGET/deploy/scripts/restore.sh" "$DB" --yes
else
  systemctl start ma-heartbeat-worker ma-heartbeat-api
  sleep 3
  bash "$TARGET/deploy/scripts/healthcheck.sh" || true
fi
echo "Rolled back to $TARGET"
