"""Testler gerçek LLM gerektirmez: veriler geçici klasöre yazılır, modeller sahte modelle değiştirilir."""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def isolated_runtime(tmp_path, monkeypatch):
    monkeypatch.setenv("RUNTIME_DIR", str(tmp_path / "runtime"))
    monkeypatch.setenv("REPORTS_DIR", str(tmp_path / "reports"))
    monkeypatch.setenv("VECTOR_DB_DIR", str(tmp_path / "vector_db"))
    monkeypatch.setenv("TOOL_FAILURE_RATE", "0")
    # Testlerde embedding/reranker modelleri indirilmez; hızlı anahtar kelime araması kullanılır.
    monkeypatch.setenv("RAG_BACKEND", "keyword")
    monkeypatch.setenv("LLM_PROVIDER", "ollama")

    from incident_assistant import agents, approval, config, memory, rag, repository

    caches = [config.get_settings, repository.get_repository, approval.get_action_store, rag.get_rag,
              memory.get_checkpointer, agents.get_supervisor, agents.get_diagnostics_agent,
              agents.get_runbook_agent]
    for cache in caches:
        cache.cache_clear()
    yield
    for cache in caches:
        cache.cache_clear()
