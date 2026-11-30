from tests.conftest import PASSWORD, login, make_user


def test_login_success_and_me(client, sf):
    make_user(sf, "alice", "VIEWER")
    h = login(client, "alice")
    r = client.get("/api/v1/auth/me", headers=h)
    assert r.status_code == 200
    body = r.json()
    assert body["username"] == "alice" and body["role"] == "VIEWER"
    assert "password_hash" not in body
    assert "monitoring.read" in body["permissions"]


def test_login_wrong_password_and_unknown_user(client, sf):
    make_user(sf, "bob", "VIEWER")
    r = client.post("/api/v1/auth/login", json={"username": "bob", "password": "nope"})
    assert r.status_code == 401 and r.json()["error"]["code"] == "invalid_credentials"
    r = client.post("/api/v1/auth/login", json={"username": "ghost", "password": "nope"})
    assert r.status_code == 401 and r.json()["error"]["code"] == "invalid_credentials"


def test_account_lockout_after_repeated_failures(client, sf):
    make_user(sf, "carol", "VIEWER")
    for _ in range(5):
        client.post("/api/v1/auth/login", json={"username": "carol", "password": "bad"})
    r = client.post("/api/v1/auth/login", json={"username": "carol", "password": PASSWORD})
    assert r.status_code == 423


def test_requires_token(client):
    assert client.get("/api/v1/brokers").status_code == 401
    r = client.get("/api/v1/brokers", headers={"Authorization": "Bearer garbage"})
    assert r.status_code == 401


def test_logout_invalidates_token(client, sf):
    make_user(sf, "dave", "VIEWER")
    h = login(client, "dave")
    assert client.post("/api/v1/auth/logout", headers=h).status_code == 200
    assert client.get("/api/v1/auth/me", headers=h).status_code == 401


def test_password_stored_hashed(sf):
    from app.models import User

    make_user(sf, "erin", "VIEWER")
    with sf() as db:
        u = db.query(User).filter_by(username="erin").one()
        assert u.password_hash.startswith("$2b$") and PASSWORD not in u.password_hash


def test_change_password(client, sf):
    make_user(sf, "frank", "VIEWER")
    h = login(client, "frank")
    r = client.post("/api/v1/auth/change-password", headers=h,
                    json={"current_password": PASSWORD, "new_password": "short"})
    assert r.status_code == 422
    r = client.post("/api/v1/auth/change-password", headers=h,
                    json={"current_password": PASSWORD, "new_password": "BrandNewPass99"})
    assert r.status_code == 200
    assert client.get("/api/v1/auth/me", headers=h).status_code == 401  # old token revoked
    r = client.post("/api/v1/auth/login", json={"username": "frank", "password": "BrandNewPass99"})
    assert r.status_code == 200


def test_login_rate_limited_per_address(client, monkeypatch):
    from app.api.v1 import auth

    monkeypatch.setattr(auth, "LOGIN_MAX_PER_IP", 3)
    auth._attempts.clear()
    codes = [client.post("/api/v1/auth/login", json={"username": "nobody", "password": "x" * 10},
                         headers={"X-Forwarded-For": f"1.2.3.{i}"}).status_code for i in range(5)]
    auth._attempts.clear()
    assert codes[:3] == [401, 401, 401] and codes[3:] == [429, 429]  # spoofed X-Forwarded-For does not help
