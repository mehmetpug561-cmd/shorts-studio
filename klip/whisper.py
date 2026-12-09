"""Whisper transkripti: varsa kullanılır, yoksa hat altyazısız devam eder."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass
class Word:
    text: str
    start: float
    end: float


def available() -> bool:
    try:
        import faster_whisper  # noqa: F401
        return True
    except Exception:  # noqa: BLE001
        return False


def transcribe(path: Path, progress=None) -> list[Word] | None:
    """Kelime zamanlamalı transkript. Paket yoksa None döner."""
    try:
        from faster_whisper import WhisperModel
    except Exception:  # noqa: BLE001
        return None
    if progress:
        progress(0, "Konuşma metni çıkarılıyor (Whisper)...")
    model = WhisperModel("small", device="cpu", compute_type="int8")
    segments, _info = model.transcribe(str(path), language="tr", word_timestamps=True)
    words: list[Word] = []
    for segment in segments:
        for word in getattr(segment, "words", []) or []:
            text = (word.word or "").strip()
            if text:
                words.append(Word(text, float(word.start), float(word.end)))
    return words or None
