"""Komut satırı arayüzü.

Kullanım:
    python main.py

Komutlar:
    /onayla ACT-XXXX   aksiyonu onaylar ve uygular
    /reddet ACT-XXXX   aksiyonu reddeder
    /bekleyen          onay bekleyen aksiyonları listeler
    /yeni              yeni olay oturumu başlatır
    /cikis             çıkar
"""

from __future__ import annotations

import logging

from incident_assistant.assistant import IncidentAssistant, new_thread_id
from incident_assistant.resilience import ToolError


def print_trace(response) -> None:
    if response.plan:
        print(f"\n[PLAN] {response.plan.intent} ({response.plan.source})")
        for i, step in enumerate(response.plan.steps, 1):
            print(f"   {i}. {step}")
    for event in response.trace:
        if event.kind == "delegation":
            print(f"[DELEGASYON] {event.name} ({event.duration_ms} ms) {'✓' if event.ok else '✗'}")
        elif event.kind == "tool":
            status = "✓" if event.ok else f"✗ {event.detail.get('error')}"
            print(f"   [ARAÇ] {event.agent} -> {event.name} {status}")


def main() -> None:
    logging.basicConfig(level=logging.WARNING)
    assistant = IncidentAssistant()
    thread_id = new_thread_id()
    print("Olay Müdahale Asistanı | oturum:", thread_id)
    print("Komutlar: /onayla ID, /reddet ID, /bekleyen, /yeni, /cikis\n")

    while True:
        try:
            text = input("Siz: ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not text:
            continue
        command, _, arg = text.partition(" ")
        try:
            if command in ("/cikis", "/exit"):
                break
            if command == "/yeni":
                thread_id = new_thread_id()
                print("Yeni oturum:", thread_id)
                continue
            if command == "/bekleyen":
                pending = assistant.actions.list(thread_id=thread_id, status="PENDING")
                for a in pending:
                    print(f"  {a.action_id}: {a.action} -> {a.service} | {a.reason}")
                print("  (yok)" if not pending else "")
                continue
            if command == "/onayla":
                print("✓", assistant.approve(arg.strip()).result)
                continue
            if command == "/reddet":
                print("✗", assistant.reject(arg.strip()).result)
                continue
        except ToolError as exc:
            print("Hata:", exc.message)
            continue

        response = assistant.handle(text, thread_id)
        print_trace(response)
        print(f"\nAsistan ({response.latency_s} sn):\n{response.answer}\n")
        for path in response.reports:
            print(f"[RAPOR] {path}")


if __name__ == "__main__":
    main()
