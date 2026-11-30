# Test Report — v2.3.0 (spec v3)

These results come from real test runs in the build environment on 2026-11-13.

> **Not run against your systems.** Nothing here was run against your Elasticsearch cluster or your EC2 server; there is no access to either from the build environment. Elasticsearch was replaced by a clearly labelled **mock** (`backend/tests/fake_es.py`). See [Not yet verified](#not-yet-verified) at the end.

## Environment

| Item | Value |
|---|---|
| OS | Ubuntu 24.04 (same release as the target server) |
| Python | 3.12 (Ubuntu 24.04 system interpreter), virtualenv from `requirements-dev.txt` |
| Database | **Real SQLite file**, created by the Alembic migration, with production pragmas (WAL, busy_timeout, foreign keys) |
| Elasticsearch | **Mock** that evaluates the exact query DSL the platform sends (bool/range/term/match_phrase, composite aggregations, sorting, msearch) |
| Browser | Chromium (Playwright) against the real standalone server on port 8090 |
| Frontend | TypeScript strict typecheck plus Vite production build |

## 1. Automated backend tests: 129 passed

To run them:

```bash
cd backend && python -m pytest -v
```

No database server is needed. Full output: [`evidence/pytest_output.txt`](evidence/pytest_output.txt).

### Discovery

| Requirement | Test(s) | Result |
|---|---|---|
| New broker and its applications are added automatically from the broker field | `test_new_broker_and_apps_added_automatically`, `test_second_broker_appears_later_and_is_monitored` | PASS |
| Existing broker reused, no duplicates on rescan | `test_existing_broker_reused_not_duplicated`, `test_rescan_does_not_duplicate` | PASS |
| Broker ownership never guessed from an application name | `test_known_application_not_assumed_kedia`, `test_unknown_broker_requires_assignment` | PASS |
| Conflicting sources never auto-approved | `test_conflicting_sources_not_auto_approved`, `test_conflicting_sources_detected` | PASS |
| Manual mode when automatic mode is switched off | `test_manual_mode_when_switched_off`, `test_discovery_*` (7) | PASS |
| **2.0.1:** logs without a broker field, one index family per broker (shaped like the real cluster: kedia-\*, univest-\*, dhan-\*, metricbeat-\*) → brokers KEDIA and UNIVEST created, only heartbeat apps monitored, metricbeat never a broker, no broker for an index family without heartbeats | `test_brokers_from_index_names_and_only_heartbeat_apps_monitored` | PASS |
| **2.0.1:** same application name in two brokers' indices stays isolated | `test_same_app_name_isolated_by_index` | PASS |
| **2.0.1:** set-aside app reopened when heartbeats start; feature can be switched off; lookback default upgrade keeps an admin's choice | `test_set_aside_app_is_reopened_when_heartbeats_start`, `test_index_brokers_can_be_switched_off`, `test_lookback_default_upgraded_only_if_untouched` | PASS |

### Heartbeat

| Requirement | Test(s) | Result |
|---|---|---|
| Never seen → UNKNOWN, never UP | `test_never_received_is_unknown` | PASS |
| `HeartBeat : OK` within timeout → UP | `test_heartbeat_received_healthy` | PASS |
| Seen, then silent beyond 30 s → DOWN; one incident per failure period; recovery | `test_timeout_then_single_incident_then_recovery` | PASS |
| Elasticsearch outage does **not** mark applications DOWN | `test_elasticsearch_unavailable_does_not_mark_unhealthy`, `test_genuine_outage_during_es_outage_detected_after_recovery` | PASS |
| One broker's heartbeat never updates another broker's application | `test_other_broker_identity_not_counted`, `test_same_application_name_under_multiple_brokers` | PASS |
| Delayed, out-of-order, duplicate and future-dated events | `test_delayed_and_out_of_order_events`, `test_delayed_event_prevents_false_timeout`, `test_duplicate_heartbeat_events`, `test_future_dated_events_ignored` | PASS |
| Restart without duplicate incidents | `test_restart_recovery_no_duplicate_incident` | PASS |

### Live updates and dashboard data

| Requirement | Test(s) | Result |
|---|---|---|
| Snapshot counts UP/DOWN/UNKNOWN per broker, with last activity and defaults 30/30/10 | `test_snapshot_counts_statuses_and_defaults` | PASS |
| Defaults editable in settings and applied | `test_settings_change_defaults_seen_by_snapshot` | PASS |
| Stream requires login | `test_stream_requires_auth` | PASS |
| Stream sends a snapshot | `test_stream_sends_snapshot` (real uvicorn server) | PASS |
| A database change reaches an open stream **without refresh** | `test_stream_pushes_change_without_refresh` | PASS |
| Broker isolation on the stream | `test_stream_broker_isolation` | PASS |
| Deactivated user's stream is ended | `test_stream_ends_when_user_deactivated` | PASS |
| No Elasticsearch address or credentials in the snapshot | assertion in `test_snapshot_counts_statuses_and_defaults` | PASS |
| Error messages scrubbed of addresses and secrets | `test_scrub_removes_addresses_urls_and_secrets` | PASS |
| UI and API served on one port (standalone mode), CSP header, SPA fallback | `test_standalone_mode_serves_ui` (×3) | PASS |

### Infrastructure and persistence

| Requirement | Test(s) | Result |
|---|---|---|
| Data persists across a restart | `test_data_persists_across_restart` | PASS |
| Concurrent writers wait instead of failing (4 × 40 commits) | `test_concurrent_writers_wait_instead_of_failing` | PASS |
| WAL, foreign keys and busy_timeout active | `test_sqlite_pragmas` | PASS |
| Migration upgrade → check (no drift) → downgrade → upgrade, partial unique index present | `test_migrations_upgrade_downgrade_and_no_drift` | PASS |
| Only one worker at a time; scans never overlap | `test_worker_singleton_file_lock`, `test_scan_lock_released_on_commit_and_rollback` | PASS |
| Online backup is verified, single-file, never overwrites, rejects a damaged file | `test_backup_create_and_verify`, `test_backup_is_single_self_contained_file` | PASS |
| **No email code**: no notifications package, no SMTP settings, no notification table or endpoints | `test_no_email_code_in_platform`, `test_no_email_endpoints` | PASS |

### Authentication and authorisation

Authentication and authorisation are covered by these tests:

- `test_auth.py` (8 tests), including the per-address sign-in throttle, which a forged `X-Forwarded-For` cannot bypass.
- `test_authorization.py` (4 tests), including broker isolation enforced by the API.

All PASS.

## 2. Frontend

- `tsc --noEmit` (strict) passes.
- `vite build` succeeds.

## 3. Browser end-to-end: 28/28 checks passed

**Setup.** The real standalone server ran on :8090, with UI, API and SSE in one process, a real SQLite file and the real worker loops. Elasticsearch was a mock that emits Kedia heartbeats every 5 s. In this setup:

- `WhiteBoxEngine` goes silent after 25 s.
- A second broker, `ZERODHA`, starts logging after 60 s.
- A test switch simulates an Elasticsearch outage.

**Evidence.** The scripts and the JSON results are in [`evidence/e2e/`](evidence/e2e/), and the screenshots are in [`evidence/screenshots/`](evidence/screenshots/).

| Check | Result |
|---|---|
| Overview shows the 5 summary cards: Total Brokers, Total Applications, UP, DOWN, UNKNOWN | PASS |
| Broker card shows name, totals, UP/DOWN/UNKNOWN, summary and **last activity** | PASS |
| Sidebar: Overview, dynamic brokers, Elasticsearch status, Settings, theme switch | PASS |
| App card: name, status, last heartbeat (IST), **time elapsed**, **expected interval**, **monitoring status** | PASS |
| `WhiteBoxEngine` turned DOWN (red) **without a page reload** | PASS |
| DOWN filter, application search, **Clear filters** | PASS |
| New broker `ZERODHA` appeared in the sidebar and on the overview **without a refresh** | PASS |
| **No polling:** 0 API requests in 30 s of watching (the single SSE connection only) | PASS |
| Theme switch; choice persists after reload | PASS |
| No console errors | PASS |
| Mobile (390 px): no horizontal scroll on the overview or broker page | PASS |
| Never-seen application shows **UNKNOWN** in grey ("never received") | PASS |
| Elasticsearch outage: banner, sidebar "Disconnected", cards "Paused", **no application marked DOWN** after 45 s | PASS |
| Elasticsearch recovery clears the banner live | PASS |
| Server killed: "Live updates interrupted" banner, last data kept on screen | PASS |
| Server restarted: **reconnected automatically**, no page reload, all data present (SQLite persistence) | PASS |
| Admin pages (Settings, System Health, Alert History, Brokers, Users, Overview) render with **no email/SMTP/notification UI**; settings show 30/30/10; Elasticsearch address not shown | PASS (8 checks) |

## 3b. Simplified screens (v2.1.0): 9/9 checks passed

The admin console was removed from the UI on request; the menu is now Overview, brokers, status, Users & Access and Settings. Run against the same standalone server with a mock Elasticsearch shaped like the real cluster (kedia-\*, modernalgos-\*, sushilfinance-\*, univest-\*, dhan-\*, metricbeat-\*, no broker field). Script and results: [`evidence/e2e/browser_simplified_ui.py`](evidence/e2e/browser_simplified_ui.py); screenshots: [`evidence/simplified_ui/`](evidence/simplified_ui/).

| Check | Result |
|---|---|
| Menu contains only Overview, brokers, status, Users & Access, Settings (no discovery, investigation, alerts, unresolved) | PASS |
| Old admin URLs (e.g. `/discovery`) return to the home dashboard | PASS |
| Admin adds a Viewer with access to Kedia and Univest through the new screen | PASS |
| Settings shows the timings 30 / 30 / 10 | PASS |
| Signed in as that viewer: only Kedia and Univest are visible | PASS |
| Viewer has "My Account" but no Users & Access; `/users` sends them home | PASS |
| Viewer cannot open another broker's dashboard | PASS |
| No page errors | PASS |

## 3c. Past data (v2.2.0)

Backend tests (`tests/test_history.py`, 6): detection finds an application that only ran 4 days ago; 7-day hourly and 30-day daily history with exact heartbeat/log counts; logs older than the window still give "first seen"; another broker's identical application name is never counted; broker access enforced (404); bad range rejected (400); Elasticsearch down → 503 without addresses; on the first check an application whose last heartbeat was 3 days ago is shown DOWN with that time, not UNKNOWN.

Browser (5/5, [`evidence/e2e/browser_past_data.py`](evidence/e2e/browser_past_data.py), screenshots in [`evidence/past_data/`](evidence/past_data/)), with 30 days of synthetic market-hours logs shaped like the real cluster:

| Check | Result |
|---|---|
| WeeklySettlement (last ran 4 days ago) found from past logs, shown red with "4 days ago" | PASS |
| Clicking a card opens its history | PASS |
| 30-day view: one bar per day (weekdays only), errors counted, first seen a month ago | PASS |
| Settings shows "Read past logs for detection: 7 days" | PASS |
| No page errors | PASS |

## 3d. Every application monitored (v2.3.0)

Backend tests: `test_default_every_application_of_every_broker_is_monitored` (all applications of KEDIA, UNIVEST and DHAN get cards; heartbeat apps HEALTHY, others UNHEALTHY), `test_never_received_is_down` (one incident, not repeated), `test_never_received_is_unknown_when_switched_off`, `test_switching_to_all_apps_brings_back_set_aside_ones`, `test_upgrade_switches_untouched_installs_to_all_apps`. All PASS.

Browser (6/6, [`evidence/e2e/browser_all_apps.py`](evidence/e2e/browser_all_apps.py), screenshots in [`evidence/all_apps/`](evidence/all_apps/)): 5 brokers including Dhan; Kedia shows all 6 applications (2 UP, 4 DOWN, "never received" on the ones without heartbeats); the Up filter shows only the 2 heartbeat applications; Univest shows 5 applications; UNKNOWN tile hidden when nothing is unknown; no page errors.

## 4. Installation rehearsal (sandbox, Ubuntu 24.04)

**Setup.** The sandbox has no systemd, so `systemctl` was replaced by a stand-in. The stand-in recorded every call and reported Grafana, Elasticsearch, Prometheus, nginx and a `grafana-emailer` unit as active. Everything else ran for real: tar, useradd, venv from the offline wheels, Alembic, file permissions, both processes and curl.

| Step | Result |
|---|---|
| `install.sh` on a pre-existing, foreign `/opt/modern-algos-heartbeat-platform` | Archived to `/opt/…preinstall-<time>.tar.gz` first; foreign `.env` renamed, not deleted; new `.env` with random secret; migration applied; [log](evidence/rehearsal_install.log) |
| `systemctl` calls made by the installer | Only read-only `list-units`/`is-active`, plus `daemon-reload`. No other service was stopped, started, restarted or reloaded |
| Processes started as `ma-heartbeat` from the installed release | API bound to 127.0.0.1 only (the default); `healthcheck.sh` passed 12/12, including "existing services unchanged" |
| Memory (RSS) | API ≈ 85 MB, worker ≈ 76 MB (idle, Elasticsearch unreachable) |
| `backup.sh` while running | One verified file plus `env.backup`, `release.txt` and checksum |
| `restore.sh` | A broker added after the backup was gone after the restore; the replaced file and a `pre-restore` backup were kept |
| `install.sh` again (upgrade path) | `pre-upgrade` backup taken; new release side by side; only `restart ma-heartbeat-worker ma-heartbeat-api`; [log](evidence/rehearsal_upgrade.log) |
| `rollback.sh` | `current` switched back; services from the rolled-back release passed the health check 12/12 |
| Graceful shutdown | `SIGTERM` → API and worker exited cleanly in under 1 s ("Worker stopped" logged) |

<a id="not-yet-verified"></a>
## Not yet verified (needs the server)

1. **Your Elasticsearch 7.14.**
   - Real field names, such as `fields.Application` and `fields.Broker`.
   - Real heartbeat volume.
   - Whether Elasticsearch security is on.

   `preflight.sh` reports these read-only.
2. **Port 8090** being free on your server, and how you will reach it: SSH tunnel, or an existing security-group rule. **Nothing in AWS is changed.**
3. **The exact names and state of your existing services**, including the Grafana Emailer unit or process. `preflight.sh` lists them and `install.sh` records them; the health check then proves they were unchanged.
4. **Real systemd behaviour.** The unit files use standard directives and were not run under systemd in the sandbox.
5. Long-run behaviour over days: retention and database growth.

## 2.3.1 — four application cards per row

Frontend-only change on the broker dashboard; backend logic unchanged.

- Application cards: 4 per row from 1360 px wide (3 from 1024 px, 2 on tablets, 1 on phones).
- To fit four cleanly: slightly smaller padding and text, long names wrap after "_", the card timestamp drops the zone suffix (full stamp in the tooltip), and the timeout moved from each card to the page subtitle.
- Checked with Playwright against the harness (mock Elasticsearch) at 1280 / 1440 / 1920 px: 3 / 4 / 4 cards in the first row, no wrapped or overflowing values. Screenshots in `docs/evidence/four_per_row/`.

## 2.3.2 — fix from the first real-server run (2026-11-17)

- **Discovery crash on a fresh install.** With 7 days of logs, the same application appears in several daily indices (`dhan-2026.11.12`, `dhan-2026.11.13`, …). The first run tried to insert one discovery record per index and failed with `UNIQUE constraint failed: discovery_records.record_key`, so no broker was ever shown. Records created in a run are now reused within that run. Regression test: `test_same_app_in_several_daily_indices_first_run` (it failed before the fix with the same error as the server).
- **Elasticsearch badge stuck on "Checking"** while no application exists yet: the worker now checks Elasticsearch directly when there is nothing to poll.
- 130 backend tests pass. Elasticsearch was still a mock here; the fix was confirmed against the error text from the real server log.

## 2.4.0 — clickable boxes, Cards/List view, Server Health

- 133 backend tests pass (3 new: metrics read from Metricbeat-shaped data incl. network rate from counters and NO_DATA for a silent server; a viewer cannot read another broker's server metrics; the link setting is validated; IP addresses never returned).
- Browser checks against the harness (mock Elasticsearch with synthetic Metricbeat data), 18/18: Overview DOWN/UP boxes show only DOWN/UP applications and the count matches the box; list view shows the same set; filter kept in the URL; Total Brokers returns to broker cards; servers start unlinked and are linked in Settings; Modern Algos shows 2 live servers; no IP on the page; broker DOWN box filters and a second click clears; sort by name; Kedia (no servers) shows the admin hint; no horizontal scroll on a phone; no console errors. Screenshots in `docs/evidence/v2_4_0/`.
- In-place patch (`ma-patch-2.4.0`) rehearsed on a copy laid out like the server (2.3.1 + hotfix): apply → 2.4.0 and all tests pass on the patched release → rollback back to 2.3.1 (new files removed, old UI restored) → apply again. `systemctl` and the health check were stand-ins.
- **Not verified:** the real Metricbeat field names and hosts on your cluster.

## 2.5.0 — Server Health from Prometheus (replaces the 2.4.0 Metricbeat panel)

- 134 backend tests pass (4 new: servers found and linked, every metric and series returned, no target address/IP in any response; a DOWN server and a Prometheus outage (503, no address leaked); a viewer cannot read another broker's servers, admin-only server list; settings validated).
- **Every PromQL query was run against a real Prometheus 2.53.2** here, scraping two stand-in targets that expose windows_exporter metric names (with 6 hours of backfilled history) and a real node_exporter 1.8.2 — Windows and Linux paths both verified. The stand-in exporters' values are synthetic.
- Browser checks 12/12: 3 servers found in Settings, 2 linked to Modern Algos; clicking Modern Algos shows Heartbeat + Server Health (badge 2); 2 servers UP; drive D: 92% shown red; charts drawn; hover read-out; Heartbeat tab returns; no target address on the page; no horizontal scroll on a phone; no console errors. Screenshots in `docs/evidence/v2_5_0/`.
- **Not verified:** your Prometheus address and which exporter/collectors your two servers run.

## 2.5.1 — minimise/maximise servers, rename on the page

- Each server on Server Health can be minimised to one line (name, EC2 host name, CPU / RAM / storage %, any drive over 90 %, UP/DOWN) and maximised again; "Minimise all" / "Expand all"; the choice is remembered in the browser.
- Admins rename a server with the pencil next to its name (Enter saves, Esc cancels, empty = back to the host name); the EC2 host name stays visible underneath. `PUT /api/v1/servers/{id}/name`, audited.
- 135 backend tests pass (new: rename, reset, unknown server 404, viewer 403). Browser checks 10/10 against the harness with the real local Prometheus. Screenshots in `docs/evidence/v2_5_1/`.

## 2.9.0 — Home page, intro, general logs, two-part admin report

- Home: light and dark, desktop and phone, no sideways scrolling, no browser errors; lanes minimised by default and remembered per browser; Action needed minimised by default with the latest alert emails inside.
- Intro plays once per sign-in, skippable (click / Esc), never with reduced motion.
- General logs: lines without the client keyword, heartbeat lines hidden unless asked, errors-only, search, application filter (test added).
- Admin report: part 1 application heartbeats, part 2 server health grouped by broker; printed to A4 it is exactly 2 pages.
- Broker overview (/broker/CODE): heartbeat and server health side by side, then the dedicated Heartbeat, Server Health and Logs pages.
- Server Health: busiest hours (average per hour of day, 1 / 7 / 14 days) and spikes (far above that server's normal for that hour), from Prometheus history; test with a week of data where 10–11 AM is busy every day and one 2 PM spike: the busy hour is reported as busiest, not as a spike, and the one spike is found.
- Readability: automated colour-contrast audit (axe-core) of 13 pages in dark and light mode: 0 problems (white text on the light-blue accent in dark mode was fixed; the `dark:` styles now follow the theme switch, not only the system setting).
- Upgrade 2.9.0 rehearsed from 2.8.0 (paste form), from 2.7.0, undo, and a second run "already done". 155 backend tests pass.

## 2.8.0 — Heartbeat emails from the platform, Modern Algos email layout, switches

- Heartbeat MISSING / RESTORED: tests for the 30 s grace, once per outage, RESTORED with "Was down for", recipients (broker contacts + administrators), switched off globally / per broker / per application (recorded as "Switched off", nothing sent, no RESTORED without a MISSING), no email for an outage that began before switching on, nothing outside monitoring hours or when the platform is not polling, inline logo + animation attached with the right Content-IDs, sender name, preview in the platform shows the images.
- End to end on the test setup: an application stopped → "[Kedia] [HEARTBEAT MISSING] AT_Trades" after 45 s; started again → "[HEARTBEAT RESTORED]" after 20 s; broker switched off → recorded, 0 emails. All emails (heartbeat, resource alerts, back to normal, reports, test) rendered in the new layout; no sideways scrolling on a phone; no console errors.
- Upgrade rehearsed from 2.6.0, from the first 2.7.0 build and from the fixed 2.7.0 build (each ends with code identical to 2.8.0), rollback in each case (.env restored; database tables removed only when coming from 2.6.0), second run "already done", the paste-file form, SMTP copied from a grafana.ini whose password contains `$`, `'` and `#` and read back correctly.
- Recipients: added, edited, removed and test-mailed from the screen; per kind and per broker delivery checked on real emails (e.g. a Kedia developer with "heartbeat only" gets Kedia's heartbeat emails and nothing else; a "reports + alerts" recipient for all brokers gets alerts and the combined report, no heartbeat emails).
- Animations: each email carries its own (warning amber, critical red, back to normal green, server down, report); checked on the emails received.
- Fixed: a server that stops reporting kept no name ("windows server"); it now keeps its last known name.
- Upgrade paste text is now about 220 KB (animations inside); the one-paste form writes the script to /tmp first and runs it (a single 220 KB command line would exceed the Linux 128 KB argument limit).
- 153 backend tests pass. Not verified: your mail server and the real heartbeat-notifier files on your server.

## 2.7.0 — Reports & alerts, clients, application versions

- **Reports** at 08:30 / 17:30: one per broker (its servers and applications) and one combined for administrators; each slot sent once. **Alerts** for CPU, memory, page file, cache memory and every drive above 75 % (critical 90 %) held for 5 minutes, sent to the broker's contacts and administrators, with a "back to normal" message and 4-hourly reminders; server-down alerts. Everything is recorded (Reports & Alerts → History, with a preview of each email).
- **Clients**: codes such as `A124468` found in `clientcode` log lines, per broker, with every log line of one client. **Application Versions**: ModernAlgos production vs each client, Same / Behind / Ahead, history, manual entries.
- 146 backend tests pass (new: report slots, alert sustain/escalation/recovery, recipients, password never returned, client-code and version extraction, viewer scoping). Real SMTP delivery tested against a local mail catcher. Browser checks 16/16 with no console errors. In-place upgrade 2.6.0 → 2.7.0 (with the database step) rehearsed on a copy laid out like the server: upgrade, rollback including the database step, upgrade again via the paste file, second run detected as already done. Screenshots in `docs/evidence/v2_7_0/`.
- **Not verified:** your SMTP server, and whether your windows_exporter collects cache memory.

## 2.6.0 — Overview Server Health, Server Health Setup page, new defaults

- **Overview** now has **Heartbeat** and **Server Health** (sidebar and tabs), like each broker. Overview → Server Health shows every server the user may see, grouped by broker; administrators also see servers not linked yet. `GET /api/v1/server-health`.
- **Server Health Setup** (`/servers/setup`, admins, in the sidebar): every server found in Prometheus with UP/DOWN, EC2 name, type, display name and broker; “Add a new server” steps; other Prometheus targets (job names only). Replaces the Servers section in Settings.
- Server panels **start minimised**; the ones you open are remembered. Heartbeat opens in **List** view by default.
- 137 backend tests pass (new: overview for admin/viewer incl. unlinked servers, other targets without addresses). Browser checks 13/13 with a real Prometheus 2.53 and stand-in windows_exporter targets. In-place upgrade 2.5.1 → 2.6.0 rehearsed on a copy laid out like the server: result identical to the tested build, rollback to 2.5.1, second run detected as already done. Screenshots in `docs/evidence/v2_6_0/`.
