from app.models.enums import SourceStatus
from app.source_investigation.identification import BrokerSourceRule, SourceFacts, evaluate, match_brokers

RULES = [
    BrokerSourceRule(1, "Kedia", "kedia-logs-*", "fields.Broker", "KEDIA"),
    BrokerSourceRule(2, "Broker 2", "broker2-*", None, None),
]


def facts(**kw):
    base = dict(index_name="kedia-logs-2026.11.12", index_pattern="kedia-logs-*", application_name="AT_Trades",
                hostname="ip-10-20-1-15", broker_value="KEDIA", broker_field="fields.Broker", identity_values={})
    base.update(kw)
    return SourceFacts(**base)


def test_identity_match_is_probable_not_confirmed():
    f = facts()
    m = match_brokers(f, RULES)
    status, reasons, suggested = evaluate(f, m)
    assert status == SourceStatus.PROBABLE and suggested == 1
    assert any("confirmation required" in r for r in reasons)


def test_admin_confirmation_makes_confirmed():
    f = facts()
    status, reasons, _ = evaluate(f, match_brokers(f, RULES), confirmed_broker_id=1, confirmed_broker_name="Kedia",
                                  confirmed_by="admin")
    assert status == SourceStatus.CONFIRMED and "confirmed" in reasons[0]


def test_dedicated_pattern_match_probable():
    f = facts(index_name="broker2-app-2026.11.12", index_pattern="broker2-app-*", broker_value=None, broker_field=None)
    status, reasons, suggested = evaluate(f, match_brokers(f, RULES))
    assert status == SourceStatus.PROBABLE and suggested == 2 and "pattern only" in " ".join(reasons)


def test_unknown_broker_value_unresolved():
    f = facts(broker_value="SOMEONE_ELSE")
    status, reasons, suggested = evaluate(f, match_brokers(f, RULES))
    assert status == SourceStatus.UNRESOLVED and suggested is None
    assert "not mapped" in reasons[0]


def test_missing_fields_reported_unavailable():
    f = facts(index_name="misc-1", index_pattern="misc-1", hostname=None, broker_value=None, broker_field=None)
    status, reasons, _ = evaluate(f, match_brokers(f, RULES))
    assert status == SourceStatus.UNRESOLVED
    assert any("Hostname not available" in r for r in reasons)


def test_conflicting_sibling_identity():
    f = facts()
    status, reasons, _ = evaluate(f, match_brokers(f, RULES), sibling_broker_values={"KEDIA", "BRK9"})
    assert status == SourceStatus.CONFLICTING and "BRK9" in reasons[0]


def test_multiple_brokers_match_conflicting():
    rules = RULES + [BrokerSourceRule(3, "Dup", "kedia-*", "fields.Broker", "KEDIA")]
    f = facts()
    status, _, suggested = evaluate(f, match_brokers(f, rules))
    assert status == SourceStatus.CONFLICTING and suggested is None


def test_confirmed_but_contradicted_becomes_conflicting():
    f = facts()
    status, _, _ = evaluate(f, match_brokers(f, RULES), confirmed_broker_id=2, confirmed_broker_name="Broker 2")
    assert status == SourceStatus.CONFLICTING


def test_ignored():
    status, reasons, _ = evaluate(facts(), [], ignored=True, ignored_reason="test noise")
    assert status == SourceStatus.IGNORED and "test noise" in reasons[0]
