"""Uygulamanın ana akışı (orchestration).

    Kullanıcı mesajı
      -> Input Guard (deterministik)
      -> Planner (LLM, yapılandırılmış çıktı + yedek plan)
      -> Supervisor ajanı (uzman ajanlar, aksiyon önerisi, rapor; SQLite hafıza)
      -> Output Validation (düşünme etiketleri, uydurma aksiyon iddiası, boş cevap)
      -> Cevap + plan + çalışma izi + onay bekleyen aksiyonlar
"""

from __future__ import annotations

import re
import time
import uuid
from dataclasses import dataclass, field

from .agents import get_supervisor
from .approval import ACTION_TYPES, STATUS_APPROVED, STATUS_PENDING, ActionRequest, get_action_store
from .config import get_settings
from .guards import check_input
from .llm import build_chat_model, strip_reasoning
from .planner import Plan, extract_action, make_plan
from .resilience import ToolError
from .repository import get_repository
from .tracing import TraceEvent, current_thread, record, set_thread, start_trace

_EXECUTION_CLAIM_RE = re.compile(
    r"\b(yeniden başlattım|yeniden başlatıldı|geri aldım|geri alındı|rollback (yaptım|edildi)|ölçeklendirdim)\b",
    re.IGNORECASE,
)
_PENDING_SECTION_RE = re.compile(r"\**\s*onay(ınızı)? bekleyen aksiyonlar", re.IGNORECASE)
_ID_RE = re.compile(r"\b[A-Z]{2,5}-[A-Z0-9][A-Z0-9-]{2,}\b")
OUT_OF_SCOPE_MESSAGE = (
    "Ben bir olay müdahale asistanıyım; servis sorunlarını teşhis etmek, runbook önermek, "
    "onaylı aksiyon hazırlamak ve olay raporu yazmak için tasarlandım. Bu talep kapsamım dışında."
)


@dataclass
class AssistantResponse:
    answer: str
    thread_id: str
    plan: Plan | None = None
    trace: list[TraceEvent] = field(default_factory=list)
    pending_actions: list[ActionRequest] = field(default_factory=list)
    blocked_reason: str | None = None
    latency_s: float = 0.0

    @property
    def delegations(self) -> list[str]:
        return [e.name for e in self.trace if e.kind == "delegation"]

    @property
    def tools_called(self) -> list[str]:
        return [e.name for e in self.trace if e.kind == "tool"]

    @property
    def reports(self) -> list[str]:
        return [e.detail["report_path"] for e in self.trace if e.detail.get("report_path")]


def new_thread_id() -> str:
    return f"incident-{uuid.uuid4().hex[:8]}"


