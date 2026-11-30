"""Outgoing mail for Server Health reports and resource alerts, and the history of everything sent.

* SMTP settings come from the server's .env (SMTP_HOST, SMTP_PORT, SMTP_SECURITY, SMTP_USERNAME,
  SMTP_PASSWORD, SMTP_FROM); the password never reaches the database, the browser or the logs.
* Recipients are kept in Settings: administrators (notify.admin_emails) and each broker's contacts
  (notify.broker_emails). An alert for a broker's server goes to that broker's contacts and to the
  administrators; a server not linked to a broker only to the administrators.
* Every report/alert is stored in `notifications` with its status (SENT, FAILED, NO_RECIPIENTS,
  MAIL_NOT_CONFIGURED), so nothing depends on mail alone.
"""
from __future__ import annotations

import logging
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid

from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.database.base import utcnow
from app.integrations.elasticsearch.client import scrub
from app.models import Notification
from app.services import brand
from app.services.settings_service import get_setting, split_emails

logger = logging.getLogger("notify")


def mail_configured(s: Settings | None = None) -> bool:
    s = s or get_settings()
    return bool(s.smtp_host and s.smtp_from)


def mail_status() -> dict:
    """What the browser may know about mail: whether it is set up, and the sender (no host, no password)."""
    s = get_settings()
    return {"configured": mail_configured(s), "sender": s.smtp_from or None, "security": s.smtp_security}


def send_mail(recipients: list[str], subject: str, html: str, text: str, s: Settings | None = None) -> str | None:
    """Send one message to all recipients. Returns None on success, otherwise a short error (no secrets)."""
    s = s or get_settings()
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = formataddr((s.smtp_from_name, s.smtp_from)) if s.smtp_from_name else s.smtp_from
    to, cc = split_cc(recipients)
    if not to:
        to, cc = cc, []
    msg["To"] = ", ".join(to)
    if cc:
        msg["Cc"] = ", ".join(cc)
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain=(s.smtp_from.split("@")[-1] or "modernalgos"))
    msg.set_content(text)
    msg.add_alternative(html, subtype="html")
    for cid, data, subtype in brand.used_in(html):          # logo / heartbeat animation, shown inline
        msg.get_payload()[1].add_related(data, maintype="image", subtype=subtype, cid=f"<{cid}>")
    try:
        if s.smtp_security == "ssl":
            server = smtplib.SMTP_SSL(s.smtp_host, s.smtp_port, timeout=s.smtp_timeout_seconds,
                                      context=ssl.create_default_context())
        else:
            server = smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=s.smtp_timeout_seconds)
        with server:
            server.ehlo()
            if s.smtp_security == "starttls":
                server.starttls(context=ssl.create_default_context())
                server.ehlo()
            if s.smtp_username:
                server.login(s.smtp_username, s.smtp_password)
            server.send_message(msg)
        return None
    except smtplib.SMTPAuthenticationError:
        return "The mail server refused the username or password (SMTP_USERNAME / SMTP_PASSWORD in .env)"
    except (smtplib.SMTPException, OSError, ssl.SSLError) as exc:
        text_err = scrub(f"{type(exc).__name__}: {exc}")
        if s.smtp_password:
            text_err = text_err.replace(s.smtp_password, "***")
        return f"Could not send mail: {text_err[:300]}"


def switched_off(db: Session, kind: str, broker_code: str | None) -> bool:
    """kind: heartbeat | alerts | reports. notify.off = {broker code: "heartbeat,alerts,reports"}."""
    if not broker_code:
        return False
    table = {k.upper(): v for k, v in (get_setting(db, "notify.off") or {}).items()}
    return kind in [x.strip() for x in table.get(broker_code.upper(), "").split(",")]


KINDS = ("heartbeat", "alerts", "reports")


def within_hours(db: Session, now) -> bool:
    """Heartbeat emails and resource alerts go out only inside `notify.hours` (default 08:30-18:30, app timezone)."""
    from zoneinfo import ZoneInfo
    try:
        a, b = str(get_setting(db, "notify.hours") or "00:00-24:00").split("-")
    except ValueError:
        return True
    t = now.astimezone(ZoneInfo(get_settings().app_timezone)).strftime("%H:%M")
    return a <= t < b


ADMIN_RULE = "Modern Algos Admin"
CC = "cc:"          # recipients stored as "cc:x@y.com" are sent as CC


def _saved(db: Session, key: str):
    """A setting's value if a person (or the installer) has saved it, else None."""
    from app.models import SystemSetting
    row = db.get(SystemSetting, key)
    return get_setting(db, key) if row is not None and row.updated_by != "system" else None


