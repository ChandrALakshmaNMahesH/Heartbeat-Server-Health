#!/usr/bin/env bash
# =============================================================================
# One-time mail setup (run by install.sh; safe to run again - it never overwrites).
#   sudo bash deploy/scripts/mail-setup.sh <release-dir>
#
# READ-ONLY towards Grafana, the Grafana error mailer and the old heartbeat notifier:
#   * logo / heartbeat animations: copied from /opt/modern-algos-assets or the notifier
#   * SMTP_*: copied from /etc/grafana/grafana.ini into .env ONLY if .env has no SMTP_HOST
#   * recipients: taken from the error mailer ONLY if the platform has none yet
# =============================================================================
set -uo pipefail
BASE=/opt/modern-algos-heartbeat-platform
REL="${1:-$(readlink -f $BASE/current)}"
PY="$REL/venv/bin/python"
python3 -I - "$BASE" <<'MA_SETUP_END' || echo "    note: logo/SMTP setup skipped"
import ast, base64, configparser, os, shutil, sys
base = sys.argv[1]
assets = os.path.join(base, "assets"); os.makedirs(assets, exist_ok=True); os.chmod(assets, 0o755)
names = {"EMBED_LOGO_PNG": "modern-algos-logo.png", "EMBED_HEARTBEAT_OK_GIF": "heartbeat-ok.gif",
         "EMBED_HEARTBEAT_MISSING_GIF": "heartbeat-missing.gif"}
embedded = {}
try:
    for n in ast.parse(open("/opt/heartbeat-notifier/notifier.py", encoding="utf-8").read()).body:
        if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name) and n.targets[0].id in names:
            embedded[names[n.targets[0].id]] = base64.b64decode("".join(ast.literal_eval(n.value).split()))
except Exception:
    pass
for f in names.values():
    dst = os.path.join(assets, f)
    if os.path.isfile(os.path.join("/opt/modern-algos-assets", f)):
        shutil.copyfile(os.path.join("/opt/modern-algos-assets", f), dst); how = "from /opt/modern-algos-assets"
    elif f in embedded:
        open(dst, "wb").write(embedded[f]); how = "from the heartbeat notifier"
    elif os.path.isfile(dst):
        how = "kept"
    else:
        print(f"    note: {f} not found - emails use a text logo instead"); continue
    os.chmod(dst, 0o644); print(f"    OK  {f} ({how})")
env = os.path.join(base, ".env")
lines = open(env, encoding="utf-8").read().splitlines()
def has(k): return any(l.split("=", 1)[0].strip() == k and l.split("=", 1)[1].strip().strip('"\'') for l in lines if "=" in l and not l.lstrip().startswith("#"))
if has("SMTP_HOST"):
    print("    OK  SMTP already set in .env - left as it is")
else:
    cfg = configparser.ConfigParser(interpolation=None, strict=False)
    try:
        cfg.read("/etc/grafana/grafana.ini"); sec = cfg["smtp"]
    except Exception:
        sec = None
    def val(k, d=""):
        v = (sec.get(k, d) if sec is not None else d).strip()
        for q in ('"""', '"', "'"):
            if v.startswith(q) and v.endswith(q) and len(v) >= 2 * len(q): v = v[len(q):-len(q)]
        return v
    host = val("host")
    if not host:
        print("    note: no SMTP host in /etc/grafana/grafana.ini - mail stays off until SMTP_* is added to .env")
    else:
        name, _, port = host.rpartition(":"); name = name or host; port = int(port or 25)
        def q(v): return "'" + v + "'" if "'" not in v else '"' + v.replace("\\", "\\\\").replace('"', '\\"') + '"'
        new = ["", "# Mail for heartbeat emails, alerts and reports - copied from /etc/grafana/grafana.ini by install.sh (2.9.0)",
               f"SMTP_HOST={name}", f"SMTP_PORT={port}", f"SMTP_SECURITY={'none' if port == 25 else 'ssl' if port == 465 else 'starttls'}",
               f"SMTP_USERNAME={q(val('user'))}", f"SMTP_PASSWORD={q(val('password'))}",
               f"SMTP_FROM={val('from_address') or val('user')}", f"SMTP_FROM_NAME={q(val('from_name') or 'Modern Algos Monitoring')}"]
        with open(env, "a", encoding="utf-8") as fh: fh.write("\n".join(new) + "\n")
        print(f"    OK  SMTP copied from grafana.ini into .env: {name}:{port}, sender {val('from_address') or val('user')} (password not shown)")
rec = []
try:
    for n in ast.parse(open("/opt/grafana-error-mailer/handler.py", encoding="utf-8").read()).body:
        if isinstance(n, ast.Assign) and any(isinstance(x, ast.Name) and x.id == "RECIPIENTS" for x in n.targets):
            rec = [str(x) for x in ast.literal_eval(n.value)]
except Exception:
    pass
open(os.path.join(assets, ".recipients"), "w").write("\n".join(rec))
MA_SETUP_END
REC="$BASE/assets/.recipients"
if [ -s "$REC" ]; then
  ( cd "$REL/backend" && sudo -u ma-heartbeat env ENV_FILE="$BASE/.env" "$PY" - "$REC" <<'MA_REC_END'
import sys
from app.database.session import get_session_factory
from app.services.notify import recipient_list
from app.services.settings_service import ensure_defaults, set_setting, validate_setting
emails = [l.strip() for l in open(sys.argv[1]) if l.strip()]
with get_session_factory()() as db:
    ensure_defaults(db)
    if recipient_list(db):
        print("    OK  email recipients already set in the platform - left as they are")
    else:
        set_setting(db, "notify.admin_emails", validate_setting("notify.admin_emails", emails), "install-2.9.0")
        print("    OK  recipients for all brokers taken from the error mailer: " + ", ".join(emails))
    db.commit()
MA_REC_END
  ) || echo "    note: recipients not set automatically - add them in Reports & Alerts -> Setup"
fi
rm -f "$REC"
exit 0
