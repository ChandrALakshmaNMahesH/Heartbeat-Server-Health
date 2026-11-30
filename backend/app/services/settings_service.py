"""Runtime-tunable, non-secret settings stored in system_settings."""
from __future__ import annotations

import threading
import time
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.database.base import utcnow
from app.models import SystemSetting


def _defaults() -> dict[str, tuple[Any, str]]:
    s = get_settings()
    return {
        "heartbeat.default_poll_interval_seconds": (10, "Default heartbeat poll interval (seconds)"),
        "heartbeat.default_timeout_seconds": (30, "Default heartbeat timeout (seconds)"),
        "heartbeat.never_seen_is_down": (True, "An application that has never logged the heartbeat message is "
                                            "shown DOWN (true) instead of UNKNOWN (false)"),
        "heartbeat.expected_interval_seconds": (30, "Expected interval between heartbeats (seconds), shown on cards"),
        "heartbeat.default_message": ("HeartBeat : OK", "Default expected heartbeat message"),
        "heartbeat.default_timezone": (s.app_timezone, "Default timezone for display and schedules"),
        "heartbeat.future_skew_seconds": (60, "Ignore heartbeat events timestamped further than this in the future"),
        "heartbeat.initial_lookback_hours": (168, "On first check, how far back to search the existing logs for an "
                                                  "application's last heartbeat (7 days)"),
        "discovery.enabled": (True, "Run the automatic discovery worker"),
        "discovery.auto_approve": (True, "Automatic mode: create brokers from broker fields found in the logs and "
                                         "start monitoring their applications without manual approval"),
        "discovery.interval_seconds": (300, "Automatic discovery interval (seconds)"),
        "discovery.lookback_minutes": (10080, "How far back automatic detection reads the existing logs to find "
                                       "brokers and applications (7 days, so applications that run only on some "
                                       "days are found too)"),
        "discovery.broker_from_index_name": (True, "Automatic mode: when the logs have no broker field, use the index "
                                             "name prefix as the broker (kedia-2026.11.13 -> KEDIA)"),
        "discovery.ignore_index_patterns": (["metricbeat-*", "filebeat-*", "heartbeat-*", "packetbeat-*",
                                             "auditbeat-*", "winlogbeat-*", "apm-*", "logstash-*", "read_me*"],
                                            "Index patterns that never become brokers (infrastructure logs)"),
        "discovery.monitor_only_heartbeat_apps": (False, "Automatic mode: true = only applications that log the "
                                                   "heartbeat message get a card; false (default) = every "
                                                   "application of each broker gets a card"),
        "discovery.index_patterns": (s.index_pattern_list, "Index patterns scanned by automatic discovery"),
        "metrics.server_brokers": ({}, "Server Health: which Prometheus server is shown under which broker "
                                       "({server id: broker code}); set by an administrator, never guessed"),
        "metrics.server_names": ({}, "Server Health: display names given to servers ({server id: name})"),
        "notify.admin_emails": ([], "Administrators who receive every report and alert"),
        "notify.broker_emails": ({}, "Contacts of each broker who receive that broker's reports and alerts "
                                     "({broker code: 'a@x.com, b@y.com'})"),
        "notify.recipients": ([], "Who receives emails: [{email, name, kinds: heartbeat/alerts/reports, "
                                  "brokers: ['*'] for all or broker codes}]"),
        "notify.rules": ([], "Email alerts: [{name, kinds: heartbeat/alerts/reports, brokers: ['*'] or codes, "
                             "to: [emails], cc: [emails]}]"),
        "notify.off": ({}, "Emails switched off per broker ({broker code: 'heartbeat,alerts,reports'})"),
        "heartbeat_mail.enabled": (False, "Send heartbeat MISSING / RESTORED emails from the platform"),
        "heartbeat_mail.grace_seconds": (30, "An application must stay down this long before the MISSING email"),
        "heartbeat_mail.apps_off": ([], "Applications (ids) that get no heartbeat emails"),
        "reports.enabled": (True, "Send the scheduled Server Health reports"),
        "notify.hours": ("08:30-18:30", "Heartbeat emails and resource alerts are sent only between these times (24 h)"),
        "reports.times": ("08:30,17:30", "Times of the daily Server Health reports (24 h, comma separated)"),
        "alerts.enabled": (True, "Send resource usage alerts"),
        "alerts.warning_pct": (75, "Warning when a resource stays above this % (CPU, memory, page file, cache, each drive)"),
        "alerts.critical_pct": (90, "Critical when a resource stays above this %"),
        "alerts.sustain_minutes": (1, "A resource must stay above the threshold this long before an alert is sent"),
        "alerts.repeat_hours": (4, "While a resource stays high, send a reminder at most this often (hours)"),
        "alerts.server_down": (True, "Also alert when a server stops reporting to Prometheus"),
        "clients.enabled": (True, "Find client codes in the broker logs"),
        "clients.keyword": ("clientcode", "Only log lines containing this word are read for client codes"),
        "clients.pattern": (r"\b[A-Z]{1,2}\d{5,8}\b", "How a client code looks (regular expression); "
                                                        "default: 1-2 capital letters and 5-8 digits, e.g. A124468"),
        "clients.scan_minutes": (2, "How often new log lines are read for client codes and versions (minutes)"),
        "versions.enabled": (True, "Read application versions from the logs"),
        "versions.keyword": ("version", "Only log lines containing this word are read for versions"),
        "versions.pattern": (r"(?i)\bv(?:ersion)?\s*[:=]?\s*v?(\d+(?:\.\d+){1,3})\b",
                             "How a version appears in a log line (regular expression; the first group is the version)"),
        "versions.reference_broker": ("MODERNALGOS", "The broker whose versions are the reference "
                                                     "(ModernAlgos production) on the Application Versions page"),
        "investigation.default_lookback_hours": (24, "Default time window for source investigation scans"),
        "investigation.max_lookback_hours": (720, "Maximum time window an investigation scan may cover"),
        "retention.heartbeat_event_days": (30, "Days to keep raw HEARTBEAT events (status changes are kept)"),
        "retention.scan_run_days": (90, "Days to keep scan run history"),
    }


