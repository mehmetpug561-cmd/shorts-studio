"""YouTube metadata (title, description, tags) for the produced Short."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from .scriptgen import Script

BASE_TAGS = [
    "gizemli olaylar",
    "ilginç gerçekler",
    "gizem",
    "shorts",
    "türkçe shorts",
    "keşfet",
    "bilgi",
]


def _clip(text: str, limit: int) -> str:
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    return text[: limit - 1].rsplit(" ", 1)[0] + "…"


def _hashtag(tag: str) -> str:
    """ASCII-only hashtag: YouTube does not like punctuation in hashtags."""
    text = tag.casefold().replace("ı", "i").replace("ş", "s").replace("ç", "c")
    text = text.replace("ğ", "g").replace("ü", "u").replace("ö", "o").replace("â", "a")
    return "#" + "".join(c for c in text if c.isalnum())


def build(script: Script, duration: float, voice: str) -> dict:
    tags: list[str] = []
    for tag in [*script.tags, *BASE_TAGS]:
        tag = tag.strip()
        if tag and tag.casefold() not in {t.casefold() for t in tags}:
            tags.append(tag)
    tags = tags[:15]

    title = _clip(script.title, 95)
    hashtag_list = [_hashtag(t) for t in tags[:4]]
    hashtags = " ".join(hashtag_list)
    description = (
        f"{script.hook}\n\n"
        f"{script.closing}\n\n"
        "Bu kısa videodaki bilgiler genel ve doğrulanabilir ifadelerle hazırlandı. "
        "Kesin bir iddia için lütfen kaynaklara bakın.\n\n"
        f"{hashtags}"
    )
    return {
        "title": title,
        "description": description,
        "tags": tags,
        "topic": script.topic,
        "slug": script.slug,
        "curated": script.curated,
        "language": "tr",
        "duration_seconds": round(duration, 2),
        "resolution": "1080x1920",
        "aspect_ratio": "9:16",
        "voice": voice,
        "hashtags": hashtag_list,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "files": {"video": "video.mp4", "script": "script.txt"},
    }


def save(meta: dict, path: Path) -> None:
    path.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
