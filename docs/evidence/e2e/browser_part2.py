"""E2E part 2: UNKNOWN state, Elasticsearch outage, server restart -> SSE reconnect, persistence."""
import json, os, subprocess, time
import urllib.request
from playwright.sync_api import sync_playwright
BASE = "http://127.0.0.1:8090"; HERE = os.path.dirname(os.path.abspath(__file__)); OUT = f"{HERE}/shots"
results = []
def check(name, cond, detail=""):
    results.append((name, bool(cond), detail)); print(("PASS " if cond else "FAIL ") + name, detail, flush=True)
def api(method, path, token=None, body=None):
    req = urllib.request.Request(BASE + "/api/v1" + path, method=method, data=json.dumps(body).encode() if body else None,
                                 headers={"Content-Type": "application/json", **({"Authorization": f"Bearer {token}"} if token else {})})
    return json.loads(urllib.request.urlopen(req).read())
tok = api("POST", "/auth/login", body={"username": "admin", "password": "AdminPass2026"})["access_token"]
kedia = [b for b in api("GET", "/brokers", tok)["items"] if b["code"] == "KEDIA"][0]
try:
    api("POST", "/applications", tok, {"broker_id": kedia["id"], "name": "NeverSeen_Service"})  # never logs -> UNKNOWN
except Exception: pass
with sync_playwright() as p:
    b = p.chromium.launch()
    page = b.new_context(viewport={"width": 1440, "height": 900}, color_scheme="dark").new_page()
    navs = []
    page.on("framenavigated", lambda f: navs.append(f.url) if f == page.main_frame else None)
    page.goto(BASE + "/login"); page.fill("#u", "admin"); page.fill("#p", "AdminPass2026"); page.click("button:has-text('Sign in')")
    page.wait_for_selector("[data-testid=broker-card-KEDIA]")
    page.goto(BASE + "/broker/KEDIA")
    page.wait_for_selector("[data-testid=app-card-NeverSeen_Service]", timeout=60000)
    page.wait_for_timeout(15000)  # a few poll cycles
    el = page.locator("[data-testid=app-card-NeverSeen_Service]")
    txt = el.inner_text()
    check("never-seen application is UNKNOWN (grey), not UP", el.get_attribute("data-status") == "UNKNOWN" and "HEARTBEAT UNKNOWN" in txt and "never received" in txt, txt.replace("\n", " | "))
    page.screenshot(path=f"{OUT}/10_unknown_dark.png")
    n0 = len(navs)
    # Elasticsearch outage
    open(f"{HERE}/es_down", "w").close()
    page.wait_for_selector("text=Elasticsearch connection problem", timeout=60000)
    page.wait_for_timeout(45000)  # longer than the 30 s timeout
    st = {n: page.get_attribute(f"[data-testid=app-card-{n}]", "data-status") for n in ["AT_Trades", "OrdersStatus_Update", "NeverSeen_Service"]}
    check("ES outage: statuses frozen, nothing marked DOWN", st == {"AT_Trades": "UP", "OrdersStatus_Update": "UP", "NeverSeen_Service": "UNKNOWN"}, json.dumps(st))
    mon = page.inner_text("[data-testid=app-card-AT_Trades]")
    check("ES outage shown on cards and sidebar", "Paused" in mon and "Disconnected" in page.inner_text("aside"), mon.split("Monitoring")[-1].strip())
    page.screenshot(path=f"{OUT}/11_es_outage_dark.png")
    os.remove(f"{HERE}/es_down")
    page.wait_for_selector("text=Elasticsearch connection problem", state="detached", timeout=60000)
    check("ES recovery clears banner live", len(navs) == n0)
    # restart the server process (simulates `systemctl restart ma-heartbeat-api`)
    subprocess.run("pkill -f e2e3/server.py", shell=True); time.sleep(2)
    page.wait_for_selector("text=Live updates interrupted", timeout=60000)
    page.screenshot(path=f"{OUT}/12_reconnecting_dark.png")
    check("stream loss shown, last data kept", page.locator("[data-testid^=app-card-]").count() == 6)
    subprocess.Popen(f"cd {HERE} && nohup /tmp/venv312/bin/python {HERE}/server.py >> server.log 2>&1 &", shell=True)
    page.wait_for_selector("text=Live updates interrupted", state="detached", timeout=90000)
    page.wait_for_selector("text=LIVE", timeout=10000)
    check("reconnected automatically after restart, no page reload", len(navs) == n0)
    check("data persisted across restart (SQLite)", page.locator("[data-testid=app-card-NeverSeen_Service]").count() == 1
          and page.locator("[data-testid^=app-card-]").count() == 6)
    page.screenshot(path=f"{OUT}/13_after_restart_dark.png")
    b.close()
json.dump(results, open(f"{HERE}/results2.json", "w"), indent=1)
print(sum(r[1] for r in results), "/", len(results), "passed")
