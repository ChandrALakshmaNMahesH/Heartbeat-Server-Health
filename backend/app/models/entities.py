"""All ORM entities.

Relationship chain: Elasticsearch index -> source_investigations (log source) -> hosts
-> applications -> brokers. Application identity is unique on (broker_id, name).
"""
from __future__ import annotations

from datetime import datetime, time

from sqlalchemy import (
    Boolean,
    ForeignKey,
    JSON,
    Index,
    Integer,
    BigInteger,
    String,
    Text,
    Time,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, BigIntPK, TimestampMixin, UTCDateTime, utcnow

TS = UTCDateTime()


# --------------------------------------------------------------------------- auth
class Role(Base):
    __tablename__ = "roles"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    description: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    permissions: Mapped[list] = mapped_column(JSON, nullable=False, default=list)


class User(TimestampMixin, Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    email: Mapped[str | None] = mapped_column(String(255))
    full_name: Mapped[str | None] = mapped_column(String(128))
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role_id: Mapped[int] = mapped_column(ForeignKey("roles.id", ondelete="RESTRICT"), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    token_version: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failed_login_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(TS)
    last_login_at: Mapped[datetime | None] = mapped_column(TS)
    must_change_password: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # extra rights a broker admin approved for a user (VIEWER / OPERATOR): server_health, logs, alerts_ack
    grants: Mapped[list] = mapped_column(JSON, nullable=False, default=list, server_default="[]")

    role: Mapped[Role] = relationship(lazy="joined")
    broker_access: Mapped[list[UserBrokerAccess]] = relationship(
        back_populates="user", cascade="all, delete-orphan", lazy="selectin"
    )


class UserBrokerAccess(Base):
    __tablename__ = "user_broker_access"
    __table_args__ = (UniqueConstraint("user_id", "broker_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    broker_id: Mapped[int] = mapped_column(ForeignKey("brokers.id", ondelete="CASCADE"), nullable=False, index=True)
    can_approve: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(TS, nullable=False, default=utcnow, server_default=func.current_timestamp())

    user: Mapped[User] = relationship(back_populates="broker_access")


# ---------------------------------------------------------------- configuration
class MonitoringSchedule(TimestampMixin, Base):
    __tablename__ = "monitoring_schedules"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="Asia/Kolkata")
    days_of_week: Mapped[list] = mapped_column(JSON, nullable=False, default=lambda: [0, 1, 2, 3, 4])  # Mon=0
    start_time: Mapped[time | None] = mapped_column(Time)
    end_time: Mapped[time | None] = mapped_column(Time)
    is_24x7: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class SystemSetting(Base):
    __tablename__ = "system_settings"
    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    value: Mapped[object] = mapped_column(JSON, nullable=True)
    description: Mapped[str | None] = mapped_column(Text)
    updated_by: Mapped[str | None] = mapped_column(String(64))
    updated_at: Mapped[datetime] = mapped_column(TS, nullable=False, default=utcnow, server_default=func.current_timestamp())


# --------------------------------------------------------------------- brokers
class Broker(TimestampMixin, Base):
    __tablename__ = "brokers"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    environment: Mapped[str] = mapped_column(String(32), nullable=False, default="production")
    description: Mapped[str | None] = mapped_column(Text)
    default_heartbeat_message: Mapped[str] = mapped_column(String(255), nullable=False, default="HeartBeat : OK")
    # NULL = use the platform default from Settings (heartbeat.default_*)
    poll_interval_seconds: Mapped[int | None] = mapped_column(Integer)
    timeout_seconds: Mapped[int | None] = mapped_column(Integer)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="Asia/Kolkata")
    schedule_id: Mapped[int | None] = mapped_column(ForeignKey("monitoring_schedules.id", ondelete="SET NULL"))
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_by: Mapped[str | None] = mapped_column(String(64))

    sources: Mapped[list[BrokerSource]] = relationship(
        back_populates="broker", cascade="all, delete-orphan", lazy="selectin"
    )
    schedule: Mapped[MonitoringSchedule | None] = relationship(lazy="joined")


class BrokerSource(TimestampMixin, Base):
    """How a broker's logs are located in Elasticsearch.

    ``identity_field``/``identity_value`` are optional: when set, only documents whose
    field equals the value belong to the broker (shared index); when unset, every
    document in ``index_pattern`` belongs to the broker (dedicated index).
    """

    __tablename__ = "broker_sources"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    broker_id: Mapped[int] = mapped_column(ForeignKey("brokers.id", ondelete="CASCADE"), nullable=False, index=True)
    index_pattern: Mapped[str] = mapped_column(String(255), nullable=False)
    identity_field: Mapped[str | None] = mapped_column(String(255))
    identity_value: Mapped[str | None] = mapped_column(String(255))
    application_field: Mapped[str | None] = mapped_column(String(255))
    host_field: Mapped[str | None] = mapped_column(String(255))
    message_field: Mapped[str | None] = mapped_column(String(255))
    timestamp_field: Mapped[str | None] = mapped_column(String(255))
    environment_field: Mapped[str | None] = mapped_column(String(255))
    description: Mapped[str | None] = mapped_column(Text)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    broker: Mapped[Broker] = relationship(back_populates="sources")


# ----------------------------------------------------------------------- hosts
class Host(TimestampMixin, Base):
    __tablename__ = "hosts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    hostname: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)  # stored lower-case
    display_name: Mapped[str | None] = mapped_column(String(255))
    private_ip: Mapped[str | None] = mapped_column(String(64))
    public_ip: Mapped[str | None] = mapped_column(String(64))
    ip_addresses: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    broker_id: Mapped[int | None] = mapped_column(ForeignKey("brokers.id", ondelete="SET NULL"), index=True)
    environment: Mapped[str | None] = mapped_column(String(32))
    os_name: Mapped[str | None] = mapped_column(String(128))
    agent_name: Mapped[str | None] = mapped_column(String(255))
    agent_type: Mapped[str | None] = mapped_column(String(64))
    agent_id: Mapped[str | None] = mapped_column(String(128))
    agent_version: Mapped[str | None] = mapped_column(String(64))
    source_indices: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    first_seen_at: Mapped[datetime | None] = mapped_column(TS)
    last_seen_at: Mapped[datetime | None] = mapped_column(TS)
    discovery_status: Mapped[str] = mapped_column(String(32), nullable=False, default="DISCOVERED")
    mapping_status: Mapped[str] = mapped_column(String(32), nullable=False, default="UNMAPPED")
    notes: Mapped[str | None] = mapped_column(Text)
    enriched_by: Mapped[str | None] = mapped_column(String(64))
    enriched_at: Mapped[datetime | None] = mapped_column(TS)

    broker: Mapped[Broker | None] = relationship(lazy="joined")


class HostSourceMapping(Base):
    __tablename__ = "host_source_mappings"
    __table_args__ = (UniqueConstraint("host_id", "source_investigation_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    host_id: Mapped[int] = mapped_column(ForeignKey("hosts.id", ondelete="CASCADE"), nullable=False, index=True)
    source_investigation_id: Mapped[int | None] = mapped_column(
        ForeignKey("source_investigations.id", ondelete="CASCADE"), index=True
    )
    application_id: Mapped[int | None] = mapped_column(
        ForeignKey("applications.id", ondelete="SET NULL"), index=True
    )
    index_pattern: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(TS, nullable=False, default=utcnow, server_default=func.current_timestamp())


# ---------------------------------------------------------- source investigation
class ScanRun(Base):
    __tablename__ = "scan_runs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    started_at: Mapped[datetime] = mapped_column(TS, nullable=False, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(TS)
    params: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    summary: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    error: Mapped[str | None] = mapped_column(Text)
    triggered_by: Mapped[str | None] = mapped_column(String(64))


class SourceInvestigation(TimestampMixin, Base):
    """One observed log source: (index, application, host, broker identity, environment)."""

    __tablename__ = "source_investigations"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source_key: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    index_name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    index_pattern: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    application_name: Mapped[str | None] = mapped_column(String(255), index=True)
    hostname: Mapped[str | None] = mapped_column(String(255), index=True)
    host_ips: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    agent_name: Mapped[str | None] = mapped_column(String(255))
    agent_type: Mapped[str | None] = mapped_column(String(64))
    agent_id: Mapped[str | None] = mapped_column(String(128))
    agent_names: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    service_name: Mapped[str | None] = mapped_column(String(255))
    log_path: Mapped[str | None] = mapped_column(Text)
    container: Mapped[str | None] = mapped_column(String(255))
    broker_value: Mapped[str | None] = mapped_column(String(255), index=True)
    identity_values: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    environment: Mapped[str | None] = mapped_column(String(64))
    levels: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    first_seen_at: Mapped[datetime | None] = mapped_column(TS)
    last_seen_at: Mapped[datetime | None] = mapped_column(TS, index=True)
    document_count: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    heartbeat_count: Mapped[int | None] = mapped_column(BigInteger)
    other_count: Mapped[int | None] = mapped_column(BigInteger)
    sample_document: Mapped[dict | None] = mapped_column(JSON)
    field_resolution: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="UNRESOLVED", index=True)
    status_reasons: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    mapping_status: Mapped[str] = mapped_column(String(16), nullable=False, default="UNMAPPED")
    broker_id: Mapped[int | None] = mapped_column(ForeignKey("brokers.id", ondelete="SET NULL"), index=True)
    suggested_broker_id: Mapped[int | None] = mapped_column(ForeignKey("brokers.id", ondelete="SET NULL"))
    host_id: Mapped[int | None] = mapped_column(ForeignKey("hosts.id", ondelete="SET NULL"))
    ignored: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    ignored_reason: Mapped[str | None] = mapped_column(Text)
    scan_window_start: Mapped[datetime | None] = mapped_column(TS)
    scan_window_end: Mapped[datetime | None] = mapped_column(TS)
    scan_run_id: Mapped[int | None] = mapped_column(ForeignKey("scan_runs.id", ondelete="SET NULL"))

    broker: Mapped[Broker | None] = relationship(foreign_keys=[broker_id], lazy="joined")
    suggested_broker: Mapped[Broker | None] = relationship(foreign_keys=[suggested_broker_id], lazy="joined")


class SourceMapping(Base):
    """Administrator workflow record: source -> broker (PENDING -> CONFIRMED/REJECTED)."""

    __tablename__ = "source_mappings"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source_investigation_id: Mapped[int] = mapped_column(
        ForeignKey("source_investigations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    broker_id: Mapped[int] = mapped_column(ForeignKey("brokers.id", ondelete="CASCADE"), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="PENDING")
    notes: Mapped[str | None] = mapped_column(Text)
    proposed_by: Mapped[str | None] = mapped_column(String(64))
    proposed_at: Mapped[datetime] = mapped_column(TS, nullable=False, default=utcnow)
    confirmed_by: Mapped[str | None] = mapped_column(String(64))
    confirmed_at: Mapped[datetime | None] = mapped_column(TS)
    updated_by: Mapped[str | None] = mapped_column(String(64))
    updated_at: Mapped[datetime] = mapped_column(TS, nullable=False, default=utcnow, onupdate=utcnow)

    broker: Mapped[Broker] = relationship(lazy="joined")
    source: Mapped[SourceInvestigation] = relationship(lazy="joined")


# ------------------------------------------------------------------ applications
class Application(TimestampMixin, Base):
    __tablename__ = "applications"
    __table_args__ = (UniqueConstraint("broker_id", "name", name="uq_applications_broker_id_name"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    broker_id: Mapped[int] = mapped_column(ForeignKey("brokers.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    broker_source_id: Mapped[int | None] = mapped_column(ForeignKey("broker_sources.id", ondelete="SET NULL"))
    host_id: Mapped[int | None] = mapped_column(ForeignKey("hosts.id", ondelete="SET NULL"))
    index_pattern: Mapped[str | None] = mapped_column(String(255))
    application_field: Mapped[str | None] = mapped_column(String(255))
    host_field: Mapped[str | None] = mapped_column(String(255))
    message_field: Mapped[str | None] = mapped_column(String(255))
    timestamp_field: Mapped[str | None] = mapped_column(String(255))
    expected_heartbeat_message: Mapped[str | None] = mapped_column(String(255))
    poll_interval_seconds: Mapped[int | None] = mapped_column(Integer)
    timeout_seconds: Mapped[int | None] = mapped_column(Integer)
    schedule_id: Mapped[int | None] = mapped_column(ForeignKey("monitoring_schedules.id", ondelete="SET NULL"))
    timezone: Mapped[str | None] = mapped_column(String(64))
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    approval_status: Mapped[str] = mapped_column(String(24), nullable=False, default="APPROVED")
    discovered: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_by: Mapped[str | None] = mapped_column(String(64))

    broker: Mapped[Broker] = relationship(lazy="joined")
    broker_source: Mapped[BrokerSource | None] = relationship(lazy="joined")
    host: Mapped[Host | None] = relationship(lazy="joined")
    schedule: Mapped[MonitoringSchedule | None] = relationship(lazy="joined")
    state: Mapped[HeartbeatState | None] = relationship(
        back_populates="application", uselist=False, cascade="all, delete-orphan", lazy="joined"
    )


class HeartbeatState(Base):
    __tablename__ = "heartbeat_states"
    application_id: Mapped[int] = mapped_column(
        ForeignKey("applications.id", ondelete="CASCADE"), primary_key=True
    )
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="UNKNOWN", index=True)
    status_reason: Mapped[str | None] = mapped_column(Text)
    last_heartbeat_at: Mapped[datetime | None] = mapped_column(TS)
    last_heartbeat_host: Mapped[str | None] = mapped_column(String(255))
    last_poll_at: Mapped[datetime | None] = mapped_column(TS)
    last_successful_poll_at: Mapped[datetime | None] = mapped_column(TS)
    last_status_change_at: Mapped[datetime | None] = mapped_column(TS)
    last_error: Mapped[str | None] = mapped_column(Text)
    last_error_at: Mapped[datetime | None] = mapped_column(TS)
    consecutive_errors: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    in_schedule: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    updated_at: Mapped[datetime] = mapped_column(TS, nullable=False, default=utcnow, onupdate=utcnow)

    application: Mapped[Application] = relationship(back_populates="state")


class HeartbeatEvent(Base):
    __tablename__ = "heartbeat_events"
    __table_args__ = (
        Index("ix_heartbeat_events_app_type_ts", "application_id", "event_type", "event_ts"),
        Index(
            "uq_heartbeat_events_app_hb_ts",
            "application_id",
            "event_ts",
            unique=True,
            sqlite_where=text("event_type = 'HEARTBEAT'"),
            postgresql_where=text("event_type = 'HEARTBEAT'"),
        ),
    )
    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True)
    application_id: Mapped[int] = mapped_column(ForeignKey("applications.id", ondelete="CASCADE"), nullable=False)
    event_type: Mapped[str] = mapped_column(String(24), nullable=False)
    event_ts: Mapped[datetime] = mapped_column(TS, nullable=False)
    from_status: Mapped[str | None] = mapped_column(String(24))
    to_status: Mapped[str | None] = mapped_column(String(24))
    hostname: Mapped[str | None] = mapped_column(String(255))
    details: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(TS, nullable=False, default=utcnow, server_default=func.current_timestamp())


# --------------------------------------------------------------------- discovery
class DiscoveryRecord(TimestampMixin, Base):
    __tablename__ = "discovery_records"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    record_key: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    record_type: Mapped[str] = mapped_column(String(24), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="PENDING_APPROVAL", index=True)
    index_pattern: Mapped[str] = mapped_column(String(255), nullable=False)
    index_name: Mapped[str | None] = mapped_column(String(255))
    application_name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    hostname: Mapped[str | None] = mapped_column(String(255))
    broker_value: Mapped[str | None] = mapped_column(String(255))
    environment: Mapped[str | None] = mapped_column(String(64))
    suggested_broker_id: Mapped[int | None] = mapped_column(ForeignKey("brokers.id", ondelete="SET NULL"))
    assigned_broker_id: Mapped[int | None] = mapped_column(ForeignKey("brokers.id", ondelete="SET NULL"))
    source_investigation_id: Mapped[int | None] = mapped_column(
        ForeignKey("source_investigations.id", ondelete="SET NULL")
    )
    application_id: Mapped[int | None] = mapped_column(ForeignKey("applications.id", ondelete="SET NULL"))
    first_seen_at: Mapped[datetime | None] = mapped_column(TS)
    last_seen_at: Mapped[datetime | None] = mapped_column(TS)
    seen_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    sample_document: Mapped[dict | None] = mapped_column(JSON)
    identification_status: Mapped[str | None] = mapped_column(String(16))
    identification_reasons: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    reviewed_by: Mapped[str | None] = mapped_column(String(64))
    reviewed_at: Mapped[datetime | None] = mapped_column(TS)
    rejection_reason: Mapped[str | None] = mapped_column(Text)
    scan_run_id: Mapped[int | None] = mapped_column(ForeignKey("scan_runs.id", ondelete="SET NULL"))

    suggested_broker: Mapped[Broker | None] = relationship(foreign_keys=[suggested_broker_id], lazy="joined")
    assigned_broker: Mapped[Broker | None] = relationship(foreign_keys=[assigned_broker_id], lazy="joined")


# ------------------------------------------------------------------------ alerts
class Alert(Base):
    __tablename__ = "alerts"
    __table_args__ = (
        # One OPEN incident per dedup key -> no duplicate alert every poll cycle.
        Index("uq_alerts_open_dedup", "dedup_key", unique=True,
              sqlite_where=text("status = 'OPEN'"), postgresql_where=text("status = 'OPEN'")),
        Index("ix_alerts_triggered_at", "triggered_at"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    dedup_key: Mapped[str] = mapped_column(String(128), nullable=False)
    alert_type: Mapped[str] = mapped_column(String(48), nullable=False, index=True)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="OPEN", index=True)
    broker_id: Mapped[int | None] = mapped_column(ForeignKey("brokers.id", ondelete="SET NULL"), index=True)
    application_id: Mapped[int | None] = mapped_column(
        ForeignKey("applications.id", ondelete="SET NULL"), index=True
    )
    source_host: Mapped[str | None] = mapped_column(String(255))
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    triggered_at: Mapped[datetime] = mapped_column(TS, nullable=False, default=utcnow)
    last_updated_at: Mapped[datetime] = mapped_column(TS, nullable=False, default=utcnow)
    resolved_at: Mapped[datetime | None] = mapped_column(TS)
    acknowledged: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    acknowledged_by: Mapped[str | None] = mapped_column(String(64))
    acknowledged_at: Mapped[datetime | None] = mapped_column(TS)
    acknowledgement_note: Mapped[str | None] = mapped_column(Text)
    related_alert_id: Mapped[int | None] = mapped_column(ForeignKey("alerts.id", ondelete="SET NULL"))
    details: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)

    broker: Mapped[Broker | None] = relationship(lazy="joined")
    application: Mapped[Application | None] = relationship(lazy="joined")



# ---------------------------------------------------- notifications (reports & alerts)
class Notification(Base):
    """Every report or alert the platform produced, whether or not the mail could be sent."""
    __tablename__ = "notifications"
    __table_args__ = (Index("ix_notifications_created_at", "created_at"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(16), nullable=False, index=True)      # REPORT | ALERT | RESOLVED | TEST
    severity: Mapped[str | None] = mapped_column(String(16))                       # WARNING | CRITICAL
    broker_code: Mapped[str | None] = mapped_column(String(32), index=True)       # NULL = administrators
    audience: Mapped[str] = mapped_column(String(16), nullable=False, default="ADMIN")  # BROKER | ADMIN
    subject: Mapped[str] = mapped_column(String(255), nullable=False)
    body_html: Mapped[str] = mapped_column(Text, nullable=False, default="")
    body_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    recipients: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="PENDING")  # SENT | FAILED | NO_RECIPIENTS | MAIL_NOT_CONFIGURED
    error: Mapped[str | None] = mapped_column(Text)
    details: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(TS, nullable=False, default=utcnow)
    sent_at: Mapped[datetime | None] = mapped_column(TS)


class ResourceAlertState(Base):
    """Current state of one watched value (a server's CPU, RAM, page file, cache or one drive)."""
    __tablename__ = "resource_alert_states"
    key: Mapped[str] = mapped_column(String(160), primary_key=True)               # server_id|metric|item
    server_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    server_name: Mapped[str] = mapped_column(String(128), nullable=False)
    broker_code: Mapped[str | None] = mapped_column(String(32))
    metric: Mapped[str] = mapped_column(String(16), nullable=False)
    item: Mapped[str | None] = mapped_column(String(128))
    value: Mapped[float | None] = mapped_column()
    level: Mapped[str] = mapped_column(String(16), nullable=False, default="OK")    # OK | WARNING | CRITICAL (now)
    above_since: Mapped[datetime | None] = mapped_column(TS)
    active_level: Mapped[str | None] = mapped_column(String(16))                   # level last notified, NULL = no open alert
    fired_at: Mapped[datetime | None] = mapped_column(TS)
    last_notified_at: Mapped[datetime | None] = mapped_column(TS)
    peak: Mapped[float | None] = mapped_column()
    updated_at: Mapped[datetime] = mapped_column(TS, nullable=False, default=utcnow)


# ----------------------------------------------------------- client codes & versions
class ClientCode(Base):
    """A client code seen in a broker's logs (e.g. A124468), with where and when."""
    __tablename__ = "client_codes"
    __table_args__ = (UniqueConstraint("broker_id", "code", name="uq_client_codes_broker_code"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    broker_id: Mapped[int] = mapped_column(ForeignKey("brokers.id", ondelete="CASCADE"), nullable=False, index=True)
    code: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    applications: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    first_seen_at: Mapped[datetime] = mapped_column(TS, nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(TS, nullable=False)
    lines: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class AppVersion(Base):
    """One version of one application at one broker; a new row each time the version changes."""
    __tablename__ = "app_versions"
    __table_args__ = (Index("ix_app_versions_broker_app", "broker_id", "application_name"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    broker_id: Mapped[int] = mapped_column(ForeignKey("brokers.id", ondelete="CASCADE"), nullable=False)
    application_name: Mapped[str] = mapped_column(String(255), nullable=False)
    version: Mapped[str] = mapped_column(String(64), nullable=False)
    source: Mapped[str] = mapped_column(String(16), nullable=False, default="LOG")  # LOG | MANUAL
    first_seen_at: Mapped[datetime] = mapped_column(TS, nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(TS, nullable=False)
    recorded_by: Mapped[str | None] = mapped_column(String(64))
    note: Mapped[str | None] = mapped_column(String(255))
    sample: Mapped[str | None] = mapped_column(String(300))


# ------------------------------------------------------------------- operations
class AuditLog(Base):
    __tablename__ = "audit_logs"
    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    username: Mapped[str | None] = mapped_column(String(64))
    action: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    entity_type: Mapped[str | None] = mapped_column(String(64), index=True)
    entity_id: Mapped[str | None] = mapped_column(String(64))
    details: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    ip_address: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(
        TS, nullable=False, default=utcnow, server_default=func.current_timestamp(), index=True
    )


class WorkerStatus(Base):
    __tablename__ = "worker_status"
    name: Mapped[str] = mapped_column(String(64), primary_key=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="STARTING")
    started_at: Mapped[datetime | None] = mapped_column(TS)
    last_heartbeat_at: Mapped[datetime | None] = mapped_column(TS)
    last_success_at: Mapped[datetime | None] = mapped_column(TS)
    last_error: Mapped[str | None] = mapped_column(Text)
    last_error_at: Mapped[datetime | None] = mapped_column(TS)
    details: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)


# Never reuse a deleted row's id (e.g. a deleted user's id must not be handed to a new user).
for _table in Base.metadata.tables.values():
    _pk = list(_table.primary_key.columns)
    if len(_pk) == 1 and _pk[0].autoincrement in (True, "auto") and not _pk[0].foreign_keys \
            and _pk[0].type._type_affinity is not None and issubclass(_pk[0].type._type_affinity, Integer):
        _table.dialect_options["sqlite"]["autoincrement"] = True


# ------------------------------------------------------------------------- requests
class AccessRequest(Base):
    """A request from a user to their broker admin, or from a broker admin to the Modern Algos super admin:
    a message, or a request for an extra right (approve / reject)."""
    __tablename__ = "requests"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    username: Mapped[str] = mapped_column(String(64), nullable=False)
    broker_id: Mapped[int | None] = mapped_column(ForeignKey("brokers.id", ondelete="SET NULL"), index=True)
    to_role: Mapped[str] = mapped_column(String(32), nullable=False)          # BROKER_ADMIN | SUPER_ADMIN | USER
    to_user_id: Mapped[int | None] = mapped_column(Integer, index=True)       # set when an admin writes to one person
    kind: Mapped[str] = mapped_column(String(16), nullable=False, default="MESSAGE")  # MESSAGE | PERMISSION
    permission: Mapped[str | None] = mapped_column(String(32))               # server_health | logs | alerts_ack
    subject: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="OPEN")  # OPEN | ANSWERED | APPROVED | REJECTED | CLOSED
    created_at: Mapped[datetime] = mapped_column(TS, nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(TS, nullable=False, default=utcnow)
    messages: Mapped[list[RequestMessage]] = relationship(back_populates="request", cascade="all, delete-orphan",
                                                          order_by="RequestMessage.id", lazy="selectin")


class RequestMessage(Base):
    __tablename__ = "request_messages"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    request_id: Mapped[int] = mapped_column(ForeignKey("requests.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    username: Mapped[str] = mapped_column(String(64), nullable=False)
    subject: Mapped[str] = mapped_column(String(200), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(TS, nullable=False, default=utcnow)
    request: Mapped[AccessRequest] = relationship(back_populates="messages")
