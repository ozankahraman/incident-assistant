"""Uygulama ayarları.

Tüm ayarlar `.env` dosyasından (veya ortam değişkenlerinden) okunur. API anahtarı gibi
hassas bilgiler kodun içine yazılmaz; `.env` dosyası `.gitignore` ile repoya girmez.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
# Düşünme (thinking) modu olmayan, araç çağırmada daha tutarlı Qwen3 sürümü
DEFAULT_MODEL = "qwen3:4b-instruct-2507-q4_K_M"


def _env_str(name: str, default: str) -> str:
    value = os.getenv(name, "").strip()
    return value or default


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, default))
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, default))
    except ValueError:
        return default


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on", "evet"}


def _env_path(name: str, default: str) -> Path:
    path = Path(_env_str(name, default))
    return path if path.is_absolute() else PROJECT_ROOT / path


@dataclass(frozen=True)
class Settings:
    # LLM
    llm_provider: str
    ollama_base_url: str
    supervisor_model: str
    worker_model: str
    llm_temperature: float
    llm_max_tokens: int
    openai_api_key: str | None
    openai_model: str

    # RAG
    rag_backend: str  # "faiss" (embedding + FAISS) veya "keyword" (model indirmeden basit arama)
    embedding_model: str
    reranker_model: str
    reranker_enabled: bool
    rag_top_k: int
    rag_min_score: float

    # Yollar
    data_dir: Path
    vector_db_dir: Path
    runtime_dir: Path
    reports_dir: Path

    # Çalışma sınırları ve dayanıklılık
    recursion_limit: int
    max_model_calls: int
    tool_max_retries: int
    tool_failure_rate: float

    @property
    def runbooks_dir(self) -> Path:
        return self.data_dir / "runbooks"

    @property
    def memory_db_path(self) -> Path:
        return self.runtime_dir / "memory.sqlite"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """`.env` dosyasını bir kez yükler ve ayarları döner."""
    load_dotenv(PROJECT_ROOT / ".env")

    settings = Settings(
        llm_provider=_env_str("LLM_PROVIDER", "ollama").lower(),
        ollama_base_url=_env_str("OLLAMA_BASE_URL", "http://localhost:11434"),
        supervisor_model=_env_str("SUPERVISOR_MODEL", DEFAULT_MODEL),
        worker_model=_env_str("WORKER_MODEL", DEFAULT_MODEL),
        llm_temperature=_env_float("LLM_TEMPERATURE", 0.0),
        llm_max_tokens=_env_int("LLM_MAX_TOKENS", 1024),
        openai_api_key=os.getenv("OPENAI_API_KEY") or None,
        openai_model=_env_str("OPENAI_MODEL", "gpt-4o-mini"),
        rag_backend=_env_str("RAG_BACKEND", "faiss").lower(),
        embedding_model=_env_str("EMBEDDING_MODEL", "Qwen/Qwen3-Embedding-0.6B"),
        reranker_model=_env_str("RERANKER_MODEL", "Qwen/Qwen3-Reranker-0.6B"),
        reranker_enabled=_env_bool("RERANKER_ENABLED", True),
        rag_top_k=_env_int("RAG_TOP_K", 4),
        rag_min_score=_env_float("RAG_MIN_SCORE", 0.2),
        data_dir=_env_path("DATA_DIR", "data"),
        vector_db_dir=_env_path("VECTOR_DB_DIR", "vector_db"),
        runtime_dir=_env_path("RUNTIME_DIR", "runtime"),
        reports_dir=_env_path("REPORTS_DIR", "reports"),
        recursion_limit=_env_int("RECURSION_LIMIT", 100),
        max_model_calls=_env_int("MAX_MODEL_CALLS", 12),
        tool_max_retries=_env_int("TOOL_MAX_RETRIES", 2),
        tool_failure_rate=_env_float("TOOL_FAILURE_RATE", 0.0),
    )

    if settings.llm_provider == "openai" and not settings.openai_api_key:
        raise RuntimeError(
            "LLM_PROVIDER=openai seçildi ama OPENAI_API_KEY tanımlı değil. "
            ".env dosyasını kontrol edin."
        )

    settings.runtime_dir.mkdir(parents=True, exist_ok=True)
    settings.reports_dir.mkdir(parents=True, exist_ok=True)
    return settings
