from __future__ import annotations

import json
import os
import random
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from PIL import Image

from . import config, visuals

IMG_W, IMG_H = visuals.IMG_W, visuals.IMG_H
UA = "shorts-studio/1.0 (https://github.com/mehmetpug561-cmd/shorts-studio)"

API_ATTEMPTS = 3
API_DELAYS = (2.0, 6.0)
# Uç noktalar arası kısa bekleme: 429 (çok istek) hatasını önler.
API_PACE = 0.6

_SUFFIXES = (
    " close up", " close-up", " closeup", " detail", " detailed",
    " hd", " 4k", " background", " wallpaper",
)


def _get_json(url: str, headers: dict | None = None):
    """JSON döndürür; 429 / 5xx / ağ hatasında bekleyip yeniden dener."""
    last_error: Exception | None = None
    for attempt in range(API_ATTEMPTS):
        try:
            req = urllib.request.Request(
                url, headers={"User-Agent": UA, **(headers or {})}
            )
            with urllib.request.urlopen(req, timeout=25) as resp:
                return json.loads(resp.read())
        except urllib.error.HTTPError as error:
            last_error = error
            if error.code == 429 or error.code >= 500:
                if attempt < len(API_DELAYS):
                    time.sleep(API_DELAYS[attempt])
                    continue
            return None
        except Exception as error:  # noqa: BLE001 - ağ hatası çeşitli
            last_error = error
            if attempt < len(API_DELAYS):
                time.sleep(API_DELAYS[attempt])
    if last_error is not None:
        print(f"    görsel arama hatası: {last_error}")
    return None


def _download(url: str, target: Path) -> bool:
    for attempt in range(2):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = resp.read()
            if len(data) < 1024:
                return False
            target.write_bytes(data)
            return True
        except urllib.error.HTTPError as error:
            if error.code == 429 and attempt == 0:
                time.sleep(2.0)
                continue
            return False
        except Exception:
            return False
    return False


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


def _keyword_variants(keyword: str) -> list[str]:
    """Arama için anahtar kelimeyi sadeleştirir.

    "cargo ship atlantic ocean close up" gibi uzun ifadeler Wikimedia'da
    sonuç bulamaz; sırayla ekleri atıp kısaltılmış halleri denenir.
    """
    base = " ".join(keyword.split())
    variants = [base]
    stripped = base
    changed = True
    while changed:
        changed = False
        low = stripped.casefold()
        for suffix in _SUFFIXES:
            if low.endswith(suffix) and len(stripped) - len(suffix) >= 3:
                stripped = stripped[: -len(suffix)].strip()
                variants.append(stripped)
                changed = True
                break
    words = stripped.split()
    for size in (4, 3, 2):
        if len(words) > size:
            variants.append(" ".join(words[:size]))
    # Tekrarsız, sıralı liste
    result: list[str] = []
    seen: set[str] = set()
    for item in variants:
        key = item.casefold()
        if item and key not in seen:
            seen.add(key)
            result.append(item)
    return result


def _pexels(
    keyword: str, out_path: Path, key: str, used: set[str]
) -> tuple[bool, str]:
    # Fotoğraf denemesi
    try:
        url = "https://api.pexels.com/v1/search?" + urllib.parse.urlencode(
            {"query": keyword, "per_page": 1, "orientation": "portrait"}
        )
        data = _get_json(url, {"Authorization": key}) or {}
        photos = data.get("photos") or []
        if photos:
            src_url = photos[0].get("src", {}).get("large2x") or photos[0].get("src", {}).get("large")
            if src_url and src_url not in used and _download(src_url, out_path.with_suffix(".src.jpg")):
                if _crop_to_vertical(out_path.with_suffix(".src.jpg"), out_path):
                    out_path.with_suffix(".src.jpg").unlink(missing_ok=True)
                    used.add(src_url)
                    return True, "pexels:photo"
    except Exception:
        pass
    # Video karesi denemesi
    try:
        url = "https://api.pexels.com/videos/search?" + urllib.parse.urlencode(
            {"query": keyword, "per_page": 1, "orientation": "portrait"}
        )
        data = _get_json(url, {"Authorization": key}) or {}
        videos = data.get("videos") or []
        if videos:
            files = videos[0].get("video_files") or []
            mp4s = [f for f in files if f.get("file_type") == "video/mp4"]
            if mp4s:
                mp4s.sort(key=lambda f: f.get("width", 0) * f.get("height", 0), reverse=True)
                src_url = mp4s[0].get("link")
                if src_url and src_url not in used and _download(src_url, out_path.with_suffix(".src.mp4")):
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
                        used.add(src_url)
                        return True, "pexels:video-frame"
    except Exception:
        pass
    return False, ""


