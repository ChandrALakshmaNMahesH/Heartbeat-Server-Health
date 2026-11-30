# Troubleshooting and operations

Start with these two checks:

```bash
sudo bash /opt/modern-algos-heartbeat-platform/current/deploy/scripts/healthcheck.sh   # this platform + "other services unchanged"
sudo journalctl -u ma-heartbeat-api -u ma-heartbeat-worker -n 100 --no-pager
```

In the UI, the sidebar shows the **Elasticsearch** and **Monitoring engine** state. For details, `GET /api/v1/health/system` (as an admin) returns each worker loop's last run and last error.

## Start, stop, restart (this platform only)

```bash
sudo systemctl start   ma-heartbeat-worker ma-heartbeat-api
sudo systemctl stop    ma-heartbeat-api ma-heartbeat-worker
sudo systemctl restart ma-heartbeat-api ma-heartbeat-worker   # after editing .env
sudo systemctl status  ma-heartbeat-api ma-heartbeat-worker --no-pager
```

These commands affect nothing else. Stopping the worker pauses monitoring. After about 90 s, the dashboard shows "Monitoring engine: Stopped" and the cards say "Paused".

## Symptoms

| Symptom | Likely cause | Check / fix |
|---|---|---|
| `ma-heartbeat-api` exits immediately | Configuration error | `journalctl -u ma-heartbeat-api -n 30`, look for "Configuration error: …" (JWT_SECRET, DATABASE_URL); fix `.env`, restart |
| "Refusing to bind to 0.0.0.0" | Safety switch | Set `API_ALLOW_NON_LOCAL_BIND=true` if exposing the port is intended |
| `address already in use` | Port 8090 taken | `sudo ss -ltnp '( sport = :8090 )'`; set another `API_PORT` in `.env` (preflight lists free ones), restart |
| Browser cannot connect | Bound to 127.0.0.1, or security group closed | Use `ssh -L 8090:127.0.0.1:8090 …`, or SSM port forwarding; opening the security group is an AWS change for its owner |
| "Database directory … does not exist" / "unable to open database file" | `data/` missing or wrong owner | `sudo install -d -m 750 -o ma-heartbeat -g ma-heartbeat /opt/modern-algos-heartbeat-platform/data` |
| `database is locked` in logs (rare) | A very long write (e.g. a huge manual scan) exceeded `DB_BUSY_TIMEOUT_MS` | The next cycle retries automatically; raise `DB_BUSY_TIMEOUT_MS` if it repeats |
| Banner "Live updates interrupted", reconnecting | API restarting, network drop, or proxy buffering | It reconnects by itself (back-off up to 30 s). Behind nginx, use the optional site file (it has `proxy_buffering off` for `/api/v1/stream`) |
| HTTP 503 "Too many live connections" | More than `SSE_MAX_CONNECTIONS` (50) open tabs | Close tabs or raise the limit |
| Sign-in returns 429 | 30 attempts in 5 min from one address | Wait 5 minutes |
| "Account temporarily locked" | 5 wrong passwords | Wait 15 min, or a Super Admin unlocks the user |
| Signed out unexpectedly | Session expired (8 h), or an admin changed or deactivated the account | Sign in again |
| Sidebar shows **Elasticsearch: Disconnected** | Wrong `ES_URL`, ES bound to the private IP, credentials, TLS | `curl -s http://127.0.0.1:9200`, then try `http://10.200.1.20:9200`; fix `.env`, restart. Statuses stay frozen meanwhile (by design) |
| No brokers appear | Discovery runs right after start and then every 5 min over the last 24 h; a broker is created only for an index family (or broker-field value) whose applications log `HeartBeat : OK`; infrastructure indices (metricbeat-\* …) are ignored | `journalctl -u ma-heartbeat-worker -n 50`; check the heartbeat text in your logs and `discovery.*` settings via the API |
| Application stays **UNKNOWN** | No `HeartBeat : OK` document found for it in the last 24 h | Check the heartbeat text and the application name in the logs |
| Application card says "Check failing" | Query rejected or the index pattern matches nothing | The card shows the scrubbed error; fix the application or broker source rule |
| Times look 5 h 30 m off in the API | Expected: storage and API use UTC | The UI shows IST (`heartbeat.default_timezone`) |
| Service killed by `oom-kill` | `MemoryMax` reached | `journalctl -k \| grep -i oom`; check scan sizes |

## Read-only database queries

Install the `sqlite3` command line tool if it is missing: `sudo apt-get install -y sqlite3`. This adds a package only.

```bash
DB=/opt/modern-algos-heartbeat-platform/data/heartbeat.db
sudo sqlite3 -readonly -header -column $DB "select b.code, a.name, s.status, s.last_heartbeat_at, s.last_error from applications a join brokers b on b.id=a.broker_id left join heartbeat_states s on s.application_id=a.id order by 1,2;"
sudo sqlite3 -readonly -header -column $DB "select id, alert_type, status, title, triggered_at, resolved_at from alerts order by id desc limit 20;"
sudo sqlite3 -readonly -header -column $DB "select name, status, last_heartbeat_at, last_error from worker_status;"
```

Use `-readonly`. Never edit the file while the services run; use the UI or the API.

## Logs

The logs are JSON lines in the systemd journal:

```bash
sudo journalctl -u ma-heartbeat-worker --since today | grep -E '"level": "(ERROR|WARNING)"'
```

Secrets and Elasticsearch addresses are redacted from messages.
