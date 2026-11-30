"""Heartbeat engine tests against the MOCK Elasticsearch with a controllable clock."""
from datetime import time, timedelta

import pytest

from app.models import Alert, HeartbeatEvent, HeartbeatState
from app.monitoring.engine import HeartbeatEngine
from tests.fake_es import FILEBEAT_SERILOG_PROPS, serilog_doc
from tests.helpers import create_broker, kedia_rule, now


class Clock:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t

    def advance(self, seconds):
        self.t = self.t + timedelta(seconds=seconds)


@pytest.fixture
def setup(client, admin, es, sf):
    t0 = now() - timedelta(minutes=10)  # keep simulated time in the past of the real clock
    idx = es.add_index(f"kedia-logs-{t0:%Y.%m.%d}", FILEBEAT_SERILOG_PROPS)
    broker = create_broker(client, admin, sources=kedia_rule())
    app = client.post("/api/v1/applications", json={"broker_id": broker["id"], "name": "strategies_create"},
                      headers=admin).json()
    clock = Clock(t0)
    engine = HeartbeatEngine(sf, es, clock)

    def beat(at=None, app_name="strategies_create", broker_value="KEDIA", host="ip-10-20-1-15"):
        idx.add(serilog_doc(at or clock.t, app_name, host, broker_value, "HeartBeat : OK"))

    return {"idx": idx, "broker": broker, "app": app, "clock": clock, "engine": engine, "beat": beat}


def state(sf, app_id):
    with sf() as db:
        return db.get(HeartbeatState, app_id)


def alerts(sf, **flt):
    with sf() as db:
        return db.query(Alert).filter_by(**flt).order_by(Alert.id).all()


def test_never_received_is_down(setup, sf):
    """Every application is monitored; one that never logs HeartBeat : OK is DOWN, with one incident."""
    setup["engine"].run_cycle(force=True)
    s = state(sf, setup["app"]["id"])
    assert s.status == "UNHEALTHY" and s.last_heartbeat_at is None
    assert "No HeartBeat : OK received" in s.status_reason
    assert len(alerts(sf, alert_type="HEARTBEAT_TIMEOUT")) == 1
    setup["engine"].run_cycle(force=True)
    assert len(alerts(sf, alert_type="HEARTBEAT_TIMEOUT")) == 1  # not repeated


def test_never_received_is_unknown_when_switched_off(setup, sf, client, admin):
    assert client.put("/api/v1/settings/heartbeat.never_seen_is_down", json={"value": False},
                      headers=admin).status_code == 200
    setup["engine"].run_cycle(force=True)
    s = state(sf, setup["app"]["id"])
    assert s.status == "UNKNOWN" and s.last_heartbeat_at is None
    assert not alerts(sf)


def test_heartbeat_received_healthy(setup, sf):
    setup["beat"](setup["clock"].t - timedelta(seconds=3))
    setup["engine"].run_cycle(force=True)
    s = state(sf, setup["app"]["id"])
    assert s.status == "HEALTHY" and s.last_heartbeat_host == "ip-10-20-1-15"
    assert s.last_heartbeat_at == setup["clock"].t - timedelta(seconds=3)  # event timestamp, not poll time


def test_other_broker_identity_not_counted(setup, sf):
    setup["beat"](setup["clock"].t, broker_value="BRK9")  # same app name, different broker
    setup["beat"](setup["clock"].t, app_name="AT_Trades")
    setup["engine"].run_cycle(force=True)
    s = state(sf, setup["app"]["id"])
    assert s.status == "UNHEALTHY" and s.last_heartbeat_at is None  # the other broker's heartbeat did not count


def test_timeout_then_single_incident_then_recovery(setup, sf):
    c, e = setup["clock"], setup["engine"]
    setup["beat"](c.t)
    e.run_cycle(force=True)
    assert state(sf, setup["app"]["id"]).status == "HEALTHY"
    for _ in range(8):  # 80 seconds of silence, poll every 10s
        c.advance(10)
        e.run_cycle()
    s = state(sf, setup["app"]["id"])
    assert s.status == "UNHEALTHY"
    timeouts = alerts(sf, alert_type="HEARTBEAT_TIMEOUT")
    assert len(timeouts) == 1 and timeouts[0].status == "OPEN"  # deduplicated across cycles
    assert timeouts[0].title == "Kedia / strategies_create: heartbeat timeout"
    c.advance(5)
    setup["beat"](c.t)
    c.advance(1)
    e.run_cycle(force=True)
    assert state(sf, setup["app"]["id"]).status == "HEALTHY"
    t = alerts(sf, alert_type="HEARTBEAT_TIMEOUT")[0]
    assert t.status == "RESOLVED" and t.resolved_at is not None
    rec = alerts(sf, alert_type="HEARTBEAT_RECOVERY")
    assert len(rec) == 1 and rec[0].related_alert_id == t.id
    assert rec[0].description.startswith("Heartbeat resumed after")
    # a second outage creates a new incident (one per failure period)
    for _ in range(5):
        c.advance(10)
        e.run_cycle()
    assert len(alerts(sf, alert_type="HEARTBEAT_TIMEOUT")) == 2


