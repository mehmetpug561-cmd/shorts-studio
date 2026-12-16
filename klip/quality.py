"""Klip kalite kapısı: boyut, süre, siyah kare, sessizlik ve örnek kare."""
from __future__ import annotations

import subprocess
from pathlib import Path

from . import config

TARGET_W, TARGET_H = 1080, 1920
BLACK_RATIO_MAX = 0.35


def _parse_segments(text: str, start_key: str, end_key: str) -> float:
    total = 0.0
    for line in text.splitlines():
        if start_key not in line:
            continue
        values: dict[str, float] = {}
        for item in line.split():
            if ":" not in item:
                continue
            key, _, value = item.partition(":")
            try:
                values[key] = float(value)
            except ValueError:
                continue
        if start_key in values and end_key in values:
            total += max(0.0, values[end_key] - values[start_key])
    return total


def _black_seconds(path: Path) -> float:
    process = subprocess.run(
        [config.ffmpeg(), "-hide_banner", "-an", "-i", str(path),
         "-vf", "blackdetect=d=0.3:pix_th=0.10", "-f", "null", "-"],
        capture_output=True, text=True,
    )
    return _parse_segments(process.stderr, "black_start", "black_end")


def _silent_seconds(path: Path) -> float:
    process = subprocess.run(
        [config.ffmpeg(), "-hide_banner", "-vn", "-i", str(path),
         "-af", "silencedetect=n=-45dB:d=2", "-f", "null", "-"],
        capture_output=True, text=True,
    )
    return _parse_segments(process.stderr, "silence_start", "silence_end")


def _tail_audio_db(path: Path, duration: float) -> float | None:
    """Son 2 saniyedeki ortalama ses seviyesi (dB). Ölçülemezse None."""
    start = max(0.0, duration - 2.0)
    process = subprocess.run(
        [config.ffmpeg(), "-hide_banner", "-ss", f"{start:.2f}", "-t", "2",
         "-i", str(path), "-vn", "-af", "volumedetect", "-f", "null", "-"],
        capture_output=True, text=True,
    )
    for line in process.stderr.splitlines():
        if "mean_volume:" not in line:
            continue
        try:
            return float(line.split("mean_volume:")[1].split("dB")[0].strip())
        except (IndexError, ValueError):
            continue
    return None


def _frame(path: Path, target: Path, at: float) -> bool:
    process = subprocess.run(
        [config.ffmpeg(), "-y", "-v", "error", "-ss", f"{max(0.0, at):.2f}",
         "-i", str(path), "-frames:v", "1", "-q:v", "3", str(target)],
        capture_output=True, text=True,
    )
    return process.returncode == 0 and target.is_file() and target.stat().st_size > 0


def inspect(
    path: Path,
    out_dir: Path,
    index: int,
    min_s: float = 0.0,
    max_s: float = 0.0,
) -> dict:
    """Klibi denetler, örnek kare yazar ve sonucu döndürür."""
    problems: list[str] = []
    notes: list[str] = []
    frame_name = ""
    try:
        info = config.probe(path)
    except Exception as error:  # noqa: BLE001
        return {
            "passed": False,
            "problems": [f"Dosya okunamadı: {error}"],
            "notes": [],
            "frame": "",
        }
    streams = info.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    width = int(video.get("width", 0)) if video else 0
    height = int(video.get("height", 0)) if video else 0
    duration = float(info.get("format", {}).get("duration") or 0)

    if (width, height) != (TARGET_W, TARGET_H):
        problems.append(f"Çözünürlük {width}x{height}, beklenen {TARGET_W}x{TARGET_H}.")
    if duration < 0.5:
        problems.append("Klip süresi neredeyse sıfır.")
    elif max_s and duration > max_s + 2.0:
        problems.append(f"Süre çok uzun: {duration:.1f} sn (en çok {max_s:.0f} sn).")
    elif min_s and duration < min_s - 3.0:
        notes.append(f"Süre istenenden kısa: {duration:.1f} sn (alt sınır {min_s:.0f} sn).")
    if audio is None:
        notes.append("Klipte ses yok.")

    video_duration = float(video.get("duration") or duration) if video else duration
    audio_duration = float(audio.get("duration") or duration) if audio else 0.0
    if audio is not None and video_duration > 0 and audio_duration < video_duration - 0.5:
        problems.append(
            f"Ses akışı kısa: {audio_duration:.2f} sn (video {video_duration:.2f} sn)."
        )

    black = _black_seconds(path)
    if duration > 0 and black / duration > BLACK_RATIO_MAX:
        problems.append(f"Klipte çok siyah kare var: {black:.1f} sn.")

    tail_db: float | None = None
    if audio is not None:
        silent = _silent_seconds(path)
        if duration > 0 and silent >= max(0.0, duration - 1.5):
            notes.append("Klibin tamamı sessiz.")
        elif silent > duration * 0.5:
            notes.append(f"Uzun sessizlik: {silent:.1f} sn.")
        tail_db = _tail_audio_db(path, video_duration or duration)
        if tail_db is None or tail_db <= -50.0:
            notes.append("Son 2 saniyede ses yok.")

    frame_path = out_dir / f"clip_{index:02d}_frame.jpg"
    if _frame(path, frame_path, min(1.0, duration / 3 if duration else 1.0)):
        frame_name = frame_path.name
    else:
        notes.append("Örnek kare çıkarılamadı.")

    return {
        "passed": not problems,
        "problems": problems,
        "notes": notes,
        "frame": frame_name,
        "resolution": f"{width}x{height}",
        "duration": round(duration, 2),
        "video_duration": round(video_duration, 2),
        "audio_duration": round(audio_duration, 2),
        "tail_audio_db": None if tail_db is None else round(tail_db, 1),
        "black_seconds": round(black, 2),
    }