class IncidentAssistant:
    def __init__(self) -> None:
        self.settings = get_settings()
        self.supervisor = get_supervisor()
        self.planner_model = build_chat_model("supervisor")
        self.actions = get_action_store()

    def _config(self, thread_id: str) -> dict:
        return {"configurable": {"thread_id": thread_id}, "recursion_limit": self.settings.recursion_limit}

    def _history(self, thread_id: str, last_n: int = 4) -> str:
        try:
            messages = self.supervisor.get_state(self._config(thread_id)).values.get("messages", [])
        except Exception:
            return ""
        turns = [m for m in messages if m.type in ("human", "ai") and str(m.content).strip()]
        return "\n".join(f"{m.type}: {str(m.content)[:300]}" for m in turns[-last_n:])

    def handle(self, message: str, thread_id: str) -> AssistantResponse:
        started = time.perf_counter()
        trace = start_trace()
        set_thread(thread_id)

        # 1) Girdi koruması
        guard = check_input(message)
        record(TraceEvent(kind="guard", agent="guard", name="input_guard", ok=guard.allowed,
                          detail={"reason": guard.reason}))
        if not guard.allowed:
            return AssistantResponse(guard.message or "", thread_id, trace=trace, blocked_reason=guard.reason,
                                     latency_s=round(time.perf_counter() - started, 2))

        # 2) Planlama
        plan = make_plan(self.planner_model, guard.text, self._history(thread_id))
        record(TraceEvent(kind="plan", agent="planner", name=plan.intent,
                          detail={"steps": plan.steps, "services": plan.services, "source": plan.source}))
        if plan.intent == "out_of_scope":
            return AssistantResponse(OUT_OF_SCOPE_MESSAGE, thread_id, plan=plan, trace=trace,
                                     blocked_reason="OUT_OF_SCOPE",
                                     latency_s=round(time.perf_counter() - started, 2))

        # 3) Supervisor
        plan_text = "\n".join(f"{i}. {s}" for i, s in enumerate(plan.steps, 1)) or "-"
        content = f"{guard.text}\n\n[PLAN] (tür: {plan.intent})\n{plan_text}"
        focus = get_repository().find_services_in_text(guard.text)
        if focus:
            content += (f"\n\n[ODAK SERVİSLER] {', '.join(focus)}: kullanıcının sorduğu servis(ler) bunlar. "
                        "Teşhise buradan başla ve uzman ajana görevi bu servis adıyla ver.")
        pending_before = {a.action_id for a in self.actions.list(thread_id=thread_id)}
        try:
            result = self.supervisor.invoke({"messages": [("user", content)]}, config=self._config(thread_id))
            answer = str(result["messages"][-1].content)
        except Exception as exc:
            is_connection = isinstance(exc, (ConnectionError, OSError)) or "connect" in type(exc).__name__.lower()
            hint = ("Model sunucusunun (Ollama) çalıştığını kontrol edin." if is_connection
                    else "Uygulamayı yeniden başlatıp tekrar deneyin.")
            answer = f"Asistan şu anda cevap üretemedi. {hint}\n\nTeknik detay: {type(exc).__name__}: {exc}"
            record(TraceEvent(kind="validation", agent="supervisor", name="supervisor_error", ok=False,
                              detail={"error": str(exc)}))

        # 4) Çıktı doğrulama
        self._recover_missing_action(answer, plan, trace)
        answer = self._validate(answer, thread_id, pending_before)
        return AssistantResponse(
            answer=answer,
            thread_id=thread_id,
            plan=plan,
            trace=trace,
            pending_actions=self.actions.list(thread_id=thread_id, status=STATUS_PENDING),
            latency_s=round(time.perf_counter() - started, 2),
        )

    def _recover_missing_action(self, answer: str, plan: Plan, trace: list[TraceEvent]) -> None:
        """Küçük modeller bazen aksiyonu araçla oluşturmak yerine metin olarak yazar.

        Cevap bir aksiyon öneriyor ama bu turda propose_action çağrılmadıysa, önerilen ana
        aksiyon yapılandırılmış çıktı ile çıkarılır ve PENDING kayıt olarak açılır. Kayıt yine
        yalnızca insan onayıyla uygulanır; bu adım sadece öneriyi kaybetmemeyi sağlar.
        """
        if plan.intent not in ("incident_investigation", "follow_up"):
            return
        if any(e.kind == "tool" and e.name == "propose_action" and e.ok for e in trace):
            return
        if not any(name in answer for name in ACTION_TYPES):
            return

        proposal = extract_action(self.planner_model, answer)
        if proposal is None:
            return
        try:
            request = self.actions.propose(proposal.action, proposal.service,
                                           f"[Cevaptan çıkarıldı] {proposal.reason}", current_thread())
        except ToolError as exc:
            record(TraceEvent(kind="validation", agent="validator", name="action_recovery_failed", ok=False,
                              detail={"error": exc.code}))
            return
        record(TraceEvent(kind="validation", agent="validator", name="action_recovered",
                          detail={"action_id": request.action_id, "action": request.action,
                                  "service": request.service, "source": proposal.source}))

    def _validate(self, answer: str, thread_id: str, pending_before: set[str]) -> str:
        leaked = "</think>" in answer.lower()
        answer = strip_reasoning(answer)
        if leaked:
            record(TraceEvent(kind="validation", agent="validator", name="reasoning_removed"))
        if not answer:
            answer = "Model boş cevap döndü. Lütfen talebi daha açık yazarak tekrar deneyin."
            record(TraceEvent(kind="validation", agent="validator", name="empty_answer", ok=False))

        thread_actions = self.actions.list(thread_id=thread_id)
        approved = [a for a in thread_actions if a.status == STATUS_APPROVED]
        if _EXECUTION_CLAIM_RE.search(answer) and not approved:
            answer += ("\n\n> ⚠️ Not: Henüz onaylanmış ve uygulanmış bir aksiyon yok. "
                       "Önerilen aksiyonlar yalnızca onayınızdan sonra uygulanır.")
            record(TraceEvent(kind="validation", agent="validator", name="unverified_execution_claim", ok=False))

        # "Onay bekleyen aksiyonlar" bölümü modele bırakılmaz: model aksiyon aracını çağırmadan
        # uydurma ID yazabilir. Bölüm, aksiyon deposundaki gerçek kayıtlardan yeniden üretilir.
        match = _PENDING_SECTION_RE.search(answer)
        if match:
            section = answer[match.start():]
            fake_ids = {i for i in _ID_RE.findall(section)} - {a.action_id for a in thread_actions}
            if fake_ids:
                record(TraceEvent(kind="validation", agent="validator", name="fabricated_action_ids", ok=False,
                                  detail={"ids": sorted(fake_ids)}))
            answer = answer[:match.start()].rstrip()

        pending = [a for a in thread_actions if a.status == STATUS_PENDING]
        if pending:
            lines = "\n".join(f"- `{a.action_id}`: {a.action} → {a.service} (onayınızı bekliyor)" for a in pending)
        else:
            lines = "- Bu oturumda onay bekleyen aksiyon kaydı yok."
        return f"{answer}\n\n**Onay bekleyen aksiyonlar**\n{lines}"

    def approve(self, action_id: str) -> ActionRequest:
        return self.actions.approve(action_id)

    def reject(self, action_id: str) -> ActionRequest:
        return self.actions.reject(action_id)
