"""LLM fabrikası: sağlayıcı seçimi tek bir yerde yapılır."""

from __future__ import annotations

import re

from langchain_core.language_models import BaseChatModel

from .config import get_settings


def build_chat_model(role: str = "worker") -> BaseChatModel:
    """Rol için sohbet modelini döner.

    role: "supervisor" (planlama ve yönlendirme) veya "worker" (uzman ajanlar).
    Varsayılan sağlayıcı lokal Ollama'dır; `.env` içinde LLM_PROVIDER=openai seçilirse
    OpenAI kullanılır ve anahtar yine `.env` dosyasından okunur.
    """
    settings = get_settings()

    if settings.llm_provider == "openai":
        from langchain_openai import ChatOpenAI  # isteğe bağlı bağımlılık

        return ChatOpenAI(
            model=settings.openai_model,
            api_key=settings.openai_api_key,
            temperature=settings.llm_temperature,
            max_tokens=settings.llm_max_tokens,
        )

    from langchain_ollama import ChatOllama

    model_name = settings.supervisor_model if role == "supervisor" else settings.worker_model
    return ChatOllama(
        model=model_name,
        base_url=settings.ollama_base_url,
        temperature=settings.llm_temperature,
        num_predict=settings.llm_max_tokens,
        reasoning=False,
    )


_THINK_BLOCK = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)


def strip_reasoning(text: str) -> str:
    """Modelin düşünce (reasoning) metnini cevaptan temizler.

    Bazı Qwen3 sürümleri düşünceyi <think>...</think> arasına yazar, bazıları ise açılış
    etiketi olmadan yalnızca kapanış etiketi (</think>) üretir. İki durumda da yalnızca
    son </think> etiketinden sonraki kısım gerçek cevaptır.
    """
    text = _THINK_BLOCK.sub("", text or "")
    lower = text.lower()
    if "</think>" in lower:
        text = text[lower.rfind("</think>") + len("</think>"):]
    return text.strip()
