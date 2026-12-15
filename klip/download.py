"""Video indirme: doğrudan dosya linki (HTTP) ve yt-dlp destekli siteler.

Doğrudan video dosyası (mp4, webm, mov, m4v, mkv) HTTP ile indirilir.
YouTube ve benzeri sayfa linkleri yt-dlp ile indirilir. İndirme yarıda kalırsa
kaldığı yerden devam eder, üç kez denenir.
"""
from __future__ import annotations

import importlib.util
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from . import config

EXAMPLE = "https://media.w3.org/2010/05/sintel/trailer.mp4"
YT_TOOL_MSG = (
    "YouTube linki için indirici kurulu değil (yt-dlp). "
    "Doğrudan video dosyası linki kullan. Örnek: " + EXAMPLE
)
BAD_LINK_MSG = "Link çalışmadı. Doğrudan video dosyası linki kullan (mp4 veya webm). Örnek: " + EXAMPLE

VIDEO_EXT = {".mp4", ".webm", ".mov", ".m4v", ".mkv"}
YOUTUBE_HOSTS = ("youtube.com", "youtu.be", "youtube-nocookie.com")
SWISSTRANSFER_HOSTS = ("swisstransfer.com",)
SWISSTRANSFER_API = "https://www.swisstransfer.com/api/1/links/{link}/files/{file}"
SWISSTRANSFER_PAGE = "https://www.swisstransfer.com/dl/{link}"
SWISSTRANSFER_REFRESH = 2   # imzalı adres dolarsa kaç kez tazelenecek
UA = "Mozilla/5.0 (compatible; shorts-studio/1.0)"
BROWSER_UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
ATTEMPTS = 3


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


def yt_dlp_ready() -> bool:
    try:
        return importlib.util.find_spec("yt_dlp") is not None
    except Exception:  # noqa: BLE001
        return False


def swisstransfer_link(url: str) -> str | None:
    """SwissTransfer sayfa linkinden link kimliğini çıkar (\".../dl/{uuid}\")."""
    parsed = urllib.parse.urlparse(normalize(url))
    host = (parsed.hostname or "").lower()
    if not any(host == name or host.endswith("." + name) for name in SWISSTRANSFER_HOSTS):
        return None
    match = re.match(
        r"^/dl/([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})/?$",
        parsed.path or "",
    )
    return match.group(1) if match else None


def is_swisstransfer(url: str) -> bool:
    return swisstransfer_link(url) is not None


def _direct_file(url: str) -> bool:
    if is_swisstransfer(url):
        return True
    suffix = Path(urllib.parse.urlparse(url).path).suffix.lower()
    return suffix in VIDEO_EXT


def validate(url: str) -> str | None:
    """Sorun varsa tek satır Türkçe mesaj döner, sorun yoksa None."""
    text = normalize(url)
    if not re.match(r"^https?://\S+$", text, re.I):
        return BAD_LINK_MSG
    if is_youtube(text) and not yt_dlp_ready():
        return YT_TOOL_MSG
    if not _direct_file(text) and not yt_dlp_ready():
        return BAD_LINK_MSG
    return None


def _slug(text: str) -> str:
    text = text.lower()
    text = re.sub(r"[^a-z0-9ğüşıöç ]+", "", text.replace("ı", "i"))
    text = re.sub(r"\s+", "-", text.strip())
    return text[:40].strip("-") or "video"


def _save(response, target: Path, progress) -> None:
    limit = int(config.MAX_DOWNLOAD_MB) * 1024 * 1024
    total = int(response.headers.get("content-length") or 0)
    done = target.stat().st_size if target.exists() else 0
    with open(target, "ab") as handle:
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


def _http_download(url: str, work_dir: Path, progress) -> tuple[Path, str]:
    name = Path(urllib.parse.urlparse(url).path).name
    suffix = Path(name).suffix.lower()
    if suffix not in VIDEO_EXT:
        suffix = ".mp4"
    target = work_dir / f"source{suffix}"
    target.unlink(missing_ok=True)
    progress(1.0, "Video indiriliyor...")

    last_error: Exception | None = None
    for attempt in range(1, ATTEMPTS + 1):
        headers = {"User-Agent": UA, "Accept": "video/*,*/*;q=0.8"}
        have = target.stat().st_size if target.exists() else 0
        if have:
            headers["Range"] = f"bytes={have}-"
        request = urllib.request.Request(url, headers=headers)
        try:
            response = urllib.request.urlopen(request, timeout=60)
            with response:
                kind = (response.headers.get("content-type") or "").split(";")[0].strip().lower()
                if kind and not (
                    kind.startswith("video/")
                    or kind in ("application/octet-stream", "binary/octet-stream", "application/mp4")
                ):
                    target.unlink(missing_ok=True)
                    raise DownloadError(BAD_LINK_MSG)
                if have and response.status != 206:
                    target.unlink(missing_ok=True)
                _save(response, target, progress)
        except DownloadError:
            raise
        except urllib.error.HTTPError as error:
            last_error = error
            if error.code in (401, 403, 404, 410):
                target.unlink(missing_ok=True)
                raise DownloadError(
                    f"Link çalışmadı (HTTP {error.code}). Link herkese açık mı?"
                ) from None
        except (urllib.error.URLError, OSError, ValueError) as error:
            last_error = error
        if target.is_file() and target.stat().st_size > 1024:
            break
        if attempt < ATTEMPTS:
            time.sleep(2 * attempt)

    if not target.is_file() or target.stat().st_size < 1024:
        target.unlink(missing_ok=True)
        detail = type(last_error).__name__ if last_error else "bilinmeyen hata"
        raise DownloadError(f"Link çalışmadı: indirme tamamlanmadı ({detail}).")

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


