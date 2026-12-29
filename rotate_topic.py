#!/usr/bin/env python3
"""Konu sırası: her gün bir sonraki konu; konular tekrar etmez.

Sıra topics.json içindeki "used" listesinde kalıcı olarak tutulur.
Seçimde ayrıca yayındaki videolara (videos/<tarih>-<slug>/ ve metadata.json)
bakılır; slug veya başlık eşleşen konu atlanır.

    python3 rotate_topic.py [--videos-dir site/videos]   # sıradaki konu
    python3 rotate_topic.py --commit --topic "..."        # kullanıldı say
    python3 rotate_topic.py --backfill [--videos-dir ...]  # used listesini doldur

stdout yalnız konu adını içerir; uyarılar stderr'e yazılır.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from pipeline import topics as topic_history

TOPICS = Path(__file__).resolve().parent / "topics.json"

LOW_POOL_LIMIT = 3


def load() -> dict:
    with TOPICS.open(encoding="utf-8") as fh:
        return json.load(fh)


def save(data: dict) -> None:
    TOPICS.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def warn(message: str) -> None:
    print(f"::warning::{message}", file=sys.stderr)


def warn_if_low(remaining: int, total: int, restarted: bool, title: str) -> None:
    if restarted:
        warn(
            "Konu havuzu bitti: kullanılmamış yeni konu kalmadı. "
            f"Sıra '{title}' ile baştan başlıyor. "
            "topics.json dosyasına yeni konu ekleyin."
        )
    elif remaining == 0:
        warn(
            f"Havuzda kullanılmamış konu kalmadı (0/{total}). "
            "Sıradaki seçim baştan başlayacak; topics.json dosyasına yeni konu ekleyin."
        )
    elif remaining < LOW_POOL_LIMIT:
        warn(
            f"Havuzda kullanılmamış sadece {remaining} konu kaldı ({total} konudan). "
            "topics.json dosyasına yeni konu ekleyin."
        )


def main() -> int:
    parser = argparse.ArgumentParser(description="Sıradaki konuyu seçer veya kullanıldı sayar.")
    parser.add_argument("--commit", action="store_true", help="Konuyu used listesine ekleyip dosyayı yazar.")
    parser.add_argument("--topic", help="Kullanıldı sayılacak konu (--commit ile).")
    parser.add_argument("--reset", action="store_true", help="Kullanılan konu listesini sıfırlar.")
    parser.add_argument(
        "--videos-dir",
        help="Yayındaki video klasörleri (ör. site/videos); tekrar kontrolü için okunur.",
    )
    parser.add_argument(
        "--backfill",
        action="store_true",
        help="Yayındaki videolardan used listesini geriye dönük doldurup dosyayı yazar.",
    )
    args = parser.parse_args()

    data = load()
    videos_dir = args.videos_dir
    total = len(topic_history.entries(data))

    if args.reset:
        data["used"] = []
        save(data)
        print("Konu sırası sıfırlandı.")
        return 0

    if args.backfill:
        data["used"] = topic_history.backfill_used(data, videos_dir)
        save(data)
        remaining = len(topic_history.remaining_titles(data, videos_dir))
        print(f"Kullanılan konu listesi: {len(data['used'])} kayıt", file=sys.stderr)
        warn_if_low(remaining, total, False, "")
        return 0

    if args.commit:
        topic = (args.topic or "").strip()
        if not topic:
            print("HATA: --commit için --topic gerekir.")
            return 1
        data["used"] = topic_history.mark_used(data, topic, videos_dir)
        save(data)
        remaining = len(topic_history.remaining_titles(data, videos_dir))
        print(
            f"Kullanıldı: {topic} (havuzda kullanılmamış {remaining}/{total})",
            file=sys.stderr,
        )
        warn_if_low(remaining, total, False, "")
        return 0

    # Seçim: used listesi yayındaki videolarla birlikte değerlendirilir.
    data["used"] = topic_history.backfill_used(data, videos_dir)
    try:
        title, remaining, restarted = topic_history.choose(data, videos_dir)
    except LookupError as error:
        print(f"HATA: {error}", file=sys.stderr)
        return 1
    print(
        f"Kullanılmamış konu: {remaining}/{total}"
        + (" (havuz baştan başlıyor)" if restarted else ""),
        file=sys.stderr,
    )
    warn_if_low(remaining, total, restarted, title)
    print(title)
    return 0


if __name__ == "__main__":
    sys.exit(main())
