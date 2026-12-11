from __future__ import annotations

import hashlib
import json
import os
import random
from pathlib import Path

import urllib.parse
import urllib.request

from PIL import Image

from . import config, visuals

IMG_W, IMG_H = visuals.IMG_W, visuals.IMG_H
UA = "shorts-studio/1.0"


def _download(url: str, target: Path) -> bool:
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = resp.read()
        if len(data) < 1024:
            return False
        target.write_bytes(data)
        return True
    except Exception:
        return False


def _digest(path: Path) -> str:
    try:
        return hashlib.md5(path.read_bytes()).hexdigest()
    except Exception:
        return ""


def _crop_to_vertical(src: Path, dst: Path) -> bool:
    try:
        with Image.open(src) as im:
            im = im.convert("RGB")
            w, h = im.size
            target_ratio = IMG_W / IMG_H
            if w / h > target_ratio:
                new_w = int(h * target_ratio)
                left = (w - new_w) // 2
                im = im.crop((left, 0, left + new_w, h))
            else:
                new_h = int(w / target_ratio)
                top = (h - new_h) // 2
                im = im.crop((0, top, w, top + new_h))
            im = im.resize((IMG_W, IMG_H), Image.LANCZOS)
            im.save(dst, "JPEG", quality=92)
            return True
    except Exception:
        return False


def _pexels(keyword: str, out_path: Path, key: str) -> tuple[bool, str]:
    try:
        url = "https://api.pexels.com/v1/search?" + urllib.parse.urlencode(
            {"query": keyword, "per_page": 1, "orientation": "portrait"}
        )
        req = urllib.request.Request(url, headers={"Authorization": key, "User-Agent": UA})
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read())
        photos = data.get("photos") or []
        if photos:
            src_url = photos[0].get("src", {}).get("large2x") or photos[0].get("src", {}).get("large")
            if src_url and _download(src_url, out_path.with_suffix(".src.jpg")):
                if _crop_to_vertical(out_path.with_suffix(".src.jpg"), out_path):
                    out_path.with_suffix(".src.jpg").unlink(missing_ok=True)
                    return True, "pexels:photo"
    except Exception:
        pass
    try:
        url = "https://api.pexels.com/videos/search?" + urllib.parse.urlencode(
            {"query": keyword, "per_page": 1, "orientation": "portrait"}
        )
        req = urllib.request.Request(url, headers={"Authorization": key, "User-Agent": UA})
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read())
        videos = data.get("videos") or []
        if videos:
            files = videos[0].get("video_files") or []
            mp4s = [f for f in files if f.get("file_type") == "video/mp4"]
            if mp4s:
                mp4s.sort(key=lambda f: f.get("width", 0) * f.get("height", 0), reverse=True)
                src_url = mp4s[0].get("link")
                if src_url and _download(src_url, out_path.with_suffix(".src.mp4")):
                    import subprocess
                    subprocess.run(
                        [config.ffmpeg(), "-y", "-v", "error", "-ss", "1", "-i",
                         str(out_path.with_suffix(".src.mp4")), "-frames:v", "1",
                         str(out_path.with_suffix(".src.jpg"))],
                        check=True, capture_output=True,
                    )
                    if _crop_to_vertical(out_path.with_suffix(".src.jpg"), out_path):
                        out_path.with_suffix(".src.jpg").unlink(missing_ok=True)
                        out_path.with_suffix(".src.mp4").unlink(missing_ok=True)
                        return True, "pexels:video-frame"
    except Exception:
        pass
    return False, ""


