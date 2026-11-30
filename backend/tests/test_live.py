"""Live updates (SSE), snapshot content, platform defaults, SQLite persistence and concurrency."""
import json
import threading
from datetime import timedelta

import pytest

from app.database.base import utcnow
from app.models import Application, Broker, HeartbeatState
from app.services.live import build_snapshot
from tests.conftest import login, make_user


def _seed(sf):
    """Two brokers; Kedia has an UP, a DOWN and a never-seen app; Zerodha has one UP app."""
    now = utcnow()
    with sf() as db:
        k = Broker(code="KEDIA", name="Kedia")
        z = Broker(code="ZERODHA", name="Zerodha")
        db.add_all([k, z])
        db.flush()
        rows = [(k, "AT_Trades", "HEALTHY", now - timedelta(seconds=5)),
                (k, "WhiteBoxEngine", "UNHEALTHY", now - timedelta(seconds=95)),
                (k, "strategies_create", "UNKNOWN", None),
                (z, "OrderRouter", "HEALTHY", now - timedelta(seconds=2))]
        for b, name, status, last in rows:
            a = Application(broker_id=b.id, name=name, approval_status="APPROVED", enabled=True)
            db.add(a)
            db.flush()
            db.add(HeartbeatState(application_id=a.id, status=status, last_heartbeat_at=last,
                                  last_heartbeat_host="ip-10-0-0-1" if last else None))
        db.commit()
        return k.id, z.id


@pytest.fixture
def server(client):
    """A real uvicorn server in a thread (TestClient buffers whole responses, so it cannot
    test an endless event stream). Shares the test database and mock Elasticsearch."""
    import socket
    import time

    import httpx
    import uvicorn

    from app.main import app

    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", lifespan="off",
                                        timeout_graceful_shutdown=1))
    t = threading.Thread(target=srv.run, daemon=True)
    t.start()
    for _ in range(100):
        if srv.started:
            break
        time.sleep(0.05)
    with httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=10) as http:
        yield http
    srv.should_exit = True
    t.join(5)


def _read_events(client, headers, n=1, path="/api/v1/stream"):
    """Read the first n SSE events, then disconnect."""
    events = []
    with client.stream("GET", path, headers=headers) as r:
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/event-stream")
        ev, data = None, None
        for line in r.iter_lines():
            if line.startswith("event: "):
                ev = line[7:]
            elif line.startswith("data: "):
                data = json.loads(line[6:])
            elif line == "" and ev:
                events.append((ev, data))
                ev, data = None, None
                if len(events) >= n:
                    break
    return events


def test_snapshot_counts_statuses_and_defaults(sf):
    _seed(sf)
    with sf() as db:
        snap = build_snapshot(db, None)
    assert snap["defaults"] == {"expected_interval_seconds": 30, "timeout_seconds": 30,
                                "poll_interval_seconds": 10, "display_timezone": "Asia/Kolkata"}
    st = {a["name"]: a["status"] for a in snap["applications"]}
    assert st == {"AT_Trades": "UP", "WhiteBoxEngine": "DOWN", "strategies_create": "UNKNOWN", "OrderRouter": "UP"}
    kedia = next(b for b in snap["brokers"] if b["code"] == "KEDIA")
    assert (kedia["total"], kedia["up"], kedia["down"], kedia["unknown"]) == (3, 1, 1, 1)
    assert kedia["last_activity_at"] is not None
    app = next(a for a in snap["applications"] if a["name"] == "AT_Trades")
    assert app["expected_interval_seconds"] == 30 and app["timeout_seconds"] == 30
    assert app["monitoring"].startswith("Paused")  # no worker running in this test -> honest status
    never = next(a for a in snap["applications"] if a["name"] == "strategies_create")
    assert never["last_heartbeat_at"] is None and never["host"] is None  # nothing invented
    blob = json.dumps(snap).lower()
    assert "password" not in blob and "9200" not in blob and "es_url" not in blob  # no ES details


def test_settings_change_defaults_seen_by_snapshot(client, admin, sf):
    _seed(sf)
    for key, value in (("heartbeat.expected_interval_seconds", 60), ("heartbeat.default_timeout_seconds", 90),
                       ("heartbeat.default_poll_interval_seconds", 15)):
        assert client.put(f"/api/v1/settings/{key}", json={"value": value}, headers=admin).status_code == 200
    with sf() as db:
        snap = build_snapshot(db, None)
    assert snap["defaults"]["expected_interval_seconds"] == 60
    app = snap["applications"][0]
    assert (app["expected_interval_seconds"], app["timeout_seconds"], app["poll_interval_seconds"]) == (60, 90, 15)


def test_stream_requires_auth(client):
    r = client.get("/api/v1/stream")
    assert r.status_code == 401
    r = client.get("/api/v1/stream", headers={"Authorization": "Bearer not-a-token"})
    assert r.status_code == 401


def test_stream_sends_snapshot(server, admin, sf):
    _seed(sf)
    (ev, data), = _read_events(server, admin, 1)
    assert ev == "snapshot"
    assert len(data["brokers"]) == 2 and len(data["applications"]) == 4 and "sent_at" in data


