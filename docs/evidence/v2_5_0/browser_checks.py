import json
from playwright.sync_api import sync_playwright
B = "http://127.0.0.1:8090"; R = {}
def login(pg):
    pg.goto(B + "/login"); pg.fill("#u", "admin"); pg.fill("#p", "AdminPass2026"); pg.click("button:has-text('Sign in')")
    pg.wait_for_selector("[data-testid^=broker-card-]"); pg.wait_for_timeout(800)
def shot(pg, path, full=True):
    pg.add_style_tag(content="header.sticky{position:relative!important}"); pg.wait_for_timeout(150); pg.screenshot(path=path, full_page=full)
with sync_playwright() as p:
    b = p.chromium.launch(); errs = []
    pg = b.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2, color_scheme="dark").new_page()
    pg.on("console", lambda m: m.type == "error" and errs.append(m.text))
    login(pg)
    # settings: link the two Windows servers to Modern Algos
    pg.goto(B + "/settings#servers"); pg.wait_for_selector("[data-testid='server-EC2AMAZ-J5H47MT']"); pg.wait_for_timeout(600)
    R["3 servers found in Prometheus"] = pg.locator("[data-testid^='server-']").count() == 3
    pg.select_option("[aria-label='Broker for EC2AMAZ-J5H47MT']", "MODERNALGOS")
    pg.select_option("[aria-label='Broker for EC2AMAZ-KTOPNTV']", "MODERNALGOS")
    pg.locator("#servers").screenshot(path="sh/5_settings_servers.png")
    pg.click("button:has-text('Save servers')"); pg.wait_for_timeout(2500)
    # sidebar: click Modern Algos -> Heartbeat + Server Health appear
    pg.goto(B + "/"); pg.wait_for_selector("[data-testid^=broker-card-]")
    R["sub-items hidden before click"] = pg.locator("[data-testid=nav-MODERNALGOS-servers]").count() == 0
    pg.click("[data-testid=nav-MODERNALGOS]"); pg.wait_for_selector("[data-testid=nav-MODERNALGOS-servers]")
    R["Heartbeat + Server Health under Modern Algos"] = pg.locator("[data-testid=nav-MODERNALGOS-heartbeat]").count() == 1
    R["server count badge"] = pg.locator("[data-testid=nav-MODERNALGOS-servers]").inner_text().strip().endswith("2")
    pg.wait_for_selector("[data-testid^=app-card-]"); pg.wait_for_timeout(600)
    shot(pg, "sh/1_heartbeat_with_tabs.png", False)
    pg.click("[data-testid=nav-MODERNALGOS-servers]"); pg.wait_for_selector("[data-testid='server-EC2AMAZ-J5H47MT']"); pg.wait_for_timeout(2000)
    R["2 servers shown, both UP"] = [e.get_attribute("data-up") for e in pg.locator("section[data-testid^='server-']").all()] == ["true", "true"]
    R["no target address/IP on page"] = "127.0.0.1" not in pg.content() and ":9182" not in pg.content()
    R["drives D: 92% shown"] = "92%" in pg.locator("[data-testid='server-EC2AMAZ-KTOPNTV'] [data-testid='disk-D:']").inner_text()
    R["charts drawn"] = pg.locator("section[data-testid^='server-'] svg path").count() >= 12
    shot(pg, "sh/2_server_health_1h.png")
    pg.click("[data-testid=range-6h]"); pg.wait_for_timeout(2500)
    box = pg.locator("[data-testid='server-EC2AMAZ-KTOPNTV'] [role=img][aria-label='CPU %']").bounding_box()
    pg.locator("[data-testid='server-EC2AMAZ-KTOPNTV'] [role=img][aria-label='Network']").scroll_into_view_if_needed(); pg.wait_for_timeout(300)
    box = pg.locator("[data-testid='server-EC2AMAZ-KTOPNTV'] [role=img][aria-label='Network']").bounding_box()
    pg.mouse.move(box["x"] + box["width"] * 0.55, box["y"] + 50); pg.wait_for_timeout(500)
    R["hover tooltip"] = pg.locator("[aria-label='Network'] div.absolute").count() == 1
    pg.add_style_tag(content="header.sticky{position:relative!important}")
    pg.screenshot(path="sh/3_hover_viewport.png")
    pg.locator("[data-testid='server-EC2AMAZ-KTOPNTV']").screenshot(path="sh/3_server_6h.png")
    pg.click("[data-testid=tab-heartbeat]"); pg.wait_for_selector("[data-testid^=app-card-]")
    R["Heartbeat tab returns to heartbeat"] = pg.url.endswith("/broker/MODERNALGOS")
    lt = b.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2, color_scheme="light").new_page()
    login(lt); lt.goto(B + "/broker/MODERNALGOS/servers"); lt.wait_for_selector("[data-testid='server-EC2AMAZ-J5H47MT']"); lt.wait_for_timeout(2000)
    shot(lt, "sh/4_server_health_light.png")
    mb = b.new_context(**p.devices["iPhone 13"], color_scheme="dark").new_page()
    login(mb); mb.goto(B + "/broker/MODERNALGOS/servers"); mb.wait_for_selector("[data-testid='server-EC2AMAZ-J5H47MT']"); mb.wait_for_timeout(2000)
    mb.screenshot(path="sh/6_mobile.png")
    R["no sideways scroll on phone"] = not mb.evaluate("document.documentElement.scrollWidth > window.innerWidth")
    R["console errors"] = errs
    b.close()
print(json.dumps(R, indent=1))
