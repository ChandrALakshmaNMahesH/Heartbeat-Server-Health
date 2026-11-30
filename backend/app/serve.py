"""Production API entry point used by systemd:  python -m app.serve

Reads API_HOST / API_PORT from the environment (.env). Binding to anything other than
127.0.0.1 (e.g. 0.0.0.0 for standalone mode on port 8090) is refused unless
API_ALLOW_NON_LOCAL_BIND=true is set explicitly, so exposure is always a deliberate choice.
"""
from __future__ import annotations

import logging
import os
import sys

import uvicorn

from app.core.config import get_settings
from app.core.logging import configure_logging


def main() -> int:
    s = get_settings()
    configure_logging(s.log_level, s.log_format)
    log = logging.getLogger("serve")
    problems = s.validate_for_runtime()
    if problems:
        for p in problems:
            log.error("Configuration error: %s", p)
        return 2
    if s.api_host not in ("127.0.0.1", "localhost", "::1") and os.environ.get("API_ALLOW_NON_LOCAL_BIND", "").lower() != "true":
        log.error("Refusing to bind to %s: set API_ALLOW_NON_LOCAL_BIND=true to allow it", s.api_host)
        return 2
    uvicorn.run(
        "app.main:app",
        host=s.api_host,
        port=s.api_port,
        workers=1,
        proxy_headers=True,
        forwarded_allow_ips="127.0.0.1",
        server_header=False,
        access_log=False,
        log_level=s.log_level.lower(),
        timeout_graceful_shutdown=5,  # open live-update streams are closed after 5 s on stop
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