def rule_list(db: Session) -> list[dict]:
    """The email alerts: [{name, kinds, brokers: ["*"] or codes, to: [...], cc: [...]}].

    Kept in `notify.rules` (Reports & Alerts -> Email alerts). Until that has been saved once it is built
    from the older settings: the 2.9.0 recipient list, or administrators + each broker's contacts. Default
    names: "Modern Algos Admin" for all brokers, the broker's own name for one broker."""
    from app.models import Broker
    rules = _saved(db, "notify.rules")
    if rules is not None:
        return list(rules)
    names = {b.code.upper(): b.name for b in db.query(Broker).all()}
    out: dict[tuple, dict] = {}

    def add(kinds, brokers, email):
        brokers = ["*"] if "*" in brokers else sorted(b.upper() for b in brokers)
        key = (tuple(sorted(kinds)), tuple(brokers))
        if key not in out:
            label = ADMIN_RULE if brokers == ["*"] else ", ".join(names.get(b, b) for b in brokers)
            n, i = label, 2
            while any(r["name"] == n for r in out.values()):
                n, i = f"{label} ({i})", i + 1
            out[key] = {"name": n, "kinds": sorted(kinds), "brokers": brokers, "to": [], "cc": []}
        if email.lower() not in {e.lower() for e in out[key]["to"]}:
            out[key]["to"].append(email)

    old = _saved(db, "notify.recipients")
    if old is not None:
        for r in old:
            add(r.get("kinds") or list(KINDS), r.get("brokers") or ["*"], r["email"])
    else:
        for e in get_setting(db, "notify.admin_emails") or []:
            add(list(KINDS), ["*"], e)
        for code, emails in (get_setting(db, "notify.broker_emails") or {}).items():
            for e in split_emails(emails):
                add(list(KINDS), [code], e)
    return list(out.values())


def recipient_list(db: Session) -> list[dict]:
    """Every address with what it gets: [{email, name (the alert), kinds, brokers, cc}]."""
    out = []
    for r in rule_list(db):
        for field in ("to", "cc"):
            for e in r.get(field) or []:
                out.append({"email": e, "name": r["name"], "kinds": r["kinds"], "brokers": r["brokers"], "cc": field == "cc"})
    return out


def recipients_for(db: Session, kind: str, broker_code: str | None, mode: str = "event") -> list[str]:
    """Addresses for one email; CC addresses come back as "cc:x@y.com".
    mode "event" (heartbeat / alert about a broker): alerts for all brokers + that broker's alerts;
    mode "combined" (the all-brokers report): alerts for all brokers;
    mode "broker" (one broker's report): that broker's own alerts."""
    code = (broker_code or "").upper()
    own, every_list = [], []
    for r in recipient_list(db):
        if kind not in (r.get("kinds") or []):
            continue
        brokers = [b.upper() for b in r.get("brokers") or []]
        every = "*" in brokers
        if (mode == "combined" and every) or (mode == "broker" and code and code in brokers) or (
                mode == "event" and (every or (code and code in brokers))):
            (every_list if every and mode == "event" else own).append(r)
    to, cc = [], []
    for r in own + every_list:                         # the broker's own contacts first
        (cc if r["cc"] else to).append(r["email"])
    tol = {e.lower() for e in to}
    to = list(dict.fromkeys(to))
    cc = [e for e in dict.fromkeys(cc) if e.lower() not in tol]
    return to + [CC + e for e in cc]


def split_cc(recipients: list[str]) -> tuple[list[str], list[str]]:
    to = [r for r in recipients if not r.startswith(CC)]
    cc = [r[len(CC):] for r in recipients if r.startswith(CC)]
    return to, cc


def admin_recipients(db: Session) -> list[str]:
    """Everyone who receives emails for all brokers (used for the test email)."""
    return list(dict.fromkeys(r["email"] for r in recipient_list(db) if "*" in (r.get("brokers") or []) and not r["cc"]))


def deliver(db: Session, *, kind: str, subject: str, html: str, text: str, recipients: list[str],
            broker_code: str | None = None, audience: str = "ADMIN", severity: str | None = None,
            details: dict | None = None, switched_off: bool = False) -> Notification:
    """Record the notification and try to send it now. Never raises for mail problems."""
    recipients = list(dict.fromkeys(r for r in recipients if r))
    n = Notification(kind=kind, severity=severity, broker_code=broker_code, audience=audience, subject=subject[:255],
                     body_html=html, body_text=text, recipients=recipients, details=details or {},
                     created_at=utcnow(), status="PENDING")
    db.add(n)
    if switched_off:
        n.status = "SWITCHED_OFF"
        n.error = "Emails of this type are switched off for this broker or application (Reports & Alerts → Setup)"
    elif not recipients:
        n.status = "NO_RECIPIENTS"
        n.error = "No email address is set for " + ("this broker" if audience == "BROKER" else "administrators")
    elif not mail_configured():
        n.status = "MAIL_NOT_CONFIGURED"
        n.error = "Mail is not set up yet (SMTP_HOST and SMTP_FROM in .env)"
    else:
        err = send_mail(recipients, subject, html, text)
        n.status, n.error = ("SENT", None) if err is None else ("FAILED", err)
        n.sent_at = utcnow() if err is None else None
        if err:
            logger.warning("Mail '%s' to %d recipient(s) failed: %s", subject, len(recipients), err)
    db.flush()
    return n