def test_duplicate_heartbeat_events(setup, sf):
    ts = setup["clock"].t - timedelta(seconds=2)
    for _ in range(4):
        setup["beat"](ts)
    setup["engine"].run_cycle(force=True)
    setup["clock"].advance(10)
    setup["engine"].run_cycle(force=True)
    with sf() as db:
        n = db.query(HeartbeatEvent).filter_by(application_id=setup["app"]["id"], event_type="HEARTBEAT").count()
    assert n == 1


def test_delayed_and_out_of_order_events(setup, sf):
    c, e = setup["clock"], setup["engine"]
    setup["beat"](c.t - timedelta(seconds=1))
    e.run_cycle(force=True)
    latest = state(sf, setup["app"]["id"]).last_heartbeat_at
    # an older event arrives late (ingestion delay) - recorded, but last heartbeat does not move back
    setup["beat"](c.t - timedelta(seconds=20))
    c.advance(10)
    e.run_cycle()
    s = state(sf, setup["app"]["id"])
    assert s.last_heartbeat_at == latest
    with sf() as db:
        assert db.query(HeartbeatEvent).filter_by(application_id=setup["app"]["id"], event_type="HEARTBEAT").count() == 2


def test_delayed_event_prevents_false_timeout(setup, sf):
    """Event timestamped within timeout but indexed late is still honoured at evaluation time."""
    c, e = setup["clock"], setup["engine"]
    setup["beat"](c.t)
    e.run_cycle(force=True)
    c.advance(25)
    setup["beat"](c.t - timedelta(seconds=5))  # arrives late but is fresh by event time
    c.advance(10)
    e.run_cycle()
    assert state(sf, setup["app"]["id"]).status == "HEALTHY"


def test_future_dated_events_ignored(setup, sf):
    setup["beat"](setup["clock"].t + timedelta(hours=2))
    setup["engine"].run_cycle(force=True)
    s = state(sf, setup["app"]["id"])
    assert s.last_heartbeat_at is None and s.status == "UNHEALTHY"  # the future-dated beat was not counted


def test_elasticsearch_unavailable_does_not_mark_unhealthy(setup, sf, es):
    c, e = setup["clock"], setup["engine"]
    setup["beat"](c.t)
    e.run_cycle(force=True)
    es.available = False
    for _ in range(10):
        c.advance(10)
        r = e.run_cycle()
    assert r.es_available is False
    s = state(sf, setup["app"]["id"])
    assert s.status == "HEALTHY"  # frozen, not falsely UNHEALTHY
    assert "Elasticsearch unavailable" in (s.last_error or "")
    es_alerts = alerts(sf, alert_type="ELASTICSEARCH_CONNECTION_FAILURE", status="OPEN")
    assert len(es_alerts) == 1 and not alerts(sf, alert_type="HEARTBEAT_TIMEOUT")
    es.available = True
    setup["beat"](c.t)
    c.advance(1)
    e.run_cycle(force=True)
    assert not alerts(sf, alert_type="ELASTICSEARCH_CONNECTION_FAILURE", status="OPEN")
    assert state(sf, setup["app"]["id"]).status == "HEALTHY"


def test_genuine_outage_during_es_outage_detected_after_recovery(setup, sf, es):
    c, e = setup["clock"], setup["engine"]
    setup["beat"](c.t)
    e.run_cycle(force=True)
    es.available = False
    c.advance(120)
    e.run_cycle()
    es.available = True
    c.advance(10)
    e.run_cycle()
    assert state(sf, setup["app"]["id"]).status == "UNHEALTHY"


def test_query_error_is_monitoring_error_not_app_failure(setup, sf, es):
    c, e = setup["clock"], setup["engine"]
    setup["beat"](c.t)
    e.run_cycle(force=True)
    es.fail_queries = True
    for _ in range(6):
        c.advance(10)
        e.run_cycle()
    s = state(sf, setup["app"]["id"])
    assert s.status == "HEALTHY" and s.consecutive_errors >= 6 and "mock failure" in s.last_error
    with sf() as db:  # error event recorded once, not every cycle
        assert db.query(HeartbeatEvent).filter_by(application_id=setup["app"]["id"],
                                                  event_type="MONITOR_ERROR").count() == 1


