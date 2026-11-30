# Upgrading a running server in place

**From 2.6.0, 2.7.0 or 2.8.0 to 2.9.0:** paste `PASTE-THIS-upgrade-2.9.0.txt` (about 340 KB: it writes the script to /tmp and runs it), or run `sudo bash ma-upgrade-2.9.0.sh`. Changes: `changes-2.8.0-to-2.9.0.diff`. Also updates `frontend/package.json` / `package-lock.json` (one font package, self-hosted).

**From 2.6.0 or 2.7.0 to 2.8.0:** paste `PASTE-THIS-upgrade-2.8.0.txt` into the EC2 / SSM terminal, or run `sudo bash ma-upgrade-2.8.0.sh`. Changes: `changes-2.7.0-to-2.8.0.diff`. It also sets up mail once (SMTP from grafana.ini, logo from the heartbeat notifier, administrators from the error mailer), reading those files only. Heartbeat emails stay off until switched on in Reports & Alerts; then run `sudo systemctl disable --now heartbeat-notifier` once.

**From 2.6.0 to 2.7.0:** paste `PASTE-THIS-upgrade-2.7.0.txt` into the EC2 / SSM terminal (one `sudo` command), or run `sudo bash ma-upgrade-2.7.0.sh`. It also adds 4 tables to the platform database (backup taken first; the rollback removes them again). Changes: `changes-2.6.0-to-2.7.0.diff`. Mail stays off until the `SMTP_*` lines are in `.env` (see `docs/CONFIGURATION.md`).

**From 2.5.1 to 2.6.0:** paste `PASTE-THIS-upgrade-2.6.0.txt` into the EC2 / SSM terminal (one `sudo` command), or run `sudo bash ma-upgrade-2.6.0.sh`. Changes: `changes-2.5.1-to-2.6.0.diff`.

## From 2.3.x to 2.5.1

Use ONE of these. Both keep the database, `.env`, users, brokers and history, touch only the
platform's own release folder, restart only `ma-heartbeat-api` / `ma-heartbeat-worker`, make a
backup first and roll back automatically if the health check fails.

| File | When to use it |
|---|---|
| `PASTE-THIS-upgrade-2.5.1.txt` | Paste the whole file into the EC2 / SSM terminal (one `sudo` command). Contains the 2.5.1 changes; builds the web page on the server (needs Node.js 18+, npm registry access, ~400 MB free memory; the build is capped at 600 MB). |
| `ma-upgrade-2.5.1.sh` | The same script as a file: `sudo bash ma-upgrade-2.5.1.sh`. |
| `ma-patch-2.5.1.tgz` | Carries the web page already built (no Node.js needed). `tar xzf ma-patch-2.5.1.tgz && sudo bash ma-patch-2.5.1/apply.sh` |
| `changes-2.3.1-to-2.5.1.diff` | For reading: every source change from 2.3.1 (+ hotfix) to 2.5.1. |

After upgrading: refresh the browser, then Settings → Servers: link the servers to their broker.
Undo: run the `rollback.sh` path the script prints.

## 3.0.0 and later: install from the ZIP (keeps the database and .env)

```
sudo rm -rf /tmp/ma30 && sudo mkdir /tmp/ma30
sudo unzip -q /tmp/Modern_Algos_Heartbeat_Platform_v3.0.0.zip -d /tmp/ma30
cd /tmp/ma30/modern-algos-heartbeat-platform && sudo bash deploy/scripts/install.sh --start
curl -s localhost:8090/api/v1/health; echo        # {"status":"ok","version":"3.0.0"}
```

`install.sh` backs up the database first, installs into a new `releases/3.0.0-<time>` folder (the running
release folder is kept), keeps `.env` and `data/`, adds the new tables, and restarts only
ma-heartbeat-api / ma-heartbeat-worker. Undo: `sudo bash /opt/modern-algos-heartbeat-platform/current/deploy/scripts/undo.sh`.
