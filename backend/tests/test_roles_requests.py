"""3.0.0: super admin -> broker admins -> users; extra rights; requests; email alerts with To / CC."""
import pytest

from tests.conftest import login, make_user
from tests.fake_prom import FakePrometheus
from tests.helpers import create_broker


@pytest.fixture
def mailbox(monkeypatch):
    from app.core.config import get_settings
    from app.services import notify
    sent = []
    monkeypatch.setattr(get_settings(), "smtp_host", "smtp.example.com")
    monkeypatch.setattr(get_settings(), "smtp_from", "alerts@example.com")
    monkeypatch.setattr(notify, "send_mail", lambda to, subject, html, text, s=None: sent.append(
        {"to": list(to), "subject": subject, "html": html, "text": text}))
    return sent


@pytest.fixture
def prom():
    from app.integrations.prometheus.client import set_prom_gateway
    from app.monitoring.server_health import clear_cache
    set_prom_gateway(FakePrometheus())
    clear_cache()
    yield
    set_prom_gateway(None)
    clear_cache()


def _email(sf, username, email):
    from app.models import User
    with sf() as db:
        db.query(User).filter(User.username == username).one().email = email
        db.commit()


def _setup(client, admin, sf):
    k = create_broker(client, admin, code="KEDIA", name="Kedia")
    m = create_broker(client, admin, code="MOTILAL", name="Motilal")
    make_user(sf, "kadmin", "BROKER_ADMIN", [(k["id"], True)])
    make_user(sf, "kuser", "VIEWER", [(k["id"], False)])
    make_user(sf, "muser", "VIEWER", [(m["id"], False)])
    _email(sf, "kadmin", "it@kedia.com")
    _email(sf, "kuser", "trader@kedia.com")
    _email(sf, "admin", "admin@modernalgos.com")
    return k, m


def test_user_sees_only_what_was_approved(client, admin, sf, prom):
    k, _ = _setup(client, admin, sf)
    h = login(client, "kuser")
    me = client.get("/api/v1/auth/me", headers=h).json()
    assert "server_health.read" not in me["permissions"] and "logs.read" not in me["permissions"]
    assert client.get(f"/api/v1/brokers/{k['id']}/server-health", headers=h).status_code == 403
    assert client.get(f"/api/v1/brokers/{k['id']}/general-logs", headers=h).status_code == 403
    assert client.get(f"/api/v1/brokers/{k['id']}", headers=h).status_code == 200        # heartbeats still visible
    ka = login(client, "kadmin")
    assert "server_health.read" in client.get("/api/v1/auth/me", headers=ka).json()["permissions"]
    assert client.get(f"/api/v1/brokers/{k['id']}/server-health", headers=ka).status_code == 200


def test_broker_admin_manages_only_own_users(client, admin, sf):
    k, m = _setup(client, admin, sf)
    h = login(client, "kadmin")
    names = [u["username"] for u in client.get("/api/v1/users", headers=h).json()["items"]]
    assert names == ["kuser"]                                    # not admin, not muser, not themselves
    assert [r["name"] for r in client.get("/api/v1/roles", headers=h).json()] == ["OPERATOR", "VIEWER"]
    body = {"username": "kuser2", "password": "Str0ng-Passw0rd!", "role": "VIEWER", "email": "two@kedia.com",
            "broker_access": [{"broker_id": k["id"], "can_approve": True}], "grants": ["logs"]}
    r = client.post("/api/v1/users", json=body, headers=h)
    assert r.status_code == 201, r.text
    assert r.json()["grants"] == ["logs"] and r.json()["broker_access"] == [{"broker_id": k["id"], "can_approve": False}]
    bad = dict(body, username="xuser1", broker_access=[{"broker_id": m["id"]}])
    r2 = client.post("/api/v1/users", json=bad, headers=h)
    assert r2.status_code == 400, r2.text
    bad = dict(body, username="xuser2", role="BROKER_ADMIN")
    assert client.post("/api/v1/users", json=bad, headers=h).status_code == 400
    muser = next(u for u in client.get("/api/v1/users", headers=admin).json()["items"] if u["username"] == "muser")
    assert client.put(f"/api/v1/users/{muser['id']}", json={"grants": ["logs"]}, headers=h).status_code == 404
    uid = r.json()["id"]
    r = client.put(f"/api/v1/users/{uid}", json={"grants": ["logs", "server_health"]}, headers=h)
    assert r.status_code == 200 and r.json()["grants"] == ["logs", "server_health"]
    assert client.put(f"/api/v1/users/{uid}", json={"role": "SUPER_ADMIN"}, headers=h).status_code == 400
    assert client.get("/api/v1/audit-logs", headers=h).status_code == 403
    assert client.put("/api/v1/settings/alerts.warning_pct", json={"value": 70}, headers=h).status_code == 403


