"""Local test run ONLY: real platform (UI + API + live updates + worker, SQLite) with a MOCK
Elasticsearch shaped like the real cluster seen on 2026-11-13: one index family per broker,
fields.Application only (no broker field, no host field), plus metricbeat. Synthetic data."""
import copy, os, sys, threading, time
from datetime import datetime, timedelta, timezone
HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = "/home/claude/modern-algos-heartbeat-platform/backend"
sys.path.insert(0, BACKEND)
os.environ.update({"ENV_FILE": "/dev/null", "ENVIRONMENT": "e2e", "DATABASE_URL": f"sqlite:///{HERE}/data/heartbeat.db",
                   "JWT_SECRET": "e2e-" + "z" * 40, "LOG_FORMAT": "text", "LOG_LEVEL": "WARNING",
                   "FRONTEND_DIST": "/home/claude/modern-algos-heartbeat-platform/frontend/dist"})
from tests.fake_es import FakeElasticsearch, FILEBEAT_SERILOG_PROPS, iso
from app.integrations.elasticsearch.client import set_es_gateway
PROPS = copy.deepcopy(FILEBEAT_SERILOG_PROPS)
PROPS["fields"]["properties"].pop("Broker", None)
for k in ("host", "agent"):
    PROPS.pop(k, None)
def doc(ts, app, msg, level="Information"):
    return {"@timestamp": iso(ts), "message": msg, "messageTemplate": msg, "level": level, "fields": {"Application": app}}
es = FakeElasticsearch()
now = datetime.now(timezone.utc); day = now.strftime("%Y.%m.%d")
idx = {b: es.add_index(f"{b}-{day}", PROPS) for b in ["kedia", "modernalgos", "sushilfinance", "univest"]}
dhan = es.add_index(f"dhan-{day}", PROPS); dhan.add(doc(now - timedelta(hours=12, minutes=39), "Dhan_Login", "Login ok"))
mb = es.add_index(f"metricbeat-7.14.0-2026.10.28-000002", {"@timestamp": {"type": "date"},
     "host": {"properties": {"name": {"type": "keyword"}, "ip": {"type": "ip"}}}, "agent": {"properties": {"type": {"type": "keyword"}}}})
for h, ip in (("EC2AMAZ-J5H47MT", "10.200.1.25"), ("EC2AMAZ-KTOPNTV", "10.200.1.22")):
    mb.add({"@timestamp": iso(now), "host": {"name": h, "ip": ip}, "agent": {"type": "metricbeat"}})
# heartbeat apps (per index family) - names from the real Log Source Explorer
HB = {"kedia": ["AT_Trades", "OrdersStatus_Update"],
      "modernalgos": ["OrdersStatus_Update", "strategies_create"],
      "sushilfinance": ["OrdersStatus_Update"],          # assumed name (not visible on page 1 of the screenshot)
      "univest": ["OrdersStatus_Update"]}
STOPPED = {("modernalgos", "strategies_create"): 20 * 60}   # last heartbeat 20 min ago -> DOWN
LOGONLY = {"kedia": [("BinFileWriting", "Exe Closed."), ("Research_Picks_Live", "rows after updating 97"), ("Inmem_Data", "Exe Closed.")],
           "modernalgos": [("MinuteCandleAggregator", "rx=0 skp=0 late=0"), ("BacktestService1", "error System.ArgumentException: symbol is required"),
                           ("BinFileWriting", "Exe Closed."), ("MAE_DashBoard_Update", "completed totaol : 389")],
           "sushilfinance": [("BinFileWriting", "Exe Closed."), ("Inmem_Data", "Exe Closed.")],
           "univest": [("AT_Trades", "recevied string INSERT ignore INTO ..."), ("RMSApp", "Telemetry RMSEnd"),
                       ("AB_BotTrading_sender", "Telemetry SignalQueuePush"), ("OrderExecutionService", "OK MAB1A214 NIFTY ...")]}
for b, apps in LOGONLY.items():
    for a, m in apps:
        for k in range(3):
            idx[b].add(doc(now - timedelta(minutes=30 + 10 * k), a, m, "Error" if "error" in m else "Information"))
for b, apps in HB.items():
    for a in apps:
        off = STOPPED.get((b, a), 0)
        for s in range(off, off + 3600, 30):
            idx[b].add(doc(now - timedelta(seconds=s), a, "HeartBeat : OK"))
# --- PAST DATA (synthetic): 30 days of market-hours runs, 09:15-15:30 IST on weekdays, heartbeat every 5 min
from zoneinfo import ZoneInfo
IST = ZoneInfo("Asia/Kolkata")
for back in range(1, 31):
    d = (now.astimezone(IST) - timedelta(days=back)).date()
    if d.weekday() >= 5:
        continue
    open_ = datetime(d.year, d.month, d.day, 9, 15, tzinfo=IST)
    for b, apps in HB.items():
        for a in apps:
            if (b, a) == ("univest", "OrdersStatus_Update") and back > 6:
                continue  # Univest only started 6 days ago
            for m in range(0, 375, 5):
                idx[b].add(doc(open_ + timedelta(minutes=m), a, "HeartBeat : OK"))
            idx[b].add(doc(open_ + timedelta(minutes=2), a, f"{a} started, loading strategies"))
            if back % 4 == 0:
                idx[b].add(doc(open_ + timedelta(hours=2, minutes=7), a, "Order rejected by RMS: margin shortfall", "Error"))
# an end-of-week job that last ran 4 days ago (found because detection reads 7 days back)
for m in range(0, 60, 5):
    idx["kedia"].add(doc(now - timedelta(days=4, minutes=m), "WeeklySettlement", "HeartBeat : OK"))
idx["kedia"].add(doc(now - timedelta(days=4, minutes=61), "WeeklySettlement", "Settlement file generated for 412 clients"))
set_es_gateway(es)
def emitter():
    while True:
        t = datetime.now(timezone.utc)
        for b, apps in HB.items():
            for a in apps:
                if (b, a) not in STOPPED:
                    idx[b].add(doc(t, a, "HeartBeat : OK"))
        time.sleep(10)
threading.Thread(target=emitter, daemon=True).start()
from app.database.session import get_session_factory
from app.services.settings_service import ensure_defaults
from app.workers.runner import Worker
with get_session_factory()() as db:
    ensure_defaults(db); db.commit()
Worker(get_session_factory(), es).start_threads()
from app.main import app
import uvicorn
uvicorn.run(app, host="127.0.0.1", port=8090, log_level="warning", timeout_graceful_shutdown=2)
