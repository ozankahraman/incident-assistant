"""Ajanların kullanabildiği araçlar (yetenek katmanı)."""

from .actions import propose_action, write_incident_report
from .diagnostics import (
    get_metrics,
    get_recent_deployments,
    get_service_status,
    get_system_overview,
    read_logs,
)
from .runbooks import search_runbooks

DIAGNOSTIC_TOOLS = [get_system_overview, get_service_status, read_logs, get_metrics, get_recent_deployments]
RUNBOOK_TOOLS = [search_runbooks]
ACTION_TOOLS = [propose_action, write_incident_report]

__all__ = ["DIAGNOSTIC_TOOLS", "RUNBOOK_TOOLS", "ACTION_TOOLS"]