def test_permission_request_approved_by_broker_admin(client, admin, sf, mailbox, prom):
    k, _ = _setup(client, admin, sf)
    u = login(client, "kuser")
    assert client.get("/api/v1/requests/summary", headers=u).json()["to"] == "Kedia admin"
    r = client.post("/api/v1/requests", headers=u, json={"subject": "Need server health", "message": "Please allow",
                                                           "kind": "PERMISSION", "permission": "server_health"})
    assert r.status_code == 201, r.text
    rid = r.json()["id"]
    assert r.json()["mail"] == "SENT" and mailbox[-1]["to"] == ["it@kedia.com"]
    assert "Need server health" in mailbox[-1]["subject"]
    # another broker's user cannot see it; the broker admin has it in the inbox
    assert client.get(f"/api/v1/requests/{rid}", headers=login(client, "muser")).status_code == 404
    ka = login(client, "kadmin")
    assert client.get("/api/v1/requests/summary", headers=ka).json()["waiting"] == 1
    inbox = client.get("/api/v1/requests", headers=ka).json()["items"]
    assert [x["id"] for x in inbox] == [rid] and inbox[0]["can_handle"] is True
    assert client.post(f"/api/v1/requests/{rid}/approve", headers=u, json={}).status_code == 404     # not their own
    r = client.post(f"/api/v1/requests/{rid}/approve", headers=ka, json={})
    assert r.status_code == 200 and r.json()["status"] == "APPROVED"
    assert mailbox[-1]["to"] == ["trader@kedia.com"] and mailbox[-1]["subject"].startswith("Re: Need server health")
    assert client.get(f"/api/v1/brokers/{k['id']}/server-health", headers=u).status_code == 200
    assert client.post(f"/api/v1/requests/{rid}/approve", headers=ka, json={}).status_code == 400   # already done


def test_messages_go_up_the_hierarchy_with_re_subject(client, admin, sf, mailbox):
    _setup(client, admin, sf)
    u, ka = login(client, "kuser"), login(client, "kadmin")
    rid = client.post("/api/v1/requests", headers=u, json={"subject": "App slow", "message": "Since 10 AM"}).json()["id"]
    r = client.post(f"/api/v1/requests/{rid}/reply", headers=ka, json={"message": "Looking into it"})
    assert r.status_code == 200 and r.json()["status"] == "ANSWERED"
    assert r.json()["thread"][-1]["subject"] == "Re: App slow" and mailbox[-1]["to"] == ["trader@kedia.com"]
    r = client.post(f"/api/v1/requests/{rid}/reply", headers=u, json={"message": "Thanks"})
    assert r.json()["status"] == "OPEN" and mailbox[-1]["to"] == ["it@kedia.com"]
    # broker admin -> Modern Algos super admin
    r = client.post("/api/v1/requests", headers=ka, json={"subject": "New server", "message": "Please link it"})
    assert r.status_code == 201 and r.json()["to"] == "Modern Algos admin" and mailbox[-1]["to"] == ["admin@modernalgos.com"]
    sid = r.json()["id"]
    assert [x["id"] for x in client.get("/api/v1/requests", headers=admin).json()["items"]][0] == sid
    assert sid not in [x["id"] for x in client.get("/api/v1/requests", headers=ka).json()["items"]]   # not in own inbox
    assert sid in [x["id"] for x in client.get("/api/v1/requests?box=sent", headers=ka).json()["items"]]
    r = client.post(f"/api/v1/requests/{sid}/reply", headers=admin, json={"message": "Done"})
    assert mailbox[-1]["to"] == ["it@kedia.com"] and r.json()["thread"][-1]["subject"] == "Re: New server"
    assert client.post("/api/v1/requests", headers=admin, json={"subject": "x", "message": "y"}).status_code == 400
    assert client.post(f"/api/v1/requests/{rid}/close", headers=u).json()["status"] == "CLOSED"
    assert client.post(f"/api/v1/requests/{rid}/reply", headers=ka, json={"message": "more"}).status_code == 400


