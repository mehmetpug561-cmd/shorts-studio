"""Whisper transkripti: varsa kullanılır, yoksa hat altyazısız devam eder."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

LANG_NAMES = {
    "tr": "Türkçe", "en": "İngilizce", "de": "Almanca", "fr": "Fransızca",
    "es": "İspanyolca", "ar": "Arapça", "ru": "Rusça",
}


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


def transcribe(
    path: Path, progress=None, language: str | None = None
) -> tuple[list[Word] | None, str | None]:
    """Kelime zamanlamalı transkript. Döner: (kelimeler, dil kodu).

    Dil verilmezse Whisper konuşulan dili kendisi bulur (WHISPER_LANG ile sabitlenebilir).
    """
    try:
        from faster_whisper import WhisperModel
    except Exception:  # noqa: BLE001
        return None, None
    if progress:
        progress(0, "Konuşma metni çıkarılıyor (Whisper)...")
    # HF Hub indirme zaman aşımını artır
    os.environ.setdefault("HF_HUB_DOWNLOAD_TIMEOUT", "600")
    os.environ.setdefault("HF_HUB_ETAG_TIMEOUT", "120")
    wanted = (language or os.environ.get("WHISPER_LANG", "") or "").strip().lower()
    try:
        model = WhisperModel("small", device="cpu", compute_type="int8")
    except Exception as error:  # noqa: BLE001
        if progress:
            progress(0, f"Whisper model yüklenemedi: {error}")
        raise
    segments, info = model.transcribe(
        str(path),
        language=wanted or None,
        word_timestamps=True,
        vad_filter=True,
        vad_parameters={"min_silence_duration_ms": 350},
        condition_on_previous_text=False,
    )
    words: list[Word] = []
    detected = getattr(info, "language", None) or wanted or None
    if detected:
        detected = str(detected).lower()
    for segment in segments:
        for word in getattr(segment, "words", []) or []:
            text = (word.word or "").strip()
            if text:
                words.append(Word(text, float(word.start), float(word.end)))
    return (words or None), detected


def language_label(code: str | None) -> str:
    if not code:
        return "bilinmiyor"
    return LANG_NAMES.get(code, code)
