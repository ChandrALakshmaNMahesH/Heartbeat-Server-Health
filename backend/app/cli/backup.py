"""Consistent online backup / verification of the platform's SQLite database.

    python -m app.cli.backup create  /path/to/heartbeat.db.bak   # safe while services run
    python -m app.cli.backup verify  /path/to/heartbeat.db.bak   # integrity + schema check

Uses SQLite's backup API (a transactionally consistent copy, WAL included), then runs
``PRAGMA integrity_check`` on the copy. Exit code 0 only when the copy is verified.
"""
from __future__ import annotations

import argparse
import os
import sqlite3
import sys

from sqlalchemy.engine import make_url

from app.core.config import get_settings

REQUIRED_TABLES = {"alembic_version", "users", "roles", "brokers", "applications", "heartbeat_states"}


def source_path() -> str:
    url = make_url(get_settings().database_url)
    if url.get_backend_name() != "sqlite" or not url.database:
        raise SystemExit("DATABASE_URL is not a SQLite file")
    return url.database


def verify(path: str) -> tuple[bool, str]:
    if not os.path.isfile(path):
        return False, f"{path} does not exist"
    try:
        con = sqlite3.connect(f"file:{path}?mode=ro&immutable=1", uri=True)  # creates no -wal/-shm files
    except sqlite3.Error as exc:
        return False, f"cannot open: {exc}"
    try:
        res = con.execute("PRAGMA integrity_check").fetchone()[0]
        if res != "ok":
            return False, f"integrity_check: {res}"
        tables = {r[0] for r in con.execute("select name from sqlite_master where type='table'")}
        missing = REQUIRED_TABLES - tables
        if missing:
            return False, f"missing tables: {sorted(missing)}"
        rev = con.execute("select version_num from alembic_version").fetchone()
        brokers = con.execute("select count(*) from brokers").fetchone()[0]
        apps = con.execute("select count(*) from applications").fetchone()[0]
        users = con.execute("select count(*) from users").fetchone()[0]
        return True, f"ok (schema {rev[0] if rev else '?'}, {brokers} brokers, {apps} applications, {users} users)"
    except sqlite3.Error as exc:
        return False, f"not a valid platform database: {exc}"
    finally:
        con.close()


def create(dest: str) -> int:
    src = source_path()
    if not os.path.isfile(src):
        print(f"Database {src} not found", file=sys.stderr)
        return 1
    if os.path.exists(dest):
        print(f"{dest} already exists; refusing to overwrite", file=sys.stderr)
        return 1
    tmp = dest + ".part"
    s = sqlite3.connect(f"file:{src}?mode=ro", uri=True, timeout=30)
    d = sqlite3.connect(tmp)
    try:
        s.backup(d, pages=1024, sleep=0.05)  # small steps: never blocks the services for long
        d.execute("PRAGMA journal_mode=DELETE")  # the copy is a single self-contained file
    finally:
        d.close()
        s.close()
    os.chmod(tmp, 0o640)
    ok, msg = verify(tmp)
    if not ok:
        os.unlink(tmp)
        print(f"Backup verification FAILED: {msg}", file=sys.stderr)
        return 1
    os.replace(tmp, dest)
    for leftover in (tmp + "-wal", tmp + "-shm"):
        if os.path.exists(leftover):
            os.unlink(leftover)
    print(f"Backup written to {dest}: {msg}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("create").add_argument("dest")
    sub.add_parser("verify").add_argument("path")
    args = ap.parse_args(argv)
    if args.cmd == "create":
        return create(args.dest)
    ok, msg = verify(args.path)
    print(msg)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
