"""Past activity of an application, read from Elasticsearch (logs older than the installation)."""
from datetime import timedelta

from app.models import Application
from tests.conftest import login, make_user
from tests.fake_es import FILEBEAT_SERILOG_PROPS, serilog_doc
from tests.helpers import now


def _setup(client, admin, es, sf):
    t = now()
    day = t.strftime("%Y.%m.%d")
    kedia = es.add_index(f"kedia-{day}", FILEBEAT_SERILOG_PROPS)
    univest = es.add_index(f"univest-{day}", FILEBEAT_SERILOG_PROPS)
    # AT_Trades ran 5 days ago (heartbeats for 2 hours) and again now; it logged an error 3 days ago
    for m in range(0, 120, 1):
        kedia.add(serilog_doc(t - timedelta(days=5, minutes=m), "AT_Trades", None, None, "HeartBeat : OK", ip=None))
    kedia.add(serilog_doc(t - timedelta(days=3), "AT_Trades", None, None, "Order rejected by RMS", ip=None,
                          level="Error"))
    for s in range(0, 300, 30):
        kedia.add(serilog_doc(t - timedelta(seconds=s), "AT_Trades", None, None, "HeartBeat : OK", ip=None))
    kedia.add(serilog_doc(t - timedelta(days=40), "AT_Trades", None, None, "HeartBeat : OK", ip=None))  # very old
    # same name under another broker must never be mixed in
    for s in range(0, 600, 30):
        univest.add(serilog_doc(t - timedelta(seconds=s), "AT_Trades", None, None, "HeartBeat : OK", ip=None))
    univest.add(serilog_doc(t - timedelta(minutes=5), "OrdersStatus_Update", None, None, "HeartBeat : OK", ip=None))
    client.put("/api/v1/settings/discovery.auto_approve", json={"value": True}, headers=admin)
    assert client.post("/api/v1/discovery/scan", headers=admin).status_code == 200
    with sf() as db:
        return {(a.broker.code, a.name): a.id for a in db.query(Application)}


def test_discovery_reads_last_7_days(client, admin, es, sf):
    t = now()
    k = es.add_index(f"kedia-{t:%Y.%m.%d}", FILEBEAT_SERILOG_PROPS)
    # an application that only ran 4 days ago is still found (24 h would miss it)
    k.add(serilog_doc(t - timedelta(days=4), "WeeklySettlement", None, None, "HeartBeat : OK", ip=None))
    client.put("/api/v1/settings/discovery.auto_approve", json={"value": True}, headers=admin)
    stats = client.post("/api/v1/discovery/scan", headers=admin).json()["summary"]["discovery"]
    assert "KEDIA/WeeklySettlement" in stats["auto_approved"]


def test_activity_7_days(client, admin, es, sf):
    ids = _setup(client, admin, es, sf)
    r = client.get(f"/api/v1/applications/{ids[('KEDIA', 'AT_Trades')]}/activity?days=7", headers=admin)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["interval"] == "1h" and d["timezone"] == "Asia/Kolkata"
    assert 168 <= len(d["timeline"]) <= 170  # one bar per hour, empty hours included
    assert d["totals"]["heartbeats"] == 130  # 120 five days ago + 10 now; not univest's, not the 40-day-old one
    assert d["totals"]["logs"] == 131
    assert 3 <= d["totals"]["periods_with_heartbeats"] <= 5  # 2-hour run spans 2-3 hours; current 5 min spans 1-2
    assert {lv["level"]: lv["count"] for lv in d["levels"]}["Error"] == 1
    assert d["first_seen_at"] is not None and d["first_seen_at"] < d["from"]  # first seen 40 days ago
    # latest non-heartbeat lines = what it did; heartbeats listed separately
    assert [x["message"] for x in d["recent_logs"]] == ["Order rejected by RMS"]
    assert d["recent_logs"][0]["level"] == "Error"
    assert len(d["recent_heartbeats"]) == 10 and all(x["heartbeat"] for x in d["recent_heartbeats"])
    assert sum(b["heartbeats"] for b in d["timeline"]) == 130


