"""Senaryo tabanlı sahte sohbet modeli.

Gerçek LLM olmadan ajan orkestrasyonunu (araç çağrısı, delegasyon, hafıza, onay akışı)
uçtan uca test etmeyi sağlar. Hangi ajanın konuştuğu sistem mesajından anlaşılır.
"""

from __future__ import annotations

import itertools
from typing import Any, Callable

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult

_ids = itertools.count()


def call(name: str, **args: Any) -> AIMessage:
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": f"call_{next(_ids)}"}])


Script = Callable[[str, list[BaseMessage]], AIMessage]


class ScriptedChatModel(BaseChatModel):
    script: Script

    @property
    def _llm_type(self) -> str:
        return "scripted-fake"

    def bind_tools(self, tools: Any, **kwargs: Any) -> "ScriptedChatModel":
        return self

    def with_structured_output(self, schema: Any, **kwargs: Any):
        raise NotImplementedError("Sahte model yapılandırılmış çıktı desteklemiyor (yedek plan test edilir).")

    def _generate(self, messages: list[BaseMessage], stop=None, run_manager=None, **kwargs: Any) -> ChatResult:
        system = str(messages[0].content) if messages and messages[0].type == "system" else ""
        if "Supervisor" in system:
            role = "supervisor"
        elif "teşhis" in system:
            role = "diagnostics"
        else:
            role = "runbook"
        # Yalnızca son kullanıcı mesajından sonraki adımlar dikkate alınır (hafızadaki eski turlar hariç)
        last_human = max(i for i, m in enumerate(messages) if m.type == "human")
        return ChatResult(generations=[ChatGeneration(message=self.script(role, messages[last_human:]))])


def tool_results(messages: list[BaseMessage]) -> list[ToolMessage]:
    return [m for m in messages if isinstance(m, ToolMessage)]


def incident_script(role: str, messages: list[BaseMessage]) -> AIMessage:
    """notification-service DOWN senaryosu: teşhis -> runbook -> aksiyon önerisi -> rapor -> cevap."""
    done = [m.name for m in tool_results(messages)]
    if role == "diagnostics":
        if "get_system_overview" not in done:
            return call("get_system_overview")
        if "read_logs" not in done:
            return call("read_logs", service="bildirim", min_level="ERROR")
        return AIMessage(content="Bulgular: notification-service DOWN, OutOfMemoryError ve OOMKilled logları var.")
    if role == "runbook":
        if "search_runbooks" not in done:
            return call("search_runbooks", query="OutOfMemoryError OOMKilled CrashLoopBackOff")
        return AIMessage(content="oom-memory.md / Müdahale: servisi yeniden başlat (insan onayı gerekir).")
    # supervisor
    if "ask_diagnostics_agent" not in done:
        return call("ask_diagnostics_agent", task="Hangi servis sorunlu? Logları incele.")
    if "ask_runbook_agent" not in done:
        return call("ask_runbook_agent", task="OOMKilled için ne yapılmalı?")
    if "propose_action" not in done:
        return call("propose_action", action="restart_service", service="notification-service",
                    reason="OOMKilled logları ve oom-memory.md Müdahale bölümü")
    if "write_incident_report" not in done:
        return call("write_incident_report", title="Bildirim servisi OOM", summary="notification-service DOWN",
                    root_cause="Bellek taşması", affected_services=["notification-service"],
                    timeline=["14:04 - OOMKilled"], recommendations=["Bellek limitini artır"])
    return AIMessage(content="**Durum özeti** notification-service DOWN. Yeniden başlatmayı onayınıza sundum.")
