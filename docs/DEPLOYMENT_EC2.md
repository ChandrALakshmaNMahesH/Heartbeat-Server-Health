# Deployment on the existing EC2 monitoring server

Target: **Grafana - 10-08-2026** (`i-096a51331d34c00bd`, private 10.200.1.20, Ubuntu 24.04, t3.medium 2 vCPU / 4 GB, ap-south-1).

> **Status:** this procedure has been rehearsed in an Ubuntu 24.04 sandbox (with a stand-in for `systemctl`, because the sandbox has no systemd). It has **not** been run on your server, because there is no access to the server from here.

## What the installation changes, and what it never touches

| Changes | Never touched |
|---|---|
| `/opt/modern-algos-heartbeat-platform/` (new; archived first if it already exists) | Grafana, **the Grafana Emailer**, Elasticsearch, Prometheus and its exporters |
| System user/group `ma-heartbeat` (no login shell) | nginx: no config change, no reload, no restart |
| Two new systemd units: `ma-heartbeat-api`, `ma-heartbeat-worker` | The existing heartbeat components and their SQLite database |
| `systemctl daemon-reload` (re-reads unit files; restarts nothing) | AWS security groups, IAM, VPC, Route 53 |
| One new listening port: **8090** (or the free port you choose) | Elasticsearch data: the platform only reads (GET/search) |

The platform runs **standalone**. One process serves the web UI, the API and the live updates on one port. A second process runs the monitoring engine. Data is kept in one SQLite file, so no database server, nginx change or Docker is needed.

**Memory:** about 80–120 MB per process, measured in the rehearsal. Each systemd unit is capped at `MemoryMax=384M` and `CPUQuota=50%`.

## Stage 1 — Pre-flight (read-only)

Copy the ZIP to the server, for example with `scp` to `/tmp`, then run:

```bash
cd /tmp && unzip -q Modern_Algos_Premium_Multi_Broker_Heartbeat_Platform.zip -d ma-hb && cd ma-hb/modern-algos-heartbeat-platform
sudo bash deploy/scripts/preflight.sh 8090 http://127.0.0.1:9200     # or http://10.200.1.20:9200
```

The script changes nothing. It reports the following:

- OS, memory and disk.
- **Whether port 8090 is free.** If it is not, it suggests a free port.
- The state of Grafana, Elasticsearch, Prometheus, nginx, **any emailer / heartbeat services**, related processes and cron entries.
- Elasticsearch reachability, the index list and how many `HeartBeat : OK` documents arrived in the last 15 minutes.
- Whether `/opt/modern-algos-heartbeat-platform` already exists, and what it contains.

Send the output back for review before continuing. If Elasticsearch needs credentials, run `export ES_USERNAME=... ES_PASSWORD=...` first; they are never printed.

If `python3.12-venv` is missing, install it first:

```bash
sudo apt-get install -y python3.12-venv
```

This adds a package and restarts no service.

## Stage 2 — Install (no service is started)

```bash
sudo bash deploy/scripts/install.sh --port 8090
```

This does the following:

1. Archives any existing `/opt/modern-algos-heartbeat-platform` to `/opt/modern-algos-heartbeat-platform.preinstall-<time>.tar.gz`. A foreign `.env` is renamed, not deleted.
2. Records the current state of the existing services in `logs/services-before-install.txt`. This is the reference the health check compares against.
3. Creates the user, the directories, the release folder, and a Python venv built from the bundled **offline wheels**, so no internet is needed.
4. Creates `.env` with a random `JWT_SECRET` and applies the database migration.
5. Installs the two unit files and runs `daemon-reload`.

## Stage 3 — Configure

Edit the configuration file:

```bash
sudo nano /opt/modern-algos-heartbeat-platform/.env
```