EDITABLE_KEYS = set(_defaults().keys())


# Defaults changed in a later release: (old default, new default). Applied only when the stored
# value is still the untouched old default (never overrides an administrator's choice).
_DEFAULT_UPGRADES = {"discovery.lookback_minutes": ((60, 1440), 10080),
                     "heartbeat.initial_lookback_hours": ((24,), 168),
                     "discovery.monitor_only_heartbeat_apps": ((True,), False),
                     "alerts.sustain_minutes": ((5,), 1),
                     "clients.scan_minutes": ((5,), 2)}
_MAX = {"discovery.lookback_minutes": 90 * 1440, "heartbeat.initial_lookback_hours": 90 * 24,
        "heartbeat_mail.grace_seconds": 3600}


def ensure_defaults(db: Session) -> None:
    rows = {r.key: r for r in db.query(SystemSetting).all()}
    defaults = _defaults()
    for key, (value, desc) in defaults.items():
        if key not in rows:
            db.add(SystemSetting(key=key, value=value, description=desc, updated_by="system"))
    for key, (olds, new) in _DEFAULT_UPGRADES.items():
        row = rows.get(key)
        if row is not None and row.updated_by == "system" and row.value in olds:
            row.value = new
            row.description = defaults[key][1]
    db.flush()


def get_setting(db: Session, key: str) -> Any:
    row = db.get(SystemSetting, key)
    if row is not None:
        return row.value
    default = _defaults().get(key)
    return default[0] if default else None


def all_settings(db: Session) -> list[SystemSetting]:
    ensure_defaults(db)
    return db.query(SystemSetting).order_by(SystemSetting.key).all()


