"""Email layouts: heartbeat MISSING / RESTORED, resource alerts, back-to-normal, reports, test.

All emails use the Modern Algos layout of the existing heartbeat notifier: logo header, coloured bar,
navy banner with the broker name, status pill, three key figures, an "Incident details" table, a
highlighted box, "Recommended checks" and the footer. Inline styles only (mail programs ignore
<style>), 600 px wide, works on phones. Images are referenced as cid:ma-logo / cid:ma-hb-ok /
cid:ma-hb-missing and attached by notify.send_mail when the files exist (see brand.py).
"""
from __future__ import annotations

import re
from datetime import datetime
from html import escape as e
from zoneinfo import ZoneInfo

from app.services import brand

RED, GREEN, AMBER, NAVY = "#b42318", "#1f6f43", "#b54708", "#0b2a4a"
TINT = {RED: "#fef3f2", GREEN: "#ecfdf3", AMBER: "#fffaeb", NAVY: "#eef4fb"}
INK, MUTED, LINE = "#101828", "#667085", "#eaecf0"
LEVEL_COLOUR = {"CRITICAL": RED, "WARNING": AMBER, "OK": GREEN, "RESOLVED": GREEN, "DOWN": RED, "UP": GREEN}
METRIC = {"cpu": "CPU", "memory": "Memory (RAM)", "pagefile": "Page file", "cache": "Cache memory",
          "disk": "Disk", "status": "Server status"}
CHECKS = {
    "cpu": ["Find the processes using the most CPU (Task Manager → Details, sort by CPU).",
            "Check whether an application is stuck in a loop or processing a backlog.",
            "If the load is expected, plan more CPU for this server."],
    "memory": ["Find the processes using the most memory (Task Manager → Details, sort by Memory).",
               "Check for an application whose memory keeps growing, and restart it in a quiet period.",
               "If the usage is expected, plan more RAM for this server."],
    "pagefile": ["High page file use means the server is short of memory: check the memory usage too.",
                 "Find the processes using the most memory and restart any that keep growing."],
    "cache": ["Cache memory is normally released when applications need it; check the available memory.",
              "If applications are slow, check the disk activity and the memory usage."],
    "disk": ["Delete or archive old log files, dumps and temporary files on this drive.",
             "Check which folders grew recently (e.g. application logs, Elasticsearch data, backups).",
             "If the data is needed, extend the volume before it fills up."],
    "status": ["Check that the server is running and reachable on the network.",
               "Check that the windows_exporter service is started on the server (port 9182).",
               "Check that Prometheus can still reach the server (security group / firewall)."],
}


# ----------------------------------------------------------------- helpers
def fmt_time(t: datetime | None, tz: str, seconds: bool = True) -> str:
    if t is None:
        return "never"
    local = t.astimezone(ZoneInfo(tz))
    zone = "IST" if tz in ("Asia/Kolkata", "Asia/Calcutta") else local.strftime("%Z")
    return local.strftime("%d %b %Y, %I:%M:%S %p " if seconds else "%d %b %Y, %I:%M %p ") + zone


def fmt_clock(t: datetime | None, tz: str) -> str:
    return t.astimezone(ZoneInfo(tz)).strftime("%I:%M:%S %p") if t else "never"


def fmt_pct(v: float | None) -> str:
    return "—" if v is None else f"{v:.0f}%"


def fmt_bytes(b: float | None) -> str:
    if b is None:
        return "—"
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if b < 1024 or unit == "TB":
            return f"{b:.0f} {unit}" if unit in ("B", "KB") or b >= 100 else f"{b:.1f} {unit}"
        b /= 1024
    return "—"


def human(seconds: float | None) -> str:
    """Same style as the heartbeat notifier: 1h 4m 9s."""
    if seconds is None:
        return "—"
    s = int(max(0, seconds))
    h, rem = divmod(s, 3600)
    m, s = divmod(rem, 60)
    return (f"{h}h " if h else "") + (f"{m}m " if h or m else "") + f"{s}s"


fmt_duration = human


def _plain(v: str) -> str:
    return re.sub(r"<[^>]+>", "", str(v)).replace("&amp;", "&").replace("&nbsp;", " ")