def test_email_alerts_with_to_and_cc(client, admin, sf, mailbox):
    from app.database.session import get_session_factory
    from app.services.notify import recipients_for, rule_list
    create_broker(client, admin, code="KEDIA", name="Kedia")
    client.put("/api/v1/settings/notify.admin_emails", headers=admin, json={"value": ["ops@modernalgos.com"]})
    client.put("/api/v1/settings/notify.broker_emails", headers=admin, json={"value": {"KEDIA": "it@kedia.com"}})
    with get_session_factory()() as db:            # defaults named after who they are for
        assert [(r["name"], r["to"]) for r in rule_list(db)] == [("Modern Algos Admin", ["ops@modernalgos.com"]),
                                                                  ("Kedia", ["it@kedia.com"])]
    rules = [{"name": "Modern Algos Admin", "kinds": ["heartbeat", "alerts", "reports"], "brokers": ["*"],
              "to": ["ops@modernalgos.com"], "cc": ["cto@modernalgos.com"]},
             {"name": "Kedia", "kinds": ["heartbeat", "alerts"], "brokers": ["KEDIA"],
              "to": "it@kedia.com", "cc": "boss@kedia.com, ops@modernalgos.com"}]
    r = client.put("/api/v1/settings/notify.rules", headers=admin, json={"value": rules})
    assert r.status_code == 200, r.text
    assert r.json()["value"][1]["cc"] == ["boss@kedia.com", "ops@modernalgos.com"]
    with get_session_factory()() as db:
        assert recipients_for(db, "alerts", "KEDIA") == ["it@kedia.com", "ops@modernalgos.com",
                                                         "cc:boss@kedia.com", "cc:cto@modernalgos.com"]
        assert recipients_for(db, "reports", "KEDIA", "broker") == []
        assert recipients_for(db, "reports", None, "combined") == ["ops@modernalgos.com", "cc:cto@modernalgos.com"]
    cfg = client.get("/api/v1/notify/config", headers=admin).json()["settings"]
    assert [x["name"] for x in cfg["notify.rules"]] == ["Modern Algos Admin", "Kedia"]
    r = client.post("/api/v1/notify/test", headers=admin, json={"rule": "Kedia"})
    assert r.status_code == 200 and mailbox[-1]["to"] == ["it@kedia.com", "cc:boss@kedia.com", "cc:ops@modernalgos.com"]
    for bad in ([{"name": "", "kinds": ["alerts"], "brokers": ["*"], "to": ["a@b.co"]}],
                [{"name": "A", "kinds": ["alerts"], "brokers": ["*"], "to": []}],
                [{"name": "A", "kinds": ["alerts"], "brokers": ["*"], "to": ["a@b.co"]}] * 2):
        assert client.put("/api/v1/settings/notify.rules", headers=admin, json={"value": bad}).status_code in (400, 422)


def test_send_mail_writes_cc_header(monkeypatch):
    from app.core.config import get_settings
    from app.services import notify
    seen = {}

    class FakeSMTP:
        def __init__(self, *a, **k): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def ehlo(self): pass
        def starttls(self, **k): pass
        def login(self, *a): pass
        def send_message(self, msg): seen["to"], seen["cc"] = msg["To"], msg["Cc"]

    monkeypatch.setattr(notify.smtplib, "SMTP", FakeSMTP)
    s = get_settings().model_copy(update={"smtp_host": "h", "smtp_from": "a@b.co", "smtp_security": "none",
                                          "smtp_username": None})
    assert notify.send_mail(["x@y.co", "cc:z@y.co"], "s", "<p>h</p>", "t", s) is None
    assert seen == {"to": "x@y.co", "cc": "z@y.co"}


