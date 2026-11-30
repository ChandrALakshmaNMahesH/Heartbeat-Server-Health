"""Heartbeat MISSING / RESTORED emails sent by the platform (2.8.0), same rules as the old notifier."""
from datetime import datetime, timedelta, timezone

import pytest

from tests.helpers import create_broker

T0 = datetime(2026, 11, 27, 6, 0, tzinfo=timezone.utc)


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
def assets(tmp_path, monkeypatch):
    from app.core.config import get_settings
    (tmp_path / "modern-algos-logo.png").write_bytes(b"\x89PNG-logo")
    (tmp_path / "heartbeat-ok.gif").write_bytes(b"GIF89a-ok")
    (tmp_path / "heartbeat-missing.gif").write_bytes(b"GIF89a-missing")
    monkeypatch.setattr(get_settings(), "assets_dir", str(tmp_path))
    return tmp_path


def _setup(client, admin, sf, enabled=True):
    b = create_broker(client, admin, code="KEDIA", name="Kedia")
    a = client.post("/api/v1/applications", json={"broker_id": b["id"], "name": "AT_Trades"}, headers=admin).json()
    client.put("/api/v1/settings/notify.admin_emails", headers=admin, json={"value": ["mahesh@ma.com"]})
    client.put("/api/v1/settings/notify.broker_emails", headers=admin, json={"value": {"KEDIA": "it@kedia.com"}})
    if enabled:
        assert client.put("/api/v1/settings/heartbeat_mail.enabled", headers=admin, json={"value": True}).status_code == 200
    _state(sf, a["id"], "HEALTHY", T0 - timedelta(hours=1), T0)
    return b, a


def _state(sf, app_id, status, changed, polled, in_schedule=True):
    from app.models import HeartbeatState
    with sf() as db:
        st = db.get(HeartbeatState, app_id) or HeartbeatState(application_id=app_id)
        st.status, st.last_status_change_at, st.last_successful_poll_at, st.in_schedule = status, changed, polled, in_schedule
        st.last_heartbeat_at = changed - timedelta(seconds=31) if status == "UNHEALTHY" else polled
        st.last_heartbeat_host = "ip-10-20-1-15"
        db.merge(st)
        db.commit()


def _run(sf, t):
    from app.monitoring import heartbeat_mail
    with sf() as db:
        out = heartbeat_mail.cycle(db, t)
        db.commit()
        return out


def test_missing_after_grace_then_restored(client, admin, sf, mailbox, assets):
    _b, a = _setup(client, admin, sf)
    _run(sf, T0)                                                     # first look: remembered quietly
    _state(sf, a["id"], "UNHEALTHY", T0 + timedelta(seconds=5), T0 + timedelta(seconds=20))
    _run(sf, T0 + timedelta(seconds=20))
    assert mailbox == []                                             # down 15 s < 30 s grace
    _state(sf, a["id"], "UNHEALTHY", T0 + timedelta(seconds=5), T0 + timedelta(seconds=40))
    _run(sf, T0 + timedelta(seconds=40))
    assert len(mailbox) == 1
    m = mailbox[0]
    assert m["subject"] == "[Kedia] [HEARTBEAT MISSING] AT_Trades"
    assert m["to"] == ["it@kedia.com", "mahesh@ma.com"]
    assert "Incident details" in m["html"] and "cid:ma-logo" in m["html"] and "cid:ma-hb-missing" in m["html"]
    assert 'No "HeartBeat : OK" received since' in m["text"]
    _run(sf, T0 + timedelta(seconds=50))
    assert len(mailbox) == 1                                         # once per outage
    _state(sf, a["id"], "HEALTHY", T0 + timedelta(minutes=3, seconds=5), T0 + timedelta(minutes=3, seconds=10))
    _run(sf, T0 + timedelta(minutes=3, seconds=10))
    assert mailbox[1]["subject"] == "[Kedia] [HEARTBEAT RESTORED] AT_Trades"
    assert "Was down for: 3m 0s" in mailbox[1]["text"] and "cid:ma-hb-ok" in mailbox[1]["html"]
    hist = client.get("/api/v1/notifications?kind=HEARTBEAT", headers=admin).json()
    assert [i["severity"] for i in hist["items"]] == ["RECOVERED", "DOWN"]
    one = client.get(f"/api/v1/notifications/{hist['items'][0]['id']}", headers=admin).json()
    assert "data:image/png;base64," in one["body_html"] and "cid:ma-logo" not in one["body_html"]   # preview shows images


