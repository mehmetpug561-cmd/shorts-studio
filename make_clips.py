#!/usr/bin/env python3
"""Klip kesici komut satırı aracı.

Örnek:
    python3 make_clips.py --url "https://media.w3.org/2010/05/sintel/trailer.mp4" --count 2
"""
from __future__ import annotations

import argparse
import json
import sys

from klip import download as download_mod
from klip import pipeline


def main() -> int:
    parser = argparse.ArgumentParser(description="Videodan dikey klipler keser.")
    parser.add_argument("--url", required=True, help="Doğrudan video dosyası linki (mp4/webm).")
    parser.add_argument("--count", type=int, default=4, choices=[1, 2, 3, 4, 6, 10, 25])
    parser.add_argument("--min", type=float, default=10.0, dest="min_s",
                        help="En kısa klip (saniye).")
    parser.add_argument("--max", type=float, default=60.0, dest="max_s",
                        help="En uzun klip (saniye).")
    args = parser.parse_args()

    if not (1 <= args.min_s < args.max_s <= 600):
        print("HATA: Süre aralığı geçersiz. Alt sınır üst sınırdan küçük olmalı.")
        return 2

    problem = download_mod.validate(args.url)
    if problem:
        print(problem)
        return 2

    try:
        result = pipeline.make_clips(
            args.url, args.count, args.min_s, args.max_s, "cli",
            progress=lambda p, m: print(f"{p:5.1f}% {m}", flush=True),
        )
    except Exception as error:  # noqa: BLE001
        print(f"HATA: {error}")
        return 1

    print("")
    print(f"{result['clip_count']} klip hazır: output/{result['folder']}/")
    for clip in result["clips"]:
        print(
            f"  {clip['file']}: {clip['start']:.1f}-{clip['end']:.1f} sn "
            f"({clip['duration']:.1f} sn), puan {clip['score']}, {clip['size_mb']} MB"
        )
    print(f"  zip: {result['folder']}/clips.zip ({result['zip_size_mb']} MB)")
    print(f"  not: {result['whisper_note']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
