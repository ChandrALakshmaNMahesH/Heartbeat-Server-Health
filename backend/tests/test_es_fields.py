from datetime import timezone

from app.integrations.elasticsearch.fields import (
    derive_index_pattern,
    flatten_properties,
    get_path,
    heartbeat_query,
    parse_es_time,
    resolve_roles,
    sanitize_document,
)
from tests.fake_es import FILEBEAT_SERILOG_PROPS, FLAT_PROPS, NO_TS_PROPS


def test_flatten_and_keyword_subfields():
    flat = flatten_properties(FILEBEAT_SERILOG_PROPS)
    assert flat["fields.Application"].type == "text"
    assert flat["fields.Application"].agg_field == "fields.Application.keyword"
    assert flat["host.ip"].agg_field == "host.ip"
    assert flat["message"].agg_field is None


def test_role_resolution_differs_per_mapping():
    a = resolve_roles(flatten_properties(FILEBEAT_SERILOG_PROPS))
    b = resolve_roles(flatten_properties(FLAT_PROPS))
    assert a["application"].field == "fields.Application" and a["hostname"].field == "host.name"
    assert a["broker"].field == "fields.Broker" and a["timestamp"].field == "@timestamp"
    assert b["application"].field == "application" and b["hostname"].field == "hostname"
    assert b["broker"] is None and b["timestamp"].field == "timestamp" and b["level"].field == "log.level"
    assert resolve_roles(flatten_properties(NO_TS_PROPS))["timestamp"] is None


def test_overrides_take_precedence():
    r = resolve_roles(flatten_properties(FILEBEAT_SERILOG_PROPS), {"hostname": "agent.name"})
    assert r["hostname"].field == "agent.name"


def test_derive_index_pattern():
    assert derive_index_pattern("kedia-logs-2026.11.12") == "kedia-logs-*"
    assert derive_index_pattern("filebeat-7.14.0-2026.11.12-000001") == "filebeat-7.14.0-*"
    assert derive_index_pattern("app_20261112") == "app_*"
    assert derive_index_pattern("legacy-misc") == "legacy-misc"


def test_parse_time_variants():
    assert parse_es_time("2026-11-12T10:00:00.123456789Z").tzinfo == timezone.utc
    assert parse_es_time(1762941600000).year == 2025
    assert parse_es_time("garbage") is None


def test_get_path_handles_dotted_keys():
    assert get_path({"fields.Application": "A"}, "fields.Application") == "A"
    assert get_path({"fields": {"Application": "B"}}, "fields.Application") == "B"


def test_heartbeat_query_uses_message_and_template():
    q = heartbeat_query(resolve_roles(flatten_properties(FILEBEAT_SERILOG_PROPS)), ["HeartBeat : OK"])
    fields = {list(s["match_phrase"])[0] for s in q["bool"]["should"]}
    assert fields == {"message", "messageTemplate"}


def test_sanitize_redacts_secrets():
    doc = sanitize_document({"user": {"password": "p"}, "token": "t", "message": "x" * 50}, max_chars=10)
    assert doc["user"]["password"] == "***REDACTED***" and doc["token"] == "***REDACTED***"
    assert doc["message"].startswith("x" * 10) and "truncated" in doc["message"]


def test_scrub_removes_addresses_urls_and_secrets(monkeypatch):
    from app.core.config import get_settings
    from app.integrations.elasticsearch.client import scrub

    monkeypatch.setattr(get_settings(), "es_password", "S3cretPass")
    msg = ("ConnectionError(<urllib3.connection.HTTPConnection object at 0x7f1c2b>: Failed to establish a new "
           "connection: [Errno 111] Connection refused) caused by: http://elastic:S3cretPass@10.200.1.20:9200/_search "
           "host='10.200.1.20', port=9200")
    out = scrub(msg)
    assert "10.200.1.20" not in out and "9200" not in out and "S3cretPass" not in out and "0x7f" not in out
    assert "Connection refused" in out
