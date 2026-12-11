"""Olay raporu üretimi ve deterministik önem seviyesi (SEV) hesabı.

Önem seviyesi LLM'e bırakılmaz: `incident-severity-policy.md` politikasındaki kurallar
burada kodla uygulanır. Böylece aynı veri her zaman aynı seviyeyi üretir.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .approval import get_action_store
from .config import get_settings
from .repository import InfraRepository, get_repository
from .resilience import ToolError


@dataclass(frozen=True)
class IncidentReport:
    report_id: str
    severity: str
    path: Path
    markdown: str


def assess_severity(repo: InfraRepository, services: list[str]) -> tuple[str, list[str]]:
    """Politika kurallarına göre SEV1/SEV2/SEV3 ve gerekçelerini döner.

    Önem seviyesi olayın en kötü anına göre hesaplanır; rapor bir aksiyon onaylandıktan
    sonra yazılsa bile düzelmiş servis "sınırlı etki" olarak görünmez.
    """
    level, reasons = 3, []
    for name in services:
        info = repo.service(name, as_of_incident=True)
        status, critical = info["status"], info["critical"]
        max_error = max(r["error_rate_pct"] for r in repo.metrics(name, 60, as_of_incident=True))
        if critical and (status == "DOWN" or max_error >= 20):
            level = min(level, 1)
            reasons.append(f"{name}: kritik servis, durum {status}, hata oranı %{max_error:.1f}")
        elif (critical and status == "DEGRADED" and max_error >= 5) or (not critical and status == "DOWN"):
            level = min(level, 2)
            reasons.append(f"{name}: durum {status}, hata oranı %{max_error:.1f}")
        else:
            reasons.append(f"{name}: durum {status}, hata oranı %{max_error:.1f} (sınırlı etki)")
    return f"SEV{level}", reasons


def _bullets(items: list[str]) -> str:
    return "\n".join(f"- {item}" for item in items) if items else "- (yok)"


def render_report(report_id: str, severity: str, severity_reasons: list[str], title: str, summary: str,
                  root_cause: str, services: list[str], timeline: list[str], recommendations: list[str],
                  actions: list, thread_id: str) -> str:
    action_lines = [
        f"{a.action_id} | {a.action} | {a.service} | **{a.status}** | {a.result or 'Onay bekliyor'}"
        for a in actions
    ]
    return f"""# {report_id}: {title}

| Alan | Değer |
|---|---|
| Önem seviyesi | **{severity}** |
| Etkilenen servisler | {", ".join(services)} |
| Oluşturulma | {datetime.now():%Y-%m-%d %H:%M} |
| Oturum | `{thread_id}` |

## Özet
{summary.strip()}

## Önem Seviyesi Gerekçesi
{_bullets(severity_reasons)}

## Zaman Çizelgesi
{_bullets(timeline)}

## Kök Neden
{root_cause.strip()}

## Aksiyonlar
{_bullets(action_lines)}

## Öneriler
{_bullets(recommendations)}

---
_Bu rapor Olay Müdahale Asistanı tarafından oluşturulmuştur. Onaylanmamış aksiyonlar uygulanmamıştır._
"""


def save_incident_report(thread_id: str, title: str, summary: str, root_cause: str,
                         affected_services: list[str], timeline: list[str],
                         recommendations: list[str]) -> IncidentReport:
    if not title.strip() or not summary.strip():
        raise ToolError("INVALID_ARGUMENT", "Rapor için başlık ve özet zorunludur.")
    repo = get_repository()
    services = sorted({repo.resolve_service(s) for s in affected_services})
    if not services:
        raise ToolError("INVALID_ARGUMENT", "En az bir etkilenen servis belirtilmeli.")

    severity, reasons = assess_severity(repo, services)
    actions = get_action_store().list(thread_id=thread_id)
    report_id = f"INC-{datetime.now():%Y%m%d-%H%M%S}"
    markdown = render_report(report_id, severity, reasons, title, summary, root_cause, services,
                             timeline, recommendations, actions, thread_id)

    path = get_settings().reports_dir / f"{report_id}.md"
    path.write_text(markdown, encoding="utf-8")
    return IncidentReport(report_id, severity, path, markdown)
