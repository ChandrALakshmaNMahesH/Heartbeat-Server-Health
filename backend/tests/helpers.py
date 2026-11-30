from __future__ import annotations

from datetime import datetime, timedelta, timezone

from tests.fake_es import FILEBEAT_SERILOG_PROPS, FLAT_PROPS, NO_TS_PROPS, iso, serilog_doc

KNOWN_APPS = ["OrdersStatus_Update", "AT_Trades", "strategies_create", "TickDataPL_Calc_inmemLive", "WhiteBoxEngine"]


def now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def seed_es(es, base: datetime | None = None):
    """Mock indices mimicking real shippers. Clearly synthetic test data."""
    base = base or now()
    day = base.strftime("%Y.%m.%d")
    kedia = es.add_index(f"kedia-logs-{day}", FILEBEAT_SERILOG_PROPS)
    for i, app in enumerate(KNOWN_APPS[:3]):
        for k in range(3):
            kedia.add(serilog_doc(base - timedelta(seconds=10 * k + i), app, "ip-10-20-1-15", "KEDIA", "HeartBeat : OK"))
        kedia.add(serilog_doc(base - timedelta(minutes=5), app, "ip-10-20-1-15", "KEDIA", f"{app} processed order 42"))
    # same application name, different host, no broker field -> unresolved
    kedia.add(serilog_doc(base - timedelta(minutes=2), "WhiteBoxEngine", "ip-10-20-1-99", None, "HeartBeat : OK",
                          ip="10.20.1.99"))
    # no host field at all
    kedia.add(serilog_doc(base - timedelta(minutes=3), "TickDataPL_Calc_inmemLive", None, "KEDIA", "Tick loaded"))
    other = es.add_index(f"broker2-app-{day}", FLAT_PROPS)
    for k in range(2):
        other.add({"timestamp": iso(base - timedelta(seconds=15 * k)), "application": "strategies_create",
                   "hostname": "b2-app-01", "message": "HeartBeat : OK", "log": {"level": "INFO"}})
    es.add_index("legacy-misc", NO_TS_PROPS, [{"message": "hello", "application": "x"}])
    es.add_index(".kibana_1", {"type": {"type": "keyword"}}, [{"type": "config"}])
    return kedia, other


def create_broker(client, headers, code="KEDIA", name="Kedia", sources=None, **kw):
    body = {"code": code, "name": name, **kw}
    if sources is not None:
        body["sources"] = sources
    r = client.post("/api/v1/brokers", json=body, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


def kedia_rule(day_pattern="kedia-logs-*"):
    return [{"index_pattern": day_pattern, "identity_field": "fields.Broker", "identity_value": "KEDIA"}]
