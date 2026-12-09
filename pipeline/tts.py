"""Turkish narration with edge-tts (free, no API key)."""
from __future__ import annotations

import asyncio
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

import edge_tts

from . import config


@dataclass
class Word:
    text: str
    start: float
    end: float


@dataclass
class Narration:
    audio_path: Path
    words: list[Word]
    duration: float
    rate: int


def _rate(delta: int) -> str:
    return f"{delta:+d}%"


async def _synthesize(text: str, voice: str, rate: str, mp3_path: Path) -> list[Word]:
    communicator = edge_tts.Communicate(text, voice, rate=rate, boundary="WordBoundary")
    words: list[Word] = []
    with mp3_path.open("wb") as fh:
        async for chunk in communicator.stream():
            kind = chunk["type"]
            if kind == "audio":
                fh.write(chunk["data"])
            elif kind == "WordBoundary":
                start = chunk["offset"] / 1e7
                end = start + chunk["duration"] / 1e7
                token = re.sub(r"\s+", " ", chunk["text"]).strip()
                if token:
                    words.append(Word(token, start, end))
    if not words:
        raise RuntimeError("edge-tts kelime zamanlaması döndürmedi.")
    return words


_TOKEN = re.compile(r"\S+")


def align_to_text(words: list[Word], text: str) -> list[Word]:
    """Put the original punctuation back on the spoken words.

    edge-tts word boundaries often drop punctuation. When both word lists
    line up one to one, the script words are used instead.
    """
    tokens = _TOKEN.findall(text)
    if len(tokens) != len(words):
        return words
    return [Word(tokens[i], w.start, w.end) for i, w in enumerate(words)]


def _duration(path: Path) -> float:
    out = subprocess.run(
        [
            config.ffprobe(),
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=nw=1:nk=1",
            str(path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return float(out.stdout.strip())


def narrate(
    text: str,
    out_mp3: Path,
    voice: str = config.DEFAULT_VOICE,
    target: float = config.TARGET_DURATION,
    log=print,
) -> Narration:
    """Synthesize speech and tune the speaking rate to land near target seconds."""
    attempts: list[tuple[float, int, list[Word]]] = []
    delta = 0
    for attempt in range(4):
        words = asyncio.run(_synthesize(text, voice, _rate(delta), out_mp3))
        dur = _duration(out_mp3)
        attempts.append((dur, delta, words))
        log(f"  seslendirme denemesi {attempt + 1}: {dur:.1f} sn (hız {_rate(delta)})")
        if 32.0 <= dur <= 41.0:
            break
        wanted = int(round((dur / target - 1) * 100))
        wanted = max(-15, min(25, wanted))
        if wanted == delta:
            break
        delta = wanted
    # Keep the attempt that is closest to the target length.
    dur, delta, words = min(attempts, key=lambda item: abs(item[0] - target))
    words = align_to_text(words, text)
    if dur > 43.5:
        log(f"  uyarı: seslendirme {dur:.1f} sn, hedefin üzerinde.")
    return Narration(audio_path=out_mp3, words=words, duration=dur, rate=delta)


def to_wav(mp3: Path, wav: Path) -> None:
    subprocess.run(
        [config.ffmpeg(), "-y", "-v", "error", "-i", str(mp3),
         "-ar", "48000", "-ac", "2", str(wav)],
        check=True,
    )


def shift(words: list[Word], offset: float) -> list[Word]:
    return [Word(w.text, w.start + offset, w.end + offset) for w in words]
