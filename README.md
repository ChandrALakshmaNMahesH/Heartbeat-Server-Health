# Modern Algos — Premium Multi-Broker Heartbeat Monitoring Platform

Version 2.9.0 · Modern Algos Private Limited

The platform finds brokers and applications **automatically** in your existing Elasticsearch logs and watches every application's `HeartBeat : OK` messages. It shows them live, as green (UP), red (DOWN) and grey (UNKNOWN) cards, with one dashboard per broker.

- **Standalone:** one port (8090) serves the web UI, the API and the live updates. No nginx change and no database server are needed.
- **SQLite:** all platform data is in one file, backed up online.
- **Live:** updates are pushed over Server-Sent Events. There is no polling and no page refresh, and the client reconnects by itself.
- **Home page (2.9.0):** one sentence for the state of all brokers, the trading day (pre-open, market hours, report times, now), one lane per broker with its applications (heartbeat) and its servers (Prometheus), minimised by default; "Action needed" below. Opening logo reveal once per sign-in. Light and dark.
- **Logs (2.9.0):** each broker's Logs tab shows logs by client (client code) and general logs (lines without a client code; errors only, search, application filter).
- **Heartbeat emails (2.8.0):** MISSING / RESTORED emails sent by the platform in the Modern Algos layout of the former heartbeat-notifier, with on/off switches per email type, broker and application (Reports & Alerts → Setup). Off after the upgrade until switched on.
- **Reports & alerts by email (2.7.0, opt-in):** Server Health reports at 08:30 and 17:30 and resource alerts above 75 %. Mail is off until `SMTP_*` is set in `.env`; every report and alert is recorded in the platform either way. The existing **Grafana Emailer is not touched**.
- **Clients and versions (2.7.0):** client codes found in the logs (each broker → Clients) and ModernAlgos vs client application versions (Insights → Application Versions).
- **Safe on a shared server:** two small systemd services capped at 384 MB each. They are read-only towards Elasticsearch, never touch Grafana, Prometheus or nginx, and never touch AWS.

## Start here

| You want to… | Read |
|---|---|
| Install on the EC2 monitoring server | [`docs/DEPLOYMENT_EC2.md`](docs/DEPLOYMENT_EC2.md) |
| Change defaults (interval, timeout, poll, ports, Elasticsearch) | [`docs/CONFIGURATION.md`](docs/CONFIGURATION.md) |
| Connect to Elasticsearch (read-only user, field names) | [`docs/ELASTICSEARCH_INTEGRATION.md`](docs/ELASTICSEARCH_INTEGRATION.md) |
| Back up, restore, roll back | [`docs/BACKUP_RESTORE.md`](docs/BACKUP_RESTORE.md), [`docs/ROLLBACK.md`](docs/ROLLBACK.md) |
| Fix a problem | [`docs/TROUBLESHOOTING.md`](docs/TROUBLESHOOTING.md) |
| Understand the design or the API | [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md), [`docs/API.md`](docs/API.md) |
| See what was tested, and what is not verified yet | [`docs/TEST_REPORT.md`](docs/TEST_REPORT.md) and [`docs/evidence/`](docs/evidence/) |

More references: [Heartbeat engine](docs/HEARTBEAT_ENGINE.md) · [Database](docs/DATABASE.md) · [Security](docs/SECURITY.md) · [Broker onboarding](docs/BROKER_ONBOARDING.md) · [Source investigation](docs/SOURCE_INVESTIGATION.md)

## What you see

- **Overview.** Five summary cards: Total Brokers, Total Applications, UP, DOWN and UNKNOWN. Below them is one card per broker showing totals, UP/DOWN/UNKNOWN, a summary ("All up", "1 down"…) and **last activity**. A search box, UP/DOWN/UNKNOWN filters and **Clear filters** sit above the broker cards.
- **Sidebar.** This is the whole menu:
  - Overview (the home dashboard).
  - Every detected broker, added automatically, with a red count when something is down.
  - **Elasticsearch connection status** and monitoring-engine status.
  - **Users & Access** (admins only) and **Settings** (timings, broker display names, own password; "My Account" for viewers).
  - The dark/light theme switch.

  Detection, source investigation and incident records all run internally; they have no screens.
- **Broker dashboard** (`/broker/<CODE>`).
  - The broker's counts and last activity.
  - One card per application, showing:
    - **status**;
    - **last heartbeat received** (IST);
    - **time elapsed**, ticking live;
    - **expected interval** and timeout;
    - **monitoring status** ("Active", "Paused — Elasticsearch unavailable", "Check failing"…).
  - Application search, status filters and Clear filters.
