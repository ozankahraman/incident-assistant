"""Aksiyon ve raporlama araçları (Supervisor kullanır)."""

from __future__ import annotations

from typing import Any

from langchain_core.tools import tool

from ..approval import ACTION_TYPES, get_action_store
from ..report import save_incident_report
from ..resilience import resilient_tool
from ..tracing import current_thread


@tool
@resilient_tool
def propose_action(action: str, service: str, reason: str) -> dict[str, Any]:
    """Üretim ortamı için bir müdahale ÖNERİSİ oluşturur. Aksiyon hemen uygulanmaz;
    insan onayı bekleyen (PENDING) bir kayıt açılır.
    action: restart_service, rollback_deployment, scale_service veya create_ticket.
    reason: loglardan/metriklerden kanıt ve ilgili runbook adımı."""
    request = get_action_store().propose(action, service, reason, current_thread())
    return {
        "ok": True,
        "action_id": request.action_id,
        "status": request.status,
        "action": request.action,
        "service": request.service,
        "description": ACTION_TYPES[request.action],
        "note": "Aksiyon insan onayı bekliyor. Kullanıcıya uygulandı deme.",
    }


@tool
@resilient_tool
def write_incident_report(
    title: str,
    summary: str,
    root_cause: str,
    affected_services: list[str],
    timeline: list[str],
    recommendations: list[str],
) -> dict[str, Any]:
    """Olay raporunu (incident report) Markdown olarak kaydeder. Teşhis bittikten sonra kullan.
    timeline: 'HH:MM - olay' biçiminde maddeler. Önem seviyesi (SEV) metriklerden otomatik hesaplanır."""
    report = save_incident_report(
        thread_id=current_thread(),
        title=title,
        summary=summary,
        root_cause=root_cause,
        affected_services=affected_services,
        timeline=timeline,
        recommendations=recommendations,
    )
    return {"ok": True, "report_id": report.report_id, "severity": report.severity, "path": str(report.path)}