def _fetch_text(url: str) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": BROWSER_UA, "Accept": "*/*"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read().decode("utf-8", errors="replace")


def _swiss_file(html: str) -> tuple[str, str, int]:
    """Sayfa HTML'indeki transfer bilgisinden dosya kimliği, adı ve boyutu."""
    match = re.search(r'"files"\s*:\s*\[(.*?)\]\s*,\s*"track_downloads"', html, re.S)
    block = match.group(1) if match else html
    files = []
    for item in re.finditer(r"\{[^{}]*\}", block):
        chunk = item.group(0)
        ident = re.search(r'"id"\s*:\s*"([0-9a-fA-F-]{36})"', chunk)
        path = re.search(r'"(?:path|title)"\s*:\s*"((?:[^"\\]|\\.)*)"', chunk)
        if not ident or not path:
            continue
        try:
            name = json.loads('"' + path.group(1) + '"')
        except ValueError:
            name = path.group(1)
        size = re.search(r'"size"\s*:\s*(\d+)', chunk)
        files.append((ident.group(1), name, int(size.group(1)) if size else 0))
    if not files:
        raise DownloadError("SwissTransfer linki çözülemedi. Link herkese açık mı?")
    videos = [f for f in files if Path(f[1]).suffix.lower() in VIDEO_EXT]
    return (videos or files)[0]


def _resolve_swisstransfer(link: str) -> tuple[str, str, int]:
    """SwissTransfer linkini imzalı doğrudan dosya adresine çevir.

    Döner: (imzalı url, dosya adı, bayt cinsinden boyut).
    """
    try:
        page = _fetch_text(SWISSTRANSFER_PAGE.format(link=link))
    except (urllib.error.URLError, OSError, ValueError):
        raise DownloadError("SwissTransfer sayfası açılamadı. Link herkese açık mı?") from None
    file_id, name, size = _swiss_file(page)
    api = SWISSTRANSFER_API.format(link=link, file=file_id)
    try:
        payload = json.loads(_fetch_text(api))
    except (urllib.error.URLError, OSError, ValueError):
        raise DownloadError("SwissTransfer dosya adresi alınamadı. Link süresi dolmuş olabilir.") from None
    data = payload.get("data") if isinstance(payload, dict) else None
    signed = (data or {}).get("url") if isinstance(data, dict) else None
    if payload.get("result") != "success" or not signed:
        raise DownloadError("SwissTransfer dosya adresi alınamadı. Link süresi dolmuş olabilir.")
    return str(signed), name, size


def _ascii_slug(name: str) -> str:
    table = str.maketrans("üöşığçÜÖŞİĞÇ", "uosigcUOSIGC")
    text = name.translate(table).lower()
    return _slug(text.replace("_", " ").replace("-", " "))


def _swisstransfer_download(url: str, work_dir: Path, progress) -> tuple[Path, str]:
    """SwissTransfer linkinden indir; imzalı adres 401/403 verirse tazele."""
    link = swisstransfer_link(url)
    if not link:
        raise DownloadError(BAD_LINK_MSG)
    target = work_dir / "source.mp4"
    target.unlink(missing_ok=True)
    progress(1.0, "Video indiriliyor...")
    signed, name, expected = _resolve_swisstransfer(link)
    refreshes = 0
    tries = 0
    last_error: Exception | None = None
    while tries < 8:
        tries += 1
        have = target.stat().st_size if target.exists() else 0
        if expected and have >= expected:
            break
        headers = {"User-Agent": UA, "Accept": "video/*,*/*;q=0.8"}
        if have:
            headers["Range"] = f"bytes={have}-"
        request = urllib.request.Request(signed, headers=headers)
        try:
            response = urllib.request.urlopen(request, timeout=60)
            with response:
                kind = (response.headers.get("content-type") or "").split(";")[0].strip().lower()
                if kind and not (
                    kind.startswith("video/")
                    or kind in ("application/octet-stream", "binary/octet-stream", "application/mp4")
                ):
                    target.unlink(missing_ok=True)
                    raise DownloadError(BAD_LINK_MSG)
                if have and response.status != 206:
                    target.unlink(missing_ok=True)
                _save(response, target, progress)
        except DownloadError:
            raise
        except urllib.error.HTTPError as error:
            last_error = error
            if error.code in (401, 403) and refreshes < SWISSTRANSFER_REFRESH:
                refreshes += 1
                progress(1.0, "Video indiriliyor... (link tazelendi)")
                try:
                    signed, name2, expected2 = _resolve_swisstransfer(link)
                except DownloadError:
                    raise
                name = name2 or name
                expected = expected2 or expected
                continue
            if error.code == 416 and expected and have >= expected:
                break
            target.unlink(missing_ok=True)
            raise DownloadError(
                f"Link çalışmadı (HTTP {error.code}). Link herkese açık mı?"
            ) from None
        except (urllib.error.URLError, OSError, ValueError) as error:
            last_error = error
        size = target.stat().st_size if target.exists() else 0
        if expected and size >= expected:
            break
        if size > 1024 and (not expected or size < expected):
            # Yarım kaldı (bağlantı koptu veya imzalı adres doldu): tazele ve devam et.
            if refreshes < SWISSTRANSFER_REFRESH:
                refreshes += 1
                progress(1.0 + min(22.0, size / max(expected or size, 1) * 22.0), "Video indiriliyor... (link tazelendi)")
                try:
                    signed, name2, expected2 = _resolve_swisstransfer(link)
                except DownloadError:
                    raise
                name = name2 or name
                expected = expected2 or expected
                continue
            if tries < 8:
                time.sleep(2)
                continue
            break
        if tries < 8:
            time.sleep(2)
    size = target.stat().st_size if target.exists() else 0
    if size < 1024:
        target.unlink(missing_ok=True)
        detail = type(last_error).__name__ if last_error else "bilinmeyen hata"
        raise DownloadError(f"Link çalışmadı: indirme tamamlanmadı ({detail}).")
    if expected and size < expected:
        target.unlink(missing_ok=True)
        raise DownloadError(
            f"İndirme yarım kaldı ({size // (1024 * 1024)} / {expected // (1024 * 1024)} MB)."
        )
    return target, _ascii_slug(Path(name).stem)