def test_stream_broker_isolation(server, client, admin, sf):
    kid, zid = _seed(sf)
    make_user(sf, "kedia_viewer", "VIEWER", [(kid, False)])
    h = login(client, "kedia_viewer")
    (ev, data), = _read_events(server, h, 1)
    assert [b["code"] for b in data["brokers"]] == ["KEDIA"]
    assert {a["broker_id"] for a in data["applications"]} == {kid}
    assert data["pending_unresolved"] == 0


def test_stream_pushes_change_without_refresh(server, admin, sf, monkeypatch):
    """A status change in the database reaches an open stream as a new snapshot."""
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "sse_check_seconds", 0.2)
    from app.api.v1 import stream as stream_mod

    stream_mod._cache = None
    _seed(sf)
    got = []
    with server.stream("GET", "/api/v1/stream", headers=admin) as r:
        ev = None
        for line in r.iter_lines():
            if line.startswith("event: "):
                ev = line[7:]
            elif line.startswith("data: ") and ev == "snapshot":
                data = json.loads(line[6:])
                got.append({a["name"]: a["status"] for a in data["applications"]})
                if len(got) == 1:
                    with sf() as db:  # the worker records a recovery
                        a = db.query(Application).filter_by(name="WhiteBoxEngine").one()
                        db.get(HeartbeatState, a.id).status = "HEALTHY"
                        db.commit()
                else:
                    break
    stream_mod._cache = None
    assert got[0]["WhiteBoxEngine"] == "DOWN" and got[1]["WhiteBoxEngine"] == "UP"


def test_stream_ends_when_user_deactivated(server, client, admin, sf, monkeypatch):
    from app.api.v1 import stream as stream_mod
    from app.core.config import get_settings
    from app.models import User

    monkeypatch.setattr(get_settings(), "sse_check_seconds", 0.1)
    monkeypatch.setattr(stream_mod, "REVALIDATE_SECONDS", 0.3)
    stream_mod._cache = None
    _seed(sf)
    make_user(sf, "temp", "VIEWER", [])
    h = login(client, "temp")
    seen = []
    with server.stream("GET", "/api/v1/stream", headers=h) as r:
        for line in r.iter_lines():
            if line.startswith("event: "):
                seen.append(line[7:])
                if line == "event: snapshot":
                    with sf() as db:
                        db.query(User).filter_by(username="temp").one().is_active = False
                        db.commit()
                if line == "event: auth":
                    break
    stream_mod._cache = None
    assert seen[0] == "snapshot" and seen[-1] == "auth"


def test_data_persists_across_restart(client, admin, sf):
    from app.database.session import get_session_factory, reset_engine

    _seed(sf)
    reset_engine()  # simulates the service restarting: new engine, new connections
    with get_session_factory()() as db:
        assert db.query(Broker).count() == 2
        assert db.query(HeartbeatState).filter_by(status="UNHEALTHY").count() == 1


def test_concurrent_writers_wait_instead_of_failing(sf):
    """API and worker write the same SQLite file at once; busy_timeout serialises them."""
    with sf() as db:
        b = Broker(code="C", name="C")
        db.add(b)
        db.commit()
        bid = b.id
    errors = []

    def writer(prefix):
        try:
            for i in range(40):
                with sf() as db:
                    db.add(Application(broker_id=bid, name=f"{prefix}{i}"))
                    db.commit()
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=writer, args=(p,)) for p in "abcd"]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors
    with sf() as db:
        assert db.query(Application).filter_by(broker_id=bid).count() == 160


def test_sqlite_pragmas(sf):
    from sqlalchemy import text

    with sf() as db:
        assert db.execute(text("PRAGMA journal_mode")).scalar() == "wal"
        assert db.execute(text("PRAGMA foreign_keys")).scalar() == 1
        assert db.execute(text("PRAGMA busy_timeout")).scalar() >= 1000


@pytest.mark.parametrize("path", ["/", "/broker/KEDIA", "/login"])
def test_standalone_mode_serves_ui(path, tmp_path, monkeypatch):
    """With FRONTEND_DIST set, the same process serves the UI (SPA fallback) and the API."""
    from fastapi.testclient import TestClient

    from app.core.config import get_settings
    from app.main import create_app

    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "app.js").write_text("console.log(1)")
    (tmp_path / "index.html").write_text("<!doctype html><title>MA</title>")
    (tmp_path / "theme-init.js").write_text("//")
    monkeypatch.setattr(get_settings(), "frontend_dist", str(tmp_path))
    with TestClient(create_app()) as c:
        r = c.get(path)
        assert r.status_code == 200 and "<title>MA</title>" in r.text
        assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
        assert c.get("/assets/app.js").headers["cache-control"].startswith("public")
        assert c.get("/theme-init.js").status_code == 200
        assert c.get("/api/v1/health").json()["status"] == "ok"
        assert c.get("/api/v1/nope").status_code == 404  # API 404s are not swallowed by the UI