def test_activity_30_days_daily_and_errors_visible(client, admin, es, sf):
    ids = _setup(client, admin, es, sf)
    d = client.get(f"/api/v1/applications/{ids[('KEDIA', 'AT_Trades')]}/activity?days=30", headers=admin).json()
    assert d["interval"] == "1d" and 30 <= len(d["timeline"]) <= 32
    assert d["totals"]["logs"] == 131


def test_activity_respects_broker_access(client, admin, es, sf):
    ids = _setup(client, admin, es, sf)
    with sf() as db:
        from app.models import Broker
        univest = db.query(Broker).filter_by(code="UNIVEST").one().id
    make_user(sf, "uv", "VIEWER", [(univest, False)])
    h = login(client, "uv")
    assert client.get(f"/api/v1/applications/{ids[('KEDIA', 'AT_Trades')]}/activity", headers=h).status_code == 404
    assert client.get(f"/api/v1/applications/{ids[('UNIVEST', 'AT_Trades')]}/activity", headers=h).status_code == 200
    assert client.get(f"/api/v1/applications/{ids[('UNIVEST', 'AT_Trades')]}/activity?days=5",
                      headers=h).status_code == 400


def test_activity_when_elasticsearch_down(client, admin, es, sf):
    ids = _setup(client, admin, es, sf)
    es.available = False
    r = client.get(f"/api/v1/applications/{ids[('KEDIA', 'AT_Trades')]}/activity", headers=admin)
    assert r.status_code == 503 and "9200" not in r.text


def test_first_check_reads_last_heartbeat_from_old_logs(client, admin, es, sf):
    """An application whose last heartbeat was 3 days ago shows that time (red), not UNKNOWN."""
    from app.models import HeartbeatState
    from app.monitoring.engine import HeartbeatEngine

    t = now()
    k = es.add_index(f"kedia-{t:%Y.%m.%d}", FILEBEAT_SERILOG_PROPS)
    k.add(serilog_doc(t, "AT_Trades", None, None, "HeartBeat : OK", ip=None))
    k.add(serilog_doc(t - timedelta(days=3), "EodJob", None, None, "HeartBeat : OK", ip=None))
    client.put("/api/v1/settings/discovery.auto_approve", json={"value": True}, headers=admin)
    client.post("/api/v1/discovery/scan", headers=admin)
    HeartbeatEngine(sf, es).run_cycle(force=True)
    with sf() as db:
        a = db.query(Application).filter_by(name="EodJob").one()
        st = db.get(HeartbeatState, a.id)
        assert st.status == "UNHEALTHY" and st.last_heartbeat_at is not None


def test_discovery_with_hundreds_of_daily_indices(client, admin, es, sf):
    """The real cluster keeps one index per broker per day; joined, their names exceed the 4096-byte URL limit."""
    t = now()
    last = None
    for d in range(200):
        last = es.add_index(f"modernalgos-{(t - timedelta(days=d)):%Y.%m.%d}", FILEBEAT_SERILOG_PROPS)
        if d == 0:
            last.add(serilog_doc(t - timedelta(minutes=1), "OrdersStatus_Update", None, None, "HeartBeat : OK", ip=None))
    client.put("/api/v1/settings/discovery.auto_approve", json={"value": True}, headers=admin)
    r = client.post("/api/v1/discovery/scan", headers=admin)
    assert r.status_code == 200, r.text
    assert any(len(c[1][0]) > 2000 for c in es.calls if c[0] == "search")      # long lists really were sent, in parts
    assert all(len(c[1][0]) <= 4000 for c in es.calls if c[0] == "search")
    with sf() as db:
        assert ("MODERNALGOS", "OrdersStatus_Update") in {(a.broker.code, a.name) for a in db.query(Application)}
