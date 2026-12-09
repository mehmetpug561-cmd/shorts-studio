#!/usr/bin/env python3
"""Yayın adımı.

Verilen klasördeki videoyu veya klipleri site klasörüne (gh-pages) kopyalar,
eski büyük klasörleri temizler ve index.html dosyasını yeniden üretir.

Kullanım:
    python3 publish.py --site site --kind video --source videos/<slug>
    python3 publish.py --site site --kind clip  --source output/<slug>
"""
from __future__ import annotations

import argparse
import html
import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

MAX_VIDEOS = 30  # gh-pages üzerinde tutulan en yeni video sayısı
MAX_CLIP_RUNS = 1  # klip çalışmalarından yalnızca sonuncusu tutulur

MONTHS = [
    "Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran",
    "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık",
]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Videoyu veya klipleri yayına yazar.")
    parser.add_argument("--site", type=Path, required=True, help="Site (gh-pages) klasörü.")
    parser.add_argument("--kind", choices=["video", "clip"], required=True, help="İçerik türü.")
    parser.add_argument("--source", type=Path, required=True, help="Kaynak klasör.")
    parser.add_argument("--date", help="Tarih (YYYY-MM-DD). Boşsa bugün (UTC).")
    return parser.parse_args()


def human_date(stamp: str) -> str:
    try:
        day = datetime.strptime(stamp, "%Y-%m-%d")
    except ValueError:
        return stamp
    return f"{day.day} {MONTHS[day.month - 1]} {day.year}"


def read_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def copy_files(source: Path, target: Path, patterns: list[str]) -> list[Path]:
    target.mkdir(parents=True, exist_ok=True)
    copied: list[Path] = []
    for pattern in patterns:
        for item in sorted(source.glob(pattern)):
            if item.is_file() and item.stat().st_size > 0:
                shutil.copy2(item, target / item.name)
                copied.append(target / item.name)
    return copied


def prune_videos(site: Path) -> None:
    root = site / "videos"
    if not root.is_dir():
        return
    folders = sorted((p for p in root.iterdir() if p.is_dir()), key=lambda p: p.name, reverse=True)
    for old in folders[MAX_VIDEOS:]:
        shutil.rmtree(old, ignore_errors=True)


def prune_clips(site: Path) -> None:
    root = site / "klipler"
    if not root.is_dir():
        return
    folders = sorted((p for p in root.iterdir() if p.is_dir()), key=lambda p: p.name, reverse=True)
    for old in folders[MAX_CLIP_RUNS:]:
        shutil.rmtree(old, ignore_errors=True)


def video_entries(site: Path) -> list[dict]:
    root = site / "videos"
    if not root.is_dir():
        return []
    entries = []
    for folder in sorted((p for p in root.iterdir() if p.is_dir()), key=lambda p: p.name, reverse=True):
        meta = read_json(folder / "metadata.json")
        video = folder / "video.mp4"
        if not video.is_file():
            continue
        stamp = folder.name[:10]
        entries.append(
            {
                "folder": folder.name,
                "date": stamp,
                "date_label": human_date(stamp),
                "title": meta.get("title") or meta.get("topic") or folder.name[11:],
                "topic": meta.get("topic", ""),
                "duration": meta.get("duration_seconds"),
                "video": f"videos/{folder.name}/{video.name}",
                "script": f"videos/{folder.name}/script.txt"
                if (folder / "script.txt").is_file()
                else "",
                "size_mb": round(video.stat().st_size / (1024 * 1024), 1),
            }
        )
    return entries


def clip_entries(site: Path) -> list[dict]:
    root = site / "klipler"
    if not root.is_dir():
        return []
    runs = []
    for folder in sorted((p for p in root.iterdir() if p.is_dir()), key=lambda p: p.name, reverse=True):
        info = read_json(folder / "info.json")
        clips = []
        for clip in info.get("clips", []):
            name = clip.get("file", "")
            if not name or not (folder / name).is_file():
                continue
            clips.append(
                {
                    "file": f"klipler/{folder.name}/{name}",
                    "duration": clip.get("duration"),
                    "size_mb": clip.get("size_mb"),
                    "start": clip.get("start"),
                    "end": clip.get("end"),
                }
            )
        if clips:
            stamp = folder.name[:10]
            runs.append(
                {
                    "folder": folder.name,
                    "date_label": human_date(stamp),
                    "source": info.get("source_url", ""),
                    "clips": clips,
                }
            )
    return runs


