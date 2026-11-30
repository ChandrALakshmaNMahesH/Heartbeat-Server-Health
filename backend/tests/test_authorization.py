from datetime import timedelta

from tests.conftest import login, make_user
from tests.helpers import create_broker


def _setup(client, admin, sf):
    b1 = create_broker(client, admin, "KEDIA", "Kedia")
    b2 = create_broker(client, admin, "BRK2", "Broker 2")
    a1 = client.post("/api/v1/applications", json={"broker_id": b1["id"], "name": "AT_Trades"}, headers=admin).json()
    a2 = client.post("/api/v1/applications", json={"broker_id": b2["id"], "name": "AT_Trades"}, headers=admin).json()
    return b1, b2, a1, a2


def test_viewer_cannot_mutate(client, admin, sf):
    b1, _, a1, _ = _setup(client, admin, sf)
    make_user(sf, "viewer", "VIEWER", [(b1["id"], False)])
    h = login(client, "viewer")
    assert client.post("/api/v1/brokers", json={"code": "Z9", "name": "Z9"}, headers=h).status_code == 403
    assert client.post(f"/api/v1/applications/{a1['id']}/disable", headers=h).status_code == 403
    assert client.get("/api/v1/users", headers=h).status_code == 403
    assert client.get("/api/v1/sources/indices", headers=h).status_code == 403


def test_broker_isolation_enforced_by_backend(client, admin, sf):
    b1, b2, a1, a2 = _setup(client, admin, sf)
    make_user(sf, "kedia_admin", "BROKER_ADMIN", [(b1["id"], True)])
    h = login(client, "kedia_admin")
    brokers = client.get("/api/v1/brokers", headers=h).json()
    assert [b["code"] for b in brokers["items"]] == ["KEDIA"]
    apps = client.get("/api/v1/applications", headers=h).json()
    assert {a["broker"]["code"] for a in apps["items"]} == {"KEDIA"}
    # direct access to another broker's objects -> 404 (existence hidden)
    assert client.get(f"/api/v1/brokers/{b2['id']}", headers=h).status_code == 404
    assert client.get(f"/api/v1/applications/{a2['id']}", headers=h).status_code == 404
    assert client.put(f"/api/v1/applications/{a2['id']}", json={"description": "x"}, headers=h).status_code == 404
    assert client.get(f"/api/v1/monitoring/applications/{a2['id']}/history", headers=h).status_code == 404
    # cannot create applications in another broker
    r = client.post("/api/v1/applications", json={"broker_id": b2["id"], "name": "x"}, headers=h)
    assert r.status_code == 404
    # can manage own
    assert client.post(f"/api/v1/applications/{a1['id']}/disable", headers=h).status_code == 200
    # cannot create brokers or change broker code
    assert client.post("/api/v1/brokers", json={"code": "Z9", "name": "Z9"}, headers=h).status_code == 403


def test_operator_acknowledges_only_own_broker_alerts(client, admin, sf):
    from app.database.base import utcnow
    from app.models import Alert

    b1, b2, a1, a2 = _setup(client, admin, sf)
    with sf() as db:
        for b, a in ((b1, a1), (b2, a2)):
            db.add(Alert(dedup_key=f"hb_timeout:{a['id']}", alert_type="HEARTBEAT_TIMEOUT", severity="CRITICAL",
                         status="OPEN", broker_id=b["id"], application_id=a["id"], title="t", description="d",
                         triggered_at=utcnow() - timedelta(minutes=1), last_updated_at=utcnow()))
        db.commit()
        ids = {x.broker_id: x.id for x in db.query(Alert).all()}
    make_user(sf, "op0", "OPERATOR", [(b1["id"], False)])          # no right approved yet
    assert client.post(f"/api/v1/alerts/{ids[b1['id']]}/acknowledge", json={}, headers=login(client, "op0")).status_code == 403
    make_user(sf, "op", "OPERATOR", [(b1["id"], False)], grants=["alerts_ack"])
    h = login(client, "op")
    listed = client.get("/api/v1/alerts", headers=h).json()
    assert {x["broker_id"] for x in listed["items"]} == {b1["id"]}
    assert client.post(f"/api/v1/alerts/{ids[b2['id']]}/acknowledge", json={}, headers=h).status_code == 404
    r = client.post(f"/api/v1/alerts/{ids[b1['id']]}/acknowledge", json={"note": "looking"}, headers=h)
    assert r.status_code == 200 and r.json()["acknowledged_by"] == "op"
    assert client.post(f"/api/v1/alerts/{ids[b1['id']]}/acknowledge", json={}, headers=h).status_code == 409
    assert client.post(f"/api/v1/applications/{a1['id']}/disable", headers=h).status_code == 403


def test_user_management_and_audit(client, admin, sf):
    b1, *_ = _setup(client, admin, sf)
    r = client.post("/api/v1/users", headers=admin, json={
        "username": "newop", "password": "OperatorPass77", "role": "OPERATOR",
        "broker_access": [{"broker_id": b1["id"], "can_approve": False}]})
    assert r.status_code == 201, r.text
    uid = r.json()["id"]
    assert r.json()["broker_access"] == [{"broker_id": b1["id"], "can_approve": False}]
    r = client.put(f"/api/v1/users/{uid}", headers=admin, json={"role": "VIEWER"})
    assert r.json()["role"] == "VIEWER"
    logs = client.get("/api/v1/audit-logs?action=user", headers=admin).json()
    actions = {x["action"] for x in logs["items"]}
    assert {"user.create", "user.update"} <= actions
    assert all("password" not in str(x["details"]).lower() or "***" in str(x["details"]) for x in logs["items"])
