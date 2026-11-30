"""Scheduled reports and resource alerts (mail captured; Prometheus is the test fake)."""
from datetime import datetime, timedelta, timezone

import pytest

from tests.fake_prom import FakePrometheus
from tests.helpers import create_broker


@pytest.fixture
def prom():
    from app.integrations.prometheus.client import set_prom_gateway
    from app.monitoring.server_health import clear_cache
    fake = FakePrometheus()
    set_prom_gateway(fake)
    clear_cache()
    yield fake
    set_prom_gateway(None)
    clear_cache()


@pytest.fixture
def mailbox(monkeypatch):
    """Mail is configured and every message is captured instead of sent."""
    from app.core.config import get_settings
    from app.services import notify
    sent = []
    monkeypatch.setattr(get_settings(), "smtp_host", "smtp.example.com")
    monkeypatch.setattr(get_settings(), "smtp_from", "alerts@example.com")
    monkeypatch.setattr(notify, "send_mail", lambda to, subject, html, text, s=None: sent.append(
        {"to": list(to), "subject": subject, "html": html, "text": text}))
    return sent


def _setup(client, admin, prom, link_both=True):
    ma = create_broker(client, admin, code="MODERNALGOS", name="Modern Algos")
    create_broker(client, admin, code="KEDIA", name="Kedia")
    items = client.get("/api/v1/servers", headers=admin).json()["items"]
    ids = {s["host_name"]: s["id"] for s in items}
    links = {ids["EC2AMAZ-J5H47MT"]: "MODERNALGOS"}
    if link_both:
        links[ids["EC2AMAZ-KTOPNTV"]] = "MODERNALGOS"
    assert client.put("/api/v1/settings/metrics.server_brokers", headers=admin, json={"value": links}).status_code == 200
    assert client.put("/api/v1/settings/notify.admin_emails", headers=admin, json={"value": ["admin@ma.com"]}).status_code == 200
    r = client.put("/api/v1/settings/notify.broker_emails", headers=admin, json={"value": {"modernalgos": "ops@ma.com; it@ma.com"}})
    assert r.status_code == 200 and r.json()["value"] == {"MODERNALGOS": "ops@ma.com, it@ma.com"}
    from app.monitoring.server_health import clear_cache
    clear_cache()
    return ma, ids


def _ist(h, m, day=26):
    return datetime(2026, 11, day, h, m, tzinfo=timezone(timedelta(hours=5, minutes=30))).astimezone(timezone.utc)


def test_report_slots_due_once_and_not_when_too_late(client, admin, sf, prom, mailbox):
    _setup(client, admin, prom)
    from app.monitoring import notifications as nt
    with sf() as db:
        assert nt.due_report_slots(db, _ist(8, 29)) == []
        assert nt.due_report_slots(db, _ist(8, 31)) == ["2026-11-26 08:30"]
        sent = nt.send_reports(db, prom, _ist(8, 31), slot="2026-11-26 08:30")
        db.commit()
        assert [n.status for n in sent] == ["SENT", "SENT"]              # admin + MODERNALGOS (KEDIA: no servers, no apps)
        assert nt.due_report_slots(db, _ist(8, 40)) == []                # sent once
        assert nt.due_report_slots(db, _ist(17, 30)) == ["2026-11-26 17:30"]
        assert nt.due_report_slots(db, _ist(19, 45)) == []               # more than 2 h late: skipped
    subjects = [m["subject"] for m in mailbox]
    assert any("All brokers" in s and "Morning" in s for s in subjects)
    admin_mail = next(m for m in mailbox if "All brokers" in m["subject"])
    assert admin_mail["to"] == ["admin@ma.com"] and "EC2AMAZ-J5H47MT" in admin_mail["html"]
    ma_mail = next(m for m in mailbox if "Modern Algos" in m["subject"])
    assert ma_mail["to"] == ["ops@ma.com", "it@ma.com"]
    assert "92%" in ma_mail["html"]                                     # drive D: shown
    assert "10.200." not in admin_mail["html"] + admin_mail["text"]      # no IP addresses in mail