def validate_setting(key: str, value: Any) -> Any:
    default = _defaults()[key][0]
    if isinstance(default, bool):
        if not isinstance(value, bool):
            raise ValueError("must be true or false")
    elif isinstance(default, int):
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError("must be an integer")
        if value < 1:
            raise ValueError("must be >= 1")
        if key in _MAX and value > _MAX[key]:
            raise ValueError(f"must be <= {_MAX[key]}" + (" (90 days)" if "lookback" in key else ""))
    elif key == "notify.recipients":
        value = _recipients(value)
    elif key == "notify.rules":
        value = _rules(value)
    elif isinstance(default, list):
        if not isinstance(value, list) or not all(isinstance(v, str) and v.strip() for v in value):
            raise ValueError("must be a list of non-empty strings")
        value = [v.strip() for v in value]
        if key == "notify.admin_emails":
            value = [_email(v) for v in value]
        if key == "heartbeat_mail.apps_off" and not all(v.isdigit() for v in value):
            raise ValueError("must be application ids")
    elif key == "notify.broker_emails":
        if not isinstance(value, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in value.items()):
            raise ValueError("must map broker codes to email addresses")
        value = {k.strip().upper(): ", ".join(_email(e) for e in split_emails(v)) for k, v in value.items()
                 if k.strip() and split_emails(v)}
    elif key == "notify.off":
        if not isinstance(value, dict):
            raise ValueError("must map broker codes to 'heartbeat,alerts,reports'")
        out = {}
        for k, v in value.items():
            kinds = sorted({x.strip().lower() for x in str(v).split(",") if x.strip()})
            if any(x not in ("heartbeat", "alerts", "reports") for x in kinds):
                raise ValueError("only heartbeat, alerts and reports can be switched off")
            if str(k).strip() and kinds:
                out[str(k).strip().upper()] = ",".join(kinds)
        value = out
    elif isinstance(default, dict):
        if not isinstance(value, dict) or len(value) > 200 or not all(
                isinstance(k, str) and k.strip() and len(k) <= 255 and isinstance(v, str) and v.strip() and len(v) <= 64
                for k, v in value.items()):
            raise ValueError("must map host names to broker codes (at most 200)")
        value = {k.strip(): v.strip() for k, v in value.items()}
    elif isinstance(default, str):
        if not isinstance(value, str) or not value.strip():
            raise ValueError("must be a non-empty string")
    if key in ("alerts.warning_pct", "alerts.critical_pct") and value > 100:
        raise ValueError("must be between 1 and 100")
    if key == "notify.hours":
        parts = [x for x in value.replace(" ", "").split("-") if x]
        if len(parts) != 2:
            raise ValueError("give a start and an end, e.g. 08:30-18:30")
        a, b = _hhmm(parts[0]), _hhmm(parts[1])
        if a >= b:
            raise ValueError("the end must be after the start")
        value = f"{a}-{b}"
    if key == "reports.times":
        value = ",".join(_hhmm(t) for t in value.split(",") if t.strip())
        if not value:
            raise ValueError("give at least one time, e.g. 08:30,17:30")
    if key in ("clients.pattern", "versions.pattern"):
        import re as _re
        try:
            rx = _re.compile(value)
        except _re.error as exc:
            raise ValueError(f"not a valid pattern: {exc}") from exc
        if key == "versions.pattern" and rx.groups < 1:
            raise ValueError("the pattern needs one group ( ) around the version number")
    if key == "heartbeat.default_timezone":
        from zoneinfo import ZoneInfo

        ZoneInfo(value)
    return value


def set_setting(db: Session, key: str, value: Any, username: str) -> SystemSetting:
    row = db.get(SystemSetting, key)
    if row is None:
        row = SystemSetting(key=key, description=_defaults()[key][1])
        db.add(row)
    row.value = value
    row.updated_by = username
    clear_cache()
    row.updated_at = utcnow()
    db.flush()
    return row


_cache: dict[str, tuple[float, Any]] = {}
_cache_lock = threading.Lock()


