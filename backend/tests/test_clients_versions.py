"""Client codes and application versions from the logs (synthetic logs shaped like the real ones)."""
from datetime import timedelta

from tests.fake_es import FILEBEAT_SERILOG_PROPS, serilog_doc
from tests.helpers import create_broker, now


def _seed(es, t):
    day = t.strftime("%Y.%m.%d")
    k = es.add_index(f"kedia-{day}", FILEBEAT_SERILOG_PROPS)
    m = es.add_index(f"modernalgos-{day}", FILEBEAT_SERILOG_PROPS)
    lines = [
        (k, 50, "AT_Trades", "clientcode in111 A124468 KEDIA 402795 symbol:NIFTY26D0125950PE dir_exitprm50 MAB1A10"),
        (k, 40, "AT_Trades", "clientcode in112 A124468 KEDIA 402796 symbol:BANKNIFTY dir_entry"),
        (k, 30, "OrdersStatus_Update", "clientcode in113 B998877 KEDIA 402797 order placed"),
        (k, 20, "OrdersStatus_Update", "order A777777 without the keyword is not read"),
        (k, 60, "AT_Trades", "Exe Started. Version 2.4.0"),
        (k, 10, "OrdersStatus_Update", "Exe Started. Version 1.9.0"),
        (m, 70, "AT_Trades", "Exe Started. Version 2.4.0"),
        (m, 5, "AT_Trades", "Exe Started. Version 2.5.0"),
        (m, 15, "OrdersStatus_Update", "Exe Started. Version 1.9.0"),
    ]
    for idx, mins, app, msg in lines:
        idx.add(serilog_doc(t - timedelta(minutes=mins), app, None, None, msg, ip=None))


def _brokers(client, admin):
    k = create_broker(client, admin, code="KEDIA", name="Kedia", sources=[{"index_pattern": "kedia-*"}])
    m = create_broker(client, admin, code="MODERNALGOS", name="Modern Algos", sources=[{"index_pattern": "modernalgos-*"}])
    return k, m


def _scan(sf, es, t):
    from app.monitoring.log_scan import scan_all
    with sf() as db:
        out = scan_all(db, es, t)
        db.commit()
        return out


def test_client_codes_found_listed_and_logs(client, admin, es, sf):
    t = now()
    _seed(es, t)
    k, _ = _brokers(client, admin)
    stats = _scan(sf, es, t)
    assert stats["clients"] == 2
    body = client.get(f"/api/v1/brokers/{k['id']}/clients", headers=admin).json()
    rows = {r["code"]: r for r in body["items"]}
    assert set(rows) == {"A124468", "B998877"}                      # A777777 is in a line without "clientcode"
    assert rows["A124468"]["lines"] == 2 and rows["A124468"]["applications"] == ["AT_Trades"]
    assert not [c for c in rows if c in ("MAB1A10", "402795", "KEDIA", "in111")]
    logs = client.get(f"/api/v1/brokers/{k['id']}/clients/A124468/logs?days=7", headers=admin).json()
    assert len(logs["lines"]) == 2 and logs["lines"][0]["application"] == "AT_Trades" and logs["known"]
    assert "402796" in logs["lines"][0]["message"]                  # newest first
    # searching any code asks Elasticsearch directly (also lines without the keyword)
    any_code = client.get(f"/api/v1/brokers/{k['id']}/clients/A777777/logs", headers=admin).json()
    assert len(any_code["lines"]) == 1 and not any_code["known"]
    # a second scan reads only new lines: counts are not doubled
    _scan(sf, es, t + timedelta(minutes=1))
    rows = {r["code"]: r for r in client.get(f"/api/v1/brokers/{k['id']}/clients", headers=admin).json()["items"]}
    assert rows["A124468"]["lines"] == 2


