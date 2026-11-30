"""Logs WITHOUT a broker field, one index family per broker (the layout seen on the real
cluster on 2026-11-13: kedia-*, univest-*, modernalgos-*, sushilfinance-*, dhan-*, metricbeat-*).
Synthetic test data shaped like it."""
from datetime import timedelta

from app.models import Application, Broker, BrokerSource, DiscoveryRecord, HeartbeatState
from app.monitoring.engine import HeartbeatEngine
from tests.fake_es import FILEBEAT_SERILOG_PROPS, serilog_doc
from tests.helpers import now

METRICBEAT_PROPS = {"@timestamp": {"type": "date"}, "host": {"properties": {"name": {"type": "keyword"},
                    "ip": {"type": "ip"}}}, "agent": {"properties": {"type": {"type": "keyword"}}}}


def _seed(es, t):
    day = t.strftime("%Y.%m.%d")
    kedia = es.add_index(f"kedia-{day}", FILEBEAT_SERILOG_PROPS)
    univest = es.add_index(f"univest-{day}", FILEBEAT_SERILOG_PROPS)
    for k in range(4):
        ts = t - timedelta(seconds=30 * k)
        kedia.add(serilog_doc(ts, "AT_Trades", None, None, "HeartBeat : OK", ip=None))
        kedia.add(serilog_doc(ts, "OrdersStatus_Update", None, None, "HeartBeat : OK", ip=None))
        univest.add(serilog_doc(ts, "OrdersStatus_Update", None, None, "HeartBeat : OK", ip=None))
    kedia.add(serilog_doc(t - timedelta(minutes=50), "BinFileWriting", None, None, "Exe Closed.", ip=None))
    univest.add(serilog_doc(t - timedelta(minutes=55), "RMSApp", None, None, "Telemetry RMSEnd", ip=None))
    dhan = es.add_index(f"dhan-{day}", FILEBEAT_SERILOG_PROPS)  # logs, but no heartbeats -> no broker
    dhan.add(serilog_doc(t - timedelta(minutes=30), "DailyReport", None, None, "report done", ip=None))
    mb = es.add_index(f"metricbeat-7.14.0-{day}-000002", METRICBEAT_PROPS)
    mb.add({"@timestamp": t.isoformat(), "host": {"name": "EC2AMAZ-J5H47MT", "ip": "10.200.1.25"},
            "agent": {"type": "metricbeat"}})
    return kedia, univest


def _scan(client, h):
    r = client.post("/api/v1/discovery/scan", headers=h)
    assert r.status_code == 200, r.text
    return r.json()["summary"]["discovery"]


def _auto(client, h, only_heartbeat_apps=False):
    assert client.put("/api/v1/settings/discovery.auto_approve", json={"value": True}, headers=h).status_code == 200
    assert client.put("/api/v1/settings/discovery.monitor_only_heartbeat_apps", json={"value": only_heartbeat_apps},
                      headers=h).status_code == 200


def test_brokers_from_index_names_and_only_heartbeat_apps_monitored(client, admin, es, sf):
    """Optional mode (discovery.monitor_only_heartbeat_apps = true): log-only applications are set aside."""
    t = now()
    _seed(es, t)
    _auto(client, admin, only_heartbeat_apps=True)
    stats = _scan(client, admin)
    assert sorted(stats["auto_created_brokers"]) == ["KEDIA", "UNIVEST"]  # metricbeat is never a broker
    assert sorted(stats["auto_approved"]) == ["KEDIA/AT_Trades", "KEDIA/OrdersStatus_Update",
                                              "UNIVEST/OrdersStatus_Update"]
    assert stats["set_aside_no_heartbeat"] == 3  # BinFileWriting, RMSApp, and DHAN DailyReport (no broker)
    with sf() as db:
        rules = {(s.broker.code, s.index_pattern, s.identity_field) for s in db.query(BrokerSource)}
        assert rules == {("KEDIA", "kedia-*", None), ("UNIVEST", "univest-*", None)}
        assert db.query(Broker).count() == 2
        aside = db.query(DiscoveryRecord).filter_by(status="REJECTED").all()
        assert {r.application_name for r in aside} == {"BinFileWriting", "RMSApp", "DailyReport"}
        assert all(r.reviewed_by == "auto-discovery" for r in aside)
    # nothing left waiting for a person
    assert client.get("/api/v1/discovery?status=PENDING_APPROVAL", headers=admin).json()["total"] == 0
    HeartbeatEngine(sf, es).run_cycle(force=True)
    with sf() as db:
        st = {(a.broker.code, a.name): db.get(HeartbeatState, a.id).status for a in db.query(Application)}
    assert st == {("KEDIA", "AT_Trades"): "HEALTHY", ("KEDIA", "OrdersStatus_Update"): "HEALTHY",
                  ("UNIVEST", "OrdersStatus_Update"): "HEALTHY"}
    assert _scan(client, admin)["auto_created_brokers"] == []  # stable on rescan