def _pct_colour(v: float | None, warn: float, crit: float) -> str:
    return INK if v is None else RED if v >= crit else AMBER if v >= warn else GREEN


# ------------------------------------------------------------------ layout
def layout(*, colour: str, section: str, title: str, subtitle: str, pill: str, summary: str,
           pulse: str | None, kpis: list[tuple[str, str]], details_title: str, details: list[tuple[str, str]],
           highlight: tuple[str, str] | None, checks: list[str], checks_title: str, footer: str,
           extra_html: str = "", kpi_colours: list[str] | None = None) -> str:
    """The Modern Algos email. Values in `details` and `kpis` are plain text (escaped here)."""
    tint = TINT.get(colour, "#f2f4f7")
    logo = ('<img src="cid:ma-logo" width="200" height="41" alt="Modern Algos" '
            'style="display:block;width:200px;height:41px;border:0">' if brand.has("ma-logo")
            else f'<span style="color:{NAVY};font-size:20px;font-weight:800">MODERN ALGOS</span>')
    pulse_html = ""
    if pulse and brand.has(pulse):
        pulse_html = (f'<td width="190" valign="middle" align="right" style="padding-left:12px">'
                      f'<img src="cid:{pulse}" width="180" height="90" alt="" '
                      f'style="display:block;width:180px;height:90px;border:0;border-radius:8px"></td>')
    n = len(kpis)
    kpi_html = "".join(
        f'<td width="{100 // n}%" style="padding:14px 12px;background:{tint};border-radius:8px;text-align:center">'
        f'<div style="font-size:10px;letter-spacing:.8px;color:{MUTED};text-transform:uppercase">{e(k)}</div>'
        f'<div style="font-size:16px;font-weight:700;color:{(kpi_colours[i] if kpi_colours else colour if i == 0 else INK)};margin-top:4px">{e(v)}</div></td>'
        + ('<td width="10">&nbsp;</td>' if i < n - 1 else '')
        for i, (k, v) in enumerate(kpis))
    table = "".join(
        f'<tr><td style="padding:10px 14px;background:{"#f9fafb" if i % 2 == 0 else "#ffffff"};color:#475467;font-size:13px;width:40%;border-bottom:1px solid {LINE}">{e(k)}</td>'
        f'<td style="padding:10px 14px;background:{"#f9fafb" if i % 2 == 0 else "#ffffff"};color:{INK};font-size:13px;font-weight:600;border-bottom:1px solid {LINE}">{e(str(v))}</td></tr>'
        for i, (k, v) in enumerate(details))
    items = "".join(
        f'<tr><td width="26" valign="top" style="padding:5px 0"><div style="width:20px;height:20px;line-height:20px;border-radius:10px;background:{colour};color:#ffffff;font-size:11px;font-weight:700;text-align:center">{i}</div></td>'
        f'<td style="padding:5px 0 5px 8px;color:#344054;font-size:13px;line-height:20px">{e(c)}</td></tr>'
        for i, c in enumerate(checks, 1))
    hl = ""
    if highlight:
        hl = f"""<tr><td style="padding:20px 28px 0">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr>
  <td style="background:#f8fafc;border-left:4px solid {colour};border-radius:6px;padding:12px 16px">
    <div style="font-size:11px;letter-spacing:.8px;color:{MUTED};text-transform:uppercase">{e(highlight[0])}</div>
    <div style="font-family:Consolas,'Courier New',monospace;font-size:13px;color:{INK};margin-top:6px">{e(highlight[1])}</div>
  </td></tr></table></td></tr>"""
    details_html = ""
    if details:
        details_html = f"""<tr><td style="padding:20px 28px 8px;font-size:15px;font-weight:700;color:{INK}">{e(details_title)}</td></tr>
<tr><td style="padding:0 28px"><table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="border:1px solid {LINE};border-radius:8px;overflow:hidden">{table}</table></td></tr>"""
    checks_html = ""
    if checks:
        checks_html = f"""<tr><td style="padding:22px 28px 6px;font-size:15px;font-weight:700;color:{INK}">{e(checks_title)}</td></tr>
<tr><td style="padding:0 28px 24px"><table role="presentation" cellpadding="0" cellspacing="0">{items}</table></td></tr>"""
    else:
        checks_html = '<tr><td style="padding:0 0 24px"></td></tr>'
    return f"""<!doctype html><html><head><meta name="viewport" content="width=device-width,initial-scale=1"></head>
<body style="margin:0;padding:0;background:#eef2f7;font-family:'Segoe UI',Roboto,Arial,sans-serif">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#eef2f7"><tr><td align="center" style="padding:28px 12px">
<table role="presentation" width="600" cellpadding="0" cellspacing="0" style="width:100%;max-width:600px;background:#ffffff;border-radius:12px;overflow:hidden;border:1px solid #e4e7ec">
<tr><td style="padding:20px 28px">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr>
    <td valign="middle">{logo}</td>
    <td valign="middle" align="right" style="font-size:10px;letter-spacing:1.2px;color:{MUTED};text-transform:uppercase">{section}</td>
  </tr></table></td></tr>
<tr><td style="height:4px;background:{colour};font-size:0;line-height:0">&nbsp;</td></tr>
<tr><td style="background:{NAVY};padding:24px 28px 26px">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr>
  <td valign="middle">
  <div style="font-size:30px;font-weight:800;letter-spacing:1px;color:#ffffff;line-height:34px">{e(title.upper())}</div>
  <div style="font-size:19px;font-weight:600;color:#cfe0f2;margin:6px 0 14px">{e(subtitle)}</div>
  <span style="display:inline-block;background:{colour};color:#ffffff;font-size:11px;font-weight:700;letter-spacing:.8px;padding:6px 12px;border-radius:14px">&#9679;&nbsp; {e(pill)}</span>
  <div style="font-size:14px;color:#d0dbe7;margin-top:14px;line-height:20px">{e(summary)}</div></td>
  {pulse_html}
  </tr></table></td></tr>
<tr><td style="padding:22px 28px 6px"><table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr>{kpi_html}</tr></table></td></tr>
{details_html}
{hl}
{extra_html}
{checks_html}
<tr><td style="padding:16px 28px;background:#f9fafb;border-top:1px solid {LINE};font-size:11px;color:{MUTED};line-height:17px">
  {footer}</td></tr>
</table></td></tr></table></body></html>"""