def test_alerts_now_after_one_minute(sf):
    from app.services.settings_service import ensure_defaults, get_setting
    with sf() as db:
        ensure_defaults(db)
        assert get_setting(db, "alerts.sustain_minutes") == 1


def test_emails_only_between_0830_and_1830(sf):
    from datetime import datetime, timezone
    from app.services.notify import within_hours
    from app.services.settings_service import ensure_defaults
    with sf() as db:
        ensure_defaults(db)
        ist = lambda h, m: datetime(2026, 11, 30, h, m, tzinfo=timezone.utc).replace(hour=(h * 60 + m - 330) // 60 % 24, minute=(h * 60 + m - 330) % 60)
        assert not within_hours(db, ist(8, 29)) and within_hours(db, ist(8, 30))
        assert within_hours(db, ist(18, 29)) and not within_hours(db, ist(18, 30))


def test_long_index_lists_are_split_for_the_url():
    from app.source_investigation.analyzer import chunk_indices
    names = [f"modernalgos-2026.11.{d:02d}" for d in range(1, 31)] * 12      # ~9 KB joined
    chunks = chunk_indices(names)
    assert len(chunks) > 1 and all(len(c) <= 2500 for c in chunks)
    assert ",".join(chunks).split(",") == names
    assert chunk_indices(["a", "b"]) == ["a,b"] and chunk_indices([]) == []


def test_admins_can_write_to_the_people_they_manage(client, admin, sf, mailbox):
    k, m = _setup(client, admin, sf)
    people = client.get("/api/v1/requests/people", headers=admin).json()["items"]
    ids = {p["username"]: p["id"] for p in people}
    assert {"kadmin", "kuser", "muser"} <= set(ids) and "admin" not in ids
    r = client.post("/api/v1/requests", headers=admin, json={"subject": "Maintenance tonight", "message": "Servers restart at 11 PM",
                                                             "to_user_id": ids["kadmin"]})
    assert r.status_code == 201, r.text
    assert r.json()["to"] == "Kadmin" or r.json()["to"] == "kadmin"
    assert mailbox[-1]["to"] == ["it@kedia.com"] and "Maintenance tonight" in mailbox[-1]["subject"]
    rid = r.json()["id"]
    ka = login(client, "kadmin")
    assert [x["id"] for x in client.get("/api/v1/requests", headers=ka).json()["items"]] == [rid]
    r = client.post(f"/api/v1/requests/{rid}/reply", headers=ka, json={"message": "Noted"})
    assert r.status_code == 200 and mailbox[-1]["to"] == ["admin@modernalgos.com"]
    assert r.json()["thread"][-1]["subject"] == "Re: Maintenance tonight"
    assert client.get(f"/api/v1/requests/{rid}", headers=login(client, "kuser")).status_code == 404   # not theirs
    # a broker admin writes to own users only
    kp = {p["username"] for p in client.get("/api/v1/requests/people", headers=ka).json()["items"]}
    assert kp == {"kuser"}
    assert client.post("/api/v1/requests", headers=ka, json={"subject": "x", "message": "y", "to_user_id": ids["muser"]}).status_code == 400
    r = client.post("/api/v1/requests", headers=ka, json={"subject": "Hi", "message": "Welcome", "to_user_id": ids["kuser"]})
    assert r.status_code == 201 and mailbox[-1]["to"] == ["trader@kedia.com"]
    assert client.get("/api/v1/requests/summary", headers=login(client, "kuser")).json()["waiting"] == 1
    assert client.post("/api/v1/requests", headers=admin, json={"subject": "x", "message": "y"}).status_code == 400


def test_client_codes_read_every_2_minutes(sf):
    from app.services.settings_service import ensure_defaults, get_setting
    with sf() as db:
        ensure_defaults(db)
        assert get_setting(db, "clients.scan_minutes") == 2