def test_same_app_name_isolated_by_index(client, admin, es, sf):
    """OrdersStatus_Update runs for both KEDIA and UNIVEST; UNIVEST's heartbeats must not
    keep KEDIA's copy UP."""
    t = now()
    kedia, univest = _seed(es, t - timedelta(minutes=5))  # kedia's last heartbeat 5 min ago
    _auto(client, admin)
    _scan(client, admin)
    for k in range(3):  # only univest keeps beating
        univest.add(serilog_doc(t - timedelta(seconds=10 * k), "OrdersStatus_Update", None, None, "HeartBeat : OK",
                                ip=None))
    HeartbeatEngine(sf, es).run_cycle(force=True)
    with sf() as db:
        st = {(a.broker.code, a.name): db.get(HeartbeatState, a.id).status
              for a in db.query(Application).filter_by(name="OrdersStatus_Update")}
    assert st == {("KEDIA", "OrdersStatus_Update"): "UNHEALTHY", ("UNIVEST", "OrdersStatus_Update"): "HEALTHY"}


def test_set_aside_app_is_reopened_when_heartbeats_start(client, admin, es, sf):
    t = now()
    kedia, _ = _seed(es, t)
    _auto(client, admin, only_heartbeat_apps=True)
    _scan(client, admin)
    kedia.add(serilog_doc(t, "BinFileWriting", None, None, "HeartBeat : OK", ip=None))
    stats = _scan(client, admin)
    assert "KEDIA/BinFileWriting" in stats["auto_approved"]


def test_index_brokers_can_be_switched_off(client, admin, es, sf):
    _seed(es, now())
    _auto(client, admin)
    assert client.put("/api/v1/settings/discovery.broker_from_index_name", json={"value": False},
                      headers=admin).status_code == 200
    stats = _scan(client, admin)
    assert stats["auto_created_brokers"] == []
    recs = client.get("/api/v1/discovery?status=PENDING_APPROVAL", headers=admin).json()["items"]
    assert recs and {r["record_type"] for r in recs} == {"UNKNOWN_BROKER"}


def test_lookback_default_upgraded_only_if_untouched(sf):
    from app.models import SystemSetting
    from app.services.settings_service import ensure_defaults, get_setting

    with sf() as db:
        db.merge(SystemSetting(key="discovery.lookback_minutes", value=60, description="", updated_by="system"))
        db.commit()
        ensure_defaults(db)
        db.commit()
        assert get_setting(db, "discovery.lookback_minutes") == 10080
        db.merge(SystemSetting(key="discovery.lookback_minutes", value=60, description="", updated_by="admin"))
        db.commit()
        ensure_defaults(db)
        db.commit()
        assert get_setting(db, "discovery.lookback_minutes") == 60  # an administrator's choice is kept


