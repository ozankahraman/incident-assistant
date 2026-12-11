"""Çalışma izi (execution trace).

Uzman ajanlar Supervisor'ın içinde araç olarak çalıştığı için onların araç çağrıları
Supervisor'ın mesaj akışında görünmez. Her araç çağrısı buraya bir olay olarak yazılır;
arayüz ve değerlendirme modülü hangi ajanın hangi aracı çağırdığını buradan okur.
"""

from __future__ import annotations

import time
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any

_current_trace: ContextVar[list["TraceEvent"] | None] = ContextVar("current_trace", default=None)
_current_agent: ContextVar[str] = ContextVar("current_agent", default="supervisor")


@dataclass
class TraceEvent:
    kind: str  # "delegation" | "tool" | "guard" | "plan" | "validation"
    agent: str
    name: str
    ok: bool = True
    detail: dict[str, Any] = field(default_factory=dict)
    duration_ms: int = 0
    timestamp: float = field(default_factory=time.time)


def start_trace() -> list[TraceEvent]:
    events: list[TraceEvent] = []
    _current_trace.set(events)
    _current_agent.set("supervisor")
    return events


def record(event: TraceEvent) -> None:
    events = _current_trace.get()
    if events is not None:
        events.append(event)


def current_agent() -> str:
    return _current_agent.get()


class agent_scope:
    """`with agent_scope("diagnostics"):` bloğu içindeki araç çağrıları o ajana yazılır."""

    def __init__(self, agent: str) -> None:
        self.agent = agent
        self._token = None

    def __enter__(self) -> "agent_scope":
        self._token = _current_agent.set(self.agent)
        return self

    def __exit__(self, *exc: object) -> None:
        if self._token is not None:
            _current_agent.reset(self._token)


# Aktif olay oturumu (konuşma) kimliği: önerilen aksiyonlar ve raporlar bu kimlikle ilişkilendirilir.
_current_thread: ContextVar[str] = ContextVar("current_thread", default="default")


def set_thread(thread_id: str) -> None:
    _current_thread.set(thread_id)


def current_thread() -> str:
    return _current_thread.get()
