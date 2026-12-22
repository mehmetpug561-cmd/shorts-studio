"""Turkish narration with edge-tts (free, no API key).

Her cümle ayrı ayrı ve farklı ton/hızda seslendirilir: kanca yavaş ve
yukarı tonlu, sorular meraklı tonda, sayılı cümleler vurgulu okunur.
Cümle sonundaki sessizlik kırpılır, aralara çok kısa duraklama girer;
böylece ses düz ve duygusuz kalmaz, cümleler kopuk kopuk okunmaz.
"""
from __future__ import annotations

import asyncio
import re
import subprocess
import time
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


_SENT_SPLIT = re.compile(r"(?<=[.!?])\s+")
_TOKEN = re.compile(r"\S+")


def _rate(delta: int) -> str:
    return f"{delta:+d}%"


def _sentence_plan(sentences: list[str]) -> list[tuple[str, int, str]]:
    """Cümle başına (metin, hız farkı, ton) planı üretir."""
    plan: list[tuple[str, int, str]] = []
    for index, sentence in enumerate(sentences):
        low = sentence.casefold()
        rate, pitch = 0, "+0Hz"
        if index == 0:
            rate, pitch = -8, "+2Hz"
        elif sentence.strip().endswith("?"):
            rate, pitch = -6, "+3Hz"
        elif sentence.strip().endswith("!"):
            rate, pitch = -3, "+3Hz"
        elif re.search(r"\d", sentence):
            rate, pitch = -7, "-1Hz"
        elif "çünkü" in low or "bu yüzden" in low or "sayesinde" in low:
            rate, pitch = -4, "+1Hz"
        if index == len(sentences) - 1:
            rate -= 2
        plan.append((sentence, rate, pitch))
    return plan


def _join(left: str, right: str) -> str:
    """İki cümleyi tek nefeste okunacak biçimde birleştir."""
    left = left.rstrip()
    if left.endswith(("!", "?")):
        return f"{left} {right.strip()}"
    if left.endswith("…") or left.endswith("..."):
        return f"{left} {right.strip()}"
    if left.endswith("."):
        left = left[:-1] + ","
    return f"{left} {right.strip()}"


def _merge_short(sentences: list[str]) -> list[str]:
    """Kısa ve virgülle biten parçaları komşusuna ekle.

    Böylece "Ama. Şimdi." gibi kopuk cümleler ve virgül sonrası boşluk kalmaz.
    """
    merged: list[str] = []
    for sentence in sentences:
        if not merged:
            merged.append(sentence)
            continue
        previous = merged[-1]
        words = len(_TOKEN.findall(sentence))
        room = len(_TOKEN.findall(previous)) + words <= 16
        if room and (previous.rstrip().endswith(",") or words <= 4):
            merged[-1] = _join(previous, sentence)
        else:
            merged.append(sentence)
    return merged


SYNTH_ATTEMPTS = 4
SYNTH_DELAYS = (2.0, 5.0, 10.0)
# Servis bir sesi reddederse sırayla denenecek yedek sesler.
VOICE_FALLBACKS = {
    "tr-TR-EmelNeural": ["tr-TR-AhmetNeural", "en-US-AvaMultilingualNeural"],
    "tr-TR-AhmetNeural": ["tr-TR-EmelNeural", "en-US-AndrewMultilingualNeural"],
}


async def _synthesize(
    text: str, voice: str, rate: str, pitch: str, mp3_path: Path
) -> list[Word]:
    communicator = edge_tts.Communicate(
        text, voice, rate=rate, pitch=pitch, boundary="WordBoundary"
    )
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


def _synthesize_retry(
    text: str, voice: str, rate: str, pitch: str, mp3_path: Path, log=print
) -> list[Word]:
    """Tek cümleyi dener; bağlantı kapanırsa bekleyip yeniden dener."""
    last_error: Exception | None = None
    for attempt in range(SYNTH_ATTEMPTS):
        try:
            return asyncio.run(_synthesize(text, voice, rate, pitch, mp3_path))
        except Exception as error:  # noqa: BLE001 - bağlantı hataları çeşitli
            last_error = error
            log(
                f"  TTS hatası ({voice}, deneme {attempt + 1}/{SYNTH_ATTEMPTS}): "
                f"{error}"
            )
            if attempt < len(SYNTH_DELAYS):
                time.sleep(SYNTH_DELAYS[attempt])
    assert last_error is not None
    raise last_error


def align_to_text(words: list[Word], text: str) -> list[Word]:
    """Put the original punctuation back on the spoken words."""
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


def _trim_tail(source: Path, out: Path) -> float:
    """Parçanın sonundaki sessizliği kırp ve gerçek süreyi döndür."""
    subprocess.run(
        [
            config.ffmpeg(), "-y", "-v", "error", "-i", str(source),
            "-af",
            "areverse,"
            "silenceremove=start_periods=1:start_duration=0.01:"
            "start_threshold=-45dB:detection=peak,"
            "areverse",
            "-c:a", "libmp3lame", "-b:a", "64k", "-ar", "24000", str(out),
        ],
        check=True,
    )
    trimmed = _duration(out)
    if trimmed < 0.05:
        out.write_bytes(source.read_bytes())
        return _duration(out)
    return trimmed


