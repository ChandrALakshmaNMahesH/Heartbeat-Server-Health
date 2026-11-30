"""Test harness: a REAL SQLite database file (migrated with Alembic) + MOCK Elasticsearch.

The database lives in a fresh temporary directory per test session, with the same
pragmas as production (WAL, busy_timeout, foreign keys).
"""
from __future__ import annotations

import os
import shutil
import tempfile

TEST_DIR = tempfile.mkdtemp(prefix="hb_platform_test_")
TEST_URL = f"sqlite:///{os.path.join(TEST_DIR, 'heartbeat.db')}"

os.environ.update({
    "ENV_FILE": "/dev/null",
    "ENVIRONMENT": "test",
    "DATABASE_URL": TEST_URL,
    "JWT_SECRET": "test-secret-" + "x" * 40,
    "LOG_FORMAT": "text",
    "LOG_LEVEL": "WARNING",
})

import pytest  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.core.config import get_settings  # noqa: E402

get_settings.cache_clear()


@pytest.fixture(scope="session", autouse=True)
def database():
    from alembic import command
    from alembic.config import Config

    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    cfg = Config(os.path.join(here, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(here, "migrations"))
    command.upgrade(cfg, "head")
    yield cfg
    from app.database.session import reset_engine

    reset_engine()
    shutil.rmtree(TEST_DIR, ignore_errors=True)


TABLES = [
    "alerts", "heartbeat_events", "heartbeat_states", "host_source_mappings",
    "source_mappings", "discovery_records", "applications", "source_investigations", "hosts",
    "broker_sources", "user_broker_access", "users", "brokers", "monitoring_schedules", "system_settings",
    "audit_logs", "worker_status", "scan_runs", "notifications", "resource_alert_states", "client_codes",
    "app_versions",
]


@pytest.fixture(autouse=True)
def clean(database):
    from app.database.session import get_engine

    with get_engine().begin() as c:
        for t in TABLES:
            c.execute(text(f"DELETE FROM {t}"))
        c.execute(text("DELETE FROM sqlite_sequence WHERE name != 'roles'"))
        # Workflow tests exercise manual approval; automatic mode is tested explicitly.
        c.execute(text("INSERT INTO system_settings (key, value, updated_by) VALUES ('discovery.auto_approve', 'false', 'test')"))
    from app.api.v1 import sources

    sources.clear_cache()
    from app.services import settings_service

    settings_service.clear_cache()
    from app.api.v1 import auth

    auth._attempts.clear()
    yield


@pytest.fixture
def sf():
    from app.database.session import get_session_factory

    return get_session_factory()


@pytest.fixture
def es():
    from app.integrations.elasticsearch.client import set_es_gateway
    from tests.fake_es import FakeElasticsearch

    fake = FakeElasticsearch()
    set_es_gateway(fake)
    yield fake
    set_es_gateway(None)


@pytest.fixture
def client(es):
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as c:
        yield c


PASSWORD = "CorrectHorse42!"


def make_user(sf, username: str, role: str, brokers: list[tuple[int, bool]] | None = None,
              grants: list[str] | None = None):
    from app.core.security import hash_password
    from app.models import Role, User, UserBrokerAccess

    with sf() as db:
        r = db.query(Role).filter(Role.name == role).one()
        u = User(username=username, password_hash=hash_password(PASSWORD), role_id=r.id, is_active=True,
                 grants=grants or [])
        db.add(u)
        db.flush()
        for bid, approve in brokers or []:
            db.add(UserBrokerAccess(user_id=u.id, broker_id=bid, can_approve=approve))
        db.commit()
        return u.id


def login(client, username: str) -> dict:
    r = client.post("/api/v1/auth/login", json={"username": username, "password": PASSWORD})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture
def admin(client, sf):
    make_user(sf, "admin", "SUPER_ADMIN")
    return login(client, "admin")
