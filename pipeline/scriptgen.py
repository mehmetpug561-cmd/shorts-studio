"""Script creation.

Scripts come from two places:
1. topics.json: curated topics with checked, general facts.
2. A topic typed with --topic: a fact-safe template that makes no claims
   about dates, names or numbers.
"""
from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from . import config


@dataclass
class Script:
    slug: str
    topic: str
    hook: str
    lines: list[str]
    closing: str
    title: str
    tags: list[str]
    curated: bool
    words: list[str] = field(default_factory=list)

    @property
    def sentences(self) -> list[str]:
        return [self.hook, *self.lines, self.closing]

    @property
    def full_text(self) -> str:
        return " ".join(self.sentences)

    @property
    def hook_word_count(self) -> int:
        return len(self.hook.split())


def slugify(text: str, max_len: int = 48) -> str:
    text = text.replace("ı", "i").replace("İ", "I")
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = text.lower()
    text = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    return (text[:max_len].rstrip("-")) or "video"


def _load_json_topics() -> list[dict]:
    if not config.TOPICS_JSON.is_file():
        return []
    with config.TOPICS_JSON.open(encoding="utf-8") as fh:
        data = json.load(fh)
    return data.get("topics", data if isinstance(data, list) else [])


def _load_txt_topics() -> list[str]:
    if not config.TOPICS_TXT.is_file():
        return []
    out = []
    for raw in config.TOPICS_TXT.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line and not line.startswith("#"):
            out.append(line)
    return out


def _normalize(text: str) -> str:
    text = text.casefold().replace("ı", "i").replace("i̇", "i")
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


def find_curated(topic: str) -> Optional[dict]:
    want = _normalize(topic)
    if not want:
        return None
    best = None
    for entry in _load_json_topics():
        names = [entry.get("title", ""), *entry.get("aliases", [])]
        for name in names:
            got = _normalize(name)
            if not got:
                continue
            if want == got or want in got or got in want:
                return entry
            score = len(set(want.split()) & set(got.split()))
            if score and (best is None or score > best[0]):
                best = (score, entry)
    return best[1] if best else None


def used_slugs() -> set[str]:
    if not config.VIDEOS.is_dir():
        return set()
    return {p.name for p in config.VIDEOS.iterdir() if p.is_dir()}


def next_topic() -> str:
    """Next topic that has no video folder yet."""
    used = used_slugs()
    for entry in _load_json_topics():
        if slugify(entry.get("title", "")) not in used:
            return entry["title"]
    for name in _load_txt_topics():
        if slugify(name) not in used:
            return name
    # Everything is used: restart from the first curated topic.
    curated = _load_json_topics()
    if curated:
        return curated[0]["title"]
    if _load_txt_topics():
        return _load_txt_topics()[0]
    raise RuntimeError("Konu bulunamadı: topics.json veya topics.txt boş.")


def _generic_script(topic: str) -> Script:
    """Fact-safe fallback: no dates, names or numbers are invented."""
    t = topic.strip()
    hook = f"{t} hakkında bilinenler, çoğu insanın sandığından daha tuhaf."
    lines = [
        f"{t} günlük hayatta sık düşünmediğimiz bir konu.",
        "Kesin bilgi için birden çok güvenilir kaynağa bakmak gerekir.",
        "Konuyla ilgili bilgiler yıllar içinde değişebiliyor.",
        "Bu yüzden iddiaları kanıtla birlikte değerlendirmek önemli.",
        "Kaynağı belli olmayan bilgiler hızla yayılıyor.",
    ]
    closing = f"Sizce {t} hakkındaki en ilginç ayrıntı ne? Yorumlara yazın."
    return Script(
        slug=slugify(t),
        topic=t,
        hook=hook,
        lines=lines,
        closing=closing,
        title=f"{t} hakkında az bilinen gerçekler",
        tags=["gizemli olaylar", "ilginç gerçekler", "shorts", t],
        curated=False,
    )


def _curated_script(entry: dict) -> Script:
    topic = entry["title"]
    tags = list(entry.get("tags", []))
    for base in ("gizemli olaylar", "ilginç gerçekler", "shorts"):
        if base not in tags:
            tags.append(base)
    return Script(
        slug=slugify(topic),
        topic=topic,
        hook=entry["hook"],
        lines=list(entry["lines"]),
        closing=entry["closing"],
        title=entry.get("video_title") or topic,
        tags=tags,
        curated=True,
    )


def build_script(topic: str) -> Script:
    curated = find_curated(topic)
    if curated:
        return _curated_script(curated)
    return _generic_script(topic)


def save_script(script: Script, path: Path) -> None:
    body = ["KANCA:", script.hook, "", "GELİŞME:"]
    body += [f"- {line}" for line in script.lines]
    body += ["", "KAPANIŞ:", script.closing, "", f"Konu: {script.topic}"]
    path.write_text("\n".join(body) + "\n", encoding="utf-8")
