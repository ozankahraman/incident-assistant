"""Altyapı verisine erişim katmanı.

Gerçek bir sistemde bu katman Prometheus, Loki/ELK, Kubernetes API gibi kaynaklara bağlanır.
Bu projede `data/` altındaki örnek JSON, CSV ve log dosyaları okunur. Onaylanan aksiyonların
etkisi (ör. yeniden başlatılan servisin durumunun düzelmesi) `runtime/state.json` içinde tutulur.
"""

from __future__ import annotations

import csv
import difflib
import json
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any

from .config import get_settings
from .resilience import ToolError

LOG_LEVELS = ("DEBUG", "INFO", "WARN", "ERROR")

# Türkçe ve kısa adlar: kullanıcı "ödeme servisi" yazsa da doğru servise ulaşılır.
SERVICE_ALIASES = {
    "ödeme": "payment-service", "odeme": "payment-service",
    "sipariş": "order-service", "siparis": "order-service",
    "kimlik": "auth-service", "giriş": "auth-service", "login": "auth-service",
    "bildirim": "notification-service", "notification": "notification-service",
    "arama": "search-service",
    "gateway": "api-gateway", "api": "api-gateway",
    "veritabanı": "postgres-main", "veritabani": "postgres-main", "db": "postgres-main",
    "database": "postgres-main", "postgres": "postgres-main",
}


@dataclass(frozen=True)
class LogLine:
    timestamp: datetime
    level: str
    service: str
    message: str

    def as_text(self) -> str:
        return f"{self.timestamp:%H:%M} {self.level} {self.message}"


