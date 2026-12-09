#!/usr/bin/env python3
"""Konu sırası: her gün bir sonraki konu.

Sıra topics.json içindeki "used" listesinde tutulur.

    python3 rotate_topic.py            # sıradaki konuyu yazar (dosyayı değiştirmez)
    python3 rotate_topic.py --commit --topic "Arıların Dansı"   # konuyu kullanıldı sayar

Listedeki tüm konular kullanıldıysa sıra baştan başlar.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

TOPICS = Path(__file__).resolve().parent / "topics.json"


def load() -> dict:
    with TOPICS.open(encoding="utf-8") as fh:
        return json.load(fh)


def save(data: dict) -> None:
    TOPICS.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def titles(data: dict) -> list[str]:
    return [entry["title"] for entry in data.get("topics", []) if entry.get("title")]


def pick(data: dict) -> str:
    all_titles = titles(data)
    if not all_titles:
        raise SystemExit("HATA: topics.json boş.")
    used = [t for t in data.get("used", []) if t in all_titles]
    remaining = [t for t in all_titles if t not in used]
    if not remaining:
        # Liste bitti: baştan başla.
        remaining = all_titles
    return remaining[0]


def main() -> int:
    parser = argparse.ArgumentParser(description="Sıradaki konuyu seçer veya kullanıldı sayar.")
    parser.add_argument("--commit", action="store_true", help="Konuyu used listesine ekleyip dosyayı yazar.")
    parser.add_argument("--topic", help="Kullanıldı sayılacak konu (--commit ile).")
    parser.add_argument("--reset", action="store_true", help="Kullanılan konu listesini sıfırlar.")
    args = parser.parse_args()

    data = load()

    if args.reset:
        data["used"] = []
        save(data)
        print("Konu sırası sıfırlandı.")
        return 0

    if args.commit:
        topic = (args.topic or "").strip()
        if not topic:
            print("HATA: --commit için --topic gerekir.")
            return 1
        all_titles = titles(data)
        used = [t for t in data.get("used", []) if t in all_titles]
        if len(used) >= len(all_titles):
            used = []
        if topic not in used:
            used.append(topic)
        data["used"] = used
        save(data)
        print(f"Kullanıldı: {topic} ({len(used)}/{len(all_titles)})")
        return 0

    print(pick(data))
    return 0


if __name__ == "__main__":
    sys.exit(main())
