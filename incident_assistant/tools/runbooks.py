"""Runbook arama aracı (RAG)."""

from __future__ import annotations

from typing import Any

from langchain_core.tools import tool

from ..rag import get_rag
from ..resilience import ToolError, resilient_tool


@tool
@resilient_tool
def search_runbooks(query: str) -> dict[str, Any]:
    """Şirketin runbook ve olay politikası dokümanlarında arama yapar.
    Sorguya belirtileri ve hata mesajlarını yaz (ör. 'connection pool exhausted DB_TIMEOUT').
    Sonuçlar kaynak dosya ve bölüm bilgisiyle döner."""
    if not query or len(query.strip()) < 3:
        raise ToolError("INVALID_ARGUMENT", "Arama sorgusu en az 3 karakter olmalı.")
    rag = get_rag()
    hits = rag.search(query)
    if not hits:
        return {
            "ok": True,
            "found": False,
            "message": "Bu konuda runbook bulunamadı. Prosedür uydurma; insan uzmana yönlendir.",
        }
    return {"ok": True, "found": True, "retriever": rag.mode, "results": [h.as_dict() for h in hits]}