| Setting | Value |
|---|---|
| `ES_URL` | `http://127.0.0.1:9200`, or `http://10.200.1.20:9200` if Elasticsearch is bound to the private IP only |
| `ES_USERNAME` / `ES_PASSWORD` or `ES_API_KEY` | A **read-only** Elasticsearch user, if security is enabled (see [ELASTICSEARCH_INTEGRATION.md](ELASTICSEARCH_INTEGRATION.md)) |
| `API_PORT` | 8090, or the port preflight suggested |
| `API_HOST` | `127.0.0.1` (default) = reachable only on the server: open it through an SSH tunnel (`ssh -L 8090:127.0.0.1:8090 ubuntu@<server>`, then http://localhost:8090) |
|  | `0.0.0.0` together with `API_ALLOW_NON_LOCAL_BIND=true` = reachable on the server's addresses, **only if the AWS security group already allows port 8090** from your network. This platform does not change the security group; ask whoever owns it. |

Create the first administrator. It prompts for the password, which must have at least 10 characters with letters and digits:

```bash
cd /opt/modern-algos-heartbeat-platform/current/backend
sudo -u ma-heartbeat env ENV_FILE=/opt/modern-algos-heartbeat-platform/.env ../venv/bin/python -m app.cli.bootstrap --username admin
```

## Stage 4 — Start and verify

```bash
sudo systemctl enable --now ma-heartbeat-worker ma-heartbeat-api
sudo bash /opt/modern-algos-heartbeat-platform/current/deploy/scripts/healthcheck.sh
```

The health check verifies the following:

- Both units are active.
- `/api/v1/health` answers.
- The UI is served.
- The live-update endpoint requires login.
- The worker is heart-beating.
- **Every pre-existing service (Grafana, Grafana Emailer, Elasticsearch, Prometheus, nginx …) is in the same state as before installation.**

Then open the UI, sign in as `admin`, and do the following:

1. Watch the overview. Brokers and their heartbeat applications appear by themselves within about a minute: from a broker field in the logs, or otherwise from the index name (`kedia-*` → KEDIA).
2. Under **Settings**, check the timings (expected interval 30 s, timeout 30 s, check every 10 s) and give the brokers friendly names if you like.
3. Under **Users & Access**, create accounts for your team. There is no self sign-up.

## Optional — publish through the existing nginx (needs authorisation)

This is not part of the installation. `deploy/nginx-optional/` contains a site file that proxies a free nginx port to the platform, with buffering disabled for the live-update stream.

Enabling it requires all of the following:

- Copying two files into `/etc/nginx/`.
- `sudo nginx -t`.
- `sudo systemctl reload nginx`.

A reload is graceful: running connections finish and nginx keeps serving. However, it re-reads the configuration for **every site** nginx serves, including Grafana if Grafana is behind nginx. If `nginx -t` fails, do not reload.

Do this only with written authorisation, in a quiet period, after backing up `/etc/nginx`.

## Upgrades

Unzip the new version and run `sudo bash deploy/scripts/install.sh` again. The script does the following:

- Detects the existing installation.
- Takes a verified `pre-upgrade` database backup.
- Installs the new release alongside the old one.
- Migrates the schema.
- Switches `current`.
- Restarts **only** `ma-heartbeat-*`.

Rollback: [ROLLBACK.md](ROLLBACK.md).

## Files and paths

```
/opt/modern-algos-heartbeat-platform/
├── .env                      secrets + configuration (root:ma-heartbeat 640)
├── current -> releases/<v>   active release (code, built UI, venv, scripts, docs)
├── releases/                 last 3 releases
├── data/heartbeat.db         the platform's SQLite database (+ -wal/-shm while running)
├── backups/<time>[-label]/   heartbeat.db, env.backup, release.txt, SHA256SUMS
└── logs/                     install-time service snapshots
/etc/systemd/system/ma-heartbeat-api.service, ma-heartbeat-worker.service
```

Logs: `journalctl -u ma-heartbeat-api -u ma-heartbeat-worker -f` (JSON lines).