class InfraRepository:
    def __init__(self, data_dir: Path, runtime_dir: Path) -> None:
        self.data_dir = data_dir
        self.state_path = runtime_dir / "state.json"
        catalog = json.loads((data_dir / "services.json").read_text(encoding="utf-8"))
        self.now = datetime.fromisoformat(catalog["simulation_now"])
        self._services: dict[str, dict[str, Any]] = catalog["services"]
        self._metrics = self._load_metrics()

    # ---------- servis kataloğu ----------
    @property
    def service_names(self) -> list[str]:
        return list(self._services)

    def resolve_service(self, name: str) -> str:
        """Kullanıcı/LLM'in yazdığı servis adını katalogdaki ada çevirir.

        "payment", "Payment Service", "payment_service" gibi yazımlar kabul edilir.
        Bulunamazsa en yakın adlar öneri olarak hataya eklenir.
        """
        if not name or not name.strip():
            raise ToolError("INVALID_ARGUMENT", "Servis adı boş olamaz.", available=self.service_names)

        key = name.strip().lower().replace("_", "-").replace(" ", "-")
        for suffix in ("-servisi", "-service", "-servis"):
            if key.endswith(suffix) and key not in self._services:
                bare = key.removesuffix(suffix)
                key = SERVICE_ALIASES.get(bare, bare)
        key = SERVICE_ALIASES.get(key, key)
        if key in self._services:
            return key
        for candidate in (f"{key}-service", key.removesuffix("-service")):
            if candidate in self._services:
                return candidate
        prefix_matches = [s for s in self._services if s.startswith(key.split("-")[0])]
        if len(prefix_matches) == 1:
            return prefix_matches[0]

        suggestions = difflib.get_close_matches(key, self.service_names, n=3, cutoff=0.5)
        raise ToolError(
            "SERVICE_NOT_FOUND",
            f"'{name}' adında bir servis yok.",
            suggestions=suggestions,
            available=self.service_names,
        )

    def find_services_in_text(self, text: str) -> list[str]:
        """Serbest metinde geçen servisleri bulur ("bildirimler gitmiyor" -> notification-service)."""
        keys = {**SERVICE_ALIASES, **{s.split("-")[0]: s for s in self._services}}
        keys = {k: v for k, v in keys.items() if len(k) >= 4}
        found: list[str] = []
        for token in re.findall(r"[\wçğıöşü-]+", text.lower()):
            if token in self._services:
                match = token
            else:
                match = next((v for k, v in keys.items() if token.startswith(k)), None)
            if match and match not in found:
                found.append(match)
        return found

    def service(self, name: str, as_of_incident: bool = False) -> dict[str, Any]:
        """as_of_incident=True: onaylanan aksiyonların etkisi yok sayılır (olay anındaki durum)."""
        service = self.resolve_service(name)
        info = dict(self._services[service])
        if not as_of_incident:
            info.update(self._state().get("services", {}).get(service, {}))
        info["name"] = service
        return info

    # ---------- loglar ----------
    def logs(self, service: str, min_level: str = "WARN", limit: int = 20) -> list[LogLine]:
        service = self.resolve_service(service)
        level = min_level.strip().upper()
        if level == "WARNING":
            level = "WARN"
        if level not in LOG_LEVELS:
            raise ToolError("INVALID_ARGUMENT", f"Geçersiz log seviyesi: {min_level}", allowed=list(LOG_LEVELS))

        path = self.data_dir / "logs" / f"{service}.log"
        if not path.exists():
            raise ToolError("LOGS_NOT_FOUND", f"{service} için log kaynağı bulunamadı.")

        threshold = LOG_LEVELS.index(level)
        lines: list[LogLine] = []
        for raw in path.read_text(encoding="utf-8").splitlines():
            parts = raw.split(maxsplit=3)
            if len(parts) < 4:
                continue  # bozuk satırı atla
            ts, lvl, _, msg = parts
            if lvl in LOG_LEVELS and LOG_LEVELS.index(lvl) >= threshold:
                lines.append(LogLine(datetime.fromisoformat(ts), lvl, service, msg))

        restarted_at = self._state().get("services", {}).get(service, {}).get("restarted_at")
        if restarted_at:
            lines = [line for line in lines if line.timestamp >= datetime.fromisoformat(restarted_at)]
        limit = max(1, min(int(limit), 50))
        return lines[-limit:]

    # ---------- metrikler ----------
    def _load_metrics(self) -> dict[str, list[dict[str, Any]]]:
        metrics: dict[str, list[dict[str, Any]]] = {}
        with open(self.data_dir / "metrics.csv", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                metrics.setdefault(row["service"], []).append(
                    {
                        "timestamp": datetime.fromisoformat(row["timestamp"]),
                        "p95_latency_ms": float(row["p95_latency_ms"]),
                        "error_rate_pct": float(row["error_rate_pct"]),
                        "cpu_pct": float(row["cpu_pct"]),
                        "memory_pct": float(row["memory_pct"]),
                        "requests_per_min": float(row["requests_per_min"]),
                    }
                )
        return metrics

    def metrics(self, service: str, minutes: int = 30, as_of_incident: bool = False) -> list[dict[str, Any]]:
        service = self.resolve_service(service)
        minutes = max(5, min(int(minutes), 120))
        since = self.now - timedelta(minutes=minutes)
        rows = [r for r in self._metrics.get(service, []) if r["timestamp"] > since]
        if not rows:
            raise ToolError("METRICS_NOT_FOUND", f"{service} için metrik bulunamadı.")
        if not as_of_incident and self._state().get("services", {}).get(service, {}).get("recovered"):
            # Onaylanan aksiyon sonrası servis normale döndü: olay öncesi değerleri göster.
            normal = self.baseline(service)
            rows = [{**r, **normal} for r in rows]
        return rows

    def baseline(self, service: str) -> dict[str, float]:
        """Olay öncesi ilk 30 dakikanın ortalaması: 'normal' değerler."""
        rows = self._metrics.get(self.resolve_service(service), [])[:6]
        keys = ("p95_latency_ms", "error_rate_pct", "cpu_pct", "memory_pct")
        return {k: round(sum(r[k] for r in rows) / len(rows), 1) for k in keys} if rows else {}

    # ---------- aksiyon etkileri (runtime state) ----------
    def _state(self) -> dict[str, Any]:
        if not self.state_path.exists():
            return {}
        try:
            return json.loads(self.state_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return {}

    def apply_service_override(self, service: str, **changes: Any) -> None:
        state = self._state()
        state.setdefault("services", {}).setdefault(service, {}).update(changes)
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        self.state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")

    def reset_state(self) -> None:
        if self.state_path.exists():
            self.state_path.unlink()


@lru_cache(maxsize=1)
def get_repository() -> InfraRepository:
    settings = get_settings()
    return InfraRepository(settings.data_dir, settings.runtime_dir)