def _footer(what: str, now: datetime, tz: str) -> str:
    return f"Automated {e(what)} generated by the Modern Algos monitoring service.<br>Sent {e(fmt_time(now, tz))}"


def _text(head: list[str], details: list[tuple[str, str]], highlight: tuple[str, str] | None, checks: list[str],
          checks_title: str = "Recommended checks") -> str:
    out = head + [""] + [f"{k}: {_plain(v)}" for k, v in details]
    if highlight:
        out += ["", f"{highlight[0]}: {highlight[1]}"]
    if checks:
        out += ["", f"{checks_title}:"] + [f"- {c}" for c in checks]
    return "\n".join(out)


# --------------------------------------------------------------- heartbeat
def heartbeat_email(*, down: bool, broker: str, app: str, last_hb: datetime | None, down_for: float, timeout: int,
                    index: str | None, host: str | None, message: str, now: datetime, tz: str) -> tuple[str, str, str]:
    """Same content as the existing heartbeat notifier (subject, banner, figures, details, checks)."""
    colour = RED if down else GREEN
    label = "HEARTBEAT MISSING" if down else "HEARTBEAT RESTORED"
    banner = "APPLICATION HEARTBEAT MISSING" if down else "APPLICATION RECOVERED"
    subject = f"[{broker}] [{label}] {app}"
    if down:
        summary = f"No new heartbeat has been received for {int(down_for)} seconds."
        latest = f'No "{message}" received since {fmt_time(last_hb, tz)}'
        checks = ["Confirm the application process is running.",
                  "Check the application's latest logs and log-forwarding pipeline.",
                  "Verify Elasticsearch connectivity and index ingestion."]
    else:
        summary = "New application activity has resumed. The application is considered healthy again."
        latest = message
        checks = ["Confirm the application continues to produce logs.",
                  "Review the incident period if any operations failed."]
    details = [("Project", broker), ("Application", app), ("Status", "MISSING" if down else "HEALTHY"),
               ("Detected at", fmt_time(now, tz)), ("Last activity", fmt_time(last_hb, tz)),
               ("Timeout", f"{timeout} seconds"), ("Elasticsearch index", index or "-"), ("Host", host or "-")]
    if not down:
        details.append(("Was down for", human(down_for)))
    kpis = [("Status", "MISSING" if down else "HEALTHY"), ("Silent for" if down else "Was down for", human(down_for)),
            ("Last heartbeat", fmt_clock(last_hb, tz))]
    html = layout(colour=colour, section="Heartbeat<br>Monitoring", title=broker, subtitle=app,
                  pill="HEARTBEAT MISSING" if down else "RECOVERED", summary=summary,
                  pulse="ma-hb-missing" if down else "ma-hb-ok", kpis=kpis, details_title="Incident details",
                  details=details, highlight=("Latest log message", latest), checks=checks,
                  checks_title="Recommended checks", footer=_footer(f"{broker} heartbeat notification", now, tz))
    text = _text([banner, f"{broker} - {app}", summary], details, ("Latest log message", latest), checks)
    return subject, html, text


