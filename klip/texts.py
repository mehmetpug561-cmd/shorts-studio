"""Kanca ve kapanış metinleri: ikisi de hiçbir zaman boş kalmaz."""
from __future__ import annotations

FALLBACK_HOOK = "BUNU GÖRMEDİN"
FALLBACK_CLOSING = "SEN NE DÜŞÜNÜYORSUN?"


def ensure_hook(text: str | None) -> str:
    """Kanca boşsa sabit yedeği döndür."""
    return (text or "").strip() or FALLBACK_HOOK


def ensure_closing(text: str | None) -> str:
    """Kapanış boşsa sabit yedeği döndür."""
    return (text or "").strip() or FALLBACK_CLOSING
