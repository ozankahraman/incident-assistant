"""Planlama adımı.

Supervisor çalışmadan önce talep sınıflandırılır ve kısa bir adım planı çıkarılır.
Plan Supervisor'a bağlam olarak verilir ve arayüzde kullanıcıya gösterilir.
LLM yapılandırılmış çıktı üretemezse (küçük lokal modellerde olabilir) kural tabanlı
yedek plana düşülür; sistem bu yüzden durmaz.
"""

from __future__ import annotations

import logging
import re
from typing import Literal

from langchain_core.language_models import BaseChatModel
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

Intent = Literal[
    "incident_investigation",  # bir sorun/alarm araştırması
    "status_question",  # genel durum sorusu
    "runbook_question",  # prosedür / politika sorusu
    "follow_up",  # önceki konuşmaya devam (aksiyon, detay, rapor)
    "out_of_scope",  # olay yönetimi dışı talepler
]


class Plan(BaseModel):
    intent: Intent = Field(description="Talebin türü")
    services: list[str] = Field(default_factory=list, description="Talepte adı geçen servisler")
    steps: list[str] = Field(default_factory=list, description="En fazla 5 kısa adım")
    source: str = Field(default="llm", description="Planın kaynağı: llm veya fallback")


PLANNER_PROMPT = """Sen bir SRE olay müdahale planlayıcısısın. Kullanıcı talebini sınıflandır ve kısa bir plan çıkar.
intent değerleri:
- incident_investigation: bir servis/sistem sorunu, alarm, yavaşlık, hata araştırması
- status_question: sistemin veya bir servisin genel durumu
- runbook_question: prosedür, politika, "ne yapmalıyım" soruları
- follow_up: önceki konuşmaya atıf (ör. "onu yeniden başlat", "rapor yaz", "detay ver")
- out_of_scope: yazılım operasyonu ve olay yönetimiyle ilgisi olmayan talepler
Adımlar şu yeteneklerden seçilmeli: sistem genel durumu, servis durumu ve bağımlılıklar,
log analizi, metrik analizi, deployment geçmişi, runbook araması, aksiyon önerisi (insan onaylı), olay raporu.
En fazla 5 adım yaz, Türkçe ve kısa olsun.

Önceki konuşma özeti:
{history}

Kullanıcı talebi:
{message}"""

_SERVICE_HINT = re.compile(r"\b(api[- ]?gateway|gateway|payment|ödeme|order|sipariş|auth|kimlik|notification|bildirim|search|arama|postgres|veritabanı|db)\b", re.IGNORECASE)
_OUT_OF_SCOPE = re.compile(r"\b(şiir|fıkra|tarif|hava durumu|maç|film|şarkı|poem|joke|recipe)\b", re.IGNORECASE)


def fallback_plan(message: str) -> Plan:
    text = message.lower()
    services = sorted({m.group(0).lower() for m in _SERVICE_HINT.finditer(message)})
    if _OUT_OF_SCOPE.search(text):
        return Plan(intent="out_of_scope", source="fallback")
    if any(w in text for w in ("rapor", "onu", "bunu", "o servisi", "devam")):
        return Plan(intent="follow_up", services=services, source="fallback",
                    steps=["Önceki bulguları hatırla", "İstenen işlemi yap"])
    if any(w in text for w in ("runbook", "prosedür", "politika", "nasıl yapılır", "ne yapmalı")):
        return Plan(intent="runbook_question", services=services, source="fallback",
                    steps=["Runbook'larda ara", "Kaynaklı cevap ver"])
    return Plan(
        intent="incident_investigation",
        services=services,
        source="fallback",
        steps=[
            "Sistem genel durumunu ve ilgili servisleri kontrol et",
            "Sorunlu servislerin log, metrik ve deployment geçmişini incele",
            "Bağımlılıkları izleyerek kök nedeni bul",
            "İlgili runbook prosedürünü bul",
            "Gerekirse insan onaylı aksiyon öner ve özetle",
        ],
    )


def make_plan(model: BaseChatModel, message: str, history: str = "") -> Plan:
    try:
        structured = model.with_structured_output(Plan)
        plan = structured.invoke(PLANNER_PROMPT.format(message=message, history=history or "(yok)"))
        if not isinstance(plan, Plan):
            plan = Plan.model_validate(plan)
        plan.steps = [s for s in plan.steps if s.strip()][:5]
        if plan.intent != "out_of_scope" and not plan.steps:
            raise ValueError("Boş plan")
        plan.source = "llm"
        return plan
    except Exception as exc:
        logger.warning("Planlayıcı yapılandırılmış çıktı üretemedi (%s); yedek plan kullanılıyor.", exc)
        return fallback_plan(message)


# ---------- aksiyon çıkarımı (ajan aracı çağırmayı unuttuğunda) ----------
ActionName = Literal["restart_service", "rollback_deployment", "scale_service", "create_ticket"]


class ActionProposal(BaseModel):
    action: ActionName = Field(description="Cevapta İLK ve ana olarak önerilen aksiyon")
    service: str = Field(description="Aksiyonun uygulanacağı servis adı (ör. notification-service)")
    reason: str = Field(description="Cevaptaki kanıt ve runbook kaynağı, tek cümle")
    source: str = Field(default="llm")


EXTRACT_PROMPT = """Aşağıdaki olay müdahale cevabında önerilen ANA aksiyonu çıkar.
Koşullu ("tekrar ederse", "gerekirse") önerileri değil, ilk ve doğrudan önerilen aksiyonu seç.

Cevap:
{answer}"""

_ACTION_RE = re.compile(r"\b(restart_service|rollback_deployment|scale_service|create_ticket)\b")
_SERVICE_RE = re.compile(r"\b([a-z]+-(?:service|gateway|main))\b")


def extract_action(model: BaseChatModel, answer: str) -> ActionProposal | None:
    try:
        proposal = model.with_structured_output(ActionProposal).invoke(EXTRACT_PROMPT.format(answer=answer))
        if not isinstance(proposal, ActionProposal):
            proposal = ActionProposal.model_validate(proposal)
        if len(proposal.reason.strip()) < 10:
            proposal.reason = "Cevaptaki teşhis ve runbook önerisine dayanır."
        return proposal
    except Exception as exc:
        logger.warning("Aksiyon çıkarımı LLM ile yapılamadı (%s); metin kuralı deneniyor.", exc)
    action, service = _ACTION_RE.search(answer), _SERVICE_RE.search(answer)
    if not action or not service:
        return None
    return ActionProposal(action=action.group(1), service=service.group(1),
                          reason="Cevaptaki teşhis ve runbook önerisine dayanır.", source="rule")