def test_index_pattern_matching_nothing_is_config_error(client, admin, es, sf):
    b = create_broker(client, admin, "B3", "Broker 3", sources=[{"index_pattern": "nothing-here-*"}])
    app = client.post("/api/v1/applications", json={"broker_id": b["id"], "name": "x"}, headers=admin).json()
    clock = Clock(now())
    e = HeartbeatEngine(sf, es, clock)
    for _ in range(6):
        e.run_cycle(force=True)
        clock.advance(10)
    s = state(sf, app["id"])
    assert s.status == "UNKNOWN" and "matches no indices" in s.last_error


def test_monitoring_schedule_suppresses_out_of_hours_alerts(setup, sf, client, admin):
    from zoneinfo import ZoneInfo

    c, e = setup["clock"], setup["engine"]
    local = c.t.astimezone(ZoneInfo("Asia/Kolkata"))
    # a window that ended one hour ago (today only)
    start = (local - timedelta(hours=3)).time().replace(second=0, microsecond=0)
    end = (local - timedelta(hours=1)).time().replace(second=0, microsecond=0)
    if start > end:  # avoid crossing midnight in this test
        start, end = time(0, 0), time(0, 1)
    r = client.post("/api/v1/schedules", headers=admin, json={
        "name": "Market hours", "timezone": "Asia/Kolkata", "days_of_week": [local.weekday()],
        "start_time": start.isoformat(), "end_time": end.isoformat()})
    assert r.status_code == 201, r.text
    client.put(f"/api/v1/applications/{setup['app']['id']}", json={"schedule_id": r.json()["id"]}, headers=admin)
    setup["beat"](c.t - timedelta(minutes=30))
    e.run_cycle(force=True)
    s = state(sf, setup["app"]["id"])
    assert s.status == "UNKNOWN" and s.in_schedule is False and "Outside monitoring schedule" in s.status_reason
    assert not alerts(sf, alert_type="HEARTBEAT_TIMEOUT")


def test_schedule_window_logic():
    from datetime import datetime, timezone

    from app.models import MonitoringSchedule
    from app.monitoring.schedule import window_status

    s = MonitoringSchedule(timezone="Asia/Kolkata", days_of_week=[0, 1, 2, 3, 4], start_time=time(9, 0),
                           end_time=time(15, 30), is_24x7=False, enabled=True)
    mon_10am_ist = datetime(2026, 11, 9, 4, 30, tzinfo=timezone.utc)
    inside, start = window_status(s, mon_10am_ist)
    assert inside and start == datetime(2026, 11, 9, 3, 30, tzinfo=timezone.utc)
    assert window_status(s, datetime(2026, 11, 8, 4, 30, tzinfo=timezone.utc))[0] is False  # Sunday
    night = MonitoringSchedule(timezone="Asia/Kolkata", days_of_week=[0], start_time=time(21, 0),
                               end_time=time(6, 0), is_24x7=False, enabled=True)
    tue_2am_ist = datetime(2026, 11, 9, 20, 30, tzinfo=timezone.utc)  # Tue 02:00 IST
    assert window_status(night, tue_2am_ist)[0] is True


def test_restart_recovery_no_duplicate_incident(setup, sf, es):
    c = setup["clock"]
    setup["beat"](c.t)
    setup["engine"].run_cycle(force=True)
    for _ in range(5):
        c.advance(10)
        setup["engine"].run_cycle()
    assert len(alerts(sf, alert_type="HEARTBEAT_TIMEOUT")) == 1
    restarted = HeartbeatEngine(sf, es, c)  # fresh process, state from DB
    for _ in range(5):
        c.advance(10)
        restarted.run_cycle()
    assert len(alerts(sf, alert_type="HEARTBEAT_TIMEOUT")) == 1
    assert state(sf, setup["app"]["id"]).status == "UNHEALTHY"


def test_disabled_application(setup, sf, client, admin):
    client.post(f"/api/v1/applications/{setup['app']['id']}/disable", headers=admin)
    setup["engine"].run_cycle(force=True)
    assert state(sf, setup["app"]["id"]).status == "DISABLED"


def test_history_and_availability_api(setup, sf, client, admin):
    c, e = setup["clock"], setup["engine"]
    setup["beat"](c.t)
    e.run_cycle(force=True)
    for _ in range(5):
        c.advance(10)
        e.run_cycle()
    r = client.get(f"/api/v1/monitoring/applications/{setup['app']['id']}/history?range=24h", headers=admin)
    assert r.status_code == 200, r.text
    body = r.json()
    kinds = [x["to_status"] for x in body["events"]["items"] if x["event_type"] == "STATUS_CHANGE"]
    assert "UNHEALTHY" in kinds and "HEALTHY" in kinds
    assert body["timeline"] and body["availability"]["incident_count"] == 1
    r = client.get(f"/api/v1/monitoring/applications/{setup['app']['id']}/history",
                   params={"range": "custom", "start": "2026-01-01T00:00:00Z"}, headers=admin)
    assert r.status_code == 400
