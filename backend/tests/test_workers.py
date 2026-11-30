from datetime import timedelta

from sqlalchemy.exc import OperationalError

from app.database.base import utcnow
from app.models import Alert, WorkerStatus
from app.services import alerts as alert_svc
from app.workers.runner import Worker


def test_alert_deduplication_unique_open_incident(sf):
    with sf() as db:
        a1, created1 = alert_svc.open_alert(db, dedup_key="x", alert_type="HEARTBEAT_TIMEOUT", severity="CRITICAL",
                                            title="t", description="d")
        a2, created2 = alert_svc.open_alert(db, dedup_key="x", alert_type="HEARTBEAT_TIMEOUT", severity="CRITICAL",
                                            title="t", description="d")
        db.commit()
        assert created1 and not created2 and a1.id == a2.id
        assert db.query(Alert).count() == 1


def test_database_unavailable_handling(sf, es):
    """Worker survives a database outage and records it as an incident after recovery."""
    state = {"down": False}

    class FlakySessionFactory:
        def __call__(self):
            if state["down"]:
                raise OperationalError("SELECT 1", {}, Exception("connection refused"))
            return sf()

    w = Worker(FlakySessionFactory(), es)
    w.heartbeat_tick()
    state["down"] = True
    w.heartbeat_tick()
    w.heartbeat_tick()
    assert w.db_down_since is not None
    state["down"] = False
    w.heartbeat_tick()
    assert w.db_down_since is None
    with sf() as db:
        a = db.query(Alert).filter_by(alert_type="DATABASE_CONNECTION_FAILURE").one()
        assert a.status == "RESOLVED"


def test_worker_failure_alert_after_threshold(sf, es, monkeypatch):
    w = Worker(sf, es)

    def boom(force=False):
        raise RuntimeError("engine exploded")

    monkeypatch.setattr(w.engine, "run_cycle", boom)
    for _ in range(3):
        w.heartbeat_tick()
    with sf() as db:
        a = db.query(Alert).filter_by(alert_type="MONITORING_WORKER_FAILURE").one()
        assert a.status == "OPEN" and "engine exploded" in a.description
        assert db.get(WorkerStatus, "heartbeat").status == "ERROR"
    monkeypatch.undo()
    w.heartbeat_tick()
    with sf() as db:
        assert db.query(Alert).filter_by(alert_type="MONITORING_WORKER_FAILURE").one().status == "RESOLVED"


def test_discovery_worker_failure_when_es_down(sf, es):
    es.available = False
    w = Worker(sf, es)
    for _ in range(3):
        w.discovery_tick(force=True)
    with sf() as db:
        assert db.query(Alert).filter_by(alert_type="DISCOVERY_WORKER_FAILURE", status="OPEN").count() == 1
        assert db.get(WorkerStatus, "discovery").status == "ERROR"


def test_maintenance_retention(sf, es):
    from app.models import Application, Broker, HeartbeatEvent

    with sf() as db:
        b = Broker(code="B", name="B")
        db.add(b)
        db.flush()
        a = Application(broker_id=b.id, name="a")
        db.add(a)
        db.flush()
        db.add(HeartbeatEvent(application_id=a.id, event_type="HEARTBEAT", event_ts=utcnow() - timedelta(days=40)))
        db.add(HeartbeatEvent(application_id=a.id, event_type="HEARTBEAT", event_ts=utcnow()))
        db.add(HeartbeatEvent(application_id=a.id, event_type="STATUS_CHANGE", event_ts=utcnow() - timedelta(days=40),
                              to_status="HEALTHY"))
        db.commit()
    Worker(sf, es).maintenance_tick()
    with sf() as db:
        assert db.query(HeartbeatEvent).count() == 2  # old raw heartbeat purged, status history kept


def test_worker_singleton_file_lock():
    from app.core.locks import FileLock

    a, b = FileLock("worker-test"), FileLock("worker-test")
    assert a.try_acquire()
    assert not b.try_acquire()  # a second worker waits
    a.release()
    assert b.try_acquire()
    b.release()


def test_scan_lock_released_on_commit_and_rollback(sf):
    from app.source_investigation.service import try_scan_lock

    with sf() as db:
        assert try_scan_lock(db)
        with sf() as other:
            assert not try_scan_lock(other)  # scans never overlap
        db.commit()
    with sf() as db:
        assert try_scan_lock(db)
        db.rollback()
    with sf() as db:
        assert try_scan_lock(db)
        db.commit()


def test_smtp_settings_only_from_env():
    """Mail settings live in .env (Settings), never in the database settings table."""
    from app.core.config import Settings
    from app.services.settings_service import _defaults

    assert {"smtp_host", "smtp_password", "smtp_from"} <= set(Settings.model_fields)
    assert not [k for k in _defaults() if "smtp" in k or "password" in k]


def test_backup_create_and_verify(sf, tmp_path):
    from app.cli import backup
    from app.models import Broker

    with sf() as db:
        db.add(Broker(code="KEDIA", name="Kedia"))
        db.commit()
    dest = tmp_path / "heartbeat.db.bak"
    assert backup.main(["create", str(dest)]) == 0  # online, while the test engine holds connections
    ok, msg = backup.verify(str(dest))
    assert ok and "1 brokers" in msg
    assert backup.main(["create", str(dest)]) == 1  # never overwrites
    bad = tmp_path / "bad.db"
    bad.write_bytes(b"not a database" * 100)
    assert backup.main(["verify", str(bad)]) == 1


def test_backup_is_single_self_contained_file(sf, tmp_path):
    from app.cli import backup

    dest = tmp_path / "b.db"
    assert backup.main(["create", str(dest)]) == 0
    assert sorted(p.name for p in tmp_path.iterdir()) == ["b.db"]


def test_discovery_runs_on_first_tick_even_right_after_boot(sf, es, monkeypatch):
    """time.monotonic() starts near 0 after a machine boots; the first discovery must not wait."""
    from app.models import ScanRun
    from app.workers import runner

    monkeypatch.setattr(runner.time, "monotonic", lambda: 12.0)
    w = Worker(sf, es)
    w.discovery_tick()
    with sf() as db:
        assert db.query(ScanRun).count() == 1