def build_index(site: Path) -> str:
    videos = video_entries(site)
    runs = clip_entries(site)

    cards = []
    for item in videos:
        duration = f"{float(item['duration']):.0f} sn" if item["duration"] else ""
        script_link = (
            f'<a class="link" href="{html.escape(item["script"])}" download>Senaryo</a>'
            if item["script"]
            else ""
        )
        cards.append(
            f"""
      <article class="card">
        <video src="{html.escape(item['video'])}" controls playsinline preload="metadata"></video>
        <div class="body">
          <h2>{html.escape(item['title'])}</h2>
          <p class="meta">{html.escape(item['date_label'])} · {duration} · {item['size_mb']} MB</p>
          <div class="links">
            <a class="button" href="{html.escape(item['video'])}" download>Videoyu indir</a>
            {script_link}
          </div>
        </div>
      </article>"""
        )

    clip_html = ""
    for run in runs:
        blocks = []
        for index, clip in enumerate(run["clips"], start=1):
            blocks.append(
                f"""
        <article class="card">
          <video src="{html.escape(clip['file'])}" controls playsinline preload="metadata"></video>
          <div class="body">
            <h3>Klip {index:02d}</h3>
            <p class="meta">{float(clip['duration'] or 0):.1f} sn · {clip['size_mb']} MB</p>
            <div class="links">
              <a class="button" href="{html.escape(clip['file'])}" download>Klibi indir</a>
            </div>
          </div>
        </article>"""
            )
        clip_html += f"""
    <section>
      <h2 class="section">Son klipler</h2>
      <p class="hint">{html.escape(run['date_label'])} · yalnızca son klip çalışması yayında</p>
      <div class="grid">{"".join(blocks)}
      </div>
    </section>"""

    empty = (
        '<p class="hint">Henüz video yok. İlk video bu sayfada görünecek.</p>'
        if not videos
        else ""
    )
    count = len(videos)

    return f"""<!DOCTYPE html>
<html lang="tr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="dark">
<title>Shorts Studio</title>
<style>
  :root {{ color-scheme: dark; }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0; padding: 24px 16px 56px;
    background: #0b0d12; color: #e7e9ee;
    font: 16px/1.5 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
  }}
  header {{ max-width: 560px; margin: 0 auto 24px; }}
  h1 {{ margin: 0 0 6px; font-size: 1.6rem; letter-spacing: -0.02em; }}
  .sub {{ margin: 0; color: #9aa3b2; font-size: 0.95rem; }}
  main {{ max-width: 560px; margin: 0 auto; }}
  .grid {{ display: grid; gap: 20px; }}
  .card {{
    background: #141822; border: 1px solid #232936; border-radius: 16px;
    overflow: hidden;
  }}
  video {{
    display: block; width: 100%; max-height: 70vh;
    background: #000; aspect-ratio: 9 / 16; object-fit: contain;
  }}
  .body {{ padding: 14px 16px 16px; }}
  h2 {{ margin: 0 0 6px; font-size: 1.05rem; line-height: 1.35; }}
  h3 {{ margin: 0 0 4px; font-size: 0.95rem; }}
  .meta {{ margin: 0 0 12px; color: #9aa3b2; font-size: 0.85rem; }}
  .links {{ display: flex; flex-wrap: wrap; gap: 10px; }}
  .button {{
    display: inline-block; padding: 10px 16px; border-radius: 10px;
    background: #3b82f6; color: #fff; text-decoration: none;
    font-weight: 600; font-size: 0.92rem;
  }}
  .button:active {{ background: #2563eb; }}
  .link {{ align-self: center; color: #9ec5ff; text-decoration: none; font-size: 0.9rem; }}
  .section {{ margin: 36px 0 4px; font-size: 1.2rem; }}
  .hint {{ margin: 0 0 16px; color: #9aa3b2; font-size: 0.88rem; }}
  footer {{ max-width: 560px; margin: 40px auto 0; color: #6b7484; font-size: 0.8rem; }}
</style>
</head>
<body>
<header>
  <h1>Shorts Studio</h1>
  <p class="sub">Her gün 09:00'da (İstanbul) yeni bir kısa video.</p>
</header>
<main>
  <section>
    <h2 class="section">Videolar</h2>
    <p class="hint">En yeni video en üstte. Toplam {count} video.</p>
    {empty}
    <div class="grid">{"".join(cards)}
    </div>
  </section>
  {clip_html}
</main>
<footer>Bu sayfa GitHub Pages üzerinde yayınlanır. Videolar her gün otomatik üretilir.</footer>
</body>
</html>
"""


def main() -> int:
    args = parse_args()
    source = args.source
    if not source.is_dir():
        print(f"HATA: kaynak klasör yok: {source}")
        return 1

    stamp = args.date or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    slug = source.name
    site = args.site
    site.mkdir(parents=True, exist_ok=True)
    (site / ".nojekyll").write_text("", encoding="utf-8")

    if args.kind == "video":
        if not (source / "video.mp4").is_file():
            print(f"HATA: video.mp4 yok: {source}")
            return 1
        target = site / "videos" / f"{stamp}-{slug}"
        copied = copy_files(source, target, ["video.mp4", "script.txt", "metadata.json"])
        prune_videos(site)
    else:
        target = site / "klipler" / f"{stamp}-{slug}"
        copied = copy_files(source, target, ["*.mp4", "*.txt", "info.json"])
        if not any(p.suffix == ".mp4" for p in copied):
            print(f"HATA: klip mp4 yok: {source}")
            return 1
        prune_clips(site)

    (site / "index.html").write_text(build_index(site), encoding="utf-8")
    size = sum(p.stat().st_size for p in copied) / (1024 * 1024)
    print(f"Yayına yazıldı: {target.relative_to(site)} ({len(copied)} dosya, {size:.1f} MB)")
    print(f"index.html güncellendi: {site / 'index.html'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