# ------------------------------------------------------------------ alerts
def alert_email(*, level: str, server: str, host_name: str | None, broker: str | None, metric: str,
                item: str | None, value: float | None, threshold: float, above_since: datetime | None,
                peak: float | None, now: datetime, tz: str, reminder: bool,
                extra: list[tuple[str, str]]) -> tuple[str, str, str]:
    what = METRIC.get(metric, metric) + (f" {item}" if item else "")
    is_status = metric == "status"
    colour = RED if level == "CRITICAL" else AMBER
    project = broker or "Server Health"
    tag = "SERVER NOT REPORTING" if is_status else f"{level} {what.upper()} {fmt_pct(value)}"
    subject = f"[{project}] [{'SERVER DOWN' if is_status else 'RESOURCE ' + level}]{' [REMINDER]' if reminder else ''} " \
              f"{server}" + ("" if is_status else f" - {what} {fmt_pct(value)}")
    held = (now - above_since).total_seconds() if above_since else None
    if is_status:
        summary = f"Prometheus has not been able to read this server for {human(held)}."
        kpis = [("Status", "NOT REPORTING"), ("Silent for", human(held)), ("Since", fmt_clock(above_since, tz))]
        details = [("Project", project), ("Server", server), ("Host", host_name if host_name and host_name != server else "-"), ("Status", "NOT REPORTING"),
                   ("Not reporting since", fmt_time(above_since, tz)), ("Detected at", fmt_time(now, tz))]
        highlight = ("Problem", "Prometheus cannot reach this server's exporter (windows_exporter).")
    else:
        summary = (f"{what} has been above {threshold:.0f}% for {human(held)}." if not reminder else
                   f"Reminder: {what} is still above {threshold:.0f}% ({human(held)} so far).")
        kpis = [("Status", level), ("Current usage", fmt_pct(value)), ("Above for", human(held))]
        details = [("Project", project), ("Server", server), ("Host", host_name if host_name and host_name != server else "-"), ("Resource", what),
                   ("Current usage", fmt_pct(value)), ("Threshold", f"{threshold:.0f}%"),
                   ("Above threshold since", fmt_time(above_since, tz)), ("Highest so far", fmt_pct(peak)),
                   ("Detected at", fmt_time(now, tz))]
        highlight = (extra[0][0], extra[0][1]) if extra else ("Current reading", f"{what} at {fmt_pct(value)}")
        details += [(k, v) for k, v in extra[1:]]
    if not broker:
        details[0] = ("Project", "Not linked to a broker")
    checks = CHECKS.get(metric, [])
    html = layout(colour=colour, section="Server Health<br>Monitoring", title=project, subtitle=server, pill=tag,
                  summary=summary, pulse="ma-server-down" if is_status else "ma-alert-critical" if level == "CRITICAL" else "ma-alert-warning", kpis=kpis, details_title="Incident details", details=details,
                  highlight=highlight, checks=checks, checks_title="Recommended checks",
                  footer=_footer(f"{project} server health alert", now, tz))
    text = _text([("REMINDER: " if reminder else "") + ("SERVER NOT REPORTING" if is_status else f"RESOURCE {level}"),
                  f"{project} - {server}", summary], details, highlight, checks)
    return subject, html, text


