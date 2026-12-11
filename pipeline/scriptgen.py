"""Senaryo üretimi.

Senaryo iki yerden gelir:
1. topics.json: doğrulanmış hazır konular.
2. --topic veya panelden yazılan konu: hazır konu değilse model ile üretilir
   (github.ai, yoksa anahtarsız pollinations).
"""
from __future__ import annotations

import json
import re
import time
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from . import config
from .models import ModelError, generate


class ScriptGenerationError(Exception):
    """Raised when a script cannot be produced."""


class InsufficientInfoError(ScriptGenerationError):
    """Raised when the topic has no usable factual answer."""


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
    scenes: list[str] = field(default_factory=list)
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


_SYSTEM_PROMPT = """Sen Türkçe YouTube Shorts senaryo yazarısın.
Yalnızca geçerli bir JSON nesnesi döndür; başka metin yazma.

JSON alanları:
{
  "ok": true,
  "reason": "",
  "title": "video başlığı",
  "hook": "ilk 3 saniyede okunacak kanca",
  "lines": ["cümle", "cümle", "..."],
  "closing": "tek cümle kapanış",
  "tags": ["etiket", "..."],
  "scenes": ["english search phrase", "..."]
}

Kurallar:
- Konu "neden" veya "nasıl" sorusu ise cevabı doğrudan ver: en az 3 somut sebep.
  Her sebep tek cümlede ve nedensellik açık olsun ("çünkü", "bu yüzden", "sayesinde").
- En az 2 sayısal gerçek yaz (kg, hp, litre, yıl, fiyat, satış adedi gibi).
  Emin değilsen sayı yerine somut bir özellik yaz; uydurma sayı yazma.
- İlk 3 saniyede kanca, sonda tek cümle kapanış.
- Toplam 90-110 kelime, sade Türkçe.
- Dolgu cümle, genel geçer laf, "büyüleyici/şaşırtıcı" gibi boş söz yasak.
- Konu hakkında güvenilir, somut bilgi yoksa ok=false yaz ve reason alanına
  "bu konuda yeterli bilgi üretilemedi" yaz; diğer alanları boş bırak.
- scenes: 6-8 İngilizce görsel arama ifadesi. Marka ve model adı aynen kalsın
  (örnek: "Yamaha MT-09 motorcycle").
- tags: 3-6 Türkçe etiket.
"""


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


# Soru/edat kelimeleri eşleştirmede puan saymaz ("neden", "nasıl" gibi).
_QUESTION_WORDS = {
    "neden", "niye", "nicin", "nasil", "gibi", "acaba", "nedir", "ne", "kim",
    "hangi", "kac", "ki", "mi", "mu", "midir", "misin", "bir", "ve", "ile",
}
# Türkçe çekim ekleri: "gemiler" ~ "gemi", "batmaz" ~ "batmadan".
_SUFFIXES = (
    "madan", "meden", "diklari", "dikleri", "leri", "lari", "lar", "ler",
    "dan", "den", "tan", "ten", "dir", "dur", "da", "de", "ta", "te",
    "nin", "nun", "in", "un", "si", "su", "yi", "yu", "na", "ne", "ya", "ye",
    "maz", "mez", "lik", "luk", "ci", "cu",
)


def _stem(word: str) -> str:
    """Kaba Türkçe gövde: en uzun eki at, en az 3 harf bırak."""
    for suffix in sorted(_SUFFIXES, key=len, reverse=True):
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            return word[: -len(suffix)]
    return word


def _content_stems(text: str) -> list[str]:
    stems: list[str] = []
    for word in _normalize(text).split():
        if len(word) < 3 or word in _QUESTION_WORDS:
            continue
        stem = _stem(word)
        if stem not in stems:
            stems.append(stem)
    return stems


def _stem_hits(want: list[str], got: list[str]) -> int:
    hits = 0
    for stem in want:
        for other in got:
            if stem == other:
                hits += 1
                break
            if len(stem) >= 4 and len(other) >= 4 and (
                stem.startswith(other) or other.startswith(stem)
            ):
                hits += 1
                break
    return hits


def find_curated(topic: str) -> Optional[dict]:
    want = _normalize(topic)
    if not want:
        return None
    want_stems = _content_stems(topic)
    best = None
    for entry in _load_json_topics():
        names = [entry.get("title", ""), *entry.get("aliases", [])]
        for name in names:
            got = _normalize(name)
            if not got:
                continue
            if want == got or want in got or got in want:
                return entry
            if not want_stems:
                continue
            score = _stem_hits(want_stems, _content_stems(name))
            # Tek kelimelik konuda 1, uzun konuda en az 2 ve yarısı eşleşmeli.
            need = 1 if len(want_stems) == 1 else max(2, (len(want_stems) + 1) // 2)
            if score >= need and (best is None or score > best[0]):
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
    curated = _load_json_topics()
    if curated:
        return curated[0]["title"]
    if _load_txt_topics():
        return _load_txt_topics()[0]
    raise RuntimeError("Konu bulunamadı: topics.json veya topics.txt boş.")


def _extract_json(text: str) -> dict:
    text = (text or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1 or end < start:
        raise ScriptGenerationError("Model JSON döndürmedi.")
    try:
        return json.loads(text[start : end + 1])
    except json.JSONDecodeError as error:
        raise ScriptGenerationError(f"Model JSON'u okunamadı: {error}")


def _model_script(topic: str) -> Script:
    # Uçlar ve tüm denemelerin hata raporu pipeline/models.py içinde.
    try:
        content = generate(topic, _SYSTEM_PROMPT)
    except ModelError as error:
        raise ScriptGenerationError(str(error)) from None

    parsed = _extract_json(content)
    if parsed.get("ok") is False:
        reason = str(parsed.get("reason") or "bu konuda yeterli bilgi üretilemedi").strip()
        raise InsufficientInfoError(reason)

    title = str(parsed.get("title") or topic).strip()
    hook = str(parsed.get("hook") or "").strip()
    lines = [str(line).strip() for line in (parsed.get("lines") or []) if str(line).strip()]
    closing = str(parsed.get("closing") or "").strip()
    tags = [str(tag).strip() for tag in (parsed.get("tags") or []) if str(tag).strip()]
    scenes = [str(scene).strip() for scene in (parsed.get("scenes") or []) if str(scene).strip()]

    if not hook or not lines or not closing:
        raise ScriptGenerationError("Model eksik senaryo döndürdü.")
    if len(scenes) < 4:
        raise ScriptGenerationError("Model sahne anahtar kelimesi üretmedi.")

    for base in ("gizemli olaylar", "ilginç gerçekler", "shorts"):
        if base not in tags:
            tags.append(base)

    return Script(
        slug=slugify(topic),
        topic=topic.strip(),
        hook=hook,
        lines=lines,
        closing=closing,
        title=title,
        tags=tags[:15],
        curated=False,
        scenes=scenes,
    )


def _generic_script(topic: str) -> Script:
    """Fact-safe fallback is no longer used for new topics."""
    raise ScriptGenerationError(
        "Bu konu için hazır senaryo yok ve model çağrısı yapılamadı."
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
        scenes=list(entry.get("scenes", [])),
    )


def build_script(topic: str) -> Script:
    curated = find_curated(topic)
    if curated:
        return _curated_script(curated)
    return _model_script(topic.strip())


def save_script(script: Script, path: Path) -> None:
    body = ["KANCA:", script.hook, "", "GELİŞME:"]
    body += [f"- {line}" for line in script.lines]
    body += ["", "KAPANIŞ:", script.closing, "", f"Konu: {script.topic}"]
    path.write_text("\n".join(body) + "\n", encoding="utf-8")
