"""İnsan onaylı aksiyon yönetimi (human-in-the-loop).

Ajan üretim ortamını değiştiren bir aksiyonu doğrudan UYGULAYAMAZ. Yalnızca öneri
(PENDING) oluşturur. Aksiyon, bir insan arayüzden ya da CLI'dan onay verdiğinde LLM
devre dışıyken deterministik kodla uygulanır. Her adım `runtime/audit.jsonl` dosyasına yazılır.
"""

from __future__ import annotations

import json
import threading
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

from .config import get_settings
from .repository import InfraRepository, get_repository
from .resilience import ToolError

ACTION_TYPES: dict[str, str] = {
    "restart_service": "Servisi kontrollü olarak yeniden başlatır.",
    "rollback_deployment": "Servisi bir önceki kararlı sürüme geri alır.",
    "scale_service": "Servisin replika sayısını artırır.",
    "create_ticket": "Sahibi takıma takip kaydı (ticket) açar.",
}
STATUS_PENDING, STATUS_APPROVED, STATUS_REJECTED = "PENDING", "APPROVED", "REJECTED"


@dataclass
class ActionRequest:
    action_id: str
    action: str
    service: str
    reason: str
    thread_id: str
    status: str = STATUS_PENDING
    created_at: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))
    decided_at: str | None = None
    result: str | None = None


class ActionStore:
    def __init__(self, path: Path, audit_path: Path, repository: InfraRepository) -> None:
        self.path = path
        self.audit_path = audit_path
        self.repo = repository
        self._lock = threading.Lock()

    # ---------- kalıcılık ----------
    def _load(self) -> dict[str, ActionRequest]:
        if not self.path.exists():
            return {}
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return {}
        return {k: ActionRequest(**v) for k, v in raw.items()}

    def _save(self, actions: dict[str, ActionRequest]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = {k: asdict(v) for k, v in actions.items()}
        self.path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def _audit(self, event: str, request: ActionRequest, **extra: Any) -> None:
        self.audit_path.parent.mkdir(parents=True, exist_ok=True)
        entry = {"time": datetime.now().isoformat(timespec="seconds"), "event": event, **asdict(request), **extra}
        with open(self.audit_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")

    # ---------- işlemler ----------
    def propose(self, action: str, service: str, reason: str, thread_id: str) -> ActionRequest:
        action = action.strip().lower()
        if action not in ACTION_TYPES:
            raise ToolError("ACTION_NOT_ALLOWED", f"'{action}' izinli bir aksiyon değil.", allowed=list(ACTION_TYPES))
        service = self.repo.resolve_service(service)
        if not reason or len(reason.strip()) < 10:
            raise ToolError("INVALID_ARGUMENT", "Aksiyon için kanıta dayalı bir gerekçe yazılmalı.")

        with self._lock:
            actions = self._load()
            for existing in actions.values():  # idempotency: aynı öneriyi iki kez oluşturma
                if (existing.status == STATUS_PENDING and existing.action == action
                        and existing.service == service and existing.thread_id == thread_id):
                    return existing
            request = ActionRequest(
                action_id=f"ACT-{uuid.uuid4().hex[:6].upper()}",
                action=action, service=service, reason=reason.strip(), thread_id=thread_id,
            )
            actions[request.action_id] = request
            self._save(actions)
        self._audit("proposed", request)
        return request

    def list(self, thread_id: str | None = None, status: str | None = None) -> list[ActionRequest]:
        items = self._load().values()
        return [a for a in items if (thread_id is None or a.thread_id == thread_id)
                and (status is None or a.status == status)]

    def approve(self, action_id: str, approver: str = "operator") -> ActionRequest:
        with self._lock:
            actions = self._load()
            request = actions.get(action_id)
            if request is None:
                raise ToolError("ACTION_NOT_FOUND", f"{action_id} bulunamadı.")
            if request.status != STATUS_PENDING:
                raise ToolError("ACTION_ALREADY_DECIDED", f"{action_id} zaten {request.status}.")
            request.result = self._execute(request)
            request.status = STATUS_APPROVED
            request.decided_at = datetime.now().isoformat(timespec="seconds")
            self._save(actions)
        self._audit("approved", request, approver=approver)
        return request

    def reject(self, action_id: str, approver: str = "operator") -> ActionRequest:
        with self._lock:
            actions = self._load()
            request = actions.get(action_id)
            if request is None:
                raise ToolError("ACTION_NOT_FOUND", f"{action_id} bulunamadı.")
            if request.status != STATUS_PENDING:
                raise ToolError("ACTION_ALREADY_DECIDED", f"{action_id} zaten {request.status}.")
            request.status = STATUS_REJECTED
            request.decided_at = datetime.now().isoformat(timespec="seconds")
            request.result = "Operatör tarafından reddedildi."
            self._save(actions)
        self._audit("rejected", request, approver=approver)
        return request

    def _execute(self, request: ActionRequest) -> str:
        """Onaylanan aksiyonu simüle eder. Gerçek sistemde Kubernetes/CI API çağrısı olurdu."""
        service = request.service
        now = self.repo.now.isoformat()
        if request.action == "restart_service":
            self.repo.apply_service_override(service, status="OPERATIONAL", recovered=True, restarted_at=now)
            return f"{service} yeniden başlatıldı; sağlık kontrolleri geçti (simülasyon)."
        if request.action == "rollback_deployment":
            deployments = self.repo.service(service).get("deployments", [])
            if len(deployments) < 2:
                raise ToolError("ROLLBACK_NOT_POSSIBLE", f"{service} için geri dönülecek önceki sürüm yok.")
            target = deployments[-2]["version"]
            self.repo.apply_service_override(
                service, status="OPERATIONAL", recovered=True, restarted_at=now, current_version=target
            )
            return f"{service} {target} sürümüne geri alındı (simülasyon)."
        if request.action == "scale_service":
            replicas = int(self.repo.service(service).get("replicas", 1)) + 2
            self.repo.apply_service_override(service, replicas=replicas)
            return f"{service} replika sayısı {replicas} yapıldı (simülasyon)."
        ticket_id = f"OPS-{uuid.uuid4().hex[:4].upper()}"
        return f"{ticket_id} numaralı ticket {self.repo.service(service)['owner_team']} takımına açıldı (simülasyon)."

    def reset(self) -> None:
        for path in (self.path, self.audit_path):
            if path.exists():
                path.unlink()


@lru_cache(maxsize=1)
def get_action_store() -> ActionStore:
    settings = get_settings()
    return ActionStore(settings.runtime_dir / "actions.json", settings.runtime_dir / "audit.jsonl", get_repository())
