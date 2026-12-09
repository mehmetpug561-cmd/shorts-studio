"""Video indirme (yt-dlp)."""
from __future__ import annotations

import os
import re
import shutil
from pathlib import Path

from . import config


class DownloadError(RuntimeError):
    pass


def _slug(text: str) -> str:
    text = text.lower()
    text = re.sub(r"[^a-z0-9ğüşıöç ]+", "", text.replace("ı", "i"))
    text = re.sub(r"\s+", "-", text.strip())
    return text[:40].strip("-") or "video"


def download(url: str, work_dir: Path, progress) -> tuple[Path, str]:
    """Videoyu indir. Döner: (dosya yolu, video başlığı)."""
    work_dir.mkdir(parents=True, exist_ok=True)
    out_tpl = str(work_dir / "source.%(ext)s")
    cmd = [
        *config.yt_dlp(),
        "--no-playlist",
        "--no-warnings",
        "--newline",
        "--restrict-filenames",
        "--max-filesize", f"{config.MAX_DOWNLOAD_MB}M",
        "--merge-output-format", "mp4",
        "-f", "bv*[ext=mp4][height<=1080]+ba[ext=m4a]/b[ext=mp4]/bv*+ba/b",
        "-o", out_tpl,
        "--print", "after_move:%(filepath)s",
    ]
    # İsteğe bağlı çerez dosyası (YouTube bot kontrolü için).
    cookies = os.environ.get("YTDLP_COOKIES", "").strip()
    if cookies and Path(cookies).is_file():
        cmd += ["--cookies", cookies]
    cmd.append(url)
    process = __import__("subprocess").Popen(
        cmd, stdout=__import__("subprocess").PIPE,
        stderr=__import__("subprocess").STDOUT, text=True, bufsize=1,
    )
    title = ""
    assert process.stdout is not None
    for line in process.stdout:
        line = line.strip()
        match = re.search(r"\[download\]\s+([\d.]+)%", line)
        if match:
            progress(float(match.group(1)) * 0.25, "Video indiriliyor...")
        if line.startswith("[download] Destination:"):
            title = Path(line.split(":", 1)[1].strip()).stem
    code = process.wait()
    files = sorted(work_dir.glob("source.*"), key=lambda p: p.stat().st_size, reverse=True)
    if code != 0 or not files:
        raise DownloadError(
            "Video indirilemedi. Link herkese açık mı? Bazı siteler giriş ister."
        )
    video = files[0]
    if video.suffix.lower() != ".mp4":
        converted = work_dir / "source_conv.mp4"
        config.run([config.ffmpeg(), "-y", "-v", "error", "-i", str(video),
                    "-c", "copy", str(converted)])
        video.unlink(missing_ok=True)
        converted.rename(work_dir / "source.mp4")
        video = work_dir / "source.mp4"
    if title:
        slug = _slug(title)
    else:
        slug = _slug(url.rsplit("/", 1)[-1].split("?")[0] or "video")
    return video, slug