def test_report_without_mail_or_recipients_is_still_recorded(client, admin, sf, prom):
    _setup(client, admin, prom)
    client.put("/api/v1/settings/notify.admin_emails", headers=admin, json={"value": []})
    r = client.post("/api/v1/reports/send-now", headers=admin, json={"target": "ADMIN"})
    assert r.status_code == 200 and r.json()["items"][0]["status"] == "NO_RECIPIENTS"
    r = client.post("/api/v1/reports/send-now", headers=admin, json={"target": "MODERNALGOS"})
    assert r.json()["items"][0]["status"] == "MAIL_NOT_CONFIGURED"
    hist = client.get("/api/v1/notifications?kind=REPORT", headers=admin).json()
    assert hist["total"] == 2
    one = client.get(f"/api/v1/notifications/{hist['items'][0]['id']}", headers=admin).json()
    assert "Application heartbeats" in one["body_html"] and "SERVER HEALTH REPORT" in one["subject"]


def test_resource_alert_sustain_escalate_remind_recover(client, admin, sf, prom, mailbox):
    _setup(client, admin, prom, link_both=False)        # KTOPNTV not linked -> its alerts go to admins only
    from app.monitoring import notifications as nt
    from app.monitoring.server_health import clear_cache
    t0 = datetime(2026, 11, 26, 6, 0, tzinfo=timezone.utc)

    def run(t):
        clear_cache()
        with sf() as db:
            out = nt.evaluate_alerts(db, prom, t)
            db.commit()
            return out
    run(t0)
    assert mailbox == []                                    # memory 75 %, drive D: 92 % - not yet 5 minutes
    run(t0 + timedelta(minutes=5))
    subj = sorted(m["subject"] for m in mailbox)
    assert len(subj) == 4                                   # 2 servers x (memory WARNING + D: CRITICAL)
    assert "[Modern Algos] [RESOURCE WARNING] EC2AMAZ-J5H47MT - Memory (RAM) 75%" in subj
    assert "[Server Health] [RESOURCE CRITICAL] EC2AMAZ-KTOPNTV - Disk D: 92%" in subj   # not linked to a broker
    j5 = [m for m in mailbox if "EC2AMAZ-J5H47MT" in m["subject"]]
    assert all(m["to"] == ["ops@ma.com", "it@ma.com", "admin@ma.com"] for m in j5)
    kt = [m for m in mailbox if "EC2AMAZ-KTOPNTV" in m["subject"]]
    assert all(m["to"] == ["admin@ma.com"] for m in kt)
    mailbox.clear()
    run(t0 + timedelta(minutes=30))
    assert mailbox == []                                    # no repeat before 4 h
    run(t0 + timedelta(hours=4, minutes=6))
    assert len(mailbox) == 4 and all("[REMINDER]" in m["subject"] for m in mailbox)
    mailbox.clear()
    prom.free_frac = 0.08                                   # memory 92 % -> escalate at once
    run(t0 + timedelta(hours=4, minutes=7))
    assert len(mailbox) == 2 and all("[RESOURCE CRITICAL]" in m["subject"] and "Memory" in m["subject"] for m in mailbox)
    mailbox.clear()
    prom.free_frac = 0.40                                   # 60 % - below 75-5 -> back to normal
    run(t0 + timedelta(hours=4, minutes=8))
    assert len(mailbox) == 2 and all("[RESOLVED]" in m["subject"] for m in mailbox)
    r = client.get("/api/v1/resource-alerts", headers=admin).json()["items"]
    assert sorted((a["metric"], a["item"]) for a in r) == [("disk", "D:"), ("disk", "D:")]   # drives still full
    hist = client.get("/api/v1/notifications?kind=ALERT", headers=admin).json()
    assert hist["total"] == 10


