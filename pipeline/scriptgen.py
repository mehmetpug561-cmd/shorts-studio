"""Script creation.

Scripts come from two places:
1. topics.json: curated topics with checked, general facts.
2. A topic typed with --topic or entered in the panel: generated with
   GitHub Models when it is not a curated topic.
   If the model cannot produce a factual answer, generation fails with a
   clear error instead of a generic template.
"""
from __future__ import annotations

import json
import os
import re
import time
import unicodedata
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from . import config


MODEL_ENDPOINTS = [
    "https://models.github.ai/inference/chat/completions",
    "https://models.inference.ai.azure.com/chat/completions",
]
GITHUB_MODELS_MODEL = os.environ.get("GITHUB_MODELS_MODEL", "openai/gpt-4o-mini")
MODEL_FALLBACKS = [
    GITHUB_MODELS_MODEL,
    "openai/gpt-4.1-mini",
    "openai/gpt-4o",
    "openai/gpt-4.1",
]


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
            # Tek ortak kelime (ör. "neden") yanlış eşleşme yapmasın.
            if score >= 2 and (best is None or score > best[0]):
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


def _call_model(topic: str, token: str, model: str, url: str) -> str:
    """Tek model çağrısı. Sorun olursa ScriptGenerationError yükseltir."""
    payload = {
        "model": model,
        "temperature": 0.3,
        "max_tokens": 900,
        "messages": [
            {"role": "system", "content": _SYSTEM_PROMPT},
            {"role": "user", "content": f"Konu: {topic}"},
        ],
    }
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "shorts-studio/1.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=90) as response:
            body = response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace").strip()
        raise ScriptGenerationError(f"HTTP {error.code}: {detail[:200]}") from None
    except (urllib.error.URLError, TimeoutError) as error:
        raise ScriptGenerationError(f"baglanti hatasi: {error}") from None

    if not body.strip():
        raise ScriptGenerationError("bos yanit")
    if len(body) < 20:
        raise ScriptGenerationError(f"kisa yanit: {body[:60]}")
    try:
        data = json.loads(body)
    except json.JSONDecodeError:
        raise ScriptGenerationError(f"JSON degil: {body[:160]}") from None
    try:
        return data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        raise ScriptGenerationError(f"beklenmeyen yanit: {body[:160]}") from None


def _model_script(topic: str) -> Script:
    token = (os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or "").strip()
    if not token:
        raise ScriptGenerationError(
            "Model çağrısı için GITHUB_TOKEN gerekli. GitHub Actions içinde secrets.GITHUB_TOKEN kullanın."
        )

    content = ""
    problems: list[str] = []
    for url in MODEL_ENDPOINTS:
        for model in dict.fromkeys(MODEL_FALLBACKS):
            try:
                content = _call_model(topic, token, model, url)
            except ScriptGenerationError as error:
                problems.append(f"{model}: {error}")
                continue
            if content:
                break
        if content:
            break
    if not content:
        raise ScriptGenerationError(
            "Model çağrısı başarısız: " + " | ".join(problems[-4:])
        )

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