def cached_setting(key: str, ttl: float = 5.0) -> Any:
    """Read a setting through a short process-wide cache (for serializers without a session)."""
    now = time.monotonic()
    with _cache_lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < ttl:
            return hit[1]
    from app.database.session import get_session_factory

    with get_session_factory()() as db:
        value = get_setting(db, key)
    with _cache_lock:
        _cache[key] = (now, value)
    return value


def clear_cache() -> None:
    with _cache_lock:
        _cache.clear()


def split_emails(text: str) -> list[str]:
    import re as _re
    return [e for e in (x.strip() for x in _re.split(r"[,;\s]+", text or "")) if e]


def _email(e: str) -> str:
    import re as _re
    e = e.strip()
    if not _re.fullmatch(r"[^@\s,;]+@[^@\s,;]+\.[^@\s,;]+", e) or len(e) > 254:
        raise ValueError(f"'{e}' is not a valid email address")
    return e


def _hhmm(t: str) -> str:
    import re as _re
    m = _re.fullmatch(r"\s*(\d{1,2}):(\d{2})\s*", t)
    if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
        raise ValueError(f"'{t.strip()}' is not a time like 08:30")
    return f"{int(m.group(1)):02d}:{m.group(2)}"


def _recipients(value: Any) -> list[dict]:
    if not isinstance(value, list) or len(value) > 300:
        raise ValueError("must be a list of recipients (at most 300)")
    out, seen = [], set()
    for r in value:
        if not isinstance(r, dict):
            raise ValueError("each recipient needs an email")
        email = _email(str(r.get("email", "")))
        if email.lower() in seen:
            raise ValueError(f"{email} is in the list twice")
        seen.add(email.lower())
        kinds = sorted({str(k).strip().lower() for k in r.get("kinds") or []})
        if not kinds or any(k not in ("heartbeat", "alerts", "reports") for k in kinds):
            raise ValueError(f"{email}: choose at least one of heartbeat, alerts, reports")
        brokers = sorted({str(b).strip().upper() for b in r.get("brokers") or [] if str(b).strip()})
        if not brokers:
            raise ValueError(f"{email}: choose all brokers or at least one broker")
        if "*" in brokers:
            brokers = ["*"]
        name = str(r.get("name") or "").strip()[:80]
        out.append({"email": email, "name": name, "kinds": kinds, "brokers": brokers})
    return out


def _rules(value: Any) -> list[dict]:
    """Email alerts: each has a name, what it is for (kinds, brokers) and To / CC addresses."""
    if not isinstance(value, list) or len(value) > 200:
        raise ValueError("must be a list of email alerts (at most 200)")
    out, names = [], set()
    for r in value:
        if not isinstance(r, dict):
            raise ValueError("each email alert needs a name and addresses")
        name = str(r.get("name") or "").strip()[:80]
        if not name:
            raise ValueError("give each email alert a name")
        if name.lower() in names:
            raise ValueError(f"'{name}' is used twice - give each email alert its own name")
        names.add(name.lower())
        kinds = sorted({str(k).strip().lower() for k in r.get("kinds") or []})
        if not kinds or any(k not in ("heartbeat", "alerts", "reports") for k in kinds):
            raise ValueError(f"{name}: choose at least one of heartbeat, alerts, reports")
        brokers = sorted({str(b).strip().upper() for b in r.get("brokers") or [] if str(b).strip()})
        if not brokers:
            raise ValueError(f"{name}: choose all brokers or at least one broker")
        if "*" in brokers:
            brokers = ["*"]
        def emails(field: str) -> list[str]:
            raw = r.get(field) or []
            items = split_emails(raw) if isinstance(raw, str) else [str(x) for x in raw]
            return list(dict.fromkeys(_email(e) for e in items if str(e).strip()))
        to, cc = emails("to"), emails("cc")
        if not to:
            raise ValueError(f"{name}: add at least one address in To")
        if len(to) + len(cc) > 500:
            raise ValueError(f"{name}: at most 500 addresses")
        cc = [e for e in cc if e.lower() not in {t.lower() for t in to}]
        out.append({"name": name, "kinds": kinds, "brokers": brokers, "to": to, "cc": cc})
    return out
