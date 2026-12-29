"""Konu geçmişi: kalıcı kullanılan listesi ve tekrar önleme.

Slug üretimi tek yerde: slugify(). Hem senaryo slug'ı hem yayındaki video
klasörü eşleştirmesi aynı fonksiyonu kullanır. Eşleştirme hem slug hem de
başlık üzerinden yapılır; yayındaki videos/<tarih>-<slug>/ klasörleri ve
metadata.json alanları taranır.
"""
from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path


def slugify(text: str, max_len: int = 48) -> str:
    text = text.replace("ı", "i").replace("İ", "I")
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = text.lower()
    text = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    return (text[:max_len].rstrip("-")) or "video"


def normalize(text: str) -> str:
    text = text.casefold().replace("ı", "i").replace("i̇", "i")
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


def name_keys(text: str) -> set[str]:
    """Bir adı hem slug hem normalize edilmiş başlık olarak anahtarlar."""
    text = str(text or "")
    keys: set[str] = set()
    slug = slugify(text)
    if slug and slug != "video":
        keys.add(slug)
    norm = normalize(text)
    if norm:
        keys.add(norm)
    return keys


def entries(data: dict) -> list[dict]:
    return [
        entry
        for entry in (data.get("topics") or [])
        if isinstance(entry, dict) and str(entry.get("title") or "").strip()
    ]


def _entry_names(entry: dict) -> list[str]:
    names: list[str] = []
    for name in [entry.get("title", ""), *entry.get("aliases", [])]:
        norm = normalize(str(name))
        if norm and norm not in names:
            names.append(norm)
    return names


def entry_keys(entry: dict) -> set[str]:
    keys: set[str] = set()
    for name in [entry.get("title", ""), *entry.get("aliases", [])]:
        keys |= name_keys(str(name))
    return keys


_FOLDER_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}-(.*)$")


def folder_slug(name: str) -> str:
    """videos/2026-12-29-isik-kirliligi -> isik-kirliligi"""
    match = _FOLDER_DATE.match(name)
    return match.group(1) if match else name


def _read_meta(folder: Path) -> dict:
    path = folder / "metadata.json"
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def published_items(videos_dir: Path | str | None) -> list[dict]:
    """Yayındaki her video klasöründen eşleştirme anahtarı ve konu etiketi."""
    if not videos_dir:
        return []
    root = Path(videos_dir)
    if not root.is_dir():
        return []
    items: list[dict] = []
    for folder in sorted((p for p in root.iterdir() if p.is_dir()), key=lambda p: p.name):
        slug = folder_slug(folder.name)
        meta = _read_meta(folder)
        names: list[str] = []

        def add_name(value: str) -> None:
            norm = normalize(value)
            if norm and norm not in names:
                names.append(norm)

        add_name(slug.replace("-", " "))
        keys = name_keys(slug.replace("-", " "))
        keys.add(slugify(slug))
        for field in ("slug", "topic", "title"):
            value = str(meta.get(field) or "").strip()
            if value:
                keys |= name_keys(value)
                add_name(value)
        keys = {key for key in keys if key and key != "video"}
        label = str(
            meta.get("topic") or meta.get("title") or slug.replace("-", " ")
        ).strip()
        items.append(
            {"folder": folder.name, "slug": slug, "label": label, "keys": keys, "names": names}
        )
    return items


def published_keys(videos_dir: Path | str | None) -> set[str]:
    keys: set[str] = set()
    for item in published_items(videos_dir):
        keys |= item["keys"]
    return keys


def _names_match(names: list[str], other_names: list[str]) -> bool:
    """Başlık eşleşmesi: tam eşitlik veya kelime sınırında içerme."""
    for name in names:
        if len(name) < 4:
            continue
        padded = f" {name} "
        for other in other_names:
            if padded in f" {other} ":
                return True
    return False


def _matches(
    keys: set[str],
    names: list[str],
    done_keys: set[str],
    done_names: list[str],
) -> bool:
    if keys & done_keys:
        return True
    return _names_match(names, done_names)


