"""Araçlar, hata yönetimi ve iş kuralları için birim testleri (LLM gerekmez)."""

from __future__ import annotations

import pytest

from incident_assistant.tools.actions import propose_action
from incident_assistant.tools.diagnostics import get_metrics, get_service_status, read_logs
from incident_assistant.tools.runbooks import search_runbooks


@pytest.mark.parametrize("name", ["payment", "Ödeme servisi", "payment_service", "PAYMENT-SERVICE"])
def test_service_name_normalization(name):
    assert get_service_status.invoke({"service": name})["service"] == "payment-service"


def test_unknown_service_returns_structured_error_with_suggestion():
    result = get_service_status.invoke({"service": "paymnt-service"})
    assert result["ok"] is False
    assert result["error"] == "SERVICE_NOT_FOUND"
    assert "payment-service" in result["suggestions"]


def test_invalid_log_level():
    result = read_logs.invoke({"service": "payment-service", "min_level": "FATAL"})
    assert result == result | {"ok": False, "error": "INVALID_ARGUMENT"}


def test_logs_contain_root_cause_evidence():
    lines = read_logs.invoke({"service": "payment-service", "min_level": "ERROR"})["lines"]
    assert any("pool exhausted" in line for line in lines)


def test_metrics_detect_anomaly_start():
    result = get_metrics.invoke({"service": "order-service", "minutes": 120})
    assert result["anomaly_started_at"] == "13:50"
    assert result["max_error_rate_pct"] > 15


def test_transient_failures_are_retried_then_reported(monkeypatch):
    monkeypatch.setenv("TOOL_FAILURE_RATE", "1.0")
    monkeypatch.setenv("TOOL_MAX_RETRIES", "1")
    from incident_assistant.config import get_settings

    get_settings.cache_clear()
    result = get_metrics.invoke({"service": "payment-service"})
    assert result["ok"] is False and result["error"] == "TOOL_UNAVAILABLE"


def test_disallowed_action_is_rejected():
    result = propose_action.invoke({"action": "drop_database", "service": "postgres-main",
                                    "reason": "denemek için yazılmış bir gerekçe"})
    assert result["error"] == "ACTION_NOT_ALLOWED"


def test_action_requires_reason():
    result = propose_action.invoke({"action": "restart_service", "service": "payment-service", "reason": "yok"})
    assert result["error"] == "INVALID_ARGUMENT"


def test_duplicate_proposal_is_idempotent():
    args = {"action": "restart_service", "service": "payment-service",
            "reason": "pool exhausted logları, db-connection-pool.md"}
    assert propose_action.invoke(args)["action_id"] == propose_action.invoke(args)["action_id"]


def test_runbook_search_returns_sources():
    result = search_runbooks.invoke({"query": "connection pool exhausted DB_TIMEOUT"})
    assert result["found"] is True
    assert result["results"][0]["source"] == "db-connection-pool.md"


def test_runbook_search_validates_query():
    assert search_runbooks.invoke({"query": "a"})["error"] == "INVALID_ARGUMENT"
