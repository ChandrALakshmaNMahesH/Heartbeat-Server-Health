"""Background worker process: heartbeat engine, discovery, maintenance.

Run as a single process (systemd unit ``heartbeat-worker``):

    python -m app.workers.runner

A lock file next to the SQLite database guarantees only one worker instance is active,
so a second copy started by mistake waits instead of double-polling.
"""
from __future__ import annotations

import logging
import signal
import threading
import time
from datetime import datetime, timedelta

from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker

from app import __version__
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.database.base import utcnow
from app.core.locks import FileLock
from app.database.session import get_session_factory
from app.integrations.elasticsearch.client import ElasticsearchUnavailable, ESGateway, get_es_gateway
from app.models import HeartbeatEvent, ScanRun, WorkerStatus
from app.models.enums import AlertSeverity, AlertType, HeartbeatEventType, ScanKind, ScanStatus
from app.monitoring.engine import HeartbeatEngine
from app.services import alerts as alert_svc
from app.services.settings_service import ensure_defaults, get_setting

logger = logging.getLogger("worker")

FAILURE_THRESHOLD = 3


class Worker:
    def __init__(self, session_factory: sessionmaker, es: ESGateway, clock=utcnow):
        self.sf = session_factory
        self.es = es
        self.clock = clock
        self.engine = HeartbeatEngine(session_factory, es, clock)
        self.stop = threading.Event()
        self.db_down_since: datetime | None = None
        self.failures: dict[str, int] = {}
        self.last_discovery: float | None = None  # None = run on the first tick after start
        self.last_alert_check: float | None = None
        self.last_logscan: float | None = None
        self._db_lock = threading.Lock()

    # --------------------------------------------------------- status rows
    def beat(self, name: str, ok: bool, error: str | None = None, details: dict | None = None) -> None:
        now = self.clock()
        with self.sf() as db:
            row = db.get(WorkerStatus, name)
            if row is None:
                row = WorkerStatus(name=name, started_at=now, details={})
                db.add(row)
            row.last_heartbeat_at = now
            row.status = "RUNNING" if ok else "ERROR"
            if ok:
                row.last_success_at = now
            else:
                row.last_error = (error or "")[:2000]
                row.last_error_at = now
            if details is not None:
                row.details = {**(row.details or {}), **details, "version": __version__}
            db.commit()

    # ---------------------------------------------------- db outage guard
    def _db_failed(self, exc: Exception) -> None:
        with self._db_lock:
            if self.db_down_since is None:
                self.db_down_since = self.clock()
                logger.error("Database unavailable: %s", str(exc).splitlines()[0][:300])

    def _db_ok(self) -> None:
        with self._db_lock:
            if self.db_down_since is None:
                return
            started, self.db_down_since = self.db_down_since, None
        now = self.clock()
        duration = (now - started).total_seconds()
        logger.warning("Database connectivity restored after %ss", int(duration))
        try:
            with self.sf() as db:
                alert_svc.record_resolved_event(
                    db, dedup_key=f"system:database:{int(started.timestamp())}",
                    alert_type=AlertType.DATABASE_CONNECTION_FAILURE, severity=AlertSeverity.CRITICAL,
                    title="Database was unavailable",
                    description=f"Worker could not use the database for {alert_svc.fmt_duration(duration)} "
                                "(recorded after recovery).",
                    started_at=started, now=now, details={"duration_seconds": int(duration)},
                )
                db.commit()
        except Exception:  # noqa: BLE001
            logger.exception("Could not record database outage alert")

    # --------------------------------------------- failure-alert tracking
    def _track(self, name: str, alert_type: AlertType, ok: bool, error: str | None) -> None:
        key = f"system:worker:{name}"
        if ok:
            if self.failures.get(name):
                self.failures[name] = 0
                with self.sf() as db:
                    alert_svc.resolve_by_key(db, key, self.clock(), note="Worker loop succeeded again")
                    db.commit()
            return
        self.failures[name] = self.failures.get(name, 0) + 1
        if self.failures[name] >= FAILURE_THRESHOLD:
            with self.sf() as db:
                alert_svc.open_alert(
                    db, dedup_key=key, alert_type=alert_type, severity=AlertSeverity.CRITICAL,
                    title=f"{name} worker failing",
                    description=f"{name} failed {self.failures[name]} consecutive times: {(error or '')[:500]}",
                    now=self.clock(),
                )
                db.commit()

    # --------------------------------------------------------------- ticks
    def heartbeat_tick(self) -> None:
        name = "heartbeat"
        try:
            result = self.engine.run_cycle()
            self._db_ok()
            if result.duration_ms > 10_000:
                logger.warning("Heartbeat cycle took %s ms for %s applications (longer than the default 10 s "
                               "poll interval); consider longer intervals or fewer index patterns",
                               result.duration_ms, result.polled)
            es_ok = result.es_available
            if not result.polled and es_ok:
                # nothing monitored yet (fresh install): still report whether Elasticsearch answers
                try:
                    self.es.info()
                except Exception:  # noqa: BLE001
                    es_ok = False
            details = {"polled": result.polled, "errors": result.errors, "duration_ms": result.duration_ms,
                       "es_available": es_ok}
            if result.polled or not es_ok:
                self.beat(name, True, details={**details, "last_cycle_at": self.clock().isoformat()})
            else:
                self.beat(name, True, details={"es_available": es_ok})
            self._track(name, AlertType.MONITORING_WORKER_FAILURE, True, None)
        except OperationalError as exc:
            self._db_failed(exc)
        except Exception as exc:  # noqa: BLE001
            logger.exception("Heartbeat cycle failed")
            self._safe_beat(name, str(exc))
            self._track(name, AlertType.MONITORING_WORKER_FAILURE, False, str(exc))

    def discovery_tick(self, force: bool = False) -> None:
        name = "discovery"
        try:
            with self.sf() as db:
                enabled = bool(get_setting(db, "discovery.enabled"))
                interval = int(get_setting(db, "discovery.interval_seconds") or 300)
                auto = bool(get_setting(db, "discovery.auto_approve"))
            due = self.last_discovery is None or time.monotonic() - self.last_discovery >= interval
            if not force and (not enabled or not due):
                self.beat(name, True, details={"enabled": enabled, "interval_seconds": interval, "auto_approve": auto})
                return
            self.last_discovery = time.monotonic()
            from app.discovery.engine import run_discovery
            from app.source_investigation.service import ScanAlreadyRunning

            try:
                with self.sf() as db:
                    run = run_discovery(db, self.es)
                    db.commit()
                    summary = dict(run.summary)
            except ScanAlreadyRunning:
                self.beat(name, True, details={"skipped": "scan already running"})
                return
            except ElasticsearchUnavailable as exc:
                self._record_failed_run(str(exc))
                self.beat(name, False, str(exc), details={"enabled": enabled, "interval_seconds": interval})
                self._track(name, AlertType.DISCOVERY_WORKER_FAILURE, False, str(exc))
                return
            self.beat(name, True, details={"enabled": enabled, "interval_seconds": interval, "auto_approve": auto,
                                           "last_run_at": self.clock().isoformat(), "summary": summary})
            self._track(name, AlertType.DISCOVERY_WORKER_FAILURE, True, None)
        except OperationalError as exc:
            self._db_failed(exc)
        except Exception as exc:  # noqa: BLE001
            logger.exception("Discovery run failed")
            self._record_failed_run(str(exc))
            self._safe_beat(name, str(exc))
            self._track(name, AlertType.DISCOVERY_WORKER_FAILURE, False, str(exc))

    def notify_tick(self) -> None:
        """Heartbeat emails (every 10 s), scheduled reports (every tick) and resource alerts (every 60 s)."""
        name = "notifications"
        try:
            from app.integrations.prometheus.client import get_prom_gateway
            from app.monitoring import notifications as nt

            prom = get_prom_gateway()
            now = self.clock()
            details: dict = {}
            from app.monitoring import heartbeat_mail
            with self.sf() as db:
                details["heartbeat_mail"] = heartbeat_mail.cycle(db, now)
                db.commit()
            with self.sf() as db:
                for slot in nt.due_report_slots(db, now):
                    sent = nt.send_reports(db, prom, now, slot=slot)
                    db.commit()
                    details["last_report_slot"] = slot
                    logger.info("Server Health report %s: %s", slot, [n.status for n in sent])
            if self.last_alert_check is None or time.monotonic() - self.last_alert_check >= 60:
                self.last_alert_check = time.monotonic()
                with self.sf() as db:
                    details["alerts"] = nt.evaluate_alerts(db, prom, now)
                    db.commit()
                details["last_alert_check_at"] = now.isoformat()
            self.beat(name, True, details=details or None)
        except OperationalError as exc:
            self._db_failed(exc)
        except Exception as exc:  # noqa: BLE001 - e.g. Prometheus down: try again next tick
            logger.warning("Reports/alerts cycle failed: %s", str(exc)[:300])
            self._safe_beat(name, str(exc)[:500])

    def logscan_tick(self) -> None:
        """Client codes and application versions from the logs (every clients.scan_minutes)."""
        name = "logscan"
        try:
            with self.sf() as db:
                minutes = int(get_setting(db, "clients.scan_minutes") or 2)
            if self.last_logscan is not None and time.monotonic() - self.last_logscan < minutes * 60:
                return
            self.last_logscan = time.monotonic()
            from app.monitoring.log_scan import scan_all
            with self.sf() as db:
                stats = scan_all(db, self.es, self.clock())
                db.commit()
            self.beat(name, True, details={**stats, "last_run_at": self.clock().isoformat()})
        except OperationalError as exc:
            self._db_failed(exc)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Log scan failed: %s", str(exc)[:300])
            self._safe_beat(name, str(exc)[:500])

    def _record_failed_run(self, error: str) -> None:
        try:
            with self.sf() as db:
                db.add(ScanRun(kind=ScanKind.DISCOVERY, status=ScanStatus.FAILED, started_at=self.clock(),
                               finished_at=self.clock(), error=error[:2000], triggered_by="discovery-worker"))
                db.commit()
        except Exception:  # noqa: BLE001
            logger.exception("Could not record failed scan run")

    def maintenance_tick(self) -> None:
        name = "maintenance"
        try:
            with self.sf() as db:
                days = int(get_setting(db, "retention.heartbeat_event_days") or 30)
                scan_days = int(get_setting(db, "retention.scan_run_days") or 90)
                cutoff = self.clock() - timedelta(days=days)
                deleted = (
                    db.query(HeartbeatEvent)
                    .filter(HeartbeatEvent.event_type == HeartbeatEventType.HEARTBEAT, HeartbeatEvent.event_ts < cutoff)
                    .delete(synchronize_session=False)
                )
                scans = (
                    db.query(ScanRun)
                    .filter(ScanRun.started_at < self.clock() - timedelta(days=scan_days))
                    .delete(synchronize_session=False)
                )
                db.commit()
            self.beat(name, True, details={"deleted_heartbeat_events": deleted, "deleted_scan_runs": scans,
                                           "retention_days": days})
        except OperationalError as exc:
            self._db_failed(exc)
        except Exception as exc:  # noqa: BLE001
            logger.exception("Maintenance failed")
            self._safe_beat(name, str(exc))

    def _safe_beat(self, name: str, error: str) -> None:
        try:
            self.beat(name, False, error)
        except Exception:  # noqa: BLE001
            pass

    # --------------------------------------------------------------- loops
    def _loop(self, fn, interval: float) -> None:
        while not self.stop.is_set():
            started = time.monotonic()
            fn()
            self.stop.wait(max(0.2, interval - (time.monotonic() - started)))

    def start_threads(self) -> list[threading.Thread]:
        s = get_settings()
        specs = [
            ("heartbeat", self.heartbeat_tick, s.worker_tick_seconds),
            ("discovery", self.discovery_tick, 15),
            ("maintenance", self.maintenance_tick, s.maintenance_interval_seconds),
            ("notifications", self.notify_tick, 10),
            ("logscan", self.logscan_tick, 30),
        ]
        threads = []
        for name, fn, interval in specs:
            t = threading.Thread(target=self._loop, args=(fn, interval), name=name, daemon=True)
            t.start()
            threads.append(t)
        return threads


