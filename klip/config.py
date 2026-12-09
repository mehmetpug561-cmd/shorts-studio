"""Ayarlar ve ffmpeg yardımcıları."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pipeline import config as pipeline_config  # noqa: E402

OUTPUT = ROOT / "output"
WORK = ROOT / "tmp" / "klip"
FONT_FILE = pipeline_config.FONT_FILE
FONTS = pipeline_config.FONTS

COUNT_CHOICES = [1, 2, 4, 6, 10, 25]
LENGTH_CHOICES = {
    "0-20": (0.0, 20.0),
    "10-30": (10.0, 30.0),
    "20-45": (20.0, 45.0),
    "10-60": (10.0, 60.0),
    "30-90": (30.0, 90.0),
}
DEFAULT_LENGTH = "10-60"
WIDTH, HEIGHT, FPS = 1080, 1920, 30
MAX_DOWNLOAD_MB = 800


def ffmpeg() -> str:
    return pipeline_config.ffmpeg()


def ffprobe() -> str:
    return pipeline_config.ffprobe()


def yt_dlp() -> list[str]:
    exe = shutil.which("yt-dlp")
    if exe:
        return [exe]
    return [sys.executable, "-m", "yt_dlp"]


def run(cmd: list[str], timeout: int = 3600) -> subprocess.CompletedProcess:
    env = dict(**__import__("os").environ,
               FONTCONFIG_FILE=pipeline_config.fontconfig_file())
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env)
    if result.returncode != 0:
        raise RuntimeError(result.stderr[-1500:] or "komut başarısız")
    return result


def probe(path: Path) -> dict:
    result = subprocess.run(
        [ffprobe(), "-v", "error", "-print_format", "json",
         "-show_format", "-show_streams", str(path)],
        capture_output=True, text=True, check=True,
    )
    return json.loads(result.stdout)


def duration_of(path: Path) -> float:
    return float(probe(path)["format"]["duration"])
