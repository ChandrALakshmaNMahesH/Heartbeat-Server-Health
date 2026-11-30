from tests.helpers import create_broker, kedia_rule, seed_es


def _scan(client, headers, **kw):
    r = client.post("/api/v1/sources/investigations/scan", json=kw, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def _sources(client, headers, **params):
    r = client.get("/api/v1/sources/investigations", params={"page_size": 200, **params}, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["items"]


def test_elasticsearch_connection_and_index_discovery(client, admin, es):
    seed_es(es)
    r = client.get("/api/v1/sources/indices", headers=admin)
    assert r.status_code == 200, r.text
    body = r.json()
    names = {i["index"] for i in body["items"]}
    assert any(n.startswith("kedia-logs-") for n in names) and "legacy-misc" in names
    assert ".kibana_1" not in names  # hidden/system indices excluded
    kedia = next(i for i in body["items"] if i["index"].startswith("kedia-logs-"))
    assert kedia["timestamp_field"] == "@timestamp" and kedia["latest_document_at"] is not None
    assert kedia["detected_fields"]["application"] == "fields.Application"
    legacy = next(i for i in body["items"] if i["index"] == "legacy-misc")
    assert legacy["timestamp_field"] is None and legacy["latest_document_at"] is None
    assert {"kedia-logs-*", "broker2-app-*"} <= {p["pattern"] for p in body["patterns"]}


def test_mapping_inspection(client, admin, es):
    seed_es(es)
    r = client.get("/api/v1/sources/indices/broker2-app-*/mappings", headers=admin)
    assert r.status_code == 200
    idx = r.json()["indices"][0]
    fields = {f["field"]: f for f in idx["fields"]}
    assert fields["application"]["is_candidate"] and fields["hostname"]["aggregatable_as"] == "hostname"
    assert idx["resolved_roles"]["broker"] is None
    assert client.get("/api/v1/sources/indices/no-such-*/mappings", headers=admin).status_code == 404
    assert client.get("/api/v1/sources/indices/bad%20name/mappings", headers=admin).status_code == 400


def test_documents_are_time_bounded_and_filterable(client, admin, es):
    kedia, _ = seed_es(es)
    r = client.get(f"/api/v1/sources/indices/{kedia.name}/documents",
                   params={"application": "AT_Trades", "heartbeat_only": True}, headers=admin)
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    assert len(items) == 3 and all(d["_source"]["fields"]["Application"] == "AT_Trades" for d in items)
    rng = es.calls[-1][1][1]["query"]["bool"]["filter"][0]["range"]["@timestamp"]
    assert "gte" in rng and "lte" in rng  # never unbounded
    r = client.get("/api/v1/sources/indices/legacy-misc/documents", headers=admin)
    assert r.status_code == 400  # no timestamp -> refuse unbounded listing
    r = client.get(f"/api/v1/sources/indices/{kedia.name}/documents",
                   params={"start": "2026-01-01T00:00:00Z", "end": "2026-02-01T00:00:00Z"}, headers=admin)
    assert r.status_code == 400  # > 7 days


def test_source_investigation_identifies_hosts_and_ips(client, admin, es):
    seed_es(es)
    run = _scan(client, admin, lookback_hours=24)
    assert run["status"] == "PARTIAL"  # legacy-misc has no timestamp -> warning, not scanned
    assert any("legacy-misc" in w for w in run["summary"]["warnings"])
    srcs = _sources(client, admin)
    at = [s for s in srcs if s["application_name"] == "AT_Trades"]
    assert len(at) == 1
    s = at[0]
    assert s["hostname"] == "ip-10-20-1-15" and s["host_ips"] == ["10.20.1.15"]
    assert s["broker_value"] == "KEDIA" and s["environment"] == "production"
    assert s["agent_name"] == "ip-10-20-1-15" and s["agent_type"] == "filebeat"
    assert s["heartbeat_count"] == 3 and s["other_count"] == 1 and s["document_count"] == 4
    assert s["first_seen_at"] and s["last_seen_at"] and s["latest_message"]
    # no broker configured yet -> nothing assigned automatically
    assert s["status"] == "UNRESOLVED" and s["broker_id"] is None
    # hosts inventory populated from real fields only
    hosts = client.get("/api/v1/hosts", headers=admin).json()["items"]
    h = next(x for x in hosts if x["hostname"] == "ip-10-20-1-15")
    assert h["private_ip"] == "10.20.1.15" and h["agent_type"] == "filebeat" and h["public_ip"] is None
    # source with no host field stays unavailable, nothing invented
    tick = [x for x in srcs if x["application_name"] == "TickDataPL_Calc_inmemLive" and x["hostname"] is None]
    assert tick and any("Hostname not available" in r for r in tick[0]["status_reasons"])


def test_known_application_not_assumed_kedia(client, admin, es):
    """strategies_create appears in two indices; a Kedia broker existing must not claim the broker2 one."""
    seed_es(es)
    create_broker(client, admin, sources=kedia_rule())
    _scan(client, admin, lookback_hours=24)
    sc = _sources(client, admin, application="strategies_create")
    by_index = {s["index_pattern"]: s for s in sc}
    assert by_index["kedia-logs-*"]["status"] == "PROBABLE"
    assert by_index["kedia-logs-*"]["suggested_broker"]["code"] == "KEDIA"
    assert by_index["kedia-logs-*"]["broker_id"] is None  # not confirmed until an admin confirms
    assert by_index["broker2-app-*"]["status"] == "UNRESOLVED"
    assert by_index["broker2-app-*"]["suggested_broker"] is None


def test_unresolved_identity_and_mapping_workflow(client, admin, es):
    seed_es(es)
    kedia = create_broker(client, admin, sources=kedia_rule())
    b2 = create_broker(client, admin, "BRK2", "Broker 2")
    _scan(client, admin, lookback_hours=24)
    src = next(s for s in _sources(client, admin, application="strategies_create") if s["index_pattern"] == "broker2-app-*")
    r = client.post("/api/v1/sources/mappings", json={"source_investigation_id": src["id"], "broker_id": b2["id"],
                                                      "notes": "verified with broker 2 ops"}, headers=admin)
    assert r.status_code == 201, r.text
    m = r.json()
    assert m["status"] == "PENDING"
    assert client.post("/api/v1/sources/mappings", json={"source_investigation_id": src["id"],
                                                         "broker_id": b2["id"]}, headers=admin).status_code == 409
    r = client.post(f"/api/v1/sources/mappings/{m['id']}/confirm", json={"create_broker_source": True}, headers=admin)
    assert r.status_code == 200, r.text
    assert r.json()["confirmed_by"] == "admin"
    detail = client.get(f"/api/v1/sources/investigations/{src['id']}", headers=admin).json()
    assert detail["status"] == "CONFIRMED" and detail["broker"]["code"] == "BRK2"
    assert detail["mapping_status"] == "CONFIRMED" and detail["host"]["broker"]["code"] == "BRK2"
    assert detail["sample_document"]["_source"]["application"] == "strategies_create"
    # rule created from confirmation (dedicated pattern, no identity field available)
    b2_full = client.get(f"/api/v1/brokers/{b2['id']}", headers=admin).json()
    assert b2_full["sources"][0]["index_pattern"] == "broker2-app-*" and b2_full["sources"][0]["identity_field"] is None
    logs = client.get("/api/v1/audit-logs?action=mapping", headers=admin).json()["items"]
    assert {"mapping.propose", "mapping.confirm"} <= {x["action"] for x in logs}
    assert kedia["id"] != b2["id"]


def test_conflicting_sources_detected(client, admin, es):
    kedia_idx, _ = seed_es(es)
    from datetime import timedelta

    from tests.fake_es import serilog_doc
    from tests.helpers import now

    kedia_idx.add(serilog_doc(now() - timedelta(minutes=1), "AT_Trades", "ip-10-20-1-15", "BRK9", "HeartBeat : OK"))
    create_broker(client, admin, sources=kedia_rule())
    _scan(client, admin, lookback_hours=24)
    rows = _sources(client, admin, application="AT_Trades")
    assert {r["status"] for r in rows} == {"CONFLICTING"}


def test_ignore_source(client, admin, es):
    seed_es(es)
    _scan(client, admin, lookback_hours=24)
    src = _sources(client, admin, application="WhiteBoxEngine")[0]
    r = client.post(f"/api/v1/sources/investigations/{src['id']}/ignore", json={"reason": "test box"}, headers=admin)
    assert r.json()["status"] == "IGNORED"


def test_inventory_rollup_and_scan_history(client, admin, es):
    seed_es(es)
    _scan(client, admin, lookback_hours=24)
    inv = client.get("/api/v1/sources/inventory", headers=admin).json()["items"]
    k = next(i for i in inv if i["index_pattern"] == "kedia-logs-*")
    assert k["applications"] == 5 and k["hosts"] == 2
    scans = client.get("/api/v1/sources/scans", headers=admin).json()
    assert scans["total"] == 1 and scans["items"][0]["kind"] == "INVESTIGATION"


def test_scan_when_elasticsearch_unavailable(client, admin, es):
    es.available = False
    r = client.post("/api/v1/sources/investigations/scan", json={}, headers=admin)
    assert r.status_code == 503 and r.json()["error"]["code"] == "elasticsearch_unavailable"
    scans = client.get("/api/v1/sources/scans", headers=admin).json()["items"]
    assert scans[0]["status"] == "FAILED"


def test_broker_admin_sees_only_own_sources(client, admin, es, sf):
    from tests.conftest import login, make_user

    seed_es(es)
    kedia = create_broker(client, admin, sources=kedia_rule())
    _scan(client, admin, lookback_hours=24)
    make_user(sf, "ka", "BROKER_ADMIN", [(kedia["id"], True)])
    h = login(client, "ka")
    rows = _sources(client, h)
    assert rows and all(r["suggested_broker_id"] == kedia["id"] or r["broker_id"] == kedia["id"] for r in rows)
    assert client.get("/api/v1/sources/indices", headers=h).status_code == 403