def used_list(data: dict) -> list[str]:
    used = data.get("used")
    if not isinstance(used, list):
        return []
    return [str(item).strip() for item in used if str(item).strip()]


def used_keys(used: list[str]) -> set[str]:
    keys: set[str] = set()
    for title in used:
        keys |= name_keys(title)
    return keys


def _used_names(used: list[str]) -> list[str]:
    names: list[str] = []
    for title in used:
        norm = normalize(title)
        if norm and norm not in names:
            names.append(norm)
    return names


def backfill_used(data: dict, videos_dir: Path | str | None = None) -> list[str]:
    """Yayındaki videolardan kullanılmış konuları geriye dönük ekler.

    Liste yalnız büyür; hiçbir kayıt silinmez ve sıfırlanmaz.
    """
    used = used_list(data)
    done_keys = used_keys(used)
    done_names = _used_names(used)
    items = published_items(videos_dir)
    if not items:
        return used
    pub_keys: set[str] = set()
    pub_names: list[str] = []
    for item in items:
        pub_keys |= item["keys"]
        for name in item["names"]:
            if name not in pub_names:
                pub_names.append(name)

    # 1) Havuzdaki konular: slug veya başlık eşleşiyorsa kullanılmış say.
    for entry in entries(data):
        title = str(entry["title"]).strip()
        ekeys = entry_keys(entry)
        enames = _entry_names(entry)
        if _matches(ekeys, enames, pub_keys, pub_names) and not _matches(
            ekeys, enames, done_keys, done_names
        ):
            used.append(title)
            done_keys |= ekeys
            for name in enames:
                if name not in done_names:
                    done_names.append(name)

    # 2) Havuzda olmayan eski videolar (ör. elle verilen konular).
    for item in items:
        if _matches(item["keys"], item["names"], done_keys, done_names):
            continue
        label = item["label"]
        if not label:
            continue
        used.append(label)
        done_keys |= item["keys"] | name_keys(label)
        for name in item["names"] + [normalize(label)]:
            if name and name not in done_names:
                done_names.append(name)
    return used


def remaining_titles(data: dict, videos_dir: Path | str | None = None) -> list[str]:
    """Havuzda henüz kullanılmamış ve yayında olmayan konular."""
    used = used_list(data)
    done_keys = used_keys(used) | published_keys(videos_dir)
    done_names = _used_names(used)
    for item in published_items(videos_dir):
        for name in item["names"]:
            if name not in done_names:
                done_names.append(name)
    out: list[str] = []
    for entry in entries(data):
        if _matches(entry_keys(entry), _entry_names(entry), done_keys, done_names):
            continue
        out.append(str(entry["title"]).strip())
    return out


def choose(data: dict, videos_dir: Path | str | None = None) -> tuple[str, int, bool]:
    """Sıradaki konuyu seçer: (konu, kalan kullanılmamış sayısı, baştan mı)."""
    pool = [str(entry["title"]).strip() for entry in entries(data)]
    if not pool:
        raise LookupError("topics.json boş.")
    remaining = remaining_titles(data, videos_dir)
    if remaining:
        return remaining[0], len(remaining), False

    # Havuzdaki her konu kullanılmış: en eski kullanılana dön.
    by_key: dict[str, str] = {}
    for entry in entries(data):
        title = str(entry["title"]).strip()
        for key in entry_keys(entry):
            by_key.setdefault(key, title)
    for old in used_list(data):
        for key in name_keys(old):
            if key in by_key:
                return by_key[key], 0, True
    return pool[0], 0, True


def mark_used(data: dict, topic: str, videos_dir: Path | str | None = None) -> list[str]:
    """Konuyu kalıcı kullanılan listesine ekler; liste asla sıfırlanmaz."""
    used = backfill_used(data, videos_dir)
    topic = str(topic or "").strip()
    if not topic:
        return used
    tkeys = name_keys(topic)
    # Zaten listedeyse sona taşı (en son kullanılan en sonda).
    used = [item for item in used if not (name_keys(item) & tkeys)]
    used.append(topic)
    return used