def _openverse(keyword: str, out_path: Path, used: set[str] | None = None) -> tuple[bool, str]:
    """Openverse (anahtarsız) üzerinden gerçek fotoğraf arar."""
    try:
        params = {
            "q": keyword,
            "page_size": "10",
            "license_type": "all",
            "orientation": "tall",
            "mature": "false",
        }
        url = "https://api.openverse.org/v1/images/?" + urllib.parse.urlencode(params)
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read())
        skip_words = (
            "diagram", "schema", "chart", "label", "map of", "poster", "flyer",
            "exhibition", "gallery", "print", "sale", "cover", "banner",
            "infographic", "illustration of", "drawing of", "poster for",
        )
        for item in (data.get("results") or []):
            src = item.get("url")
            if not src:
                continue
            source_name = str(item.get("source") or "").casefold()
            if "wikimedia" in source_name:
                continue
            title = str(item.get("title") or "").casefold()
            if any(word in title for word in skip_words):
                continue
            if str(item.get("mature") or "false").casefold() == "true":
                continue
            if int(item.get("width") or 0) < 1000:
                continue
            if _download(src, out_path.with_suffix(".src.jpg")):
                if _crop_to_vertical(out_path.with_suffix(".src.jpg"), out_path):
                    out_path.with_suffix(".src.jpg").unlink(missing_ok=True)
                    digest = _digest(out_path)
                    if used is not None and digest in used:
                        continue
                    if used is not None:
                        used.add(digest)
                    return True, "openverse"
    except Exception:
        pass
    return False, ""


def _wikimedia(keyword: str, out_path: Path, used: set[str] | None = None) -> tuple[bool, str]:
    queries = [keyword]
    words = keyword.split()
    if len(words) > 2:
        queries.append(" ".join(words[:2]))
    if len(words) > 1:
        queries.append(words[0])
    allowed = ("image/jpeg", "image/png", "image/webp")
    for query in queries:
        try:
            params = {
                "action": "query",
                "generator": "search",
                "gsrsearch": f"{query} filetype:bitmap",
                "gsrnamespace": "6",
                "gsrlimit": "8",
                "prop": "imageinfo",
                "iiprop": "url|mime|size",
                "iiurlwidth": "1600",
                "format": "json",
            }
            url = "https://commons.wikimedia.org/w/api.php?" + urllib.parse.urlencode(params)
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=20) as resp:
                data = json.loads(resp.read())
            pages = (data.get("query") or {}).get("pages") or {}
            for page in pages.values():
                info = (page.get("imageinfo") or [{}])[0]
                mime = info.get("mime", "")
                if mime not in allowed:
                    continue
                if int(info.get("width") or 0) < 1000:
                    continue
                src = info.get("thumburl") or info.get("url")
                if not src:
                    continue
                if _download(src, out_path.with_suffix(".src.jpg")):
                    if _crop_to_vertical(out_path.with_suffix(".src.jpg"), out_path):
                        out_path.with_suffix(".src.jpg").unlink(missing_ok=True)
                        digest = _digest(out_path)
                        if used is not None and digest in used:
                            continue
                        if used is not None:
                            used.add(digest)
                        return True, "wikimedia"
        except Exception:
            continue
    return False, ""


def fetch_scene_images(
    keywords: list[str],
    out_dir: Path,
    seed: int = 0,
    pexels_key: str | None = None,
) -> tuple[list[Path], list[dict]]:
    out_dir.mkdir(parents=True, exist_ok=True)
    if pexels_key is None:
        pexels_key = os.environ.get("PEXELS_API_KEY", "").strip() or None
    rng = random.Random(seed)
    paths: list[Path] = []
    meta: list[dict] = []
    seen_queries: dict[str, int] = {}
    used_images: set[str] = set()
    for i, kw in enumerate(keywords):
        keyword = (kw or "").strip()
        if not keyword:
            keyword = "abstract background"
        repeats = seen_queries.get(keyword, 0)
        seen_queries[keyword] = repeats + 1
        if repeats:
            variants = ["close up", "detail", "macro", "background", "science", "abstract"]
            keyword = f"{keyword} {variants[(repeats - 1) % len(variants)]}"
        out_path = out_dir / f"scene_{i:02d}.jpg"
        source = ""
        ok = False
        if pexels_key:
            ok, source = _pexels(keyword, out_path, pexels_key)
        if not ok:
            ok, source = _openverse(keyword, out_path, used_images)
        if not ok:
            ok, source = _wikimedia(keyword, out_path, used_images)
        if not ok:
            palette = visuals.PALETTES[i % len(visuals.PALETTES)]
            style = ["stars", "rings", "grid", "topo", "rain", "orbs", "geometry"][i % 7]
            visuals.make_scene(out_path, palette, style, rng.randint(0, 10**6))
            source = "local-generated"
            ok = True
        paths.append(out_path)
        meta.append({"scene": i, "keyword": keyword, "source": source, "file": out_path.name})
    return paths, meta
