#!/usr/bin/env python3
"""Yayının kısmi klon sürümü.

gh-pages dalı ~1,2 GB olduğu için yayın adımı mp4'leri indirmeden kısmi klon
kullanır (blobless + sparse). Bu sürüm, mp4'ü indirilmemiş eski video ve klip
klasörlerini metadata.json ve info.json üzerinden listeler. Şablon, stil ve
JS üretimi için publish.py'yi aynen kullanır.

Kullanım:
    python3 publish_sparse.py --site site --kind video --source videos/<slug>
"""
from __future__ import annotations

import html
import shutil
import subprocess
import sys
from pathlib import Path

import publish


def drop_from_index(site: Path, rel: str) -> None:
    """Kısmi klonda mp4 indirilmediği için klasörü git dizininden de düşür."""
    try:
        subprocess.run(
            ["git", "-C", str(site), "rm", "-r", "-q", "--cached", "--ignore-unmatch", "--", rel],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError:
        pass


def prune_videos(site: Path, keep: str) -> None:
    """Yeni klasör her zaman kalır; yalnız eskiler silinir."""
    root = site / "videos"
    if not root.is_dir():
        return
    folders = [p for p in root.iterdir() if p.is_dir() and p.name != keep]
    folders.sort(key=lambda p: p.name, reverse=True)
    for old in folders[max(0, publish.MAX_VIDEOS - 1):]:
        shutil.rmtree(old, ignore_errors=True)
        drop_from_index(site, f"videos/{old.name}")


def prune_clips(site: Path, keep: str) -> None:
    """Yeni klasör her zaman kalır; yalnız eskiler silinir."""
    root = site / "klipler"
    if not root.is_dir():
        return
    folders = [p for p in root.iterdir() if p.is_dir() and p.name != keep]
    folders.sort(key=lambda p: p.name, reverse=True)
    for old in folders[max(0, publish.MAX_CLIP_RUNS - 1):]:
        shutil.rmtree(old, ignore_errors=True)
        drop_from_index(site, f"klipler/{old.name}")


def video_entries(site: Path) -> list[dict]:
    root = site / "videos"
    if not root.is_dir():
        return []
    entries = []
    for folder in sorted((p for p in root.iterdir() if p.is_dir()), key=lambda p: p.name, reverse=True):
        meta = publish.read_json(folder / "metadata.json")
        video = folder / "video.mp4"
        # mp4 indirilmediyse klasör metadata.json'dan tanınır.
        if not video.is_file() and not meta:
            continue
        stamp = folder.name[:10]
        entries.append(
            {
                "folder": folder.name,
                "date_label": publish.human_date(stamp),
                "title": meta.get("title") or meta.get("topic") or folder.name[11:],
                "duration": meta.get("duration_seconds"),
                "video": f"videos/{folder.name}/{video.name}",
                "script": f"videos/{folder.name}/script.txt"
                if (folder / "script.txt").is_file()
                else "",
                "size_mb": round(video.stat().st_size / (1024 * 1024), 1)
                if video.is_file()
                else None,
                "quality_pass": meta.get("quality_pass", True),
                "quality_notes": meta.get("quality_notes", []),
            }
        )
    return entries


def clip_entries(site: Path) -> list[dict]:
    root = site / "klipler"
    if not root.is_dir():
        return []
    runs = []
    for folder in sorted((p for p in root.iterdir() if p.is_dir()), key=lambda p: p.name, reverse=True):
        info = publish.read_json(folder / "info.json")
        clips = []
        for clip in info.get("clips", []):
            name = clip.get("file", "")
            # Klip mp4'ü indirilmediyse info.json'daki kayıt yeterli.
            if not name or (not (folder / name).is_file() and not info):
                continue
            frame = clip.get("frame") or ""
            check = clip.get("check") or {}
            clips.append(
                {
                    "file": f"klipler/{folder.name}/{name}",
                    "duration": clip.get("duration"),
                    "size_mb": clip.get("size_mb"),
                    "hook": clip.get("hook") or "",
                    "poster": f"klipler/{folder.name}/{frame}"
                    if frame and (folder / frame).is_file()
                    else "",
                    "check_notes": check.get("notes") or [],
                }
            )
        if clips:
            runs.append(
                {
                    "folder": folder.name,
                    "date_label": publish.human_date(folder.name[:10]),
                    "source": info.get("source_url", ""),
                    "note": info.get("whisper_note", ""),
                    "clips": clips,
                }
            )
    return runs


def video_cards(entries: list[dict]) -> str:
    cards = []
    for item in entries:
        parts = [item["date_label"]]
        if item.get("duration"):
            parts.append(f"{float(item['duration']):.0f} sn")
        if item.get("size_mb"):
            parts.append(f"{item['size_mb']} MB")
        meta_line = html.escape(" · ".join(parts))
        script_link = (
            f'<a class="link" href="{html.escape(item["script"])}" download>Senaryo</a>'
            if item["script"]
            else ""
        )
        quality_html = ""
        if not item.get("quality_pass", True):
            notes = ", ".join(item.get("quality_notes", []))
            quality_html = (
                f'<p class="meta" style="color:var(--warn)">Kalite kapısı geçmedi: '
                f"{html.escape(notes)}</p>"
            )
        cards.append(
            f"""
      <article class="card">
        <video src="{html.escape(item['video'])}" controls playsinline preload="metadata"></video>
        <div class="body">
          <h3>{html.escape(item['title'])}</h3>
          <p class="meta">{meta_line}</p>
          {quality_html}
          <div class="links">
            <a class="button" href="{html.escape(item['video'])}" download>Videoyu indir</a>
            {script_link}
          </div>
        </div>
      </article>"""
        )
    return "".join(cards)


def main() -> int:
    publish.video_entries = video_entries
    publish.clip_entries = clip_entries
    publish.video_cards = video_cards
    publish.prune_videos = prune_videos
    publish.prune_clips = prune_clips
    return publish.main()


if __name__ == "__main__":
    sys.exit(main())
