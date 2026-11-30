# Backup and restore

All platform data is in **one SQLite file**: `/opt/modern-algos-heartbeat-platform/data/heartbeat.db`. This file holds users, brokers, applications, heartbeat state and history, incidents, settings and the audit log. Configuration and secrets are in `/opt/modern-algos-heartbeat-platform/.env`.

Nothing here touches Elasticsearch or any other service's data.

## Backup (safe while the services run)

```bash
sudo bash /opt/modern-algos-heartbeat-platform/current/deploy/scripts/backup.sh [label]
```

- **Consistency.** The copy is made with SQLite's **online backup API**, in small steps. This gives a transactionally consistent snapshot without stopping anything. Copying the `.db` file with `cp` while it runs is **not** safe, because the WAL may not be included.
- **Verification.** The copy is verified with `PRAGMA integrity_check` and a schema check before it is kept. A failed check deletes the copy and exits non-zero.
- **Output.** It writes `backups/<UTC time>[-label]/` containing:
  - `heartbeat.db`: one self-contained file.
  - `env.backup`: mode 600; contains secrets.
  - `release.txt`: release path and schema revision.
  - `SHA256SUMS`.
- **Retention.** The 14 newest backups are kept.

Automatic backups are taken by `install.sh` (`pre-upgrade`) and `restore.sh` (`pre-restore`).

Suggested daily cron entry for root, at 02:15 IST:

```
45 20 * * * bash /opt/modern-algos-heartbeat-platform/current/deploy/scripts/backup.sh daily >/dev/null 2>&1
```

To keep copies off the server, copy the backup directories to S3 or another host using your normal tooling. This platform does not configure AWS.

Verify any backup at any time:

```bash
cd /opt/modern-algos-heartbeat-platform/current/backend
sudo env ENV_FILE=/opt/modern-algos-heartbeat-platform/.env ../venv/bin/python -m app.cli.backup verify /opt/modern-algos-heartbeat-platform/backups/<dir>/heartbeat.db
```

## Restore

```bash
sudo bash /opt/modern-algos-heartbeat-platform/current/deploy/scripts/restore.sh /opt/modern-algos-heartbeat-platform/backups/<dir>
```

The script does the following:

1. Checks the checksum, the SQLite integrity and the schema of the backup. It refuses a damaged backup.
2. Asks for confirmation, unless you pass `--yes`.
3. Backs up the current database (`pre-restore`).
4. Stops **only** `ma-heartbeat-api` and `ma-heartbeat-worker`.
5. Keeps the current file as `data/heartbeat.db.replaced-<time>` and puts the backup in place.
6. Brings an older backup up to the current schema (`alembic upgrade head`).
7. Starts the two services and runs the health check.

`.env` is **not** overwritten. If you also need the old configuration, compare it with `env.backup` by hand.

After a restore, heartbeat **status** catches up within one poll cycle, because statuses are recalculated from Elasticsearch timestamps. Incidents and history are as they were at backup time.

## Rehearsal evidence

In the sandbox the following was run against an installed copy:

1. Backup.
2. A broker was added *after* the backup.
3. Restore.

After the restore, the broker was gone, the replaced file was kept, a `pre-restore` backup existed and the health check passed. See [TEST_REPORT.md](TEST_REPORT.md).