def resolved_email(*, server: str, host_name: str | None, broker: str | None, metric: str, item: str | None,
                   value: float | None, threshold: float, fired_at: datetime | None, peak: float | None,
                   now: datetime, tz: str) -> tuple[str, str, str]:
    what = METRIC.get(metric, metric) + (f" {item}" if item else "")
    is_status = metric == "status"
    project = broker or "Server Health"
    subject = f"[{project}] [RESOLVED] {server}" + (" - reporting again" if is_status else f" - {what} back to {fmt_pct(value)}")
    lasted = (now - fired_at).total_seconds() if fired_at else None
    summary = ("The server is reporting to Prometheus again." if is_status else
               f"{what} is back below the threshold. No action is needed.")
    kpis = [("Status", "BACK TO NORMAL"), ("Lasted", human(lasted)),
            ("Now" if not is_status else "Back at", fmt_pct(value) if not is_status else fmt_clock(now, tz))]
    details = [("Project", project if broker else "Not linked to a broker"), ("Server", server),
               ("Host", host_name if host_name and host_name != server else "-"), ("Resource", what)]
    if not is_status:
        details += [("Current usage", fmt_pct(value)), ("Threshold", f"{threshold:.0f}%"), ("Highest", fmt_pct(peak))]
    details += [("Alert raised", fmt_time(fired_at, tz)), ("Back to normal", fmt_time(now, tz)), ("Lasted", human(lasted))]
    checks = ["Review the period if any application was slow or failed."]
    html = layout(colour=GREEN, section="Server Health<br>Monitoring", title=project, subtitle=server,
                  pill="BACK TO NORMAL", summary=summary, pulse="ma-hb-ok" if is_status else "ma-alert-resolved", kpis=kpis, details_title="Incident details",
                  details=details, highlight=None, checks=checks, checks_title="Recommended checks",
                  footer=_footer(f"{project} server health notification", now, tz))
    return subject, html, _text(["BACK TO NORMAL", f"{project} - {server}", summary], details, None, checks)


# ----------------------------------------------------------------- reports
def _grid(headers: list[str], rows: list[list[str]], right: set[int] | None = None) -> str:
    right = right or set()
    th = "".join(f'<td style="padding:9px 10px;background:#f9fafb;color:#475467;font-size:11px;letter-spacing:.5px;'
                 f'text-transform:uppercase;border-bottom:1px solid {LINE};text-align:{"right" if i in right else "left"}">{e(h)}</td>'
                 for i, h in enumerate(headers))
    tr = "".join("<tr>" + "".join(
        f'<td style="padding:9px 10px;border-bottom:1px solid {LINE};font-size:12.5px;color:{INK};vertical-align:top;'
        f'text-align:{"right" if i in right else "left"}">{c}</td>' for i, c in enumerate(r)) + "</tr>" for r in rows)
    return (f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
            f'style="border:1px solid {LINE};border-radius:8px;overflow:hidden"><tr>{th}</tr>{tr}</table>')


def _section(title: str, inner: str) -> str:
    head = f'<tr><td style="padding:18px 28px 8px;font-size:14px;font-weight:700;color:{INK}">{e(title)}</td></tr>' if title else \
        '<tr><td style="padding:12px 0 0"></td></tr>'
    return head + f'<tr><td style="padding:0 28px">{inner}</td></tr>'


def _part(n: int, title: str, summary: str, page_break: bool = False) -> str:
    """A numbered part of the report (1 heartbeats, 2 servers); part 2 starts a new page when printed."""
    brk = "page-break-before:always;break-before:page;" if page_break else ""
    return (f'<tr><td style="{brk}padding:{30 if page_break else 22}px 28px 0">'
            f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr>'
            f'<td style="background:{NAVY};border-radius:10px;padding:14px 18px">'
            f'<span style="display:inline-block;width:26px;height:26px;line-height:26px;border-radius:13px;background:#ffffff;color:{NAVY};'
            f'font-size:13px;font-weight:800;text-align:center;margin-right:10px">{n}</span>'
            f'<span style="color:#ffffff;font-size:17px;font-weight:800;vertical-align:middle">{e(title)}</span>'
            f'<div style="color:#cfe0f2;font-size:12.5px;margin-top:6px">{e(summary)}</div></td></tr></table></td></tr>')


