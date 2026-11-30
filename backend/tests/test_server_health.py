"""Server Health from Prometheus (fake gateway; PromQL verified separately against a real Prometheus)."""
import pytest

from tests.conftest import login, make_user
from tests.fake_prom import FakePrometheus
from tests.helpers import create_broker


@pytest.fixture
def prom():
    from app.integrations.prometheus.client import set_prom_gateway
    from app.monitoring.server_health import clear_cache

    fake = FakePrometheus()
    set_prom_gateway(fake)
    clear_cache()
    yield fake
    set_prom_gateway(None)
    clear_cache()


def _link(client, admin, mapping):
    r = client.put("/api/v1/settings/metrics.server_brokers", headers=admin, json={"value": mapping})
    assert r.status_code == 200, r.text
    from app.monitoring.server_health import clear_cache
    clear_cache()


def test_servers_found_linked_and_shown_under_broker(client, admin, prom):
    ma = create_broker(client, admin, code="MODERNALGOS", name="Modern Algos")
    kedia = create_broker(client, admin, code="KEDIA", name="Kedia")
    r = client.get("/api/v1/servers", headers=admin)
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    assert [s["name"] for s in items] == ["EC2AMAZ-J5H47MT", "EC2AMAZ-KTOPNTV"]
    assert all(s["broker_code"] is None and s["up"] for s in items)
    assert "10.200." not in r.text and ":9182" not in r.text           # target addresses never sent
    # nothing linked yet: nothing shown, never guessed
    assert client.get(f"/api/v1/brokers/{ma['id']}/server-health", headers=admin).json()["servers"] == []
    _link(client, admin, {s["id"]: "MODERNALGOS" for s in items})
    r = client.get(f"/api/v1/brokers/{ma['id']}/server-health?range=6h", headers=admin)
    assert r.status_code == 200, r.text
    assert "10.200." not in r.text and ":9182" not in r.text
    body = r.json()
    assert body["range"] == "6h" and len(body["servers"]) == 2
    s = {x["name"]: x for x in body["servers"]}["EC2AMAZ-KTOPNTV"]
    assert s["os"] == "Microsoft Windows Server 2019 Datacenter" and s["cores"] == 8 and s["up"] is True
    assert s["memory"]["total_bytes"] == 32 * 2**30 and s["memory"]["used_pct"] == 75.0
    assert s["memory"]["available_bytes"] == 8 * 2**30
    assert s["swap"] == {"label": "Page file", "total_bytes": 8 * 2**30, "used_bytes": 2 * 2**30, "used_pct": 25.0}
    assert [(d["name"], d["used_pct"]) for d in s["disks"]] == [("C:", 60.0), ("D:", 92.0)]
    assert s["storage"]["total_bytes"] == 200 * 2**30 and s["storage"]["free_bytes"] == 48 * 2**30
    assert s["network"] == {"in_bytes_per_s": 1e6, "out_bytes_per_s": 2e5}
    assert s["tcp_connections"] == 120 and s["processes"] == 150 and 86000 < s["uptime_seconds"] < 86800
    assert len(s["series"]["cpu"]) > 200 and len(s["series"]["memory"]) > 200
    # the sidebar learns which brokers have servers
    from app.database.session import get_session_factory
    from app.services.live import build_snapshot
    with get_session_factory()() as db:
        snap = build_snapshot(db, None)
    b = {x["code"]: x for x in snap["brokers"]}
    assert b["MODERNALGOS"]["servers"] == 2 and b["KEDIA"]["servers"] == 0
    assert client.get(f"/api/v1/brokers/{kedia['id']}/server-health", headers=admin).json()["servers"] == []


def test_down_server_and_prometheus_outage(client, admin, prom):
    ma = create_broker(client, admin, code="MODERNALGOS", name="Modern Algos")
    items = client.get("/api/v1/servers", headers=admin).json()["items"]
    _link(client, admin, {items[0]["id"]: "MODERNALGOS"})
    prom.up = {i: 0 for i in prom.up}
    from app.monitoring.server_health import clear_cache
    clear_cache()
    s = client.get(f"/api/v1/brokers/{ma['id']}/server-health", headers=admin).json()["servers"][0]
    assert s["up"] is False
    prom.down = True
    clear_cache()
    r = client.get(f"/api/v1/brokers/{ma['id']}/server-health", headers=admin)
    assert r.status_code == 503 and "Prometheus" in r.json()["error"]["message"]
    assert "127.0.0.1" not in r.text and "9090" not in r.text


def test_viewer_sees_only_own_brokers_servers(client, admin, sf, prom):
    ma = create_broker(client, admin, code="MODERNALGOS", name="Modern Algos")
    kedia = create_broker(client, admin, code="KEDIA", name="Kedia")
    items = client.get("/api/v1/servers", headers=admin).json()["items"]
    _link(client, admin, {items[0]["id"]: "MODERNALGOS"})
    make_user(sf, "kv", "VIEWER", [(kedia["id"], False)], grants=["server_health"])
    v = login(client, "kv")
    assert client.get(f"/api/v1/brokers/{ma['id']}/server-health", headers=v).status_code == 404
    assert client.get(f"/api/v1/brokers/{kedia['id']}/server-health", headers=v).json()["servers"] == []
    assert client.get("/api/v1/servers", headers=v).status_code == 403
    assert client.get(f"/api/v1/brokers/{ma['id']}/server-health?range=99d", headers=admin).status_code == 400


