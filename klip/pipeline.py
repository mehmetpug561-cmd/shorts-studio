"""Klip kesici akışı: indir → analiz → seç → kes → paketle."""
from __future__ import annotations

import json
import re
import shutil
import time
import zipfile
from pathlib import Path

from . import analyze, config, download, edit, select, whisper
from .whisper import Word

def _speech_peaks(track, words, start, end):
    """Konuşma enerjisi yüksek anlar (punch-in için)."""
    peaks = []
    # Whisper kelime işaretleri
    for word in words:
        if not (start - 0.2 <= word.start <= end):
            continue
        text = word.text.strip()
        if text.endswith(("!", "?")) or (text.isupper() and len(text) > 2):
            peaks.append(word.start)
    # Ses enerjisi yerel maksimumları
    levels = getattr(track, "audio", [])
    step = getattr(track, "step", 0.25)
    first = track.index(start)
    last = track.index(end)
    for i in range(first + 1, max(first + 2, last)):
        if i <= 0 or i >= len(levels) - 1:
            continue
        if levels[i] > 0.7 and levels[i] >= levels[i - 1] and levels[i] >= levels[i + 1]:
            t = i * step
            if start <= t <= end:
                peaks.append(t)
    # Tekrarları ve yakınları temizle
    peaks = sorted(set(round(p, 2) for p in peaks))
    filtered = []
    for p in peaks:
        if not filtered or p - filtered[-1] >= 1.5:
            filtered.append(p)
    return filtered[:6]


STOPWORDS = {
    "bir", "ve", "bu", "da", "de", "ile", "için", "ama", "çok", "daha", "gibi",
    "olarak", "ne", "ki", "mi", "mı", "mu", "mü", "the", "and", "you", "that",
}


def _hook_words(title: str, words: list[Word], start: float, end: float) -> str:
    counts: dict[str, int] = {}
    for word in words:
        if not (start - 0.2 <= word.start <= end):
            continue
        clean = re.sub(r"[^\wçğıöşüÇĞİÖŞÜ]", "", word.text)
        if len(clean) < 4 or clean.casefold() in STOPWORDS:
            continue
        counts[clean] = counts.get(clean, 0) + 1
    if counts:
        best = sorted(counts.items(), key=lambda kv: (-kv[1], -len(kv[0])))[:2]
        return " ".join(word for word, _ in best)
    candidates = [
        w for w in re.split(r"\s+", title or "")
        if len(re.sub(r"[^\wçğıöşüÇĞİÖŞÜ]", "", w)) >= 4
        and w.casefold() not in STOPWORDS
        and not re.search(r"\d{3,}|mp4|webm|video|trailer|final", w, re.IGNORECASE)
    ]
    return " ".join(candidates[:2]) or "İZLE"


def _unique_dir(base: Path) -> Path:
    path = base
    index = 2
    while path.exists():
        path = base.with_name(f"{base.name}-{index}")
        index += 1
    path.mkdir(parents=True, exist_ok=True)
    return path


def make_clips(
    url: str,
    count: int,
    min_s: float,
    max_s: float,
    job_id: str,
    progress=print,
    face_region: str | None = None,
    face_size