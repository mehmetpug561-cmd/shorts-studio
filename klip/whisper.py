"""Whisper transkripti: varsa kullanılır, yoksa hat altyazısız devam eder."""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from . import config

LANG_NAMES = {
    "tr": "Türkçe", "en": "İngilizce", "de": "Almanca", "fr": "Fransızca",
    "es": "İspanyolca", "ar": "Arapça", "ru": "Rusça",
}


@dataclass
class Word:
    text: str
    start: float
    end: float


def _word_key(text: str) -> str:
    """Karşılaştırma için noktalama ve büyük/küçük harf farkını siler."""
    return "".join(ch for ch in (text or "").casefold() if ch.isalnum())


def dedupe_words(words: list[Word]) -> list[Word]:
    """Aynı anda söylenen aynı kelimenin kopyalarını atar.

    Aynı ses iki kez transkripsiyonlanırsa (çakışan bölge, bölge sınırı)
    kelime listesinde aynı kelime iki kez yer alır. Zamanı kesişen ve metni
    aynı olan kopyalar tekilleştirilir; gerçek tekrarlar ("bu bu") korunur.
    """
    ordered = sorted(words, key=lambda item: (item.start, item.end))
    kept: list[Word] = []
    for word in ordered:
        key = _word_key(word.text)
        if not key:
            continue
        duplicate = False
        for previous in reversed(kept[-8:]):
            if word.start - previous.start > 0.6:
                break
            if _word_key(previous.text) != key:
                continue
            overlap = min(previous.end, word.end) - max(previous.start, word.start)
            if overlap > 0.02 or abs(previous.start - word.start) <= 0.08:
                duplicate = True
                break
        if not duplicate:
            kept.append(word)
    return kept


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
    words = dedupe_words(words)
    return (words or None), detected


def transcribe_regions(
    path: Path,
    regions: list[tuple[float, float]],
    progress=None,
    language: str | None = None,
) -> tuple[list[Word] | None, str | None]:
    """Uzun videonun yalnız seçili bölgelerini yazıya çevirir.

    Zamanlar videonun başına göre mutlak saniyedir.
    """
    try:
        from faster_whisper import WhisperModel
    except Exception:  # noqa: BLE001
        return None, None
    os.environ.setdefault("HF_HUB_DOWNLOAD_TIMEOUT", "600")
    os.environ.setdefault("HF_HUB_ETAG_TIMEOUT", "120")
    wanted = (language or os.environ.get("WHISPER_LANG", "") or "").strip().lower()
    try:
        model = WhisperModel("small", device="cpu", compute_type="int8")
    except Exception as error:  # noqa: BLE001
        if progress:
            progress(0, f"Whisper model yüklenemedi: {error}")
        raise
    words: list[Word] = []
    detected: str | None = None
    total = sum(max(0.0, b - a) for a, b in regions) or 1.0
    done = 0.0
    temp = Path(tempfile.mkdtemp(prefix="klip-whisper-"))
    try:
        for slot, (first_at, last_at) in enumerate(regions, start=1):
            span = max(0.5, float(last_at) - float(first_at))
            audio_path = temp / f"part_{slot:02d}.wav"
            subprocess.run(
                [config.ffmpeg(), "-y", "-v", "error",
                 "-ss", f"{float(first_at):.3f}", "-t", f"{span:.3f}",
                 "-i", str(path), "-vn", "-ac", "1", "-ar", "16000", str(audio_path)],
                capture_output=True, text=True, check=True,
            )
            if progress:
                progress(
                    min(0.97, done / total),
                    f"Konuşma metni çıkarılıyor (Whisper {slot}/{len(regions)})...",
                )
            segments, info = model.transcribe(
                str(audio_path),
                language=wanted or None,
                word_timestamps=True,
                vad_filter=True,
                vad_parameters={"min_silence_duration_ms": 350},
                condition_on_previous_text=False,
            )
            found = getattr(info, "language", None) or wanted or None
            if found and not detected:
                detected = str(found).lower()
                if not wanted:
                    wanted = detected
            for segment in segments:
                for word in getattr(segment, "words", []) or []:
                    text = (word.word or "").strip()
                    if text:
                        words.append(Word(text, float(first_at) + float(word.start), float(first_at) + float(word.end)))
            audio_path.unlink(missing_ok=True)
            done += span
    finally:
        shutil.rmtree(temp, ignore_errors=True)
    words = dedupe_words(words)
    if progress:
        progress(1.0, "Konuşma metni hazır.")
    return (words or None), detected


def language_label(code: str | None) -> str:
    if not code:
        return "bilinmiyor"
    return LANG_NAMES.get(code, code)