def test_server_names_and_links_validated(client, admin, prom):
    for bad in ([], {"x": 1}, "MODERNALGOS"):
        assert client.put("/api/v1/settings/metrics.server_brokers", headers=admin, json={"value": bad}).status_code == 400
    items = client.get("/api/v1/servers", headers=admin).json()["items"]
    r = client.put("/api/v1/settings/metrics.server_names", headers=admin, json={"value": {items[0]["id"]: "Trading Server 1"}})
    assert r.status_code == 200
    from app.monitoring.server_health import clear_cache
    clear_cache()
    names = [s["name"] for s in client.get("/api/v1/servers", headers=admin).json()["items"]]
    assert "Trading Server 1" in names


def test_rename_server_on_the_page(client, admin, sf, prom):
    ma = create_broker(client, admin, code="MODERNALGOS", name="Modern Algos")
    items = client.get("/api/v1/servers", headers=admin).json()["items"]
    sid = items[0]["id"]
    _link(client, admin, {sid: "MODERNALGOS"})
    r = client.put(f"/api/v1/servers/{sid}/name", headers=admin, json={"name": "  Trading   Server 1 "})
    assert r.status_code == 200 and r.json()["name"] == "Trading Server 1"
    s = client.get(f"/api/v1/brokers/{ma['id']}/server-health", headers=admin).json()["servers"][0]
    assert s["name"] == "Trading Server 1" and s["host_name"] == "EC2AMAZ-J5H47MT"
    assert client.put(f"/api/v1/servers/{sid}/name", headers=admin, json={"name": ""}).json()["name"] is None
    from app.monitoring.server_health import clear_cache
    clear_cache()
    assert client.get(f"/api/v1/brokers/{ma['id']}/server-health", headers=admin).json()["servers"][0]["name"] == "EC2AMAZ-J5H47MT"
    assert client.put("/api/v1/servers/nope/name", headers=admin, json={"name": "x"}).status_code == 404
    make_user(sf, "mv", "VIEWER", [(ma["id"], False)], grants=["server_health"])
    assert client.put(f"/api/v1/servers/{sid}/name", headers=login(client, "mv"), json={"name": "x"}).status_code == 403


def test_overview_all_servers_admin_and_viewer(client, admin, sf, prom):
    ma = create_broker(client, admin, code="MODERNALGOS", name="Modern Algos")
    kedia = create_broker(client, admin, code="KEDIA", name="Kedia")
    items = client.get("/api/v1/servers", headers=admin).json()["items"]
    _link(client, admin, {items[0]["id"]: "MODERNALGOS"})
    body = client.get("/api/v1/server-health?range=1h", headers=admin).json()
    assert len(body["servers"]) == 2 and body["unlinked"] == 1          # admin sees unlinked ones too
    assert {s["broker_code"] for s in body["servers"]} == {"MODERNALGOS", None}
    r = client.get("/api/v1/server-health", headers=admin)
    assert "10.200." not in r.text and ":9182" not in r.text
    make_user(sf, "mv", "VIEWER", [(ma["id"], False)], grants=["server_health"])
    v = client.get("/api/v1/server-health", headers=login(client, "mv")).json()
    assert [s["broker_code"] for s in v["servers"]] == ["MODERNALGOS"] and v["unlinked"] == 0
    make_user(sf, "kv", "VIEWER", [(kedia["id"], False)], grants=["server_health"])
    assert client.get("/api/v1/server-health", headers=login(client, "kv")).json()["servers"] == []
    assert client.get("/api/v1/server-health?range=2y", headers=admin).status_code == 400


def test_setup_lists_other_prometheus_targets(client, admin, prom):
    prom.up["10.200.1.20:9090"] = 1
    body = client.get("/api/v1/servers", headers=admin).json()
    assert len(body["items"]) == 2
    assert body["other_targets"] == [{"job": "windows", "targets": 1, "up": 1}]
    assert "10.200." not in str(body["other_targets"])


def test_busiest_hours_and_spikes(client, admin, sf, prom, monkeypatch):
    """A week of CPU: busy 10-11 AM IST every day, one spike at 2 PM on one day."""
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo
    servers = client.get("/api/v1/servers", headers=admin).json()["items"]
    sid = servers[0]["id"]
    z = ZoneInfo("Asia/Kolkata")
    calls = {}

    def fake_range(q, start, end, step):
        vals, t = [], start
        while t <= end:
            local = datetime.fromtimestamp(t, z)
            v = 20.0 + (40.0 if local.hour == 10 else 0) + (25.0 if local.hour == 9 else 0)
            if local.date() == (datetime.fromtimestamp(end, z) - timedelta(days=2)).date() and local.hour == 14 and local.minute < 30:
                v = 97.0
            vals.append([t, str(v)])
            t += step
        calls[q[:20]] = step
        return [{"metric": {"instance": "x"}, "values": vals}]
    monkeypatch.setattr(prom, "query_range", fake_range)
    r = client.get(f"/api/v1/server-health/servers/{sid}/patterns?days=7", headers=admin)
    assert r.status_code == 200, r.text
    cpu = r.json()["cpu"]
    assert cpu["busiest"][:2] == [10, 9] and cpu["hours"][10] == 60.0 and cpu["hours"][3] == 20.0
    assert len(cpu["spikes"]) == 1 and cpu["spikes"][0]["peak"] == 97.0
    assert datetime.fromisoformat(cpu["spikes"][0]["at"]).astimezone(z).hour == 14
    assert cpu["peak"]["value"] == 97.0
    assert client.get(f"/api/v1/server-health/servers/{sid}/patterns?days=3", headers=admin).status_code == 400
    assert client.get("/api/v1/server-health/servers/nope/patterns", headers=admin).status_code == 404
    # a viewer without the broker cannot read it
    make_user(sf, "v_pat", "VIEWER", grants=["server_health"])
    v = login(client, "v_pat")
    assert client.get(f"/api/v1/server-health/servers/{sid}/patterns", headers=v).status_code == 404