def _site_download(url: str, work_dir: Path, progress) -> tuple[Path, str]:
    """yt-dlp ile sayfa linkini (YouTube dahil) indir."""
    try:
        import yt_dlp
    except Exception:  # noqa: BLE001
        raise DownloadError(YT_TOOL_MSG) from None

    def hook(data) -> None:
        if data.get("status") != "downloading":
            return
        total = data.get("total_bytes") or data.get("total_bytes_estimate") or 0
        done = data.get("downloaded_bytes") or 0
        if total:
            progress(min(24.0, done / total * 24.0), "Video indiriliyor...")

    opts = {
        "outtmpl": str(work_dir / "source.%(ext)s"),
        "format": "bv*[height<=1080][ext=mp4]+ba[ext=m4a]/b[ext=mp4]/b",
        "merge_output_format": "mp4",
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "max_filesize": int(config.MAX_DOWNLOAD_MB) * 1024 * 1024,
        "retries": ATTEMPTS,
        "fragment_retries": ATTEMPTS,
        "socket_timeout": 30,
        "progress_hooks": [hook],
        "nocheckcertificate": True,
    }
    progress(1.0, "Video indiriliyor...")
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)
    except DownloadError:
        raise
    except Exception as error:  # noqa: BLE001
        raise DownloadError(
            f"Video indirilemedi: {str(error)[:200]}. Link herkese açık mı?"
        ) from None

    target = work_dir / "source.mp4"
    if not target.is_file():
        found = sorted(work_dir.glob("source.*"))
        found = [p for p in found if p.suffix.lower() in VIDEO_EXT]
        if not found:
            raise DownloadError(BAD_LINK_MSG)
        target = found[0]
        if target.suffix.lower() != ".mp4":
            converted = work_dir / "source_conv.mp4"
            try:
                config.run([config.ffmpeg(), "-y", "-v", "error", "-i", str(target),
                            "-c", "copy", str(converted)])
            except Exception:  # noqa: BLE001
                converted.unlink(missing_ok=True)
            else:
                target = converted
        if target != work_dir / "source.mp4":
            final = work_dir / "source.mp4"
            final.unlink(missing_ok=True)
            target.rename(final)
            target = final
    if target.stat().st_size < 1024:
        target.unlink(missing_ok=True)
        raise DownloadError(BAD_LINK_MSG)

    title = str((info or {}).get("title") or "").strip()
    slug = _slug(title.replace("_", " ").replace("-", " ")) if title else "video"
    return target, slug


def download(url: str, work_dir: Path, progress) -> tuple[Path, str]:
    """Videoyu indir. Döner: (dosya yolu, video adı (slug))."""
    text = normalize(url)
    problem = validate(text)
    if problem:
        raise DownloadError(problem)

    work_dir.mkdir(parents=True, exist_ok=True)
    if is_swisstransfer(text):
        return _swisstransfer_download(text, work_dir, progress)
    if is_youtube(text) or not _direct_file(text):
        return _site_download(text, work_dir, progress)
    try:
        return _http_download(text, work_dir, progress)
    except DownloadError:
        # Doğrudan indirme olmadıysa site indiricisiyle bir kez dene.
        if yt_dlp_ready():
            progress(1.0, "Doğrudan indirme olmadı, sayfa olarak deneniyor...")
            for old in work_dir.glob("source.*"):
                old.unlink(missing_ok=True)
            return _site_download(text, work_dir, progress)
        raise
