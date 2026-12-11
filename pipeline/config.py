"""Shared paths and settings for the Shorts pipeline."""
from __future__ import annotations

import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
FONTS = ASSETS / "fonts"
FONT_FILE = FONTS / "ArchivoBlack-Regular.ttf"
TOOLS = ROOT / "tools"
VIDEOS = ROOT / "videos"
TMP = ROOT / "tmp" / "work"
TOPICS_JSON = ROOT / "topics.json"
TOPICS_TXT = ROOT / "topics.txt"

WIDTH = 1080
HEIGHT = 1920
FPS = 30

# Caption placement: bottom-middle but above the YouTube Shorts UI buttons.
CAPTION_MARGIN_V = 470
CAPTION_FONT_SIZE = 88

TRANSITION = 0.45          # seconds of cross fade between scenes
SCENE_MIN = 2.0            # seconds
SCENE_MAX = 3.0            # seconds
LEAD_SILENCE = 0.35        # seconds before the voice starts
TAIL_SILENCE = 0.55        # seconds after the voice ends

# Cümle arası yapay boşluklar: kısa tutulur, konuşma akıcı kalsın diye.
PAUSE_SENTENCE = 0.06      # normal cümle sonu
PAUSE_QUESTION = 0.18      # soru cümlesi sonu
PAUSE_FIRST = 0.12         # ilk cümleden sonra
TARGET_DURATION = 38.0     # seconds, inside the required 30-45 range

VOICES = {
    "kadin": "tr-TR-EmelNeural",
    "erkek": "tr-TR-AhmetNeural",
}
DEFAULT_VOICE = VOICES["kadin"]


def fontconfig_file() -> str:
    """Write a minimal fontconfig file so libass can find our font."""
    path = ASSETS / "fonts.conf"
    cache = ROOT / "tmp" / "fc-cache"
    cache.mkdir(parents=True, exist_ok=True)
    body = (
        '<?xml version="1.0"?>\n'
        '<!DOCTYPE fontconfig SYSTEM "fonts.dtd">\n'
        "<fontconfig>\n"
        f"  <dir>{FONTS}</dir>\n"
        f"  <cachedir>{cache}</cachedir>\n"
        "  <match target=\"pattern\"><edit name=\"hintstyle\" mode=\"assign\">"
        "<const>hintslight</const></edit></match>\n"
        "</fontconfig>\n"
    )
    if not path.is_file() or path.read_text() != body:
        path.write_text(body)
    return str(path)


def _find(name: str) -> str:
    local = TOOLS / name
    if local.is_file():
        return str(local)
    found = shutil.which(name)
    if not found:
        raise RuntimeError(
            f"'{name}' bulunamadı. ./setup.sh çalıştırın ya da ffmpeg kurun."
        )
    return found


def ffmpeg() -> str:
    return _find("ffmpeg")


def ffprobe() -> str:
    return _find("ffprobe")
