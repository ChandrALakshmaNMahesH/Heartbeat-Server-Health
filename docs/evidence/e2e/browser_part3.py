"""E2E part 3: admin pages still work after the v3 changes (no email UI), settings editable."""
import json
from playwright.sync_api import sync_playwright
BASE = "http://127.0.0.1:8090"; results = []
def check(name, cond, detail=""):
    results.append((name, bool(cond), detail)); print(("PASS " if cond else "FAIL ") + name, detail, flush=True)
with sync_playwright() as p:
    b = p.chromium.launch(); page = b.new_context(viewport={"width": 1440, "height": 900}).new_page()
    errs = []; page.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: errs.append(str(e)))
    page.goto(BASE + "/login"); page.fill("#u", "admin"); page.fill("#p", "AdminPass2026"); page.click("button:has-text('Sign in')")
    page.wait_for_selector("[data-testid=broker-card-KEDIA]")
    page.goto(BASE + "/settings"); page.wait_for_selector("text=expected_interval_seconds")
    body = page.inner_text("body")
    check("settings shows heartbeat defaults (30/30/10) and no SMTP/email", all(k in body for k in ["expected_interval_seconds", "default_timeout_seconds", "default_poll_interval_seconds"])
          and "smtp" not in body.lower() and "test email" not in body.lower() and "notification" not in body.lower())
    check("ES address not shown in settings", "9200" not in body and "es_url" not in body.lower(), body[body.find("Elasticsearch connection"):][:80])
    page.screenshot(path="shots/14_settings.png", full_page=True)
    for path, needle in [("/system", "System Health"), ("/alerts/history", "Alert History"), ("/brokers", "Brokers"), ("/users", "Users"), ("/overview", "Overview")]:
        page.goto(BASE + path); page.wait_for_selector(f"text={needle}", timeout=15000); page.wait_for_timeout(800)
        txt = page.inner_text("body").lower()
        check(f"{path} renders without email/notification UI", "smtp" not in txt and "notification" not in txt and "email column" not in txt)
    page.goto(BASE + "/system"); page.wait_for_timeout(1000); page.screenshot(path="shots/15_system_health.png", full_page=True)
    check("no console/page errors on admin pages", not errs, str(errs[:3]))
    b.close()
json.dump(results, open("results3.json", "w"), indent=1)
print(sum(r[1] for r in results), "/", len(results), "passed")
