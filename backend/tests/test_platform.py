from datetime import timedelta

from sqlalchemy import create_engine, text

from app.database.base import utcnow
from app.models import Application, Broker, HeartbeatEvent
from app.monitoring.availability import compute_availability
from tests.helpers import create_broker


def test_availability_from_persisted_status_changes(sf):
    t = utcnow() - timedelta(hours=2)
    with sf() as db:
        b = Broker(code="B", name="B")
        db.add(b)
        db.flush()
        a = Application(broker_id=b.id, name="a")
        db.add(a)
        db.flush()
        for offset, frm, to in ((0, None, "UNKNOWN"), (10, "UNKNOWN", "HEALTHY"), (70, "HEALTHY", "UNHEALTHY"),
                                (80, "UNHEALTHY", "HEALTHY")):
            db.add(HeartbeatEvent(application_id=a.id, event_type="STATUS_CHANGE", event_ts=t + timedelta(minutes=offset),
                                  from_status=frm, to_status=to))
        db.commit()
        av = compute_availability(db, a.id, t, t + timedelta(minutes=100), 10)
    assert av["unknown_seconds"] == 600
    assert av["unhealthy_seconds"] == 600 and av["healthy_seconds"] == 80 * 60
    assert av["availability_percent"] == round(80 * 60 * 100 / (90 * 60), 3)
    assert av["recoveries"] == 1 and av["estimated_missed_heartbeats"] == 60
    assert [s["status"] for s in av["segments"]] == ["UNKNOWN", "HEALTHY", "UNHEALTHY", "HEALTHY"]


def test_availability_without_data_is_none(sf):
    with sf() as db:
        b = Broker(code="B", name="B")
        db.add(b)
        db.flush()
        a = Application(broker_id=b.id, name="a")
        db.add(a)
        db.commit()
        av = compute_availability(db, a.id, utcnow() - timedelta(hours=1), utcnow(), 10)
    assert av["availability_percent"] is None and av["no_data_seconds"] > 0


def test_api_validation_and_error_shape(client, admin):
    r = client.post("/api/v1/brokers", json={"code": "bad code!", "name": "x"}, headers=admin)
    assert r.status_code == 422
    err = r.json()["error"]
    assert err["code"] == "validation_error" and err["details"]
    r = client.post("/api/v1/brokers", json={"code": "OK1", "name": "Ok", "timeout_seconds": 1}, headers=admin)
    assert r.status_code == 422
    r = client.post("/api/v1/brokers", json={"code": "OK1", "name": "Ok", "timezone": "Mars/Olympus"}, headers=admin)
    assert r.status_code == 422
    b = create_broker(client, admin)
    r = client.post("/api/v1/applications", json={"broker_id": b["id"], "name": "x", "index_pattern": "a b"},
                    headers=admin)
    assert r.status_code == 422
    assert client.get("/api/v1/brokers?page_size=1000", headers=admin).status_code == 422
    assert client.get("/api/v1/brokers/999999", headers=admin).json()["error"]["code"] == "not_found"


def test_pagination_sort_filter(client, admin):
    for i in range(7):
        create_broker(client, admin, f"B{i}", f"Broker {i}")
    r = client.get("/api/v1/brokers?page=2&page_size=3&sort=code&order=asc", headers=admin).json()
    assert r["total"] == 7 and [b["code"] for b in r["items"]] == ["B3", "B4", "B5"]
    assert client.get("/api/v1/brokers?q=Broker 6", headers=admin).json()["total"] == 1


def test_settings_and_schedules(client, admin):
    r = client.get("/api/v1/settings", headers=admin).json()
    keys = {s["key"] for s in r["settings"]}
    assert "heartbeat.default_timeout_seconds" in keys and "smtp" not in str(r).lower()
    assert "heartbeat.expected_interval_seconds" in keys
    assert client.put("/api/v1/settings/heartbeat.default_timeout_seconds", json={"value": "x"},
                      headers=admin).status_code == 400
    assert client.put("/api/v1/settings/heartbeat.default_timeout_seconds", json={"value": 45},
                      headers=admin).status_code == 200
    assert client.put("/api/v1/settings/notifications.global_recipients", json={"value": ["x@y.z"]},
                      headers=admin).status_code == 404
    assert client.put("/api/v1/settings/unknown.key", json={"value": 1}, headers=admin).status_code == 404
    r = client.post("/api/v1/schedules", json={"name": "NSE", "start_time": "09:00", "end_time": "15:30"},
                    headers=admin)
    assert r.status_code == 201 and r.json()["days_of_week"] == [0, 1, 2, 3, 4]
    assert client.post("/api/v1/schedules", json={"name": "Bad"}, headers=admin).status_code == 400


