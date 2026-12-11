"""Streamlit web arayüzü.

Çalıştırma:  streamlit run app.py
"""

from __future__ import annotations

import json

import pandas as pd
import streamlit as st

from incident_assistant.approval import get_action_store
from incident_assistant.assistant import IncidentAssistant, new_thread_id
from incident_assistant.config import get_settings
from incident_assistant.repository import get_repository
from incident_assistant.resilience import ToolError

st.set_page_config(page_title="Olay Müdahale Asistanı", page_icon="🚨", layout="wide")

STATUS_ICON = {"OPERATIONAL": "🟢", "DEGRADED": "🟠", "DOWN": "🔴"}
EXAMPLES = [
    "API gateway'de hata oranı arttı, kök nedeni bul ve ne yapmamız gerektiğini söyle.",
    "Sipariş servisinde 13:50'den beri 500 hataları alıyoruz.",
    "Bildirimler gitmiyor, ne oldu?",
    "Sistemin genel durumu nedir?",
    "Bu olay için rapor yaz.",
]


@st.cache_resource(show_spinner="Ajanlar hazırlanıyor...")
def get_assistant() -> IncidentAssistant:
    return IncidentAssistant()


def init_state() -> None:
    st.session_state.setdefault("thread_id", new_thread_id())
    st.session_state.setdefault("history", [])  # [{"role", "content", "response"}]


def render_trace(response) -> None:
    with st.expander("🧭 Plan ve çalışma izi", expanded=False):
        if response.plan:
            st.markdown(f"**Talep türü:** `{response.plan.intent}`  ·  **Plan kaynağı:** `{response.plan.source}`")
            for i, step in enumerate(response.plan.steps, 1):
                st.markdown(f"{i}. {step}")
        rows = []
        for e in response.trace:
            if e.kind in ("delegation", "tool", "guard", "validation"):
                rows.append({
                    "Tür": e.kind,
                    "Ajan": e.agent,
                    "Adım": e.name,
                    "Sonuç": "✓" if e.ok else f"✗ {e.detail.get('error') or e.detail.get('reason') or ''}",
                    "Süre (ms)": e.duration_ms,
                })
        if rows:
            st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
        st.caption(f"Toplam süre: {response.latency_s} sn")


def sidebar() -> None:
    with st.sidebar:
        st.header("🚨 Olay Müdahale")
        st.caption(f"Oturum: `{st.session_state.thread_id}`")
        col1, col2 = st.columns(2)
        if col1.button("Yeni oturum", width="stretch"):
            st.session_state.thread_id = new_thread_id()
            st.session_state.history = []
            st.rerun()
        if col2.button("Demoyu sıfırla", width="stretch"):
            from scripts.reset_demo import main as reset

            reset()
            st.session_state.thread_id = new_thread_id()
            st.session_state.history = []
            st.rerun()

        st.subheader("Sistem durumu")
        repo = get_repository()
        for name in repo.service_names:
            info = repo.service(name)
            critical = " · kritik" if info["critical"] else ""
            st.markdown(f"{STATUS_ICON.get(info['status'], '⚪')} **{name}**  \n"
                        f"<small>{info['status']}{critical}</small>", unsafe_allow_html=True)
        st.caption(f"Simülasyon saati: {repo.now:%Y-%m-%d %H:%M}")

        st.subheader("Örnek senaryolar")
        for example in EXAMPLES:
            if st.button(example, width="stretch"):
                st.session_state.pending_prompt = example
                st.rerun()


def chat_tab(assistant: IncidentAssistant) -> None:
    for item in st.session_state.history:
        with st.chat_message(item["role"]):
            st.markdown(item["content"])
            if item.get("response") is not None:
                render_trace(item["response"])

    prompt = st.chat_input("Sorunu anlatın (ör. ödeme servisi yavaş)...")
    prompt = prompt or st.session_state.pop("pending_prompt", None)
    if not prompt:
        return

    st.session_state.history.append({"role": "user", "content": prompt})
    with st.chat_message("user"):
        st.markdown(prompt)
    with st.chat_message("assistant"):
        with st.spinner("Ajanlar inceliyor: planlama → teşhis → runbook → aksiyon..."):
            response = assistant.handle(prompt, st.session_state.thread_id)
        st.markdown(response.answer)
        render_trace(response)
    st.session_state.history.append({"role": "assistant", "content": response.answer, "response": response})
    if response.pending_actions or response.reports:
        st.rerun()


def approvals_tab(assistant: IncidentAssistant) -> None:
    store = get_action_store()
    pending = store.list(status="PENDING")
    if not pending:
        st.info("Onay bekleyen aksiyon yok.")
    for action in pending:
        with st.container(border=True):
            st.markdown(f"**{action.action_id}** · `{action.action}` → **{action.service}**")
            st.markdown(f"Gerekçe: {action.reason}")
            st.caption(f"Oturum: {action.thread_id} · {action.created_at}")
            c1, c2, _ = st.columns([1, 1, 4])
            try:
                if c1.button("✅ Onayla", key=f"ok-{action.action_id}"):
                    st.success(assistant.approve(action.action_id).result)
                    st.rerun()
                if c2.button("❌ Reddet", key=f"no-{action.action_id}"):
                    assistant.reject(action.action_id)
                    st.rerun()
            except ToolError as exc:
                st.error(exc.message)

    decided = [a for a in store.list() if a.status != "PENDING"]
    if decided:
        st.subheader("Karara bağlananlar")
        st.dataframe(pd.DataFrame([{
            "ID": a.action_id, "Aksiyon": a.action, "Servis": a.service,
            "Durum": a.status, "Sonuç": a.result, "Zaman": a.decided_at,
        } for a in decided]), hide_index=True, width="stretch")


def reports_tab() -> None:
    reports = sorted(get_settings().reports_dir.glob("INC-*.md"), reverse=True)
    if not reports:
        st.info("Henüz rapor yok. Asistana 'rapor yaz' diyebilirsiniz.")
        return
    choice = st.selectbox("Rapor", reports, format_func=lambda p: p.stem)
    content = choice.read_text(encoding="utf-8")
    st.download_button("Markdown indir", content, file_name=choice.name)
    st.markdown(content)


def audit_tab() -> None:
    path = get_action_store().audit_path
    if not path.exists():
        st.info("Denetim kaydı boş.")
        return
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    st.dataframe(pd.DataFrame(rows)[["time", "event", "action_id", "action", "service", "status", "result"]],
                 hide_index=True, width="stretch")


def main() -> None:
    init_state()
    sidebar()
    st.title("🚨 Olay Müdahale Asistanı")
    st.caption("Planlayıcı + Supervisor + Teşhis ve Runbook ajanları · RAG · insan onaylı aksiyonlar")

    try:
        assistant = get_assistant()
    except Exception as exc:
        st.error(f"Asistan başlatılamadı: {exc}")
        st.stop()

    pending_count = len(get_action_store().list(status="PENDING"))
    tabs = st.tabs(["💬 Asistan", f"✅ Onay bekleyenler ({pending_count})", "📄 Olay raporları", "🧾 Denetim kaydı"])
    with tabs[0]:
        chat_tab(assistant)
    with tabs[1]:
        approvals_tab(assistant)
    with tabs[2]:
        reports_tab()
    with tabs[3]:
        audit_tab()


main()
