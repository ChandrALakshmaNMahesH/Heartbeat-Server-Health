"""Simplified UI: home dashboards, user access, settings. Local run, mock Elasticsearch shaped like the real cluster."""
import json, os
from playwright.sync_api import sync_playwright
BASE = "http://127.0.0.1:8090"; OUT = "simple"; os.makedirs(OUT, exist_ok=True)
res = []
def check(n, c, d=""): res.append((n, bool(c), d)); print(("PASS " if c else "FAIL ") + n, d, flush=True)
CAP = """(t)=>{let d=document.getElementById('__cap');if(!d){d=document.createElement('div');d.id='__cap';
d.style.cssText='position:fixed;left:50%;bottom:22px;transform:translateX(-50%);z-index:99999;max-width:1100px;background:rgba(15,23,42,.94);color:#fff;font:600 17px/1.45 system-ui,sans-serif;padding:12px 20px;border-radius:12px;border:1px solid rgba(255,255,255,.15);text-align:center';document.body.appendChild(d)}d.textContent=t}"""
with sync_playwright() as p:
    br = p.chromium.launch()
    ctx = br.new_context(viewport={"width": 1440, "height": 900}, color_scheme="dark", record_video_dir="simplevid", record_video_size={"width": 1440, "height": 900})
    pg = ctx.new_page(); errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    cap = lambda t, ms=3500: (pg.evaluate(CAP, t), pg.wait_for_timeout(ms))
    pg.goto(BASE + "/login"); pg.type("#u", "admin", delay=50); pg.type("#p", "AdminPass2026", delay=30); pg.click("button:has-text('Sign in')")
    pg.wait_for_selector("[data-testid=broker-card-KEDIA]"); pg.wait_for_timeout(1000)
    side = pg.inner_text("aside")
    check("menu has only Overview, brokers, status, Users & Access, Settings", all(x in side for x in ["Overview", "Kedia", "Univest", "Users & Access", "Settings"])
          and not any(x in side for x in ["Unresolved", "Settings & Admin", "Discovery", "Alerts", "Investigat"]), side.replace("\n", " | "))
    cap("HOME — every broker detected automatically, live status. This is the main screen."); pg.screenshot(path=f"{OUT}/1_home.png")
    pg.click("aside a[href='/broker/KEDIA']"); pg.wait_for_selector("[data-testid^=app-card-]"); pg.wait_for_timeout(800)
    cap("KEDIA DASHBOARD — its applications, green = heartbeat OK, updates live."); pg.screenshot(path=f"{OUT}/2_kedia.png")
    pg.click("aside a[href='/broker/MODERNALGOS']"); pg.wait_for_selector("[data-testid^=app-card-]"); pg.wait_for_timeout(800)
    cap("MODERN ALGOS DASHBOARD — red = no heartbeat for more than 30 s."); pg.screenshot(path=f"{OUT}/3_modernalgos.png")
    pg.goto(BASE + "/discovery"); pg.wait_for_timeout(800)
    check("old admin URLs go back to the home dashboard", pg.evaluate("location.pathname") == "/")
    # users & access
    pg.click("aside >> text=Users & Access"); pg.wait_for_selector("text=Add user"); pg.wait_for_timeout(600)
    cap("USERS & ACCESS — add people and choose which brokers they can see."); pg.screenshot(path=f"{OUT}/4_users.png")
    pg.click("text=Add user"); pg.wait_for_selector("[role=dialog]")
    dlg = pg.locator("[role=dialog]")
    dlg.locator("input").nth(0).fill("ravi"); dlg.locator("input").nth(1).fill("Ravi (Kedia desk)"); dlg.locator("input").nth(2).fill("Welcome2026kd")
    dlg.locator("label:has-text('Kedia') input").check(); dlg.locator("label:has-text('Univest') input").check()
    pg.wait_for_timeout(500); cap("Adding a Viewer who may only see Kedia and Univest.", 3000); pg.screenshot(path=f"{OUT}/5_add_user.png")
    dlg.locator("button:has-text('Save')").click(); pg.wait_for_selector("[data-testid=user-ravi]"); pg.wait_for_timeout(800)
    row = pg.inner_text("[data-testid=user-ravi]")
    check("user added with broker access", "Viewer" in row and "Kedia" in row and "Univest" in row, row.replace("\n", " | "))
    # settings
    pg.click("aside >> text=Settings"); pg.wait_for_selector("text=Heartbeat timings"); pg.wait_for_timeout(800)
    cap("SETTINGS — timings for all brokers, broker display names, your password. Nothing else to configure."); pg.screenshot(path=f"{OUT}/6_settings.png", full_page=True)
    check("settings show 30 / 30 / 10", [pg.locator("input").nth(i).input_value() for i in range(3)] == ["30", "30", "10"])
    # sign out, sign in as ravi
    pg.click("button[aria-label='Sign out']"); pg.wait_for_url(BASE + "/login")
    pg.type("#u", "ravi", delay=50); pg.type("#p", "Welcome2026kd", delay=30); pg.click("button:has-text('Sign in')")
    pg.wait_for_selector("[data-testid=broker-card-KEDIA]"); pg.wait_for_timeout(1500)
    cards = sorted(x.get_attribute("data-testid") for x in pg.locator("[data-testid^=broker-card-]").all())
    side = pg.inner_text("aside")
    check("viewer sees ONLY Kedia and Univest", cards == ["broker-card-KEDIA", "broker-card-UNIVEST"], str(cards))
    check("viewer has no Users & Access, only My Account", "Users & Access" not in side and "My Account" in side)
    cap("Signed in as the new viewer: only Kedia and Univest are visible. Asked to change the temporary password.", 4500)
    pg.screenshot(path=f"{OUT}/7_viewer_home.png")
    pg.goto(BASE + "/broker/MODERNALGOS"); pg.wait_for_timeout(1500)
    check("viewer cannot open another broker's dashboard", "Broker not found" in pg.inner_text("main") if pg.locator("main").count() else "Broker not found" in pg.inner_text("body"))
    pg.goto(BASE + "/users"); pg.wait_for_timeout(800)
    check("viewer is sent home from /users", pg.evaluate("location.pathname") == "/")
    check("no page errors", not errs, str(errs[:2]))
    ctx.close(); br.close()
json.dump(res, open("simple_results.json", "w"), indent=1)
print(sum(r[1] for r in res), "/", len(res), "passed")