def test_server_down_alert_and_back(client, admin, sf, prom, mailbox):
    _setup(client, admin, prom)
    client.put("/api/v1/settings/alerts.warning_pct", headers=admin, json={"value": 95})
    client.put("/api/v1/settings/alerts.critical_pct", headers=admin, json={"value": 99})
    from app.monitoring import notifications as nt
    from app.monitoring.server_health import clear_cache
    t0 = datetime(2026, 11, 26, 6, 0, tzinfo=timezone.utc)
    prom.up = {i: 0 for i in prom.up}
    for k in (0, 5):
        clear_cache()
        with sf() as db:
            nt.evaluate_alerts(db, prom, t0 + timedelta(minutes=k))
            db.commit()
    assert len(mailbox) == 2 and all("[SERVER DOWN]" in m["subject"] for m in mailbox)
    assert sorted(m["subject"].split("] ")[-1] for m in mailbox) == ["EC2AMAZ-J5H47MT", "EC2AMAZ-KTOPNTV"]   # names kept while down
    mailbox.clear()
    prom.up = {i: 1 for i in prom.up}
    clear_cache()
    with sf() as db:
        nt.evaluate_alerts(db, prom, t0 + timedelta(minutes=6))
        db.commit()
    assert len(mailbox) == 2 and all("reporting again" in m["subject"] for m in mailbox)


def test_viewer_sees_only_own_broker_history(client, admin, sf, prom, mailbox):
    from tests.conftest import login, make_user
    _setup(client, admin, prom)
    client.post("/api/v1/reports/send-now", headers=admin, json={"target": "ADMIN"})
    client.post("/api/v1/reports/send-now", headers=admin, json={"target": "MODERNALGOS"})
    kedia = client.get("/api/v1/brokers?page_size=50", headers=admin).json()["items"]
    kid = next(b["id"] for b in kedia if b["code"] == "KEDIA")
    make_user(sf, "kv", "VIEWER", [(kid, False)])
    v = login(client, "kv")
    assert client.get("/api/v1/notifications", headers=v).json()["total"] == 0
    assert client.get("/api/v1/notify/config", headers=v).status_code == 403
    assert client.post("/api/v1/notify/test", headers=v, json={}).status_code == 403


def test_test_email(client, admin, prom, mailbox):
    _setup(client, admin, prom)
    r = client.post("/api/v1/notify/test", headers=admin, json={"to": "me@ma.com"})
    assert r.status_code == 200 and r.json()["status"] == "SENT" and mailbox[0]["to"] == ["me@ma.com"]
    assert client.post("/api/v1/notify/test", headers=admin, json={"to": "not-an-email"}).status_code == 400


def test_alert_that_could_not_be_mailed_is_retried_and_stuck_alerts_are_sent(client, admin, sf, prom, monkeypatch):
    """An alert whose email failed (or had no recipients) must not stay silent until the 4-hour reminder."""
    from app.core.config import get_settings
    from app.models import ResourceAlertState
    from app.monitoring import notifications as nt
    from app.monitoring.server_health import clear_cache
    from app.services import notify
    nt._retry_at.clear(); nt._checked.clear()
    _setup(client, admin, prom, link_both=False)
    monkeypatch.setattr(get_settings(), "smtp_host", "smtp.example.com")
    monkeypatch.setattr(get_settings(), "smtp_from", "alerts@example.com")
    box, fail = [], [True]
    monkeypatch.setattr(notify, "send_mail", lambda to, subject, html, text, s=None: "Could not send mail: refused" if fail[0] else box.append(subject))
    t0 = datetime(2026, 11, 26, 6, 0, tzinfo=timezone.utc)

    def run(t):
        clear_cache()
        with sf() as db:
            nt.evaluate_alerts(db, prom, t); db.commit()
    run(t0); run(t0 + timedelta(minutes=2))                 # attempts fail
    with sf() as db:
        assert all(s.active_level is None for s in db.query(ResourceAlertState))
    fail[0] = False
    run(t0 + timedelta(minutes=5)); assert box == []        # waits 10 min before trying again
    run(t0 + timedelta(minutes=13)); assert len(box) == 4   # delivered now
    box.clear(); run(t0 + timedelta(minutes=20)); assert box == []
    # an alert left "open" by an older version without any email that went out is sent once
    with sf() as db:
        st = db.query(ResourceAlertState).filter(ResourceAlertState.key.like("%disk|D:")).first()
        db.query(notify.Notification).delete()
        db.commit()
    nt._checked.clear()
    run(t0 + timedelta(minutes=25))
    assert len(box) == 4 and any("Disk D:" in s for s in box)
