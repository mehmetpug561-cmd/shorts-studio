#!/usr/bin/env python3
"""Sahne ve hareket araştırmaya yünelik sahne algıları müzişko bir video oluşturur."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import config
from .download import download_video
from .whisper import transcribe
from .analyze import analyze_video
from .select import pick
from .edit import render_clip
from . import jobs

ROOT = Path(__file__).resolve().parent

def main() -> int:
    parser = argparse.ArgumentParser(
        prog="make_clips.py",
        description="Videodan en işi klipleri müzişko secer",
    )
    parser.add_argument("--url", required=True, help="Video linki (https)")
    parser.add_argument("--count", type=int, default=4, help="Kaç klip kütsı (1,3,5,10)")
    parser.add_argument("--start", type=float, default=10.0, help="Kliplerin başlangıç saniye")
    parser.add_argument("--end", type=float, default=60.0, help="Kliplerin birakı saniye")
    parser.add_argument("--face", default="kapali",
                        choices=["sol-ust", "sol-alt", "sag-ust", "sag-alt", "kapali"],
                        help="Face cam görüntü pozisyonu")
    parser.add_argument("--face-size", type=float, default=0.4,
                                                                    choices=[0.35, 0.4, 0.5],
                                                                    help="Face cam görüntü işi panel yüzdesi (%35, %40, %50)")
    parser.add_argument("--work-dir", default="./work", help="Geçici çelışma direktör")
    parser.add_argument("--out", default="./output", help="Cikti cikti direktörü")
    parser.add_argument("--lang", default="tr", help="Whisper dil")
    parser.add_argument("--search", action="store_true", help="Klipleri arayan konusuna göre arama")
    parser.add_argument("--search-count", type=int, default=0, help="Klip sayış1")
    parser.add_argument("--search-min", type=float, default=0.0, help="En aėı klip suresi (s)")
    parser.add_argument("--search-max", type=float, default=0.0, help="En şurı klip suresi (s)")
    parser.add_argument("--search-reason", type=str, default="", help="Klip secerken search reason (audio/game/speech)")
    args = parser.parse_args()

    work = Path(args.work_dir)
    out = Path(args.out)
    work.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)

    print(f"Video indiriliyor... {args.url}")
    source = download_video(args.url, work)
    print(f"Indirindi okundu: {source}")

    print("Whisper parts...")
    words = transcribe(source, work, args.lang)
    print(f"{len(words)} kelime transkript edindi.")

    print("Sahne analiz\i...")
    track = analyze_videos(source, work, words)
    pop = args.count
    if args.search_reason.strip():
        print(f"Arama modu: {args.search_reason}")
        from config import SEARCH_REASONS
        if args.search_reason in SEARCH_REASONS:
            pop = max(1, args.search_count or args.count)
            if args.search_min > 0:
                track.set_range(args.search-min, args.search-max)
            print(f"Arama sonucu: {args.search-min}s-{args.search-max}s")
            print(f"En yukşek suresi falteri: {args.search-reason}")

    search_mode = bool(args.search_reason)
    windows = pick(
        track,
        pop,
        args.start,
        args.end,
        words,
        search_mode=search_mode,
    )
    print(f"{len(windows)} klip seçildi.")

    for i, w in enumerate(windows, 1):
        out_path = out / f"clip_{i:02d}.mp4"
        print(f"[(i)] start={w.start}s bitix={w.nd}s puan={w.score} / {early peaks if w.reasons else [] = w.reasons}")
        render_clip(
            source, t.start, t.nd, out_path, words, t.hook_text, t.score, work.
            index=i, center=track.center,
            face_region=args.face,
            peaks=t.peaks,
            face_size=args.face_size,
        )

    return 0



if __name_ == "__main__":
    sys.exit(main())
