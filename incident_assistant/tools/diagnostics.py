"""Teşhis araçları: servis durumu, log, metrik ve deployment geçmişi."""

from __future__ import annotations

from typing import Any

from langchain_core.tools import tool

from ..repository import get_repository
from ..resilience import maybe_inject_failure, resilient_tool


@tool
@resilient_tool
def get_system_overview() -> dict[str, Any]:
    """Tüm servislerin anlık durumunu (OPERATIONAL/DEGRADED/DOWN) ve kritiklik bilgisini listeler.
    Kullanıcı hangi servisin sorunlu olduğunu belirtmediyse ilk olarak bu aracı kullan."""
    repo = get_repository()
    services = []
    for name in repo.service_names:
        info = repo.service(name)
        services.append({"service": name, "status": info["status"], "critical": info["critical"]})
    unhealthy = [s["service"] for s in services if s["status"] != "OPERATIONAL"]
    return {"ok": True, "as_of": repo.now.isoformat(), "services": services, "unhealthy": unhealthy}


@tool
@resilient_tool
def get_service_status(service: str) -> dict[str, Any]:
    """Bir servisin durumunu, sahibi takımı, replika sayısını ve bağımlı olduğu servisleri döner.
    Bağımlılıklar (dependencies) kök nedenin başka bir serviste olup olmadığını anlamak için önemlidir."""
    info = get_repository().service(service)
    return {
        "ok": True,
        "service": info["name"],
        "status": info["status"],
        "critical": info["critical"],
        "owner_team": info["owner_team"],
        "replicas": info["replicas"],
        "dependencies": info["dependencies"],
        "current_version": info.get("current_version")
        or (info["deployments"][-1]["version"] if info["deployments"] else None),
    }


@tool
@resilient_tool
def read_logs(service: str, min_level: str = "WARN", limit: int = 15) -> dict[str, Any]:
    """Bir servisin son loglarını okur. min_level: DEBUG, INFO, WARN veya ERROR.
    Hata mesajları kök neden için en önemli kanıttır."""
    maybe_inject_failure("Log sistemi")
    lines = get_repository().logs(service, min_level=min_level, limit=limit)
    return {
        "ok": True,
        "service": get_repository().resolve_service(service),
        "count": len(lines),
        "lines": [line.as_text() for line in lines],
        "note": None if lines else "Bu seviyede log yok.",
    }


@tool
@resilient_tool
def get_metrics(service: str, minutes: int = 60) -> dict[str, Any]:
    """Bir servisin son N dakikalık metrik özetini döner (p95 gecikme, hata oranı, CPU, bellek)
    ve bunları olay öncesi normal değerlerle karşılaştırır. Anomalinin başlangıç zamanını da verir."""
    maybe_inject_failure("Metrik sistemi")
    repo = get_repository()
    rows = repo.metrics(service, minutes)
    baseline = repo.baseline(service)
    latest = rows[-1]

    anomaly_start = None
    for row in rows:
        if baseline and (row["error_rate_pct"] > max(2.0, baseline["error_rate_pct"] * 3)
                         or row["p95_latency_ms"] > baseline["p95_latency_ms"] * 3
                         or row["memory_pct"] > 90):
            anomaly_start = row["timestamp"].strftime("%H:%M")
            break

    return {
        "ok": True,
        "service": repo.resolve_service(service),
        "window_minutes": minutes,
        "latest": {k: v for k, v in latest.items() if k != "timestamp"},
        "max_error_rate_pct": max(r["error_rate_pct"] for r in rows),
        "max_p95_latency_ms": max(r["p95_latency_ms"] for r in rows),
        "baseline": baseline,
        "anomaly_started_at": anomaly_start,
    }


@tool
@resilient_tool
def get_recent_deployments(service: str) -> dict[str, Any]:
    """Bir servisin deployment geçmişini döner. Hata, yeni bir deployment'tan hemen sonra
    başladıysa sorun büyük olasılıkla o sürümdedir (rollback adayı)."""
    info = get_repository().service(service)
    return {"ok": True, "service": info["name"], "deployments": info["deployments"][-3:]}
