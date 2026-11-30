"""Cross-process locks for a single-server SQLite deployment (replace PostgreSQL advisory locks).

``fcntl.flock`` locks belong to an open file description, so they also exclude a second
holder inside the same process, and the kernel drops them if the process dies.
"""
from __future__ import annotations

import fcntl
import os
import tempfile
import threading

from sqlalchemy.engine import make_url

from app.core.config import get_settings


def lock_dir() -> str:
    url = make_url(get_settings().database_url)
    if url.get_backend_name() == "sqlite" and url.database and url.database != ":memory:":
        d = os.path.dirname(os.path.abspath(url.database))
        if os.path.isdir(d) and os.access(d, os.W_OK):
            return d
    return tempfile.gettempdir()


class FileLock:
    def __init__(self, name: str):
        self.path = os.path.join(lock_dir(), f".{name}.lock")
        self._fd: int | None = None
        self._guard = threading.Lock()

    def try_acquire(self) -> bool:
        with self._guard:
            if self._fd is not None:
                return False
            fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o600)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                os.close(fd)
                return False
            os.ftruncate(fd, 0)
            os.write(fd, str(os.getpid()).encode())
            self._fd = fd
            return True

    def release(self) -> None:
        with self._guard:
            if self._fd is None:
                return
            try:
                fcntl.flock(self._fd, fcntl.LOCK_UN)
            finally:
                os.close(self._fd)
                self._fd = None

    @property
    def held(self) -> bool:
        return self._fd is not None
