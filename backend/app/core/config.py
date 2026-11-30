"""Environment-driven configuration.

Secrets and infrastructure endpoints come only from environment variables (or the
.env file referenced by ENV_FILE). Operational defaults that administrators may tune
at runtime live in the ``system_settings`` table (see app/services/settings_service.py).
"""
from __future__ import annotations

import json
import os
from functools import lru_cache
from typing import Any

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=os.environ.get("ENV_FILE", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Application
    app_name: str = "Modern Algos Heartbeat Platform"
    environment: str = "production"
    log_level: str = "INFO"
    log_format: str = "json"  # json | text
    app_timezone: str = "Asia/Kolkata"
    cors_origins: str = ""  # comma separated; empty = same-origin only (behind nginx)

    # HTTP bind. Standalone mode serves the UI and the API from this one port.
    api_host: str = "127.0.0.1"
    api_port: int = 8090
    # Built frontend (index.html + assets). Empty = API only (e.g. behind nginx).
    frontend_dist: str = ""

    # Database (SQLite file; WAL mode). Directory must be writable by the service user.
    database_url: str = "sqlite:////opt/modern-algos-heartbeat-platform/data/heartbeat.db"
    db_busy_timeout_ms: int = 15000

    # Live updates (Server-Sent Events)
    sse_check_seconds: float = 1.0
    sse_keepalive_seconds: int = 15
    sse_max_connections: int = 50

    # Authentication
    jwt_secret: str = Field(default="", description="Required. Long random string.")
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 480
    login_max_failures: int = 5
    login_lockout_minutes: int = 15

    # Elasticsearch (read-only)
    # Prometheus (Server Health), read-only HTTP API. Credentials stay on the server, never sent to the browser.
    prometheus_url: str = "http://127.0.0.1:9090"
    prometheus_username: str = ""
    prometheus_password: str = ""
    prometheus_verify_certs: bool = True
    prometheus_timeout_seconds: int = 10
    # Outgoing mail for Server Health reports and resource alerts (the existing error emailer is separate).
    # Password stays in .env on the server; it is never stored in the database or sent to the browser.
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_security: str = "starttls"   # starttls | ssl | none
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_timeout_seconds: int = 20
    smtp_from_name: str = "Modern Algos Monitoring"
    # Logo and heartbeat animations used in the emails (copied from the existing notifier at upgrade time).
    assets_dir: str = "/opt/modern-algos-heartbeat-platform/assets"
    es_url: str = "http://127.0.0.1:9200"
    es_username: str = ""
    es_password: str = ""
    es_api_key: str = ""  # "id:key" or base64 encoded
    es_verify_certs: bool = True
    es_ca_certs: str = ""
    es_timeout_seconds: int = 15
    es_default_timestamp_field: str = "@timestamp"
    es_index_patterns: str = "*"  # default patterns for discovery/investigation
    es_exclude_hidden: bool = True  # skip indices starting with "."
    es_field_overrides: str = ""  # JSON: {"application": "fields.Application", ...}
    es_max_composite_buckets: int = 5000
    es_sample_source_max_chars: int = 8000

    # Workers
    worker_tick_seconds: float = 1.0
    worker_stale_after_seconds: int = 90
    maintenance_interval_seconds: int = 900

    # Bootstrap (used only by `python -m app.cli.bootstrap`)
    initial_admin_username: str = ""
    initial_admin_password: str = ""
    initial_admin_email: str = ""

    @field_validator("log_level")
    @classmethod
    def _upper(cls, v: str) -> str:
        return v.upper()

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def index_pattern_list(self) -> list[str]:
        return [p.strip() for p in self.es_index_patterns.split(",") if p.strip()]

    @property
    def field_overrides(self) -> dict[str, str]:
        if not self.es_field_overrides.strip():
            return {}
        try:
            data: Any = json.loads(self.es_field_overrides)
        except json.JSONDecodeError as exc:  # pragma: no cover - config error surfaced at startup
            raise ValueError(f"ES_FIELD_OVERRIDES is not valid JSON: {exc}") from exc
        return {str(k): str(v) for k, v in data.items()}

    def validate_for_runtime(self) -> list[str]:
        """Return a list of fatal configuration problems."""
        problems: list[str] = []
        if len(self.jwt_secret) < 32:
            problems.append("JWT_SECRET must be set to a random string of at least 32 characters")
        if not self.database_url.startswith(("sqlite:", "postgresql")):
            problems.append("DATABASE_URL must be a sqlite:/// URL")
        return problems


@lru_cache
def get_settings() -> Settings:
    return Settings()
