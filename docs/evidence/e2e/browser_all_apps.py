"""All applications per broker: heartbeat -> UP, no heartbeat -> DOWN (mock ES shaped like the real cluster)."""
import json, os
from playwright.sync_api import sync_playwright
BASE = "http://127.0.0.1:8090"; OUT = "allapps"; os.makedirs(OUT, exist_ok=True); res = []
def check(n, c, d=""): res.append((n, bool(c), d)); print(("PASS " if c else "FAIL ") + n, d, flush=True)
with sync_playwright() as p:
    br = p.chromium.launch(); pg = br.new_context(viewport={"width": 1440, "height": 900}, color_scheme="dark").new_page()
    errs = []; pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(BASE + "/login"); pg.fill("#u", "admin"); pg.fill("#p", "AdminPass2026"); pg.click("button:has-text('Sign in')")
    pg.wait_for_selector("[data-testid=broker-card-DHAN]"); pg.wait_for_timeout(1500)
    tiles = pg.locator("[data-testid^=tile-]").all_inner_texts()
    check("overview: 5 brokers incl. Dhan, UNKNOWN tile hidden", pg.locator("[data-testid^=broker-card-]").count() == 5 and not any("UNKNOWN" in t for t in tiles), str([t.replace(chr(10), ' ') for t in tiles]))
    pg.screenshot(path=f"{OUT}/1_overview.png")
    pg.click("aside a[href='/broker/KEDIA']"); pg.wait_for_selector("[data-testid=app-card-BinFileWriting]"); pg.wait_for_timeout(1200)
    st = {x.get_attribute("data-testid")[9:]: x.get_attribute("data-status") for x in pg.locator("[data-testid^=app-card-]").all()}
    check("Kedia: all 6 applications shown; heartbeat apps UP, others DOWN", st == {"AT_Trades": "UP", "OrdersStatus_Update": "UP", "BinFileWriting": "DOWN", "Research_Picks_Live": "DOWN", "Inmem_Data": "DOWN", "WeeklySettlement": "DOWN"}, str(st))
    t = pg.inner_text("[data-testid=app-card-BinFileWriting]")
    check("never-heartbeat card says NOT OK and 'never received'", "HEARTBEAT NOT OK" in t and "never received" in t, t.replace("\n", " | "))
    pg.screenshot(path=f"{OUT}/2_kedia.png")
    pg.click("button[aria-pressed]:has-text('Up')"); pg.wait_for_timeout(800)
    pg.screenshot(path=f"{OUT}/3_kedia_up_filter.png")
    check("Up filter shows the 2 heartbeat apps", pg.locator("[data-testid^=app-card-]").count() == 2)
    pg.click("text=Clear filters")
    pg.click("aside a[href='/broker/UNIVEST']"); pg.wait_for_selector("[data-testid=app-card-RMSApp]"); pg.wait_for_timeout(1200)
    pg.screenshot(path=f"{OUT}/4_univest.png")
    check("Univest: 5 applications", pg.locator("[data-testid^=app-card-]").count() == 5)
    check("no page errors", not errs, str(errs[:2]))
    br.close()
json.dump(res, open("allapps_results.json", "w"), indent=1)
print(sum(r[1] for r in res), "/", len(res), "passed")