- **Clickable summary boxes.** On the Overview, Total Applications / UP / DOWN open a list of every matching application across all brokers (Total Brokers goes back to the broker cards). On a broker dashboard they filter that broker's applications; click again to clear.
- **Cards or List.** Every application view has a Cards / List switch. List is a data grid with sortable columns (status, application, broker, last heartbeat, time elapsed, expected, monitoring); the choice is remembered in the browser.
- **Server Health** (per broker, from **Prometheus**). Click a broker in the sidebar: it opens **Heartbeat** and **Server Health**. Server Health shows each linked server's status (UP/DOWN), CPU (user/system, processor queue or load), memory (used, available, cached), page file/swap, storage per drive (used, free, total, busy), disk activity (MB/s and operations/s), network in/out, errors and link speed, TCP connections, processes, threads, uptime and last boot — with charts for 1 h / 6 h / 24 h / 7 days, refreshed every 15 s. Works with windows_exporter and node_exporter. An administrator links each server to a broker under **Settings → Servers**; nothing is linked automatically, and Prometheus target addresses are never sent to the browser.
- **Application history** (click any card). Read straight from the existing Elasticsearch logs, so it covers the time before installation too: a bar per hour or day showing when the application ran and sent heartbeats (24 h, 7, 30 or 90 days), heartbeat and log counts, errors, when it first appeared in the logs, and its latest log lines.
- **Every application is monitored.** Each application found in a broker's logs gets a card. A recent `HeartBeat : OK` shows UP (green); no heartbeat within 30 s, or never one at all, shows DOWN (red).
- **Statuses.**
  - **UP:** a heartbeat arrived within the timeout (30 s).
  - **DOWN:** a heartbeat was seen before, but none within the timeout.
  - **UNKNOWN:** never seen.

  An Elasticsearch outage freezes statuses and never marks an application DOWN. Each broker's heartbeats only count for that broker's applications.
- **Themes.** Separate dark and light designs. The first choice follows the system setting and is remembered after that.
- **Access.** There is no self sign-up. An admin adds people under **Users & Access** as either **Viewer** (sees only the brokers ticked for them) or **Admin** (sees all brokers, manages users and settings). A new user must replace the temporary password at first sign-in. The API enforces broker access on every request and on the live stream.

## Defaults (editable in Settings, no restart)

| Setting | Default |
|---|---|
| Expected heartbeat interval | 30 s |
| Timeout (DOWN after) | 30 s |
| Poll interval | 10 s |
| Storage / display time | UTC / Asia/Kolkata |
| Detection | Right after start, then every 5 min, reading the last **7 days** of existing logs (1–90, in Settings); broker = broker field, or the index prefix (`kedia-*` → KEDIA) |

## Repository layout

```
modern-algos-heartbeat-platform/
├── backend/            FastAPI app (app/), Alembic migration, 134 tests, requirements
│   └── app/  api/v1 (REST + stream.py SSE) · core · database · models · integrations/elasticsearch
│             source_investigation · discovery · monitoring · services (incl. live snapshot) · workers · cli
├── frontend/           React + TypeScript source (src/) and production build (dist/)
│   └── src/live/       SSE client (fetch stream, back-off, watchdog), shared 1 s clock
├── deploy/
│   ├── scripts/        preflight.sh (read-only) · install.sh · healthcheck.sh · backup.sh · restore.sh · rollback.sh
│   ├── systemd/        ma-heartbeat-api.service · ma-heartbeat-worker.service
│   └── nginx-optional/ only if you later authorise publishing through nginx
├── vendor/wheels/      offline Python wheels (Python 3.12, x86_64)
├── docs/               documentation, test report, evidence (screenshots, E2E scripts and results)
└── .env.example
```

## Development

```bash
cd backend && python3.12 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest                                  # 134 tests, SQLite + mock Elasticsearch, ~1 min
mkdir -p ../data && export ENV_FILE=/dev/null JWT_SECRET=$(openssl rand -hex 32) DATABASE_URL=sqlite:///$PWD/../data/dev.db
.venv/bin/alembic upgrade head && .venv/bin/python -m app.cli.bootstrap --username admin
FRONTEND_DIST=$PWD/../frontend/dist .venv/bin/python -m app.serve &     # UI + API on 127.0.0.1:8090
.venv/bin/python -m app.workers.runner                                  # monitoring engine
cd ../frontend && npm ci && npm run dev        # hot reload; proxies /api to 127.0.0.1:8090.  npm run build → dist/
```

## Status

The platform was built and verified in an Ubuntu 24.04 environment:

- 129 automated backend tests on real SQLite.
- 28 browser checks against the real standalone server: live DOWN detection, a new broker appearing without refresh, an Elasticsearch outage, a server restart with automatic reconnect, mobile layout and themes.
- A full rehearsal of install, upgrade, backup, restore and rollback.

In those tests, **Elasticsearch was a mock**, and in the rehearsal `systemctl` was a stand-in. **The platform has not been connected to your Elasticsearch or installed on your server.** Start with `deploy/scripts/preflight.sh`, which is read-only, and send back its output.