def _dot(ok: bool) -> str:
    c = GREEN if ok else RED
    return f'<span style="color:{c};font-weight:700">&#9679; {"UP" if ok else "DOWN"}</span>'


def report_email(*, label: str, audience_name: str, now: datetime, tz: str, servers: list[dict],
                 brokers: list[dict], warn: float, crit: float, open_alerts: int) -> tuple[str, str, str]:
    up = sum(1 for s in servers if s.get("up"))
    apps_total = sum(b["total"] for b in brokers)
    apps_down = sum(b["down"] for b in brokers)
    date = now.astimezone(ZoneInfo(tz)).strftime("%d %b %Y")
    subject = f"[{audience_name}] [SERVER HEALTH REPORT] {label}, {date}"
    bad = (servers and up < len(servers)) or apps_down or open_alerts
    colour = RED if bad else GREEN
    summary = ("Everything is running and all resources are below the threshold." if not bad else
               "Some servers, applications or resources need attention — see below.")
    kpis = [("Servers up", f"{up}/{len(servers)}" if servers else "—"),
            ("Applications up", f"{apps_total - apps_down}/{apps_total}" if apps_total else "—"),
            ("Open resource alerts", str(open_alerts))]
    parts = []
    # Page 1: application heartbeats (running / stopped per broker)
    parts.append(_part(1, "Application heartbeats", f"{apps_total - apps_down} of {apps_total} applications running" if apps_total else "No applications yet"))
    if brokers:
        rows = []
        for b in brokers:
            down = ", ".join(e(a) for a in b["down_apps"][:12]) + (" …" if len(b["down_apps"]) > 12 else "")
            rows.append([f'<b>{e(b["name"])}</b>', str(b["total"]), f'<span style="color:{GREEN};font-weight:700">{b["up"]}</span>',
                         f'<span style="color:{RED if b["down"] else INK};font-weight:700">{b["down"]}</span>', down or "—"])
        parts.append(_section("", _grid(["Broker", "Apps", "Running", "Stopped", "Stopped applications"], rows, {1, 2, 3})))
    # Page 2: server health, grouped by broker
    parts.append(_part(2, "Server health", f"{up} of {len(servers)} servers up" if servers else "No servers linked yet", page_break=True))
    if servers:
        groups: dict[str, list[dict]] = {}
        for s in servers:
            groups.setdefault(s.get("broker_name") or "Not linked to a broker", []).append(s)
        for gname, items in sorted(groups.items(), key=lambda kv: (kv[0] == "Not linked to a broker", kv[0])):
            rows = []
            for s in items:
                mem = s.get("memory") or {}
                drives = "<br>".join(f'{e(d["name"])} <span style="color:{_pct_colour(d.get("used_pct"), warn, crit)};font-weight:700">'
                                     f'{fmt_pct(d.get("used_pct"))}</span>' for d in s.get("disks", [])) or "—"
                rows.append([
                    f'<b>{e(s["name"])}</b>',
                    _dot(bool(s.get("up"))),
                    f'<span style="color:{_pct_colour(s.get("cpu_pct"), warn, crit)};font-weight:700">{fmt_pct(s.get("cpu_pct"))}</span>',
                    f'<span style="color:{_pct_colour(mem.get("used_pct"), warn, crit)};font-weight:700">{fmt_pct(mem.get("used_pct"))}</span>'
                    f'<br><span style="color:{MUTED};font-size:11.5px">{fmt_bytes(mem.get("available_bytes"))} free</span>',
                    f'<span style="color:{_pct_colour((s.get("swap") or {}).get("used_pct"), warn, crit)};font-weight:700">{fmt_pct((s.get("swap") or {}).get("used_pct"))}</span>',
                    drives])
            parts.append(_section(f"{gname} — {sum(1 for s in items if s.get('up'))}/{len(items)} up",
                                  _grid(["Server", "Status", "CPU", "Memory", "Page file", "Disks"], rows)))
    legend = (f'<tr><td style="padding:10px 28px 0;font-size:11px;color:{MUTED}">Colours: green below {warn:.0f}%, '
              f'amber from {warn:.0f}%, red from {crit:.0f}%.</td></tr>')
    html = layout(colour=colour, section="Server Health<br>Report", title=audience_name, subtitle=f"{label} report · {date}",
                  pill="ALL HEALTHY" if not bad else "NEEDS ATTENTION", summary=summary, pulse="ma-report", kpis=kpis,
                  details_title="", details=[], highlight=None, checks=[], checks_title="",
                  footer=_footer("server health report", now, tz), extra_html="".join(parts) + legend,
                  kpi_colours=[GREEN if up == len(servers) else RED, GREEN if not apps_down else RED,
                               RED if open_alerts else GREEN])
    lines = [subject, "", f"Servers up: {up}/{len(servers)}   Applications up: {apps_total - apps_down}/{apps_total}   "
             f"Open resource alerts: {open_alerts}", ""]
    for s in servers:
        lines.append(f"- {s['name']} [{'UP' if s.get('up') else 'DOWN'}] CPU {fmt_pct(s.get('cpu_pct'))}, "
                     f"RAM {fmt_pct((s.get('memory') or {}).get('used_pct'))}, page file {fmt_pct((s.get('swap') or {}).get('used_pct'))}, "
                     "disks " + (", ".join(f"{d['name']} {fmt_pct(d.get('used_pct'))}" for d in s.get('disks', [])) or "—"))
    lines.append("")
    for b in brokers:
        lines.append(f"- {b['name']}: {b['up']}/{b['total']} up" + (f"; down: {', '.join(b['down_apps'])}" if b["down_apps"] else ""))
    return subject, html, "\n".join(lines)


