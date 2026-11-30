"""Pure source-identification rules (no I/O) - unit tested directly.

Policy (deliberately conservative):
  * CONFIRMED   only when an administrator has confirmed the source -> broker mapping.
  * PROBABLE    exactly one configured broker source matches (identity value, or a
                dedicated index pattern) and nothing contradicts it.
  * CONFLICTING evidence points to more than one broker, or the same application/host
                in the same index pattern carries different broker identity values,
                or a confirmed mapping now disagrees with the observed identity.
  * UNRESOLVED  no configured broker matches, or the application name is missing.
  * IGNORED     an administrator chose to ignore the source.
"""
from __future__ import annotations

import fnmatch
from dataclasses import dataclass

from app.models.enums import SourceStatus


@dataclass(frozen=True)
class BrokerSourceRule:
    broker_id: int
    broker_name: str
    index_pattern: str
    identity_field: str | None
    identity_value: str | None


@dataclass(frozen=True)
class BrokerMatch:
    broker_id: int
    broker_name: str
    strength: str  # "identity" | "pattern"
    reason: str


@dataclass(frozen=True)
class SourceFacts:
    index_name: str
    index_pattern: str
    application_name: str | None
    hostname: str | None
    broker_value: str | None
    broker_field: str | None
    identity_values: dict


def match_brokers(facts: SourceFacts, rules: list[BrokerSourceRule]) -> list[BrokerMatch]:
    identity: dict[int, BrokerMatch] = {}
    pattern: dict[int, BrokerMatch] = {}
    for r in rules:
        if not (fnmatch.fnmatchcase(facts.index_name, r.index_pattern) or facts.index_pattern == r.index_pattern):
            continue
        if r.identity_field:
            if r.identity_field == facts.broker_field:
                observed = facts.broker_value
            else:
                observed = facts.identity_values.get(r.identity_field)
            if observed is not None and str(observed) == str(r.identity_value):
                identity[r.broker_id] = BrokerMatch(
                    r.broker_id, r.broker_name, "identity",
                    f"{r.identity_field} = '{observed}' matches broker '{r.broker_name}' source rule "
                    f"on pattern '{r.index_pattern}'",
                )
        else:
            pattern[r.broker_id] = BrokerMatch(
                r.broker_id, r.broker_name, "pattern",
                f"index '{facts.index_name}' matches dedicated pattern '{r.index_pattern}' of broker '{r.broker_name}'",
            )
    if identity:
        return list(identity.values())
    return list(pattern.values())


def evaluate(
    facts: SourceFacts,
    matches: list[BrokerMatch],
    *,
    ignored: bool = False,
    ignored_reason: str | None = None,
    confirmed_broker_id: int | None = None,
    confirmed_broker_name: str | None = None,
    confirmed_by: str | None = None,
    sibling_broker_values: set[str] | None = None,
) -> tuple[SourceStatus, list[str], int | None]:
    """Return (status, human-readable reasons, suggested broker id)."""
    reasons: list[str] = []
    if ignored:
        return SourceStatus.IGNORED, [f"Ignored by administrator: {ignored_reason or 'no reason given'}"], None

    if facts.application_name is None:
        reasons.append("Application name field not present in these documents")
    if facts.hostname is None:
        reasons.append("Hostname not available in these documents")
    if facts.broker_value is None:
        reasons.append("No broker identity value present in the documents")

    conflicts = sorted(v for v in (sibling_broker_values or set()) if v != facts.broker_value)
    suggested = matches[0].broker_id if len(matches) == 1 else None

    if confirmed_broker_id is not None:
        reasons.insert(0, f"Administrator {confirmed_by or ''} confirmed ownership by broker "
                          f"'{confirmed_broker_name}'".replace("  ", " "))
        contradicting = [m for m in matches if m.broker_id != confirmed_broker_id and m.strength == "identity"]
        if contradicting:
            reasons.append("Observed identity now points to another broker: " + "; ".join(m.reason for m in contradicting))
            return SourceStatus.CONFLICTING, reasons, confirmed_broker_id
        return SourceStatus.CONFIRMED, reasons, confirmed_broker_id

    if len(matches) > 1:
        reasons.insert(0, "Multiple brokers match this source: " + "; ".join(m.reason for m in matches))
        return SourceStatus.CONFLICTING, reasons, None
    if conflicts and facts.application_name:
        reasons.insert(
            0,
            f"Application '{facts.application_name}' on host '{facts.hostname or 'unknown'}' in pattern "
            f"'{facts.index_pattern}' also reports broker identity value(s): {', '.join(conflicts)}",
        )
        return SourceStatus.CONFLICTING, reasons, None
    if len(matches) == 1:
        reasons.insert(0, matches[0].reason)
        if matches[0].strength == "pattern":
            reasons.append("Ownership inferred from index pattern only; administrator confirmation required")
        else:
            reasons.append("Administrator confirmation required before this source is CONFIRMED")
        if facts.application_name is None:
            return SourceStatus.UNRESOLVED, reasons, suggested
        return SourceStatus.PROBABLE, reasons, suggested

    if facts.broker_value is not None:
        reasons.insert(0, f"Broker identity value '{facts.broker_value}' is not mapped to any configured broker")
    else:
        reasons.insert(0, "No configured broker source rule matches this index")
    return SourceStatus.UNRESOLVED, reasons, None