def test_versions_matrix_reference_and_history(client, admin, es, sf):
    t = now()
    _seed(es, t)
    _brokers(client, admin)
    _scan(sf, es, t)
    m = client.get("/api/v1/versions", headers=admin).json()
    assert m["reference"] == "MODERNALGOS" and [c["code"] for c in m["columns"]][0] == "MODERNALGOS"
    rows = {r["application"]: r["cells"] for r in m["rows"]}
    assert rows["AT_Trades"]["MODERNALGOS"]["version"] == "2.5.0"
    assert rows["AT_Trades"]["KEDIA"]["version"] == "2.4.0" and rows["AT_Trades"]["KEDIA"]["vs_reference"] == "behind"
    assert rows["OrdersStatus_Update"]["KEDIA"]["vs_reference"] == "same"
    h = client.get("/api/v1/versions/history?broker=MODERNALGOS&application=AT_Trades", headers=admin).json()["items"]
    assert [x["version"] for x in h] == ["2.5.0", "2.4.0"]
    # recorded by hand (apps that do not log their version)
    r = client.post("/api/v1/versions", headers=admin, json={"broker_code": "KEDIA", "application": "AT_Trades",
                                                              "version": "2.5.0", "note": "deployed by release team"})
    assert r.json() == {"recorded": True}
    rows = {r["application"]: r["cells"] for r in client.get("/api/v1/versions", headers=admin).json()["rows"]}
    assert rows["AT_Trades"]["KEDIA"]["version"] == "2.5.0" and rows["AT_Trades"]["KEDIA"]["source"] == "MANUAL"
    assert rows["AT_Trades"]["KEDIA"]["vs_reference"] == "same"


def test_viewer_access_and_pattern_test(client, admin, es, sf):
    from tests.conftest import login, make_user
    t = now()
    _seed(es, t)
    k, m = _brokers(client, admin)
    _scan(sf, es, t)
    make_user(sf, "kv", "VIEWER", [(k["id"], False)], grants=["logs"])
    v = login(client, "kv")
    assert client.get(f"/api/v1/brokers/{m['id']}/clients", headers=v).status_code == 404
    assert client.get(f"/api/v1/brokers/{k['id']}/clients", headers=v).json()["total"] == 2
    cols = [c["code"] for c in client.get("/api/v1/versions", headers=v).json()["columns"]]
    assert cols == ["MODERNALGOS", "KEDIA"]                          # reference column + own broker only
    assert client.post("/api/v1/versions", headers=v, json={"broker_code": "KEDIA", "application": "x", "version": "1"}).status_code == 403
    for bad in ("abc", "latest", "-", "1..2"):
        assert client.post("/api/v1/versions", headers=admin, json={"broker_code": "KEDIA", "application": "x", "version": bad}).status_code == 422, bad
    for good in ("2.5.0", "v2.5", "2.5.0.1", "2.5.0-beta1", "3"):
        assert client.post("/api/v1/versions", headers=admin, json={"broker_code": "KEDIA", "application": "y", "version": good}).status_code == 200, good
    r = client.post("/api/v1/log-patterns/test", headers=admin,
                    json={"kind": "clients", "pattern": r"\b[A-Z]{1,2}\d{5,8}\b", "keyword": "clientcode"}).json()["items"]
    kd = next(x for x in r if x["broker"] == "KEDIA")
    assert set(kd["found"]) == {"A124468", "B998877"} and "clientcode" in kd["sample"]
    assert client.post("/api/v1/log-patterns/test", headers=admin,
                       json={"kind": "versions", "pattern": "version", "keyword": "version"}).status_code == 400