def test_default_every_application_of_every_broker_is_monitored(client, admin, es, sf):
    """Default: all applications in each broker's indices get a card. Heartbeat -> UP, none -> DOWN."""
    from app.models import HeartbeatState
    from app.monitoring.engine import HeartbeatEngine

    t = now()
    _seed(es, t)
    _auto(client, admin)
    stats = _scan(client, admin)
    assert sorted(stats["auto_created_brokers"]) == ["DHAN", "KEDIA", "UNIVEST"]  # dhan has logs, no heartbeats
    assert sorted(stats["auto_approved"]) == ["DHAN/DailyReport", "KEDIA/AT_Trades", "KEDIA/BinFileWriting",
                                              "KEDIA/OrdersStatus_Update", "UNIVEST/OrdersStatus_Update",
                                              "UNIVEST/RMSApp"]
    assert client.get("/api/v1/discovery?status=PENDING_APPROVAL", headers=admin).json()["total"] == 0
    HeartbeatEngine(sf, es).run_cycle(force=True)
    with sf() as db:
        st = {(a.broker.code, a.name): db.get(HeartbeatState, a.id).status for a in db.query(Application)}
    assert st == {("KEDIA", "AT_Trades"): "HEALTHY", ("KEDIA", "OrdersStatus_Update"): "HEALTHY",
                  ("KEDIA", "BinFileWriting"): "UNHEALTHY", ("UNIVEST", "OrdersStatus_Update"): "HEALTHY",
                  ("UNIVEST", "RMSApp"): "UNHEALTHY", ("DHAN", "DailyReport"): "UNHEALTHY"}


def test_switching_to_all_apps_brings_back_set_aside_ones(client, admin, es, sf):
    _seed(es, now())
    _auto(client, admin, only_heartbeat_apps=True)
    assert _scan(client, admin)["set_aside_no_heartbeat"] == 3
    _auto(client, admin, only_heartbeat_apps=False)
    stats = _scan(client, admin)
    assert {"KEDIA/BinFileWriting", "UNIVEST/RMSApp", "DHAN/DailyReport"} <= set(stats["auto_approved"])


def test_upgrade_switches_untouched_installs_to_all_apps(sf):
    from app.models import SystemSetting
    from app.services.settings_service import ensure_defaults, get_setting

    with sf() as db:
        db.merge(SystemSetting(key="discovery.monitor_only_heartbeat_apps", value=True, description="",
                               updated_by="system"))
        db.commit()
        ensure_defaults(db)
        db.commit()
        assert get_setting(db, "discovery.monitor_only_heartbeat_apps") is False


def test_same_app_in_several_daily_indices_first_run(client, admin, es, sf):
    """Real-server regression (2026-11-17): a fresh install reading 7 days of logs sees the same
    application in several daily indices (dhan-2026.11.12, dhan-2026.11.13, ...). Discovery must
    not crash with a duplicate key, and every broker and application must appear."""
    t = now()
    for d in range(4):
        day = (t - timedelta(days=d)).strftime("%Y.%m.%d")
        dhan = es.add_index(f"dhan-{day}", FILEBEAT_SERILOG_PROPS)
        kedia = es.add_index(f"kedia-{day}", FILEBEAT_SERILOG_PROPS)
        ts = t - timedelta(days=d, seconds=20)
        dhan.add(serilog_doc(ts, "AT_Trades", None, None, "Exe Started.", ip=None))
        kedia.add(serilog_doc(ts, "AT_Trades", None, None, "HeartBeat : OK", ip=None))
        kedia.add(serilog_doc(ts, "BinFileWriting", None, None, "Exe Closed.", ip=None))
    _auto(client, admin)
    stats = _scan(client, admin)
    assert sorted(stats["auto_created_brokers"]) == ["DHAN", "KEDIA"]
    assert sorted(stats["auto_approved"]) == ["DHAN/AT_Trades", "KEDIA/AT_Trades", "KEDIA/BinFileWriting"]
    with sf() as db:
        assert db.query(DiscoveryRecord).count() == 3
    assert _scan(client, admin)["auto_created_brokers"] == []  # rescan is stable
    with sf() as db:
        assert db.query(DiscoveryRecord).count() == 3
        assert db.query(Application).count() == 3
