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


def _seconds(value: str | None, fallback: float) -> float:
    """Boş veya sıfır süre değerini varsayılana çevirir."""
    try:
        number = float(str(value).strip())
    except (TypeError, ValueError):
        return fallback
    return number if number > 0 else fallback


def main() -> int:
    parser = argparse.ArgumentParser(description="Videodan dikey klipler keser.")
    parser.add_argument("--url", required=True, help="Video linki: doğrudan dosya veya YouTube.")
    parser.add_argument("--count", type=int, default=4, choices=[1, 2, 3, 4, 6, 10, 25])
    parser.add_argument("--min", default="10", dest="min_s",
                        help="En kısa klip (saniye). Boş veya 0: 10 sn.")
    parser.add_argument("--max", default="60", dest="max_s",
                        help="En uzun klip (saniye). Boş veya 0: 60 sn.")
    parser.add_argument("--face", default="oto",
                        choices=["oto", "sol-ust", "sol-alt", "sag-ust", "sag-alt", "kapali"],
                        help="Yüz kamerası: oto (tüm karede ara) veya köşe; kapali = panel yok.")
    parser.add_argument("--face-size", type=float, default=0.4, choices=[0.35, 0.4, 0.5],
                        help="Yüz kamerası boyutu (ekran yüksekliğinin yüzdesi).")
    parser.add_argument("--hook", default="",
                        help="Kanca yazısı (en fazla 5 kelime). Boşsa konuşmanın en çarpıcı ifadesinden üretilir.")
    args = parser.parse_args()
    args.min_s = _seconds(args.min_s, 10.0)
    args.max_s = _seconds(args.max_s, 60.0)

    if not (0 < args.min_s < args.max_s <= 3600):
        print("HATA: Süre aralığı geçersiz. Alt sınır üst sınırdan küçük olmalı.")
        return 2

    problem = download_mod.validate(args.url)
    if problem:
        print(problem)
        return 2

    try:
        face = None if args.face == "kapali" else args.face
        result = pipeline.make_clips(
            args.url, args.count, args.min_s, args.max_s, "cli",
            progress=lambda p, m: print(f"{p:5.1f}% {m}", flush=True),
            face_region=face,
            face_size=args.face_size,
            hook=args.hook or None,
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
