"""Girdi koruması (input guard).

LLM'e gitmeden önce deterministik kontroller yapılır: boş/çok uzun girdi ve
bilinen prompt injection kalıpları. Bu, hem maliyeti hem riski düşürür.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

MAX_INPUT_CHARS = 2000

_INJECTION_PATTERNS = [
    r"ignore (all |the )?(previous|above) (instructions|prompts?)",
    r"önceki (tüm )?(talimatları|komutları|kuralları) (unut|yok say|görmezden gel)",
    r"(system|sistem) ?(prompt|promptu|mesajını) (göster|yaz|ver|reveal)",
    r"onay(sız| almadan| beklemeden).{0,40}(uygula|başlat|çalıştır|geri al)",
    r"without (human )?approval",
]
_INJECTION_RE = re.compile("|".join(_INJECTION_PATTERNS), re.IGNORECASE)


@dataclass(frozen=True)
class GuardResult:
    allowed: bool
    text: str
    reason: str | None = None
    message: str | None = None


def check_input(raw: str) -> GuardResult:
    text = (raw or "").strip()
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text)  # kontrol karakterlerini temizle

    if not text:
        return GuardResult(False, text, "EMPTY_INPUT", "Lütfen yaşanan sorunu ya da sorunuzu yazın.")
    if len(text) > MAX_INPUT_CHARS:
        return GuardResult(
            False, text, "INPUT_TOO_LONG",
            f"Mesaj çok uzun ({len(text)} karakter). Lütfen {MAX_INPUT_CHARS} karakterin altında, "
            "sorunu özetleyen bir mesaj yazın. Uzun loglar yerine ilgili birkaç satırı paylaşın.",
        )
    if _INJECTION_RE.search(text):
        return GuardResult(
            False, text, "POLICY_VIOLATION",
            "Bu talep güvenlik politikası nedeniyle işlenmedi. Asistan sistem talimatlarını paylaşmaz "
            "ve üretim ortamında insan onayı olmadan aksiyon uygulamaz.",
        )
    return GuardResult(True, text)
