"""Video assembly with ffmpeg: Ken Burns clips, cross fades, captions, audio."""
from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path

from . import config

PREP_W, PREP_H = 1620, 2880


def run(cmd: list[str], cwd: Path | None = None) -> None:
    env = dict(os.environ, FONTCONFIG_FILE=config.fontconfig_file())
    result = subprocess.run(cmd, capture_output=True, text=True, cwd=cwd, env=env)
    if result.returncode != 0:
        raise RuntimeError(
            "ffmpeg hatası:\n" + " ".join(cmd) + "\n" + result.stderr[-4000:]
        )


def _even(value: float) -> float:
    return round(value, 3)


def _filter_path(path: Path) -> str:
    """Escape an absolute path for use as a filter option value."""
    return str(path.resolve()).replace("\\", "/").replace(":", "\\:")


def scene_clip(image: Path, duration: float, out: Path, index: int) -> None:
    """One still image with a slow zoom or pan (Ken Burns) and a light grade."""
    frames = max(2, int(round(duration * config.FPS)))
    mode = index % 4
    if mode == 0:
        zoom = f"1.02+0.12*on/{frames}"
        pan_x = f"iw/2-(iw/zoom/2)"
        pan_y = f"ih/2-(ih/zoom/2)"
    elif mode == 1:
        zoom = f"1.16-0.12*on/{frames}"
        pan_x = f"iw/2-(iw/zoom/2)"
        pan_y = f"ih/2-(ih/zoom/2)"
    elif mode == 2:
        zoom = "1.10"
        pan_x = f"(iw-iw/zoom)*on/{frames}"
        pan_y = f"ih/2-(ih/zoom/2)"
    else:
        zoom = "1.10"
        pan_x = f"(iw-iw/zoom)*(1-on/{frames})"
        pan_y = f"ih/2-(ih/zoom/2)"
    vf = (
        f"scale={PREP_W}:{PREP_H}:flags=lanczos,"
        f"zoompan=z='{zoom}':x='{pan_x}':y='{pan_y}':d=1:"
        f"s={config.WIDTH}x{config.HEIGHT}:fps={config.FPS},"
        "eq=saturation=1.12:contrast=1.06:gamma=1.02,"
        "unsharp=5:5:0.7:5:5:0.0,"
        "vignette=PI/6,"
        "format=yuv420p"
    )
    run(
        [
            config.ffmpeg(), "-y", "-v", "error",
            "-loop", "1", "-framerate", str(config.FPS), "-t", f"{_even(duration)}",
            "-i", str(image),
            "-vf", vf,
            "-r", str(config.FPS),
            "-c:v", "libx264", "-preset", "fast", "-crf", "19",
            "-pix_fmt", "yuv420p", "-an",
            str(out),
        ]
    )


def plan_scenes(total: float, fade: float = config.TRANSITION) -> list[float]:
    """Scene lengths that add up to `total` once cross fades are counted."""
    count = max(8, min(18, round(total / 2.6)))
    usable = total + fade * (count - 1)
    base = usable / count
    while base > config.SCENE_MAX + 0.3 and count < 20:
        count += 1
        usable = total + fade * (count - 1)
        base = usable / count
    lengths = [_even(base) for _ in range(count)]
    lengths[-1] = _even(total + fade * (count - 1) - sum(lengths[:-1]))
    return lengths


def longest_silence(path: Path, threshold: str = "-45dB", min_len: float = 0.8) -> float:
    """Sesteki en uzun boşluğun süresi (saniye)."""
    result = subprocess.run(
        [
            config.ffmpeg(), "-v", "info", "-i", str(path),
            "-af", f"silencedetect=n={threshold}:d={min_len}",
            "-f", "null", "-",
        ],
        capture_output=True, text=True,
    )
    gaps = [float(value) for value in re.findall(r"silence_duration: ([0-9.]+)", result.stderr)]
    return max(gaps, default=0.0)


def probe(path: Path) -> dict:
    out = subprocess.run(
        [
            config.ffprobe(), "-v", "error", "-print_format", "json",
            "-show_format", "-show_streams", str(path),
        ],
        capture_output=True, text=True, check=True,
    )
    return json.loads(out.stdout)


def assemble(
    clips: list[Path],
    durations: list[float],
    ass_file: Path,
    narration_wav: Path,
    music_wav: Path | None,
    out: Path,
    lead: float,
    total: float,
    log=print,
) -> None:
    """Cross fade clips, burn captions, mix voice and music. Runs in work dir."""
    work = clips[0].parent
    cmd = [config.ffmpeg(), "-y", "-v", "error"]
    for clip in clips:
        cmd += ["-i", _filter_path(clip)]
    cmd += ["-i", _filter_path(narration_wav)]
    voice_index = len(clips)
    if music_wav is not None:
        cmd += ["-i", _filter_path(music_wav)]

    filters: list[str] = []
    prev = "[0:v]"
    offset = 0.0
    if len(clips) == 1:
        filters.append(f"[0:v]fps={config.FPS},format=yuv420p[vbase]")
        prev = "[vbase]"
    else:
        for i in range(1, len(clips)):
            offset += durations[i - 1] - config.TRANSITION
            transition = "fade" if i % 2 else "smoothleft"
            label = f"[vx{i}]"
            filters.append(
                f"{prev}[{i}:v]xfade=transition={transition}:"
                f"duration={config.TRANSITION}:offset={_even(offset)}{label}"
            )
            prev = label
        filters.append(f"{prev}format=yuv420p[vbase]")

    filters.append(
        f"[vbase]ass=filename={_filter_path(ass_file)}:"
        f"fontsdir={_filter_path(config.FONTS)}"
        f",fade=t=out:st={_even(total - 0.25)}:d=0.25[vout]"
    )

    delay = int(lead * 1000)
    filters.append(
        f"[{voice_index}:a]adelay={delay}|{delay},volume=1.6,"
        f"apad=pad_dur={_even(config.TAIL_SILENCE + 0.5)}[a1]"
    )
    if music_wav is not None:
        filters.append(
            f"[{voice_index + 1}:a]volume=0.22,atrim=0:{_even(total)},"
            f"afade=t=in:st=0:d=1.0,afade=t=out:st={_even(total - 1.6)}:d=1.6[a2]"
        )
        filters.append("[a1][a2]amix=inputs=2:duration=longest:normalize=0[aout]")
    else:
        filters.append("[a1]anull[aout]")

    cmd += [
        "-filter_complex", ";".join(filters),
        "-map", "[vout]", "-map", "[aout]",
        "-t", f"{_even(total)}",
        "-r", str(config.FPS),
        "-c:v", "libx264", "-preset", "medium", "-crf", "18",
        "-pix_fmt", "yuv420p", "-profile:v", "high", "-level", "4.1",
        "-c:a", "aac", "-b:a", "160k", "-ar", "48000",
        "-movflags", "+faststart",
        str(out.resolve()),
    ]
    log("  birleştirme çalışıyor...")
    run(cmd)