def test_no_email_for_old_outage_or_when_switched_off(client, admin, sf, mailbox):
    _b, a = _setup(client, admin, sf, enabled=False)
    _run(sf, T0)
    _state(sf, a["id"], "UNHEALTHY", T0 + timedelta(seconds=1), T0 + timedelta(minutes=2))
    _run(sf, T0 + timedelta(minutes=2))                              # switched off: followed quietly
    client.put("/api/v1/settings/heartbeat_mail.enabled", headers=admin, json={"value": True})
    _run(sf, T0 + timedelta(minutes=3))
    assert mailbox == []                                             # switching on never mails an old outage
    _state(sf, a["id"], "HEALTHY", T0 + timedelta(minutes=4), T0 + timedelta(minutes=4))
    _run(sf, T0 + timedelta(minutes=4))
    assert mailbox == []                                             # no RESTORED without a MISSING
    # broker switched off: recorded in History as SWITCHED_OFF, nothing sent; its recovery stays quiet
    r = client.put("/api/v1/settings/notify.off", headers=admin, json={"value": {"kedia": "heartbeat, alerts"}})
    assert r.json()["value"] == {"KEDIA": "alerts,heartbeat"}
    _state(sf, a["id"], "UNHEALTHY", T0 + timedelta(minutes=5), T0 + timedelta(minutes=6))
    _run(sf, T0 + timedelta(minutes=6))
    assert mailbox == []
    hist = client.get("/api/v1/notifications?kind=HEARTBEAT", headers=admin).json()["items"]
    assert [i["status"] for i in hist] == ["SWITCHED_OFF"]
    _state(sf, a["id"], "HEALTHY", T0 + timedelta(minutes=7), T0 + timedelta(minutes=7))
    _run(sf, T0 + timedelta(minutes=7))
    assert len(client.get("/api/v1/notifications?kind=HEARTBEAT", headers=admin).json()["items"]) == 1
    # one application switched off
    client.put("/api/v1/settings/notify.off", headers=admin, json={"value": {}})
    client.put("/api/v1/settings/heartbeat_mail.apps_off", headers=admin, json={"value": [str(a["id"])]})
    _state(sf, a["id"], "UNHEALTHY", T0 + timedelta(minutes=8), T0 + timedelta(minutes=9))
    _run(sf, T0 + timedelta(minutes=9))
    assert mailbox == []
    assert client.put("/api/v1/settings/notify.off", headers=admin, json={"value": {"KEDIA": "everything"}}).status_code == 400
    assert client.put("/api/v1/settings/heartbeat_mail.apps_off", headers=admin, json={"value": ["abc"]}).status_code == 400


def test_quiet_outside_hours_and_when_platform_not_polling(client, admin, sf, mailbox):
    _b, a = _setup(client, admin, sf)
    _run(sf, T0)
    _state(sf, a["id"], "UNHEALTHY", T0, T0 + timedelta(minutes=1), in_schedule=False)
    _run(sf, T0 + timedelta(minutes=1))
    _state(sf, a["id"], "UNHEALTHY", T0, T0 + timedelta(minutes=1))          # last poll 4 minutes ago
    _run(sf, T0 + timedelta(minutes=5))
    assert mailbox == []
    _state(sf, a["id"], "UNHEALTHY", T0, T0 + timedelta(minutes=5))
    _run(sf, T0 + timedelta(minutes=5))
    assert len(mailbox) == 1


def test_mail_carries_inline_logo_and_sender_name(assets, monkeypatch):
    """The real send_mail attaches the referenced images inline and uses the sender name."""
    import smtplib

    from app.core.config import get_settings
    from app.services import notify
    from app.services import email_templates as tpl
    got = {}

    class FakeSMTP:
        def __init__(self, *a, **k): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def ehlo(self): pass
        def starttls(self, **k): pass
        def login(self, *a): pass
        def send_message(self, msg): got["msg"] = msg
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    s = get_settings()
    monkeypatch.setattr(s, "smtp_host", "smtp.example.com")
    monkeypatch.setattr(s, "smtp_from", "monitoring@ma.com")
    subject, html, text = tpl.heartbeat_email(down=True, broker="Kedia", app="AT_Trades", last_hb=T0, down_for=45,
                                              timeout=30, index="kedia-*", host="h", message="HeartBeat : OK",
                                              now=T0, tz="Asia/Kolkata")
    assert notify.send_mail(["a@b.com"], subject, html, text) is None
    msg = got["msg"]
    assert msg["From"] == "Modern Algos Monitoring <monitoring@ma.com>"
    cids = {p["Content-ID"] for p in msg.walk() if p.get_content_maintype() == "image"}
    assert cids == {"<ma-logo>", "<ma-hb-missing>"}


def test_config_reports_old_notifier_state(client, admin):
    r = client.get("/api/v1/notify/config", headers=admin).json()
    assert r["old_notifier"] in ("active", "inactive", "unknown")
    assert r["settings"]["heartbeat_mail.enabled"] is False                  # off until switched on