def test_email(sender: str, now: datetime, tz: str) -> tuple[str, str, str]:
    subject = "[Modern Algos] [TEST] Heartbeat & Server Health email"
    details = [("Sent from", sender), ("Time", fmt_time(now, tz))]
    html = layout(colour=GREEN, section="Heartbeat &amp;<br>Server Health", title="Modern Algos", subtitle="Test email",
                  pill="MAIL WORKS", summary="Mail from the platform works. Heartbeat emails, alerts and reports will look like this.",
                  pulse="ma-hb-ok", kpis=[("Status", "OK"), ("Sent at", fmt_clock(now, tz))], details_title="Details",
                  details=details, highlight=None, checks=[], checks_title="", footer=_footer("test email", now, tz))
    return subject, html, f"{subject}\nMail from the platform works ({fmt_time(now, tz)})."


def request_email(*, subject: str, sender: str, broker: str | None, body: str, kind_label: str, status: str,
                  link: str | None, now: datetime, tz: str, reply: bool) -> tuple[str, str, str]:
    """A request (or a reply to one) between a user, their broker admin and the Modern Algos super admin."""
    colour = {"APPROVED": GREEN, "REJECTED": RED}.get(status, NAVY)
    paras = "".join(f'<p style="margin:0 0 10px">{e(p)}</p>' for p in body.split("\n") if p.strip())
    msg = (f'<tr><td style="padding:20px 28px 0"><div style="font-size:11px;letter-spacing:.8px;color:{MUTED};'
           f'text-transform:uppercase;margin-bottom:8px">Message</div><div style="border-left:4px solid {colour};'
           f'background:#f8fafc;border-radius:6px;padding:14px 16px;color:{INK};font-size:14px;line-height:21px">'
           f'{paras}</div></td></tr>')
    details = [("From", sender), ("Broker", broker or "—"), ("Type", kind_label), ("Status", status.title())]
    checks = [f"Open Requests in the platform to reply{': ' + link if link else ''}"]
    html = layout(colour=colour, section="Requests", title="Modern Algos", subtitle="Reply" if reply else "New request",
                  pill=status, summary=subject, pulse=None, kpis=[("From", sender), ("Sent at", fmt_clock(now, tz))],
                  details_title="Request", details=details, highlight=None, checks=checks, checks_title="What next",
                  footer=_footer("request message", now, tz), extra_html=msg, kpi_colours=[colour, INK])
    text = f"{subject}\nFrom: {sender}\nBroker: {broker or '-'}\nType: {kind_label}\nStatus: {status}\n\n{body}\n"
    return subject, html, text