def _acquire_singleton_lock(stop: threading.Event) -> FileLock | None:
    lock = FileLock("worker")
    warned = False
    while not stop.is_set():
        if lock.try_acquire():
            return lock
        if not warned:
            logger.warning("Another worker instance holds %s; waiting", lock.path)
            warned = True
        stop.wait(10)
    return None


def main() -> None:
    s = get_settings()
    configure_logging(s.log_level, s.log_format)
    problems = s.validate_for_runtime()
    if problems:
        for p in problems:
            logger.error("Configuration error: %s", p)
        raise SystemExit(2)
    stop = threading.Event()

    def _sig(signum, _frame):
        logger.info("Signal %s received, stopping worker", signum)
        stop.set()

    signal.signal(signal.SIGTERM, _sig)
    signal.signal(signal.SIGINT, _sig)
    lock = _acquire_singleton_lock(stop)
    if lock is None:
        return
    sf = get_session_factory()
    with sf() as db:
        ensure_defaults(db)
        db.commit()
    worker = Worker(sf, get_es_gateway())
    worker.stop = stop
    logger.info("Worker %s started", __version__)
    threads = worker.start_threads()
    while not stop.is_set():
        stop.wait(5)
    for t in threads:
        t.join(timeout=30)
    lock.release()
    logger.info("Worker stopped")


if __name__ == "__main__":
    main()
