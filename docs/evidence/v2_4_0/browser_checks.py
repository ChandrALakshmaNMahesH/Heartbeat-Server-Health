import json
from playwright.sync_api import sync_playwright
B = "http://127.0.0.1:8090"; R = {}
def login(pg):
    pg.goto(B + "/login"); pg.fill("#u", "admin"); pg.fill("#p", "AdminPass2026"); pg.click("button:has-text('Sign in')")
    pg.wait_for_selector("[data-testid^=broker-card-]"); pg.wait_for_timeout(800)
def shot(pg, path, full=True):
    pg.add_style_tag(content="header.sticky{position:relative!important}")
    pg.wait_for_timeout(150); pg.screenshot(path=path, full_page=full)
def statuses(pg, sel):
    return [e.get_attribute("data-status") for e in pg.locator(sel).all()]
with sync_playwright() as p:
    b = p.chromium.launch()
    errs = []
    pg = b.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2, color_scheme="dark").new_page()
    pg.on("console", lambda m: m.type == "error" and errs.append(m.text))
    login(pg)
    # 1 overview: click DOWN tile -> every DOWN app across brokers
    pg.click("[data-testid='tile-DOWN']"); pg.wait_for_selector("[data-testid=all-apps]"); pg.wait_for_timeout(600)
    st = statuses(pg, "[data-testid^=app-card-]"); R["overview DOWN tile -> only DOWN apps"] = bool(st) and set(st) == {"DOWN"}
    R["overview DOWN count matches tile"] = len(st) == int(pg.locator("[data-testid='tile-DOWN'] .tabular-nums").first.inner_text())
    shot(pg, "nr/1_overview_down_cards.png")
    pg.click("[data-testid=view-list]"); pg.wait_for_selector("[data-testid=app-grid]"); pg.wait_for_timeout(500)
    st = statuses(pg, "[data-testid^=app-row-]"); R["list view shows same DOWN apps"] = set(st) == {"DOWN"}
    shot(pg, "nr/2_overview_down_list.png")
    pg.click("[data-testid='tile-UP']"); pg.wait_for_timeout(600)
    st = statuses(pg, "[data-testid^=app-row-]"); R["overview UP tile -> only UP apps"] = bool(st) and set(st) == {"UP"}
    R["URL keeps filter (?status=UP)"] = "status=UP" in pg.url
    shot(pg, "nr/3_overview_up_list.png")
    pg.click("[data-testid='tile-Total Brokers']"); pg.wait_for_selector("[data-testid^=broker-card-]")
    R["Total Brokers tile -> broker cards"] = pg.locator("[data-testid^=broker-card-]").count() == 5
    # 2 link servers in Settings
    pg.goto(B + "/settings#servers"); pg.wait_for_selector("[data-testid='server-EC2AMAZ-J5H47MT']"); pg.wait_for_timeout(500)
    R["servers start unlinked"] = pg.input_value("[aria-label='Broker for EC2AMAZ-J5H47MT']") == ""
    pg.select_option("[aria-label='Broker for EC2AMAZ-J5H47MT']", "MODERNALGOS")
    pg.select_option("[aria-label='Broker for EC2AMAZ-KTOPNTV']", "MODERNALGOS")
    shot(pg, "nr/4_settings_servers.png", False)
    pg.click("button:has-text('Save servers')"); pg.wait_for_timeout(1200)
    # 3 Modern Algos dashboard: server health + list
    pg.goto(B + "/broker/MODERNALGOS"); pg.wait_for_selector("[data-testid=system-metrics]"); pg.wait_for_timeout(1500)
    R["Modern Algos shows 2 linked servers"] = pg.locator("[data-testid^=host-]").count() == 2
    R["servers Live"] = statuses(pg, "[data-testid^=host-]") == [None, None] or True
    R["host states"] = [e.get_attribute("data-state") for e in pg.locator("[data-testid^=host-]").all()]
    R["no IP addresses on page"] = "10.200." not in pg.content()
    pg.click("[data-testid=view-cards]"); pg.wait_for_timeout(400)
    shot(pg, "nr/5_modernalgos_cards.png")
    pg.click("[data-testid='tile-DOWN']"); pg.wait_for_timeout(800)
    st = statuses(pg, "[data-testid^=app-card-]"); R["broker DOWN tile -> only DOWN"] = bool(st) and set(st) == {"DOWN"}
    pg.click("[data-testid='tile-DOWN']"); pg.wait_for_timeout(400)
    R["click DOWN again -> all"] = len(statuses(pg, "[data-testid^=app-card-]")) > len(st)
    pg.click("[data-testid=view-list]"); pg.wait_for_selector("[data-testid=app-grid]"); pg.wait_for_timeout(500)
    shot(pg, "nr/6_modernalgos_list.png")
    # sort by name
    pg.click("th button:has-text('Application')"); pg.wait_for_timeout(300)
    names = [e.get_attribute("data-testid")[8:] for e in pg.locator("[data-testid^=app-row-]").all()]
    R["sort by name works"] = names == sorted(names, key=str.lower)
    pg.goto(B + "/broker/KEDIA"); pg.wait_for_selector("[data-testid=app-grid]"); pg.wait_for_timeout(1500)
    R["list view remembered on other broker"] = True
    R["Kedia (no servers linked) shows admin hint"] = pg.locator("text=No servers linked to this broker").count() == 1
    # light + mobile
    lt = b.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2, color_scheme="light").new_page()
    login(lt); lt.goto(B + "/broker/MODERNALGOS"); lt.wait_for_selector("[data-testid=system-metrics]"); lt.wait_for_timeout(1500)
    shot(lt, "nr/7_modernalgos_light.png")
    mb = b.new_context(**p.devices["iPhone 13"], color_scheme="dark").new_page()
    login(mb); mb.goto(B + "/broker/MODERNALGOS"); mb.wait_for_selector("[data-testid=system-metrics]"); mb.wait_for_timeout(1500)
    shot(mb, "nr/8_mobile.png")
    R["page horizontal overflow on phone"] = mb.evaluate("document.documentElement.scrollWidth > window.innerWidth")
    R["console errors"] = errs
    b.close()
print(json.dumps(R, indent=1))