def _silence(path: Path, seconds: float) -> None:
    if path.exists():
        return
    subprocess.run(
        [
            config.ffmpeg(), "-y", "-v", "error",
            "-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono",
            "-t", f"{seconds:.2f}",
            "-c:a", "libmp3lame", "-b:a", "48k", str(path),
        ],
        check=True,
    )


def _render(
    plan: list[tuple[str, int, str]],
    voice: str,
    delta: int,
    out_mp3: Path,
    log=print,
) -> tuple[list[Word], float]:
    parts_dir = out_mp3.parent / "tts_parts"
    parts_dir.mkdir(parents=True, exist_ok=True)
    parts: list[Path] = []
    words: list[Word] = []
    offset = 0.0
    for index, (sentence, rate, pitch) in enumerate(plan):
        raw = parts_dir / f"raw_{index:02d}.mp3"
        spoken = _synthesize_retry(
            sentence, voice, _rate(rate + delta), pitch, raw, log=log
        )
        # Parça sonundaki sessizliği kırp; kelime zamanları yeni süreye kayar.
        part = parts_dir / f"part_{index:02d}.mp3"
        part_duration = _trim_tail(raw, part)
        for word in spoken:
            start_w = word.start + offset
            end_w = min(word.end, part_duration) + offset
            words.append(Word(word.text, start_w, max(start_w + 0.02, end_w)))
        parts.append(part)
        offset += part_duration
        if index < len(plan) - 1:
            text = sentence.strip()
            if text.endswith(("?", "!")):
                pause = config.PAUSE_QUESTION
            elif index == 0:
                pause = config.PAUSE_FIRST
            else:
                pause = config.PAUSE_SENTENCE
            silence = parts_dir / f"sil_{index:02d}_{pause:.2f}.mp3"
            _silence(silence, pause)
            parts.append(silence)
            offset += pause
    list_file = parts_dir / "list.txt"
    list_file.write_text(
        "".join(f"file '{p.as_posix()}'\n" for p in parts), encoding="utf-8"
    )
    subprocess.run(
        [
            config.ffmpeg(), "-y", "-v", "error",
            "-f", "concat", "-safe", "0", "-i", str(list_file),
            "-c:a", "libmp3lame", "-b:a", "64k", "-ar", "24000", str(out_mp3),
        ],
        check=True,
    )
    duration = _duration(out_mp3)
    full_text = " ".join(sentence for sentence, _, _ in plan)
    return align_to_text(words, full_text), duration


def _narrate_voice(
    plan: list[tuple[str, int, str]],
    voice: str,
    out_mp3: Path,
    target: float,
    log=print,
) -> Narration:
    """Tek sesle hız denemelerini yapar ve en yakın süreyi seçer."""
    attempts: list[tuple[float, int, list[Word]]] = []
    delta = 0
    for attempt in range(3):
        words, duration = _render(plan, voice, delta, out_mp3, log=log)
        attempts.append((duration, delta, words))
        log(f"  seslendirme denemesi {attempt + 1}: {duration:.1f} sn (hız {_rate(delta)})")
        if 32.0 <= duration <= 41.0:
            break
        wanted = int(round((duration / target - 1) * 100))
        wanted = max(-15, min(30, wanted))
        if wanted == delta:
            break
        delta = wanted

    duration, delta, words = min(attempts, key=lambda item: abs(item[0] - target))
    if duration > 43.5:
        log(f"  uyarı: seslendirme {duration:.1f} sn, hedefin üzerinde.")
    return Narration(audio_path=out_mp3, words=words, duration=duration, rate=delta)


def narrate(
    text: str,
    out_mp3: Path,
    voice: str = config.DEFAULT_VOICE,
    target: float = config.TARGET_DURATION,
    log=print,
) -> Narration:
    """Seslendirir; servis reddederse bekleyip yedek sesle yeniden dener."""
    sentences = [s.strip() for s in _SENT_SPLIT.split(text.strip()) if s.strip()]
    if not sentences:
        sentences = [text.strip()]
    sentences = _merge_short(sentences)
    plan = _sentence_plan(sentences)

    voices = [voice] + [
        candidate for candidate in VOICE_FALLBACKS.get(voice, []) if candidate != voice
    ]
    last_error: Exception | None = None
    for index, candidate in enumerate(voices):
        try:
            narration = _narrate_voice(plan, candidate, out_mp3, target, log=log)
            if candidate != voice:
                log(f"  yedek ses kullanıldı: {candidate}")
            return narration
        except Exception as error:  # noqa: BLE001 - sonraki ses denenir
            last_error = error
            log(f"  seslendirme başarısız ({candidate}): {error}")
            if index + 1 < len(voices):
                log(f"  yedek ses deneniyor: {voices[index + 1]}")
                time.sleep(3.0)
    assert last_error is not None
    raise last_error


def to_wav(mp3: Path, wav: Path) -> None:
    subprocess.run(
        [config.ffmpeg(), "-y", "-v", "error", "-i", str(mp3),
         "-ar", "48000", "-ac", "2", str(wav)],
        check=True,
    )


def shift(words: list[Word], offset: float) -> list[Word]:
    return [Word(w.text, w.start + offset, w.end + offset) for w in words]
