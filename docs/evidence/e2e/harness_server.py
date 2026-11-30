"""E2E harness ONLY: the real standalone app (UI + API + SSE on one port), real SQLite file,
real worker loops - with a MOCK Elasticsearch (no access to the real cluster from here)."""
import os, sys, threading, time
from datetime import datetime, timedelta, timezone
HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = "/home/claude/modern-algos-heartbeat-platform/backend"
sys.path.insert(0, BACKEND)
os.environ.update({"ENV_FILE": "/dev/null", "ENVIRONMENT": "e2e", "DATABASE_URL": f"sqlite:///{HERE}/data/heartbeat.db",
                   "JWT_SECRET": "e2e-" + "z" * 40, "LOG_FORMAT": "text", "LOG_LEVEL": "WARNING",
                   "FRONTEND_DIST": "/home/claude/modern-algos-heartbeat-platform/frontend/dist"})
from tests.fake_es import FakeElasticsearch, FILEBEAT_SERILOG_PROPS, FLAT_PROPS, serilog_doc, iso
from app.integrations.elasticsearch.client import set_es_gateway
es = FakeElasticsearch()
now = datetime.now(timezone.utc)
k = es.add_index(f"kedia-logs-{now:%Y.%m.%d}", FILEBEAT_SERILOG_PROPS)
APPS = ["OrdersStatus_Update", "AT_Trades", "strategies_create", "TickDataPL_Calc_inmemLive", "WhiteBoxEngine"]
for a in APPS:
    for s in range(0, 600, 30):
        k.add(serilog_doc(now - timedelta(seconds=s), a, "ip-10-20-1-15", "KEDIA", "HeartBeat : OK"))
set_es_gateway(es)
T0 = time.time()
SILENT_FROM = float(os.environ.get("SILENT_FROM", "25"))   # WhiteBoxEngine stops -> DOWN after timeout
SILENT_TO = float(os.environ.get("SILENT_TO", "1e9"))      # ... and recovers (optional)
ZERODHA_AT = float(os.environ.get("ZERODHA_AT", "60"))     # a new broker starts logging
def emitter():
    while True:
        t = datetime.now(timezone.utc)
        el = time.time() - T0
        es.available = not os.path.exists(os.path.join(HERE, "es_down"))  # test switch: simulate ES outage
        for a in APPS:
            if a == "WhiteBoxEngine" and SILENT_FROM < el < SILENT_TO:
                continue
            k.add(serilog_doc(t, a, "ip-10-20-1-15", "KEDIA", "HeartBeat : OK"))
        if el > ZERODHA_AT:
            for a in ("AT_Trades", "RiskEngine", "OrderRouter"):
                k.add(serilog_doc(t, a, "zerodha-app-01", "ZERODHA", "HeartBeat : OK", ip="10.30.0.7"))
        time.sleep(5)
threading.Thread(target=emitter, daemon=True).start()
from app.database.session import get_session_factory
from app.workers.runner import Worker
from app.services.settings_service import ensure_defaults
with get_session_factory()() as db:
    ensure_defaults(db); db.commit()
w = Worker(get_session_factory(), es)
w.start_threads()
from app.main import app
import uvicorn
uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("PORT", "8090")), log_level="warning", timeout_graceful_shutdown=2)
