from __future__ import annotations

import re
from datetime import datetime, time
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_FIELD = re.compile(r"^[A-Za-z0-9_@.\-]+$")
_PATTERN = re.compile(r"^[A-Za-z0-9_@.\-*,]+$")


def check_timezone(v: str) -> str:
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

    try:
        ZoneInfo(v)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError(f"unknown timezone '{v}'") from exc
    return v


def validate_emails(v: list[str]) -> list[str]:
    out = []
    for e in v:
        e = e.strip()
        if not _EMAIL.match(e):
            raise ValueError(f"invalid email address: {e}")
        out.append(e)
    return out


def validate_field_name(v: str | None) -> str | None:
    if v is None or v == "":
        return None
    if not _FIELD.match(v) or len(v) > 255:
        raise ValueError("field names may contain letters, digits, _ @ . -")
    return v


def validate_index_pattern(v: str | None) -> str | None:
    if v is None or v == "":
        return None
    v = v.strip()
    if not _PATTERN.match(v) or len(v) > 255:
        raise ValueError("index pattern may contain letters, digits, _ @ . - * and commas")
    if v.startswith("-"):
        raise ValueError("index pattern may not start with '-'")
    return v


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Page(BaseModel):
    items: list[Any]
    total: int
    page: int
    page_size: int


class Message(BaseModel):
    message: str


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_at: datetime
    user: dict


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=10, max_length=72)


# ----------------------------------------------------------------- brokers
class BrokerSourceIn(BaseModel):
    index_pattern: str = Field(min_length=1, max_length=255)
    identity_field: str | None = None
    identity_value: str | None = Field(None, max_length=255)
    application_field: str | None = None
    host_field: str | None = None
    message_field: str | None = None
    timestamp_field: str | None = None
    environment_field: str | None = None
    description: str | None = Field(None, max_length=2000)
    enabled: bool = True

    check_fields = field_validator("identity_field", "application_field", "host_field", "message_field", "timestamp_field",
                         "environment_field")(validate_field_name)
    check_pattern = field_validator("index_pattern")(validate_index_pattern)

    @field_validator("identity_value")
    @classmethod
    def _iv(cls, v):
        return v.strip() if isinstance(v, str) and v.strip() else None


class BrokerIn(BaseModel):
    code: str = Field(min_length=2, max_length=32, pattern=r"^[A-Za-z0-9_\-]+$")
    name: str = Field(min_length=2, max_length=128)
    environment: str = Field("production", max_length=32)
    description: str | None = Field(None, max_length=4000)
    default_heartbeat_message: str = Field("HeartBeat : OK", min_length=1, max_length=255)
    poll_interval_seconds: int | None = Field(None, ge=5, le=3600)  # None = platform default
    timeout_seconds: int | None = Field(None, ge=10, le=86400)
    timezone: str = Field("Asia/Kolkata", max_length=64)
    schedule_id: int | None = None
    enabled: bool = True
    sources: list[BrokerSourceIn] | None = None


    @field_validator("timezone")
    @classmethod
    def _tz(cls, v: str) -> str:
        return check_timezone(v)


class BrokerUpdate(BrokerIn):
    code: str | None = Field(None, min_length=2, max_length=32, pattern=r"^[A-Za-z0-9_\-]+$")  # type: ignore[assignment]
    name: str | None = Field(None, min_length=2, max_length=128)  # type: ignore[assignment]


# -------------------------------------------------------------- applications
class ApplicationIn(BaseModel):
    broker_id: int
    name: str = Field(min_length=1, max_length=255)
    description: str | None = Field(None, max_length=4000)
    broker_source_id: int | None = None
    host_id: int | None = None
    index_pattern: str | None = None
    application_field: str | None = None
    host_field: str | None = None
    message_field: str | None = None
    timestamp_field: str | None = None
    expected_heartbeat_message: str | None = Field(None, max_length=255)
    poll_interval_seconds: int | None = Field(None, ge=5, le=3600)
    timeout_seconds: int | None = Field(None, ge=10, le=86400)
    schedule_id: int | None = None
    timezone: str | None = Field(None, max_length=64)
    enabled: bool = True

    check_fields = field_validator("application_field", "host_field", "message_field", "timestamp_field")(validate_field_name)
    check_pattern = field_validator("index_pattern")(validate_index_pattern)

    @field_validator("timezone")
    @classmethod
    def _tz(cls, v: str | None) -> str | None:
        return check_timezone(v) if v else None

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        return v.strip()


class ApplicationUpdate(ApplicationIn):
    broker_id: int | None = None  # type: ignore[assignment]
    name: str | None = Field(None, min_length=1, max_length=255)  # type: ignore[assignment]
    enabled: bool | None = None  # type: ignore[assignment]