def _wikimedia(
    keyword: str, out_path: Path, used: set[str]
) -> tuple[bool, str]:
    params = {
        "action": "query",
        "generator": "search",
        "gsrsearch": keyword,
        "gsrnamespace": "6",
        "gsrlimit": "8",
        "prop": "imageinfo",
        "iiprop": "url|mime",
        "iiurlwidth": "1440",
        "format": "json",
    }
    url = "https://commons.wikimedia.org/w/api.php?" + urllib.parse.urlencode(params)
    data = _get_json(url)
    time.sleep(API_PACE)
    pages = (data or {}).get("query", {}).get("pages") or {}
    for page in pages.values():
        info = (page.get("imageinfo") or [{}])[0]
        mime = info.get("mime", "")
        if not mime.startswith("image/"):
            continue
        src = info.get("thumburl") or info.get("url")
        if not src or src in used:
            continue
        if _download(src, out_path.with_suffix(".src.jpg")):
            if _crop_to_vertical(out_path.with_suffix(".src.jpg"), out_path):
                out_path.with_suffix(".src.jpg").unlink(missing_ok=True)
                used.add(src)
                return True, "wikimedia"
    return False, ""


def _openverse(
    keyword: str, out_path: Path, used: set[str]
) -> tuple[bool, str]:
    """Anahtarsız yedek kaynak: Openverse (Flickr, Wikimedia, NASA...)."""
    params = {
        "q": keyword,
        "page_size": "8",
        "license_type": "commercial",
        "mature": "false",
    }
    url = "https://api.openverse.org/v1/images/?" + urllib.parse.urlencode(params)
    data = _get_json(url)
    time.sleep(API_PACE)
    results = (data or {}).get("results") or []
    for item in results:
        for field in ("url", "thumbnail"):
            src = (item.get(field) or "").strip()
            if not src or src in used:
                continue
            if _download(src, out_path.with_suffix(".src.jpg")):
                if _crop_to_vertical(out_path.with_suffix(".src.jpg"), out_path):
                    out_path.with_suffix(".src.jpg").unlink(missing_ok=True)
                    used.add(src)
                    return True, "openverse"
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
    used: set[str] = set()
    for i, kw in enumerate(keywords):
        keyword = (kw or "").strip()
        if not keyword:
            keyword = "abstract background"
        out_path = out_dir / f"scene_{i:02d}.jpg"
        source = ""
        ok = False

        for variant in _keyword_variants(keyword):
            if pexels_key:
                ok, source = _pexels(variant, out_path, pexels_key, used)
                if ok:
                    break
            ok, source = _wikimedia(variant, out_path, used)
            if ok:
                break
            ok, source = _openverse(variant, out_path, used)
            if ok:
                break
            if i:
                time.sleep(API_PACE)

        if not ok:
            # fallback: yerel üretilmiş görsel
            palette = visuals.PALETTES[i % len(visuals.PALETTES)]
            style = ["stars", "rings", "grid", "topo", "rain", "orbs", "geometry"][i % 7]
            visuals.make_scene(out_path, palette, style, rng.randint(0, 10**6))
            source = "local-generated"
            ok = True
        print(f"  sahne {i:02d} [{source}] {keyword}")
        paths.append(out_path)
        meta.append({"scene": i, "keyword": keyword, "source": source, "file": out_path.name})
    return paths, meta
