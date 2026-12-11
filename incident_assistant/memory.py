"""Konuşma hafızası.

Supervisor'ın konuşma geçmişi LangGraph checkpointer ile `thread_id` bazında saklanır.
Eğitimdeki InMemorySaver'dan farklı olarak SqliteSaver kullanılır: uygulama kapanıp
açılsa da aynı olay oturumuna devam edilebilir.
"""

from __future__ import annotations

import sqlite3
from functools import lru_cache

from langgraph.checkpoint.memory import InMemorySaver

from .config import get_settings


@lru_cache(maxsize=1)
def get_checkpointer():
    try:
        from langgraph.checkpoint.sqlite import SqliteSaver

        conn = sqlite3.connect(get_settings().memory_db_path, check_same_thread=False)
        return SqliteSaver(conn)
    except ImportError:  # paket kurulu değilse süreç içi hafızaya düş
        return InMemorySaver()