def test_general_logs_are_the_lines_without_a_client(client, admin, es, sf):
    t = now()
    _seed(es, t)
    k, _ = _brokers(client, admin)
    idx = es.indices[f"kedia-{t.strftime('%Y.%m.%d')}"] if hasattr(es, "indices") else None
    extra = [(25, "AT_Trades", "HeartBeat : OK"), (24, "AT_Trades", "Connection timeout to exchange gateway, retrying"),
             (23, "OrdersStatus_Update", "Order book refreshed")]
    from tests.fake_es import serilog_doc
    target = idx or next(i for name, i in getattr(es, "_indices", {}).items() if name.startswith("kedia-"))
    for mins, app, msg in extra:
        target.add(serilog_doc(t - timedelta(minutes=mins), app, None, None, msg, ip=None))
    g = client.get(f"/api/v1/brokers/{k['id']}/general-logs?days=1", headers=admin).json()
    msgs = [x["message"] for x in g["lines"]]
    assert not any("clientcode" in m for m in msgs)                    # client lines are on the client pages
    assert "HeartBeat : OK" not in msgs                                 # heartbeat lines hidden by default
    assert "Order book refreshed" in msgs and "Exe Started. Version 2.4.0" in msgs
    g = client.get(f"/api/v1/brokers/{k['id']}/general-logs?days=1&errors=true", headers=admin).json()
    assert [x["message"] for x in g["lines"]] == ["Connection timeout to exchange gateway, retrying"]
    g = client.get(f"/api/v1/brokers/{k['id']}/general-logs?days=1&q=order%20book", headers=admin).json()
    assert [x["message"] for x in g["lines"]] == ["Order book refreshed"]
    g = client.get(f"/api/v1/brokers/{k['id']}/general-logs?days=1&heartbeats=true&app=AT_Trades", headers=admin).json()
    assert "HeartBeat : OK" in [x["message"] for x in g["lines"]] and {x["application"] for x in g["lines"]} == {"AT_Trades"}


def test_find_a_client_by_any_detail(client, admin, es, sf):
    """Client code not known: search an order number or a symbol and get the client(s) it belongs to."""
    t = now()
    _seed(es, t)
    k, _ = _brokers(client, admin)
    r = client.get(f"/api/v1/brokers/{k['id']}/clients/find?q=BANKNIFTY", headers=admin)
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    assert [i["code"] for i in items] == ["A124468"] and items[0]["applications"] == ["AT_Trades"]
    assert "BANKNIFTY" in items[0]["sample"]
    assert [i["code"] for i in client.get(f"/api/v1/brokers/{k['id']}/clients/find?q=402797", headers=admin).json()["items"]] == ["B998877"]
    # part of a longer word: NIFTY inside "symbol:NIFTY26D0125950PE" (and BANKNIFTY)
    assert [i["code"] for i in client.get(f"/api/v1/brokers/{k['id']}/clients/find?q=26D01259", headers=admin).json()["items"]] == ["A124468"]
    assert client.get(f"/api/v1/brokers/{k['id']}/clients/find?q=nothing-like-this", headers=admin).json()["items"] == []
    assert client.get(f"/api/v1/brokers/{k["id"]}/clients/find?q=%20", headers=admin).status_code == 400


def test_client_period_filters_and_one_letter_search(client, admin, es, sf):
    from urllib.parse import quote
    t = now()
    _seed(es, t)
    k, _ = _brokers(client, admin)
    _scan(sf, es, t)
    iso = lambda x: quote(x.isoformat())
    base = f"/api/v1/brokers/{k['id']}/clients"
    assert {r["code"] for r in client.get(f"{base}?since={iso(t - timedelta(hours=1))}", headers=admin).json()["items"]} == {"A124468", "B998877"}
    assert client.get(f"{base}?since={iso(t + timedelta(hours=1))}", headers=admin).json()["items"] == []
    assert client.get(f"{base}?until={iso(t - timedelta(days=2))}", headers=admin).json()["items"] == []
    # live search from one letter
    r = client.get(f"{base}/find?q=B", headers=admin)
    assert r.status_code == 200 and "A124468" in {i["code"] for i in r.json()["items"]}        # BANKNIFTY
    win = f"since={iso(t - timedelta(minutes=45))}&until={iso(t)}"
    assert [i["code"] for i in client.get(f"{base}/find?q=BANKNIFTY&{win}", headers=admin).json()["items"]] == ["A124468"]
    win_old = f"since={iso(t - timedelta(days=3))}&until={iso(t - timedelta(days=2))}"
    assert client.get(f"{base}/find?q=BANKNIFTY&{win_old}", headers=admin).json()["items"] == []
