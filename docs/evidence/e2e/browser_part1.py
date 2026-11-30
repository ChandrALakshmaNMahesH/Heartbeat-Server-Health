"""Browser E2E for spec v3 against the standalone app on :8090 (mock Elasticsearch)."""
import json, sys, time
from playwright.sync_api import sync_playwright
BASE = "http://127.0.0.1:8090"
OUT = "shots"
import os; os.makedirs(OUT, exist_ok=True)
results = []
def check(name, cond, detail=""):
    results.append((name, bool(cond), detail)); print(("PASS " if cond else "FAIL ") + name, detail, flush=True)

with sync_playwright() as p:
    b = p.chromium.launch()
    ctx = b.new_context(viewport={"width": 1440, "height": 900}, color_scheme="dark", device_scale_factor=1)
    page = ctx.new_page()
    api_calls, navs, console_err = [], [], []
    page.on("request", lambda r: api_calls.append((time.time(), r.url)) if "/api/" in r.url else None)
    page.on("framenavigated", lambda f: navs.append(f.url) if f == page.main_frame else None)
    page.on("console", lambda m: console_err.append(m.text) if m.type == "error" else None)
    page.goto(BASE + "/login")
    page.fill("#u", "admin"); page.fill("#p", "AdminPass2026"); page.click("button:has-text('Sign in')")
    page.wait_for_url(BASE + "/")
    page.wait_for_selector("[data-testid=broker-card-KEDIA]", timeout=60000)
    t_login = time.time()
    page.wait_for_timeout(1500)
    tiles = {l: page.inner_text(f"[data-testid='tile-{l}']") for l in ["Total Brokers", "Total Applications", "UP", "DOWN", "UNKNOWN"]}
    check("overview has 5 summary cards", len(tiles) == 5, json.dumps({k: v.split(chr(10))[0] for k, v in tiles.items()}))
    card = page.inner_text("[data-testid=broker-card-KEDIA]")
    check("broker card shows last activity", "Last activity" in card and "ago" in card, card.replace("\n", " | "))
    page.screenshot(path=f"{OUT}/01_overview_dark.png")
    # sidebar: overview, brokers, ES status, settings, theme
    side = page.inner_text("aside")
    check("sidebar items", all(x in side for x in ["Overview", "KEDIA", "Elasticsearch", "Settings", "Light mode"]), side.replace("\n", " | ")[:200])
    # broker dashboard
    page.click("aside >> text=Kedia")
    page.wait_for_selector("[data-testid=app-card-AT_Trades]")
    nav_before = len(navs)
    c = page.inner_text("[data-testid=app-card-AT_Trades]")
    check("app card fields", all(x in c for x in ["Last heartbeat", "Time elapsed", "Expected every", "30 s", "Monitoring", "Active", "HEARTBEAT OK"]), c.replace("\n", " | "))
    page.screenshot(path=f"{OUT}/02_kedia_dark.png")
    # wait for WhiteBoxEngine to go DOWN live
    t0 = time.time()
    page.wait_for_selector("[data-testid=app-card-WhiteBoxEngine][data-status=DOWN]", timeout=120000)
    check("WhiteBoxEngine turned DOWN without reload", len(navs) == nav_before, f"after {int(time.time()-t0)}s, navigations={len(navs)-nav_before}")
    page.screenshot(path=f"{OUT}/03_kedia_down_dark.png")
    # filters
    page.click("button[aria-pressed]:has-text('Down')")
    shown = page.locator("[data-testid^=app-card-]").count()
    check("DOWN filter shows only down apps", shown == 1, f"{shown} shown")
    page.fill("input[placeholder='Search applications or hosts']", "white")
    page.screenshot(path=f"{OUT}/04_filters.png")
    page.click("text=Clear filters")
    check("Clear filters restores all", page.locator("[data-testid^=app-card-]").count() == 5)
    # new broker appears without refresh
    page.wait_for_selector("aside >> text=Zerodha", timeout=180000)
    check("new broker ZERODHA appeared in sidebar live", len(navs) == nav_before)
    page.click("aside >> text=Overview")
    page.wait_for_selector("[data-testid=broker-card-ZERODHA]")
    page.wait_for_timeout(1000)
    page.screenshot(path=f"{OUT}/05_overview_two_brokers_dark.png")
    # request budget: only the stream + initial calls, no polling
    t_w = time.time(); n0 = len(api_calls)
    page.wait_for_timeout(30000)
    window = [u for t, u in api_calls if t >= t_w]
    check("no polling: API requests in 30 s", len(window) == 0, f"{len(window)} requests: {window[:5]}")
    # theme
    page.click("aside >> text=Light mode")
    page.wait_for_timeout(500)
    page.screenshot(path=f"{OUT}/06_overview_light.png")
    page.click("aside >> text=Zerodha")
    page.wait_for_selector("[data-testid=app-card-RiskEngine]")
    page.wait_for_timeout(800)
    page.screenshot(path=f"{OUT}/07_zerodha_light.png")
    page.reload(); page.wait_for_selector("[data-testid=app-card-RiskEngine]")
    check("theme persists after reload", page.evaluate("document.documentElement.dataset.theme") == "light")
    check("no console errors", not console_err, str(console_err[:3]))
    # mobile
    m = b.new_context(viewport={"width": 390, "height": 844}, color_scheme="light", device_scale_factor=2, is_mobile=True)
    mp = m.new_page()
    mp.goto(BASE + "/login"); mp.fill("#u", "admin"); mp.fill("#p", "AdminPass2026"); mp.click("button:has-text('Sign in')")
    mp.wait_for_selector("[data-testid=broker-card-KEDIA]")
    mp.wait_for_timeout(800)
    sw = mp.evaluate("document.documentElement.scrollWidth"); cw = mp.evaluate("document.documentElement.clientWidth")
    check("mobile overview: no horizontal scroll", sw <= cw, f"{sw} vs {cw}")
    mp.screenshot(path=f"{OUT}/08_mobile_overview.png", full_page=True)
    mp.goto(BASE + "/broker/KEDIA"); mp.wait_for_selector("[data-testid=app-card-AT_Trades]"); mp.wait_for_timeout(600)
    sw = mp.evaluate("document.documentElement.scrollWidth")
    check("mobile broker: no horizontal scroll", sw <= cw, f"{sw} vs {cw}")
    mp.screenshot(path=f"{OUT}/09_mobile_kedia.png")
    json.dump(results, open("results.json", "w"), indent=1)
    b.close()
print(sum(r[1] for r in results), "/", len(results), "passed")