def test_mail_is_opt_in_and_password_never_exposed(client, admin, monkeypatch):
    """Reports/alerts mail (2.7.0) is off until SMTP is set in .env; the password is never returned."""
    r = client.get("/api/v1/notify/config", headers=admin).json()
    assert r["mail"]["configured"] is False
    from app.core.config import get_settings
    monkeypatch.setattr(get_settings(), "smtp_host", "smtp.example.com")
    monkeypatch.setattr(get_settings(), "smtp_from", "alerts@example.com")
    monkeypatch.setattr(get_settings(), "smtp_password", "S3cret-Pass-123")
    r = client.get("/api/v1/notify/config", headers=admin)
    assert r.json()["mail"] == {"configured": True, "sender": "alerts@example.com", "security": "starttls"}
    assert "S3cret" not in r.text and "smtp.example.com" not in r.text
    assert client.post("/api/v1/settings/test-email", json={"recipient": "ops@example.com"},
                       headers=admin).status_code in (404, 405)


def test_health_endpoints(client, admin, es):
    assert client.get("/api/v1/health").json()["status"] == "ok"
    r = client.get("/api/v1/health/system", headers=admin).json()
    comps = r["components"]
    assert comps["database"]["status"] == "UP" and comps["elasticsearch"]["status"] == "UP"
    assert comps["heartbeat_worker"]["status"] == "NOT_STARTED"
    es.available = False
    r = client.get("/api/v1/health/system", headers=admin).json()
    assert r["components"]["elasticsearch"]["status"] == "DOWN"
    assert client.get("/api/v1/system/status", headers=admin).json()["version"] == "3.0.6"


def test_overview_real_counts(client, admin, es):
    from tests.helpers import seed_es

    seed_es(es)
    b = create_broker(client, admin)
    client.post("/api/v1/applications", json={"broker_id": b["id"], "name": "AT_Trades"}, headers=admin)
    client.post("/api/v1/sources/investigations/scan", json={}, headers=admin)
    o = client.get("/api/v1/monitoring/overview", headers=admin).json()
    assert o["brokers"]["total"] == 1 and o["brokers"]["pending"] == 1
    assert o["applications"]["total"] == 1 and o["applications"]["unknown"] == 1
    assert o["sources"]["total"] > 0 and o["sources"]["unresolved"] > 0 and o["sources"]["indices"] == 2
    assert len(o["availability_trend"]) == 7 and o["operations"]["database"] == "UP"


def test_openapi_generated(client):
    spec = client.get("/api/openapi.json").json()
    assert "/api/v1/sources/investigations/scan" in spec["paths"]
    assert "/api/v1/discovery/{record_id}/approve" in spec["paths"]


def test_migrations_upgrade_downgrade_and_no_drift(database, tmp_path):
    """Fresh SQLite file: upgrade -> check models match -> downgrade -> upgrade."""
    import os

    from alembic import command
    from alembic.config import Config

    url = f"sqlite:///{tmp_path / 'migration.db'}"
    old = os.environ["DATABASE_URL"]
    from app.core.config import get_settings

    try:
        os.environ["DATABASE_URL"] = url
        get_settings.cache_clear()
        cfg = Config(database.config_file_name)
        cfg.set_main_option("script_location", database.get_main_option("script_location"))
        command.upgrade(cfg, "head")
        command.check(cfg)  # raises if models and migrations differ
        command.downgrade(cfg, "base")
        command.upgrade(cfg, "head")
        eng = create_engine(url)
        with eng.connect() as c:
            assert c.execute(text("select count(*) from roles")).scalar() == 4
            idx = {r[0]: r[1] for r in c.execute(text("select name, sql from sqlite_master where type='index'"))}
            assert "WHERE status = 'OPEN'" in idx["uq_alerts_open_dedup"]  # partial unique index exists
        eng.dispose()
    finally:
        os.environ["DATABASE_URL"] = old
        get_settings.cache_clear()


def test_standalone_investigation_cli(es, tmp_path, monkeypatch):
    """Phase-1 CLI (no database) produces a report and never invents missing identities."""
    from app.cli import investigate
    from tests.helpers import seed_es

    seed_es(es)
    monkeypatch.setattr(investigate, "ElasticsearchGateway", lambda settings: es)
    out = tmp_path / "report"
    names = "OrdersStatus_Update,AT_Trades,strategies_create,TickDataPL_Calc_inmemLive,WhiteBoxEngine"  # test data only
    assert investigate.main(["--hours", "24", "--candidates", names, "--out", str(out)]) == 0
    import json

    rep = json.loads((tmp_path / "report.json").read_text())
    c = rep["candidates"]
    assert c["AT_Trades"]["found"] and c["AT_Trades"]["hosts"] == ["ip-10-20-1-15"]
    assert c["AT_Trades"]["host_ips"] == ["10.20.1.15"] and c["AT_Trades"]["broker_values"] == ["KEDIA"]
    assert c["WhiteBoxEngine"]["broker_values"] == ["UNAVAILABLE"] and c["WhiteBoxEngine"]["multiple_sources"] is False
    assert c["strategies_create"]["multiple_sources"] is True
    assert "UNAVAILABLE" in c["TickDataPL_Calc_inmemLive"]["hosts"]
    md = (tmp_path / "report.md").read_text()
    assert "Application candidates" in md and "legacy-misc" in md
    assert all(call[0] != "index" for call in es.calls)  # read-only
