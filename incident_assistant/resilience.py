"""Araç hatalarının yönetimi.

Her araç `resilient_tool` ile sarılır. Böylece:
- Geçici hatalar (zaman aşımı, bağlantı) sınırlı sayıda yeniden denenir (exponential backoff).
- Kalıcı hatalar istisna fırlatmak yerine yapılandırılmış bir hata sözlüğü olarak ajana döner.
  Ajan bu hatayı okuyup plan değiştirebilir (ör. başka bir kaynağa bakmak).
- Her çağrı süre ve sonuç bilgisiyle trace'e yazılır.
"""

from __future__ import annotations

import functools
import random
import time
from typing import Any, Callable

from .config import get_settings
from .tracing import TraceEvent, current_agent, record


class ToolError(Exception):
    """Kalıcı, yeniden denenmeyecek araç hatası (geçersiz girdi, bulunamayan kayıt...)."""

    def __init__(self, code: str, message: str, **details: Any) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details


class TransientToolError(Exception):
    """Geçici hata; yeniden denemeye değer (zaman aşımı, kaynak meşgul...)."""


def error_result(code: str, message: str, **details: Any) -> dict[str, Any]:
    return {"ok": False, "error": code, "message": message, **details}


def maybe_inject_failure(source: str) -> None:
    """Demo ve test için: TOOL_FAILURE_RATE > 0 ise rastgele geçici hata üretir."""
    rate = get_settings().tool_failure_rate
    if rate > 0 and random.random() < rate:
        raise TransientToolError(f"{source} zaman aşımına uğradı (simülasyon)")


def resilient_tool(func: Callable[..., dict[str, Any]]) -> Callable[..., dict[str, Any]]:
    @functools.wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> dict[str, Any]:
        retries = get_settings().tool_max_retries
        started = time.perf_counter()
        attempt = 0
        result: dict[str, Any]

        while True:
            attempt += 1
            try:
                result = func(*args, **kwargs)
                break
            except TransientToolError as exc:
                if attempt > retries:
                    result = error_result(
                        "TOOL_UNAVAILABLE",
                        f"{exc}. {attempt} deneme sonrası başarısız. Bu veriye şu an ulaşılamıyor, "
                        "diğer kaynaklarla devam et ve raporda belirt.",
                    )
                    break
                time.sleep(min(0.2 * 2 ** (attempt - 1), 2.0))
            except ToolError as exc:
                result = error_result(exc.code, exc.message, **exc.details)
                break
            except Exception as exc:  # beklenmeyen hata: ajanı çökertme
                result = error_result("INTERNAL_ERROR", f"Beklenmeyen hata: {type(exc).__name__}: {exc}")
                break

        record(
            TraceEvent(
                kind="tool",
                agent=current_agent(),
                name=func.__name__,
                ok=bool(result.get("ok", True)),
                detail={
                    "args": kwargs or list(args),
                    "attempts": attempt,
                    "error": result.get("error"),
                    "message": result.get("message"),
                    "report_path": result.get("path"),
                },
                duration_ms=int((time.perf_counter() - started) * 1000),
            )
        )
        return result

    return wrapper
