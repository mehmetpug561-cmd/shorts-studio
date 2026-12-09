"""Video indirme: doğrudan dosya linki (HTTP).

YouTube sayfası desteklenmez. Yalnızca tarayıcıda açılan video dosyası
(mp4, webm, mov, m4v) indirilir. İndirme tek denemedir.
"""
from __future__ import annotations

import re
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from . import config

EXAMPLE = "https://media.w3.org/2010/05/sintel/trailer.mp4"
YOUTUBE_MSG = "YouTube linki desteklenmiyor. Doğrudan video dosyası linki kullan. Örnek: " + EXAMPLE
BAD_LINK_MSG = "Link çalışmadı. Doğrudan video dosyası linki kullan (mp4 veya webm). Örnek: " + EXAMPLE

VIDEO_EXT = {".mp4", ".webm", ".mov", ".m4v", ".mkv"}
YOUTUBE_HOSTS = ("youtube.com", "youtu.be", "youtube-nocookie.com")
UA = "Mozilla/5.0 (compatible; shorts-studio/1.0)"


class DownloadError(RuntimeError):
    pass


def normalize(url: str) -> str:
    """Başında http yoksa https ekle."""
    text = (url or "").strip()
    if text and not re.match(r"^[a-z][a-z0-9+.-]*://", text, re.I):
        text = "https://" + text
    return text


def is_youtube(url: str) -> bool:
    host = (urllib.parse.urlparse(normalize(url)).hostname or "").lower()
    return any(host == name or host.endswith("." + name) for name in YOUTUBE_HOSTS)


def validate(url: str) -> str | None:
    """Sorun varsa tek satır Türkçe mesaj döner, sorun yoksa None."""
    text = normalize(url)
    if not re.match(r"^https?://\S+$", text, re.I):
        return BAD_LINK_MSG
    if is_youtube(text):
        return YOUTUBE_MSG
    return None


def _slug(text: str) -> str:
    text = text.lower()
    text = re.sub(r"[^a-z0-9ğüşıöç ]+", "", text.replace("ı", "i"))
    text = re.sub(r"\s+", "-", text.strip())
    return text[:40].strip("-") or "video"


def _save(response, target: Path, progress) -> None:
    limit = int(config.MAX_DOWNLOAD_MB) * 1024 * 1024
    total = int(response.headers.get("content-length") or 0)
    done = 0
    with open(target, "wb") as handle:
        while True:
            chunk = response.read(1 << 20)
            if not chunk:
                break
            done += len(chunk)
            if done > limit:
                raise DownloadError(
                    f"Video çok büyük (en çok {config.MAX_DOWNLOAD_MB} MB). Daha kısa bir video dene."
                )
            handle.write(chunk)
            if total:
                progress(min(24.0, done / total * 24.0), "Video indiriliyor...")


def download(url: str, work_dir: Path, progress) -> tuple[Path, str]:
    """Videoyu indir. Döner: (dosya yolu, video adı (slug))."""
    text = normalize(url)
    problem = validate(text)
    if problem:
        raise DownloadError(problem)

    work_dir.mkdir(parents=True, exist_ok=True)
    request = urllib.request.Request(
        text, headers={"User-Agent": UA, "Accept": "video/*,*/*;q=0.8"}
    )
    try:
        response = urllib.request.urlopen(request, timeout=60)
    except urllib.error.HTTPError as error:
        raise DownloadError(f"Link çalışmadı (HTTP {error.code}). Link herkese açık mı?") from None
    except (urllib.error.URLError, OSError, ValueError):
        raise DownloadError(BAD_LINK_MSG) from None

    with response:
        kind = (response.headers.get("content-type") or "").split(";")[0].strip().lower()
        if kind and not (
            kind.startswith("video/")
            or kind in ("application/octet-stream", "binary/octet-stream", "application/mp4")
        ):
            raise DownloadError(BAD_LINK_MSG)

        name = Path(urllib.parse.urlparse(text).path).name
        suffix = Path(name).suffix.lower()
        if suffix not in VIDEO_EXT:
            suffix = ".mp4"
        target = work_dir / f"source{suffix}"
        try:
            progress(1.0, "Video indiriliyor...")
            _save(response, target, progress)
        except DownloadError:
            target.unlink(missing_ok=True)
            raise
        except (urllib.error.URLError, OSError) as error:
            target.unlink(missing_ok=True)
            raise DownloadError(f"Link çalışmadı: indirme yarıda kesildi ({type(error).__name__}).") from None

    if not target.is_file() or target.stat().st_size < 1024:
        target.unlink(missing_ok=True)
        raise DownloadError(BAD_LINK_MSG)

    if target.suffix.lower() != ".mp4":
        converted = work_dir / "source_conv.mp4"
        try:
            config.run([config.ffmpeg(), "-y", "-v", "error", "-i", str(target),
                        "-c", "copy", str(converted)])
        except Exception:  # noqa: BLE001 - remux olmazsa dosyayı olduğu gibi kullan
            converted.unlink(missing_ok=True)
        else:
            target.unlink(missing_ok=True)
            converted.rename(work_dir / "source.mp4")
            target = work_dir / "source.mp4"

    stem = Path(name).stem or "video"
    slug = _slug(stem.replace("_", " ").replace("-", " "))
    return target, slug
