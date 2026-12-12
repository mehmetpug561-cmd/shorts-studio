"""Parçaları 0,15 sn yumuşak geçişle birleştirir.

`klip/edit.py: render_clip` her parçayı tek başına üretir; bu modül parçaları
sırayla üretir ve xfade (video) + acrossfade (ses) ile tek klibe indirir.
Yüz/panel kararı burada KLİP BAŞINA bir kez verilir ve tüm parçalara aynı
plan verilir; böylece panel parçalar arasında açılıp kapanmaz.
Geçiş ofsetleri dosyadan okunan GERÇEK video süreleriyle hesaplanır; istenen
süre ile kodlanan süre farklıysa son parça kesilmez.
"""
from __future__ import annotations

import shutil
from pathlib import Path

from . import config
from .edit import XFADE, ZOOM_AMOUNT, render_clip
from .face import build_face_plan
from .whisper import Word


def _video_duration(path: Path, fallback: float) -> float:
    """Dosyadaki video akışının gerçek süresi (yoksa kapsayıcı süresi)."""
    try:
        info = config.probe(path)
    except Exception:  # noqa: BLE001
        return fallback
    frames = [s for s in info.get("streams", []) if s.get("codec_type") == "video"]
    if frames:
        try:
            value = float(frames[0].get("duration") or 0.0)
        except (TypeError, ValueError):
            value = 0.0
        if value > 0:
            return value
    try:
        return float(info["format"]["duration"])
    except Exception:  # noqa: BLE001
        return fallback


def _has_audio(path: Path) -> bool:
    try:
        info = config.probe(path)
    except Exception:  # noqa: BLE001
        return False
    return any(s.get("codec_type") == "audio" for s in info.get("streams", []))


def join_parts(files: list[Path], out: Path, d: float = XFADE) -> None:
    """Parçaları xfade/acrossfade ile birleştirir."""
    if len(files) == 1:
        shutil.copy2(files[0], out)
        return
    real = [_video_duration(item, 0.0) for item in files]
    if any(value <= d * 2 for value in real):
        raise RuntimeError("Bir parça geçiş süresi için çok kısa.")
    args = [config.ffmpeg(), "-y", "-v", "error"]
    for item in files:
        args += ["-i", str(item)]
    filters: list[str] = []
    previous = "[0:v]"
    total = real[0]
    for i in range(1, len(files)):
        offset = max(0.0, total - d)
        label = f"[vx{i}]"
        filters.append(
            f"{previous}[{i}:v]xfade=transition=fade:duration={d}"
            f":offset={offset:.3f}{label}"
        )
        previous = label
        total += real[i] - d
    audio = _has_audio(files[0])
    audio_label = ""
    if audio:
        audio_label = "[0:a]"
        for i in range(1, len(files)):
            label = f"[ax{i}]"
            filters.append(
                f"{audio_label}[{i}:a]acrossfade=d={d}:c1=tri:c2=tri{label}"
            )
            audio_label = label
    args += ["-filter_complex", ";".join(filters), "-map", previous]
    if audio:
        args += ["-map", audio_label, "-c:a", "aac", "-b:a", "160k", "-ar", "48000"]
    else:
        args += ["-an"]
    args += [
        "-shortest",
        "-r", str(config.FPS),
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
        "-pix_fmt", "yuv420p", "-profile:v", "high",
        "-movflags", "+faststart",
        str(out),
    ]
    config.run(args)


def render_sequence(
    source: Path,
    parts: list[tuple[float, float]],
    out: Path,
    words: list[Word],
    hook: str,
    centre: float,
    work_dir: Path,
    index: int,
    content_rect: tuple[int, int, int, int] | None = None,
    face_region: str | None = None,
    face_size: float = 0.4,
    zoom_part: int = 0,
    closing: str = "",
) -> list[dict]:
    """Parçaları ayrı ayrı üretir, xfade ile birleştirir; parça bilgisi döner.

    zoom_part: yalnız bu parça yavaş içeri yaklaşır (0 tabanlı).
    closing: yalnız SON parçada görünen kapanış sorusu.
    """
    clean = [(float(a), float(b)) for a, b in parts if float(b) - float(a) >= 0.6]
    if not clean:
        raise RuntimeError("Birleştirilecek parça yok.")
    # Yüz/panel kararı KLİP BAŞINA bir kez: tüm parçalar aynı düzeni kullanır.
    # Parçalar kronolojik değilse (heyecanlı an başta) tarama aralığı min-max alınır.
    face_from = min(a for a, _b in clean)
    face_to = max(b for _a, b in clean)
    face_plan = build_face_plan(
        source, face_from, face_to, content_rect, face_region
    )
    meta: list[dict] = []
    files: list[Path] = []
    for i, (start, end) in enumerate(clean):
        segment = work_dir / f"seq_{index:02d}_{i:02d}.mp4"
        zoomed = i == zoom_part
        render_clip(
            source=source, start=start, end=end, out=segment, words=words,
            hook=hook if i == 0 else "", centre=centre, work_dir=work_dir,
            index=index * 10 + i, content_rect=content_rect,
            face_region=face_region, face_size=face_size,
            zoom=ZOOM_AMOUNT if zoomed else 0.0,
            face_plan=face_plan,
            closing=closing if i == len(clean) - 1 else "",
        )
        files.append(segment)
        meta.append({
            "start": round(start, 2), "end": round(end, 2),
            "duration": round(end - start, 2), "zoom": zoomed,
        })
    if len(files) == 1:
        shutil.copy2(files[0], out)
        files[0].unlink(missing_ok=True)
        return meta
    join_parts(files, out)
    for item in files:
        item.unlink(missing_ok=True)
    return meta