# ------------------------------------------------------------------- hosts
class HostIn(BaseModel):
    hostname: str = Field(min_length=1, max_length=255)
    private_ip: str | None = Field(None, max_length=64)
    public_ip: str | None = Field(None, max_length=64)
    broker_id: int | None = None
    environment: str | None = Field(None, max_length=32)
    os_name: str | None = Field(None, max_length=128)
    notes: str | None = Field(None, max_length=4000)

    @field_validator("private_ip", "public_ip")
    @classmethod
    def _ip(cls, v):
        if v in (None, ""):
            return None
        import ipaddress

        ipaddress.ip_address(v)
        return v


class HostUpdate(HostIn):
    hostname: str | None = Field(None, min_length=1, max_length=255)  # type: ignore[assignment]


# ------------------------------------------------------------- source mapping
class SourceMappingIn(BaseModel):
    source_investigation_id: int
    broker_id: int
    notes: str | None = Field(None, max_length=2000)


class SourceMappingUpdate(BaseModel):
    broker_id: int | None = None
    notes: str | None = Field(None, max_length=2000)
    status: str | None = Field(None, pattern="^(PENDING|REJECTED)$")


class SourceMappingConfirm(BaseModel):
    create_broker_source: bool = False
    notes: str | None = Field(None, max_length=2000)


class InvestigationScanIn(BaseModel):
    index_pattern: str | None = None
    lookback_hours: int | None = Field(None, ge=1, le=720)

    check_pattern = field_validator("index_pattern")(validate_index_pattern)


class IgnoreIn(BaseModel):
    ignored: bool = True
    reason: str | None = Field(None, max_length=1000)


# --------------------------------------------------------------- discovery
class DiscoveryApproveIn(BaseModel):
    broker_id: int | None = None
    application_name: str | None = Field(None, min_length=1, max_length=255)
    expected_heartbeat_message: str | None = Field(None, max_length=255)
    poll_interval_seconds: int | None = Field(None, ge=5, le=3600)
    timeout_seconds: int | None = Field(None, ge=10, le=86400)


class DiscoveryRejectIn(BaseModel):
    reason: str = Field(min_length=3, max_length=2000)


# ------------------------------------------------------------------ alerts
class AcknowledgeIn(BaseModel):
    note: str | None = Field(None, max_length=2000)


# ------------------------------------------------------------------- users
class UserIn(BaseModel):
    username: str = Field(min_length=3, max_length=64, pattern=r"^[A-Za-z0-9_.\-]+$")
    email: str | None = Field(None, max_length=255)
    full_name: str | None = Field(None, max_length=128)
    password: str = Field(min_length=10, max_length=72)
    role: str = Field(pattern="^(SUPER_ADMIN|BROKER_ADMIN|OPERATOR|VIEWER)$")
    is_active: bool = True
    broker_access: list[dict] = Field(default_factory=list)
    grants: list[str] = Field(default_factory=list)

    @field_validator("email")
    @classmethod
    def _email(cls, v):
        if v in (None, ""):
            return None
        return validate_emails([v])[0]


class UserUpdate(BaseModel):
    email: str | None = Field(None, max_length=255)
    full_name: str | None = Field(None, max_length=128)
    password: str | None = Field(None, min_length=10, max_length=72)
    role: str | None = Field(None, pattern="^(SUPER_ADMIN|BROKER_ADMIN|OPERATOR|VIEWER)$")
    is_active: bool | None = None
    broker_access: list[dict] | None = None
    grants: list[str] | None = None
    unlock: bool = False

    @field_validator("email")
    @classmethod
    def _email(cls, v):
        if v in (None, ""):
            return None
        return validate_emails([v])[0]


# --------------------------------------------------------------- schedules
class ScheduleIn(BaseModel):
    name: str = Field(min_length=2, max_length=128)
    description: str | None = Field(None, max_length=2000)
    timezone: str = Field("Asia/Kolkata", max_length=64)
    days_of_week: list[int] = Field(default_factory=lambda: [0, 1, 2, 3, 4])
    start_time: time | None = None
    end_time: time | None = None
    is_24x7: bool = False
    enabled: bool = True

    @field_validator("days_of_week")
    @classmethod
    def _days(cls, v: list[int]) -> list[int]:
        if not v or any(d < 0 or d > 6 for d in v):
            raise ValueError("days_of_week must contain values 0 (Mon) .. 6 (Sun)")
        return sorted(set(v))

    @field_validator("timezone")
    @classmethod
    def _tz(cls, v: str) -> str:
        return check_timezone(v)


class SettingUpdate(BaseModel):
    value: Any