def test_recipient_list_kinds_and_brokers(client, admin, sf, mailbox):
    """Anyone can be added, with what they get (heartbeat / alerts / reports) and for which brokers."""
    _b, a = _setup(client, admin, sf)
    cfg = client.get("/api/v1/notify/config", headers=admin).json()["settings"]["notify.recipients"]
    assert {r["email"]: r["brokers"] for r in cfg} == {"mahesh@ma.com": ["*"], "it@kedia.com": ["KEDIA"]}   # from older settings
    recips = [{"email": "mahesh@ma.com", "name": "Mahesh", "kinds": ["heartbeat", "alerts", "reports"], "brokers": ["*"]},
              {"email": "reports-only@ma.com", "kinds": ["reports"], "brokers": ["*"]},
              {"email": "dev@kedia.com", "kinds": ["heartbeat"], "brokers": ["kedia"]},
              {"email": "ops@dhan.com", "kinds": ["heartbeat", "alerts"], "brokers": ["DHAN"]}]
    r = client.put("/api/v1/settings/notify.recipients", headers=admin, json={"value": recips})
    assert r.status_code == 200 and r.json()["value"][2]["brokers"] == ["KEDIA"]
    from app.services.notify import recipients_for
    with sf() as db:
        assert recipients_for(db, "heartbeat", "KEDIA") == ["dev@kedia.com", "mahesh@ma.com"]
        assert recipients_for(db, "alerts", "KEDIA") == ["mahesh@ma.com"]
        assert recipients_for(db, "alerts", None) == ["mahesh@ma.com"]                  # server not linked to a broker
        assert recipients_for(db, "reports", None, "combined") == ["mahesh@ma.com", "reports-only@ma.com"]
        assert recipients_for(db, "reports", "KEDIA", "broker") == []
    _run(sf, T0)
    _state(sf, a["id"], "UNHEALTHY", T0, T0 + timedelta(minutes=1))
    _run(sf, T0 + timedelta(minutes=1))
    assert mailbox[0]["to"] == ["dev@kedia.com", "mahesh@ma.com"]
    for bad in ([{"email": "x"}], [{"email": "a@b.com", "kinds": [], "brokers": ["*"]}],
                [{"email": "a@b.com", "kinds": ["sms"], "brokers": ["*"]}], [{"email": "a@b.com", "kinds": ["alerts"], "brokers": []}],
                [{"email": "a@b.com", "kinds": ["alerts"], "brokers": ["*"]}, {"email": "A@b.com", "kinds": ["alerts"], "brokers": ["*"]}]):
        assert client.put("/api/v1/settings/notify.recipients", headers=admin, json={"value": bad}).status_code == 400, bad
    assert client.put("/api/v1/settings/notify.recipients", headers=admin, json={"value": []}).status_code == 200
    with sf() as db:
        assert recipients_for(db, "heartbeat", "KEDIA") == []                          # an emptied list stays empty


def test_every_email_kind_has_its_animation():
    from app.services import brand
    from app.services import email_templates as tpl
    now = T0
    common = dict(server="S1", host_name=None, broker="Kedia", item=None, now=now, tz="Asia/Kolkata")
    cases = {
        "ma-alert-warning": tpl.alert_email(level="WARNING", metric="cpu", value=80, threshold=75, above_since=now, peak=80, reminder=False, extra=[], **common),
        "ma-alert-critical": tpl.alert_email(level="CRITICAL", metric="cpu", value=95, threshold=90, above_since=now, peak=95, reminder=False, extra=[], **common),
        "ma-server-down": tpl.alert_email(level="CRITICAL", metric="status", value=None, threshold=90, above_since=now, peak=None, reminder=False, extra=[], **common),
        "ma-alert-resolved": tpl.resolved_email(metric="cpu", value=40, threshold=75, fired_at=now, peak=95, **common),
        "ma-report": tpl.report_email(label="Morning", audience_name="All brokers", now=now, tz="Asia/Kolkata", servers=[], brokers=[], warn=75, crit=90, open_alerts=0),
    }
    for cid, (_s, html, _t) in cases.items():
        assert f"cid:{cid}" in html and brand.has(cid), cid           # built into the platform
        assert any(c == cid for c, _d, _st in brand.used_in(html))


def test_recipients_fall_back_to_admin_emails_until_saved(sf):
    from app.services.notify import recipient_list
    from app.services.settings_service import ensure_defaults, set_setting
    with sf() as db_session:
        _check_fallback(db_session, ensure_defaults, set_setting, recipient_list)


def _check_fallback(db_session, ensure_defaults, set_setting, recipient_list):
    ensure_defaults(db_session)                       # creates an empty notify.recipients row (system)
    set_setting(db_session, "notify.admin_emails", ["ops@example.com"], "installer")
    assert [r["email"] for r in recipient_list(db_session)] == ["ops@example.com"]
    set_setting(db_session, "notify.recipients", [], "admin")   # a person removed everyone on purpose
    assert recipient_list(db_session) == []
    db_session.rollback()
