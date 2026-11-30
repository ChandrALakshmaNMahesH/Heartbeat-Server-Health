"""Role and permission catalogue.

Roles are seeded into the ``roles`` table by migration; this module is the source of
truth for what each permission means. Broker-level scoping is applied separately
(see app/api/deps.py: AccessScope).
"""
from __future__ import annotations

SUPER_ADMIN = "SUPER_ADMIN"
BROKER_ADMIN = "BROKER_ADMIN"
OPERATOR = "OPERATOR"
VIEWER = "VIEWER"

ALL_ROLES = (SUPER_ADMIN, BROKER_ADMIN, OPERATOR, VIEWER)

# Permission strings
P_READ = "monitoring.read"
P_ALERT_ACK = "alerts.acknowledge"
P_BROKER_CREATE = "brokers.create"
P_BROKER_DELETE = "brokers.delete"
P_BROKER_UPDATE = "brokers.update"
P_APP_WRITE = "applications.write"
P_HOST_WRITE = "hosts.write"
P_SOURCE_READ = "sources.read"
P_SOURCE_INDEX_READ = "sources.indices.read"  # raw ES index/mapping/document access
P_SOURCE_SCAN = "sources.scan"
P_MAPPING_WRITE = "mappings.write"
P_MAPPING_CONFIRM = "mappings.confirm"
P_DISCOVERY_SCAN = "discovery.scan"
P_DISCOVERY_APPROVE = "discovery.approve"
P_USERS_MANAGE = "users.manage"
P_SETTINGS_MANAGE = "settings.manage"
P_AUDIT_READ = "audit.read"
P_SCHEDULE_WRITE = "schedules.write"
P_SERVER_HEALTH_READ = "server_health.read"
P_LOGS_READ = "logs.read"

USER_ROLES = (OPERATOR, VIEWER)
# Extra rights a broker admin (or the super admin) can approve for a user, and the permission each gives.
GRANTS: dict[str, tuple[str, str]] = {
    "server_health": (P_SERVER_HEALTH_READ, "See Server Health (CPU, memory, disks of the broker's servers)"),
    "logs": (P_LOGS_READ, "See logs (client logs and general logs)"),
    "alerts_ack": (P_ALERT_ACK, "Acknowledge alerts"),
}

ROLE_PERMISSIONS: dict[str, set[str]] = {
    SUPER_ADMIN: {
        P_READ, P_ALERT_ACK, P_BROKER_CREATE, P_BROKER_DELETE, P_BROKER_UPDATE, P_APP_WRITE, P_HOST_WRITE,
        P_SOURCE_READ, P_SOURCE_INDEX_READ, P_SOURCE_SCAN, P_MAPPING_WRITE, P_MAPPING_CONFIRM,
        P_DISCOVERY_SCAN, P_DISCOVERY_APPROVE, P_USERS_MANAGE, P_SETTINGS_MANAGE, P_AUDIT_READ,
        P_SCHEDULE_WRITE, P_SERVER_HEALTH_READ, P_LOGS_READ,
    },
    BROKER_ADMIN: {
        P_READ, P_ALERT_ACK, P_BROKER_UPDATE, P_APP_WRITE, P_HOST_WRITE, P_SOURCE_READ,
        P_MAPPING_WRITE, P_MAPPING_CONFIRM, P_DISCOVERY_APPROVE, P_SERVER_HEALTH_READ, P_LOGS_READ,
        P_USERS_MANAGE,   # only the users of their own brokers (checked in the users API)
    },
    OPERATOR: {P_READ, P_SOURCE_READ},
    VIEWER: {P_READ, P_SOURCE_READ},
}

ROLE_DESCRIPTIONS = {
    SUPER_ADMIN: "Modern Algos super admin: every broker, all settings, every user",
    BROKER_ADMIN: "Admin of their own broker: its applications and servers, its users and their requests",
    OPERATOR: "User of a broker: sees its heartbeats; extra rights only when the admin approves them",
    VIEWER: "User of a broker (view only): sees its heartbeats; extra rights only when the admin approves them",
}


def has_permission(role: str, permission: str, grants: list | tuple | set | None = None) -> bool:
    if permission in ROLE_PERMISSIONS.get(role, set()):
        return True
    return role in USER_ROLES and any(GRANTS[g][0] == permission for g in (grants or []) if g in GRANTS)


def effective_permissions(role: str, grants: list | None = None) -> set[str]:
    out = set(ROLE_PERMISSIONS.get(role, set()))
    if role in USER_ROLES:
        out |= {GRANTS[g][0] for g in (grants or []) if g in GRANTS}
    return out
