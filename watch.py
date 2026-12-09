#!/usr/bin/env python3
"""Kanal izleme.

YouTube kanal RSS'ini okur ve son işlenen videodan yeni bir video var mı bakar.
Bu sürüm indirme yapmaz: yeni video yalnız kaydedilir.

    python3 watch.py check     # yeni video var mı (JSON yazar, GitHub çıktısı da yazar)
    python3 watch.py mark --video-id ID --title "Başlık"   # videoyu işlendi sayar

Ayarlar config.json içinde: watch.enabled, watch.channel_id.
Ortam değişkenleri ayarı geçersiz kılar: WATCH_ENABLED=1/0, WATCH_CHANNEL_ID.
Boş ortam değişkeni ayarı geçersiz kılmaz.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CONFIG = ROOT / "config.json"
STATE = ROOT / "state.json"
FEED = "https://www.youtube.com/feeds/videos.xml?channel_id={channel}"
ATOM = "{http://www.w3.org/2005/Atom}"
YT = "{http://www.youtube.com/xml/schemas/2015}"
UA = "Mozilla/5.0 (compatible; shorts-studio-watch/1.0)"


def load_json(path: Path, default: dict) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def write_outputs(values: dict) -> None:
    """GitHub Actions adımları arasında değer aktar."""
    out = os.environ.get("GITHUB_OUTPUT")
    if not out:
        return
    with open(out, "a", encoding="utf-8") as fh:
        for key, value in values.items():
            text = str(value).replace("\n", " ")
            fh.write(f"{key}={text}\n")


def settings() -> tuple[bool, str]:
    config = load_json(CONFIG, {})
    watch = config.get("watch", {}) if isinstance(config, dict) else {}
    enabled = bool(watch.get("enabled", False))
    channel = str(watch.get("channel_id", "") or "").strip()
    override = os.environ.get("WATCH_ENABLED", "").strip()
    if override:
        enabled = override in ("1", "true", "on", "yes")
    if os.environ.get("WATCH_CHANNEL_ID", "").strip():
        channel = os.environ["WATCH_CHANNEL_ID"].strip()
    return enabled, channel


def fetch_feed(channel: str) -> list[dict]:
    request = urllib.request.Request(FEED.format(channel=channel), headers={"User-Agent": UA})
    with urllib.request.urlopen(request, timeout=30) as response:
        body = response.read()
    root = ET.fromstring(body)
    videos = []
    for entry in root.findall(f"{ATOM}entry"):
        video_id = (entry.findtext(f"{YT}videoId") or "").strip()
        if not video_id:
            continue
        videos.append(
            {
                "video_id": video_id,
                "title": (entry.findtext(f"{ATOM}title") or "").strip(),
                "published": (entry.findtext(f"{ATOM}published") or "").strip(),
                "url": f"https://www.youtube.com/watch?v={video_id}",
            }
        )
    return videos


def processed_ids(state: dict) -> list[str]:
    ids = [str(x) for x in state.get("processed", []) if x]
    last = str(state.get("last_video_id", "") or "")
    if last and last not in ids:
        ids.insert(0, last)
    return ids


def check() -> int:
    enabled, channel = settings()
    if not enabled:
        print("Kanal izleme kapalı (config.json → watch.enabled).")
        write_outputs({"new": "false", "reason": "kapalı"})
        return 0
    if not channel:
        print("Kanal kimliği yok (config.json → watch.channel_id).")
        write_outputs({"new": "false", "reason": "kanal kimliği yok"})
        return 0

    try:
        videos = fetch_feed(channel)
    except Exception as error:  # noqa: BLE001 - hata kullanıcıya yazılır
        print(f"RSS okunamadı: {error}")
        write_outputs({"new": "false", "reason": f"RSS hatası: {error}"})
        return 0

    if not videos:
        print("Kanaldan video dönmedi.")
        write_outputs({"new": "false", "reason": "video yok"})
        return 0

    state = load_json(STATE, {})
    seen = set(processed_ids(state))
    fresh = [v for v in videos if v["video_id"] not in seen]
    if not fresh:
        print(f"Yeni video yok. Son video: {videos[0]['video_id']}")
        write_outputs({"new": "false", "reason": "yeni video yok"})
        return 0

    newest = fresh[0]
    print(f"Yeni video: {newest['title']} ({newest['video_id']})")
    print("İndirme kapalı, doğrudan link gerekli.")
    write_outputs(
        {
            "new": "true",
            "video_id": newest["video_id"],
            "url": newest["url"],
            "title": newest["title"],
            "published": newest["published"],
        }
    )
    print(json.dumps(newest, ensure_ascii=False))
    return 0


def mark(video_id: str, title: str) -> int:
    state = load_json(STATE, {})
    ids = [video_id, *[x for x in processed_ids(state) if x != video_id]]
    state = {
        "last_video_id": video_id,
        "last_title": title.strip(),
        "processed": ids[:50],
        "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"İşlendi olarak yazıldı: {video_id}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="YouTube kanal izleme.")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check", help="Yeni video var mı bakar.")
    mark_parser = sub.add_parser("mark", help="Videoyu işlendi sayar.")
    mark_parser.add_argument("--video-id", required=True)
    mark_parser.add_argument("--title", default="")
    args = parser.parse_args()

    if args.command == "check":
        return check()
    if not args.video_id.strip():
        print("HATA: --video-id gerekli.")
        return 1
    return mark(args.video_id.strip(), args.title)


if __name__ == "__main__":
    sys.exit(main())
