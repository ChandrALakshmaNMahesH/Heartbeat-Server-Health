from tests.helpers import create_broker


def test_broker_creation(client, admin):
    b = create_broker(client, admin, sources=[{"index_pattern": "kedia-logs-*"}])
    assert b["code"] == "KEDIA" and b["poll_interval_seconds"] is None and b["timeout_seconds"] is None  # platform defaults apply
    assert b["default_heartbeat_message"] == "HeartBeat : OK" and b["timezone"] == "Asia/Kolkata"
    assert b["sources"][0]["index_pattern"] == "kedia-logs-*"
    r = client.get(f"/api/v1/brokers/{b['id']}", headers=admin)
    assert r.status_code == 200 and r.json()["health"] == "PENDING"


def test_duplicate_broker_rejected(client, admin):
    create_broker(client, admin)
    r = client.post("/api/v1/brokers", json={"code": "kedia", "name": "Other"}, headers=admin)
    assert r.status_code == 409
    r = client.post("/api/v1/brokers", json={"code": "OTHER", "name": "KEDIA"}, headers=admin)
    assert r.status_code == 409


def test_application_creation_and_duplicate(client, admin):
    b = create_broker(client, admin, sources=[{"index_pattern": "kedia-logs-*"}])
    r = client.post("/api/v1/applications", json={"broker_id": b["id"], "name": "strategies_create"}, headers=admin)
    assert r.status_code == 201, r.text
    app = r.json()
    assert app["state"]["status"] == "UNKNOWN"  # never falsely HEALTHY
    assert app["effective"]["index_pattern"] == "kedia-logs-*"
    r = client.post("/api/v1/applications", json={"broker_id": b["id"], "name": "strategies_create"}, headers=admin)
    assert r.status_code == 409


def test_same_application_name_under_multiple_brokers(client, admin):
    b1 = create_broker(client, admin, "KEDIA", "Kedia")
    b2 = create_broker(client, admin, "BRK2", "Broker 2")
    for b in (b1, b2):
        r = client.post("/api/v1/applications", json={"broker_id": b["id"], "name": "AT_Trades"}, headers=admin)
        assert r.status_code == 201, r.text
    r = client.get("/api/v1/applications?q=AT_Trades", headers=admin)
    assert r.json()["total"] == 2


def test_enable_disable_application(client, admin, sf):
    b = create_broker(client, admin)
    app = client.post("/api/v1/applications", json={"broker_id": b["id"], "name": "AT_Trades"}, headers=admin).json()
    r = client.post(f"/api/v1/applications/{app['id']}/disable", headers=admin)
    assert r.json()["state"]["status"] == "DISABLED" and r.json()["enabled"] is False
    r = client.post(f"/api/v1/applications/{app['id']}/enable", headers=admin)
    assert r.json()["state"]["status"] == "UNKNOWN"


def test_delete_broker_requires_confirmation(client, admin):
    b = create_broker(client, admin)
    assert client.delete(f"/api/v1/brokers/{b['id']}?confirm=WRONG", headers=admin).status_code == 400
    assert client.delete(f"/api/v1/brokers/{b['id']}?confirm=KEDIA", headers=admin).status_code == 200
    assert client.get(f"/api/v1/brokers/{b['id']}", headers=admin).status_code == 404


def test_broker_source_rule_validation(client, admin):
    r = client.post("/api/v1/brokers", headers=admin, json={
        "code": "X1", "name": "X1", "sources": [{"index_pattern": "a-*", "identity_field": "fields.Broker"}]})
    assert r.status_code == 400  # identity field without value


def test_host_management(client, admin):
    b = create_broker(client, admin)
    r = client.post("/api/v1/hosts", headers=admin, json={"hostname": "App-Server-01", "private_ip": "10.0.0.5",
                                                          "broker_id": b["id"], "os_name": "Ubuntu 22.04"})
    assert r.status_code == 201, r.text
    h = r.json()
    assert h["hostname"] == "App-Server-01" and h["discovery_status"] == "MANUAL"
    r = client.put(f"/api/v1/hosts/{h['id']}", headers=admin, json={"public_ip": "not-an-ip"})
    assert r.status_code == 422
    r = client.put(f"/api/v1/hosts/{h['id']}", headers=admin, json={"notes": "primary OMS box"})
    assert r.status_code == 200 and r.json()["enriched_by"] == "admin"
    assert client.get(f"/api/v1/brokers/{b['id']}/hosts", headers=admin).json()["total"] == 1
