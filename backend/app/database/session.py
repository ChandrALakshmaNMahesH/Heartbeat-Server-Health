"""SQLAlchemy engine/session factory.

The platform stores its own data in one SQLite file (WAL mode). Two processes use it:
the API (reads, admin edits) and the worker (heartbeat writes). WAL lets readers run
while the worker writes; ``busy_timeout`` makes a second writer wait instead of failing.
Writes are kept short (no Elasticsearch I/O while a write transaction is open).
"""
from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings

_engine: Engine | None = None
_SessionLocal: sessionmaker | None = None


def _sqlite_pragmas(busy_ms: int):
    def on_connect(dbapi_conn, _record):
        cur = dbapi_conn.cursor()
        cur.execute(f"PRAGMA busy_timeout = {int(busy_ms)}")
        cur.execute("PRAGMA journal_mode = WAL")
        cur.execute("PRAGMA synchronous = NORMAL")
        cur.execute("PRAGMA foreign_keys = ON")
        cur.execute("PRAGMA temp_store = MEMORY")
        cur.close()

    return on_connect


def build_engine(url: str) -> Engine:
    s = get_settings()
    u = make_url(url)
    if u.get_backend_name() == "sqlite":
        if u.database and u.database != ":memory:":
            directory = os.path.dirname(os.path.abspath(u.database))
            if not os.path.isdir(directory):
                raise RuntimeError(f"Database directory {directory} does not exist")
        engine = create_engine(
            url,
            connect_args={"check_same_thread": False, "timeout": s.db_busy_timeout_ms / 1000},
            pool_pre_ping=True,
            future=True,
        )
        event.listen(engine, "connect", _sqlite_pragmas(s.db_busy_timeout_ms))
        return engine
    return create_engine(url, pool_pre_ping=True, future=True)


def get_engine() -> Engine:
    global _engine, _SessionLocal
    if _engine is None:
        _engine = build_engine(get_settings().database_url)
        _SessionLocal = sessionmaker(bind=_engine, autoflush=False, expire_on_commit=False)
    return _engine


def get_session_factory() -> sessionmaker:
    get_engine()
    assert _SessionLocal is not None
    return _SessionLocal


def reset_engine() -> None:
    """Used by tests to rebuild the engine after changing settings."""
    global _engine, _SessionLocal
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _SessionLocal = None


@contextmanager
def session_scope(factory: sessionmaker | None = None) -> Iterator[Session]:
    session = (factory or get_session_factory())()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def db_ping(factory: sessionmaker | None = None) -> tuple[bool, str | None]:
    try:
        with (factory or get_session_factory())() as s:
            s.execute(text("SELECT 1"))
        return True, None
    except Exception as exc:  # noqa: BLE001
        return False, str(exc).splitlines()[0][:300]
