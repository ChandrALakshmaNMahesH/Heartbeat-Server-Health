"""Automatic mode: new brokers and applications are added without manual approval."""
from datetime import timedelta

from app.models import Application, Broker, HeartbeatState
from app.monitoring.engine import HeartbeatEngine
from tests.fake_es import serilog_doc
from tests.helpers import create_broker, kedia_rule, now, seed_es


def _auto_on(client, h):
    r = client.put("/api/v1/settings/discovery.auto_approve", json={"value": True}, headers=h)
    assert r.status_code == 200


def _scan(client, h):
    r = client.post("/api/v1/discovery/scan", headers=h)
    assert r.status_code == 200, r.text
    return r.json()["summary"]["discovery"]


def test_new_broker_and_apps_added_automatically(client, admin, es, sf):
    seed_es(es)
    _auto_on(client, admin)
    stats = _scan(client, admin)
    assert stats["auto_created_brokers"] == ["KEDIA"]
    # 4 applications carry fields.Broker=KEDIA; WhiteBoxEngine logs have no broker field.
    # Every application is monitored, including TickDataPL_Calc_inmemLive which never logs a heartbeat
    assert len(stats["auto_approved"]) == 4
    assert "set_aside_no_heartbeat" not in stats
    with sf() as db:
        b = db.query(Broker).filter_by(code="KEDIA").one()
        assert b.created_by == "auto-discovery"
        assert [(s.identity_field, s.identity_value) for s in b.sources] == [("fields.Broker", "KEDIA")]
        names = {a.name for a in db.query(Application).filter_by(broker_id=b.id)}
        assert names == {"OrdersStatus_Update", "AT_Trades", "strategies_create", "TickDataPL_Calc_inmemLive"}
    recs = client.get("/api/v1/discovery?status=PENDING_APPROVAL", headers=admin).json()["items"]
    # logs without any broker field cannot be assigned automatically -> still waiting for a person
    assert {r["record_type"] for r in recs} == {"UNKNOWN_BROKER"}
    assert {r["broker_value"] for r in recs} == {None}
    log = client.get("/api/v1/audit-logs?action=auto", headers=admin).json()["items"]
    assert any(x["action"] == "broker.auto_create" for x in log)


def test_second_broker_appears_later_and_is_monitored(client, admin, es, sf):
    kedia_idx, _ = seed_es(es)
    _auto_on(client, admin)
    _scan(client, admin)
    t = now()
    for k in range(3):
        kedia_idx.add(serilog_doc(t - timedelta(seconds=5 * k), "AT_Trades", "zerodha-app-01", "ZERODHA", "HeartBeat : OK",
                                  ip="10.30.0.7"))
    stats = _scan(client, admin)
    assert stats["auto_created_brokers"] == ["ZERODHA"]
    assert "ZERODHA/AT_Trades" in stats["auto_approved"]
    HeartbeatEngine(sf, es).run_cycle(force=True)
    with sf() as db:
        z = db.query(Broker).filter_by(code="ZERODHA").one()
        app = db.query(Application).filter_by(broker_id=z.id, name="AT_Trades").one()
        assert db.get(HeartbeatState, app.id).status == "HEALTHY"
        # same application name under Kedia is a separate application
        assert db.query(Application).filter_by(name="AT_Trades").count() == 2
    assert _scan(client, admin)["auto_created_brokers"] == []  # no duplicates on rescan


def test_existing_broker_reused_not_duplicated(client, admin, es, sf):
    seed_es(es)
    create_broker(client, admin, sources=kedia_rule())
    _auto_on(client, admin)
    stats = _scan(client, admin)
    assert stats["auto_created_brokers"] == []
    with sf() as db:
        assert db.query(Broker).count() == 1


def test_conflicting_sources_not_auto_approved(client, admin, es, sf):
    kedia_idx, _ = seed_es(es)
    kedia_idx.add(serilog_doc(now(), "AT_Trades", "ip-10-20-1-15", "BRK9", "HeartBeat : OK"))
    create_broker(client, admin, sources=kedia_rule())
    _auto_on(client, admin)
    stats = _scan(client, admin)
    assert not any(x.endswith("/AT_Trades") for x in stats["auto_approved"])
    with sf() as db:
        assert db.query(Application).filter_by(name="AT_Trades").count() == 0


def test_manual_mode_when_switched_off(client, admin, es, sf):
    seed_es(es)  # conftest leaves automatic mode OFF
    stats = _scan(client, admin)
    assert "auto_created_brokers" not in stats
    with sf() as db:
        assert db.query(Broker).count() == 0 and db.query(Application).count() == 0


def test_auto_mode_is_default_setting():
    from app.services.settings_service import _defaults

    assert _defaults()["discovery.auto_approve"][0] is True
