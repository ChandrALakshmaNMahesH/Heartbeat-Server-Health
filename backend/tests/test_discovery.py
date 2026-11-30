from tests.conftest import login, make_user
from tests.helpers import create_broker, kedia_rule, seed_es


def _scan(client, h):
    r = client.post("/api/v1/discovery/scan", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def _pending(client, h, **params):
    return client.get("/api/v1/discovery", params={"status": "PENDING_APPROVAL", "page_size": 200, **params},
                      headers=h).json()["items"]


def test_discovery_scan_creates_pending_records_only(client, admin, es, sf):
    seed_es(es)
    create_broker(client, admin, sources=kedia_rule())
    run = _scan(client, admin)
    assert run["kind"] == "DISCOVERY" and run["summary"]["discovery"]["new_records"] > 0
    recs = _pending(client, admin)
    names = {(r["application_name"], r["record_type"]) for r in recs}
    assert ("AT_Trades", "NEW_APPLICATION") in names
    assert ("WhiteBoxEngine", "UNKNOWN_BROKER") in names  # no broker identity -> unresolved
    # nothing entered monitoring automatically
    assert client.get("/api/v1/applications", headers=admin).json()["total"] == 0


def test_rescan_does_not_duplicate(client, admin, es):
    seed_es(es)
    create_broker(client, admin, sources=kedia_rule())
    _scan(client, admin)
    n = len(_pending(client, admin))
    run = _scan(client, admin)
    assert len(_pending(client, admin)) == n
    assert run["summary"]["discovery"]["new_records"] == 0


def test_discovery_approval_creates_monitored_application(client, admin, es):
    seed_es(es)
    kedia = create_broker(client, admin, sources=kedia_rule())
    _scan(client, admin)
    rec = next(r for r in _pending(client, admin) if r["application_name"] == "AT_Trades")
    detail = client.get(f"/api/v1/discovery/{rec['id']}", headers=admin).json()
    assert detail["sample_document"]["_source"]["fields"]["Application"] == "AT_Trades"
    r = client.post(f"/api/v1/discovery/{rec['id']}/approve", json={}, headers=admin)
    assert r.status_code == 200, r.text
    app = r.json()["application"]
    assert app["broker"]["code"] == "KEDIA" and app["discovered"] is True and app["state"]["status"] == "UNKNOWN"
    assert app["index_pattern"] == "kedia-logs-*" and app["application_field"] == "fields.Application"
    src = client.get(f"/api/v1/sources/investigations/{rec['source_investigation_id']}", headers=admin).json()
    assert src["status"] == "CONFIRMED" and src["broker_id"] == kedia["id"]
    assert client.post(f"/api/v1/discovery/{rec['id']}/approve", json={}, headers=admin).status_code == 409
    # re-scan: now monitored, not re-proposed
    _scan(client, admin)
    assert not [r for r in _pending(client, admin) if r["application_name"] == "AT_Trades"]


def test_unknown_broker_requires_assignment(client, admin, es):
    seed_es(es)
    b2 = create_broker(client, admin, "BRK2", "Broker 2")
    _scan(client, admin)
    rec = next(r for r in _pending(client, admin) if r["index_pattern"] == "broker2-app-*")
    assert rec["record_type"] == "UNKNOWN_BROKER" and rec["suggested_broker"] is None
    r = client.post(f"/api/v1/discovery/{rec['id']}/approve", json={}, headers=admin)
    assert r.status_code == 400
    r = client.post(f"/api/v1/discovery/{rec['id']}/approve", json={"broker_id": b2["id"], "timeout_seconds": 60},
                    headers=admin)
    assert r.status_code == 200 and r.json()["application"]["timeout_seconds"] == 60


def test_discovery_rejection_requires_reason_and_sticks(client, admin, es):
    seed_es(es)
    _scan(client, admin)
    rec = _pending(client, admin)[0]
    assert client.post(f"/api/v1/discovery/{rec['id']}/reject", json={"reason": ""}, headers=admin).status_code == 422
    r = client.post(f"/api/v1/discovery/{rec['id']}/reject", json={"reason": "test instance"}, headers=admin)
    assert r.status_code == 200 and r.json()["status"] == "REJECTED" and r.json()["rejection_reason"] == "test instance"
    _scan(client, admin)
    again = client.get(f"/api/v1/discovery/{rec['id']}", headers=admin).json()
    assert again["status"] == "REJECTED" and again["seen_count"] >= 2


def test_broker_admin_approval_permission(client, admin, es, sf):
    seed_es(es)
    kedia = create_broker(client, admin, sources=kedia_rule())
    _scan(client, admin)
    make_user(sf, "noapprove", "BROKER_ADMIN", [(kedia["id"], False)])
    make_user(sf, "approver", "BROKER_ADMIN", [(kedia["id"], True)])
    rec = next(r for r in _pending(client, admin) if r["application_name"] == "AT_Trades")
    h1, h2 = login(client, "noapprove"), login(client, "approver")
    assert client.post(f"/api/v1/discovery/{rec['id']}/approve", json={}, headers=h1).status_code == 403
    assert client.post(f"/api/v1/discovery/{rec['id']}/approve", json={}, headers=h2).status_code == 200
    unknown = next(r for r in _pending(client, admin) if r["record_type"] == "UNKNOWN_BROKER")
    r = client.post(f"/api/v1/discovery/{unknown['id']}/approve", json={"broker_id": kedia["id"]}, headers=h2)
    assert r.status_code == 404  # unresolved records are Super Admin territory


def test_new_source_for_existing_application(client, admin, es):
    from datetime import timedelta

    from tests.fake_es import serilog_doc
    from tests.helpers import now

    kedia_idx, _ = seed_es(es)
    create_broker(client, admin, sources=kedia_rule())
    _scan(client, admin)
    rec = next(r for r in _pending(client, admin) if r["application_name"] == "AT_Trades")
    client.post(f"/api/v1/discovery/{rec['id']}/approve", json={}, headers=admin)
    kedia_idx.add(serilog_doc(now() - timedelta(seconds=5), "AT_Trades", "ip-10-20-1-77", "KEDIA", "HeartBeat : OK",
                              ip="10.20.1.77"))
    _scan(client, admin)
    new = [r for r in _pending(client, admin) if r["application_name"] == "AT_Trades"]
    assert len(new) == 1 and new[0]["record_type"] == "NEW_SOURCE" and new[0]["hostname"] == "ip-10-20-1-77"
    r = client.post(f"/api/v1/discovery/{new[0]['id']}/approve", json={}, headers=admin)
    assert r.status_code == 200
    assert client.get("/api/v1/applications?q=AT_Trades", headers=admin).json()["total"] == 1
