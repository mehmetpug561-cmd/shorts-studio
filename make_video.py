#!/usr/bin/env python3
"""Türkçe YouTube Shorts üretim hattı.

Kullanım:
    python make_video.py --topic "Bermuda Şeytan Üçgeni"
    python make_video.py                 # sıradaki konu topics.json'dan gelir
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from pathlib import Path

from pipeline import config, metadata, music, render, scriptgen, subtitles, tts, visuals


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Türkçe dikey Shorts videosu üretir (yükleme yapmaz).",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--topic", help="Video konusu. Boşsa sıradaki konu seçilir.")
    parser.add_argument(
        "--voice",
        default="kadin",
        choices=["kadin", "erkek", *config.VOICES.values()],
        help="Seslendirme sesi: kadin (tr-TR-EmelNeural) veya erkek (tr-TR-AhmetNeural).",
    )
    parser.add_argument("--no-music", action="store_true", help="Müziği kapat.")
    parser.add_argument("--seed", type=int, help="Görsel rastgeleliği için tohum.")
    parser.add_argument(
        "--out-root", type=Path, default=config.VIDEOS, help="Çıktı klasörü"
    )
    parser.add_argument(
        "--keep-temp", action="store_true", help="Ara dosyaları tmp/ altında bırak."
    )
    return parser.parse_args()


def resolve_voice(value: str) -> str:
    return config.VOICES.get(value, value)


def unique_slug(base: str, out_root: Path) -> str:
    slug = base
    index = 2
    while (out_root / slug).exists():
        slug = f"{base}-{index}"
        index += 1
    return slug


def main() -> int:
    args = parse_args()
    started = time.time()
    voice = resolve_voice(args.voice)

    topic = args.topic.strip() if args.topic else scriptgen.next_topic()
    script = scriptgen.build_script(topic)
    slug = unique_slug(script.slug, args.out_root)
    script.slug = slug

    out_dir = args.out_root / slug
    work = config.TMP / slug
    frames_dir = work / "frames"
    clips_dir = work / "clips"
    for folder in (out_dir, work, frames_dir, clips_dir):
        folder.mkdir(parents=True, exist_ok=True)

    print(f"Konu: {script.topic}")
    print(f"Çıktı: {out_dir}")

    # 1) Seslendirme + kelime zamanlaması
    print("[1/6] Seslendirme (edge-tts)...")
    try:
        narration = tts.narrate(
            script.full_text, work / "narration.mp3", voice=voice, log=print
        )
    except Exception as error:  # noqa: BLE001 - hata kullanıcıya açık yazılır
        print("HATA: Seslendirme başarısız. Video üretilmedi.")
        print(f"  sebep: {error}")
        print("  edge-tts internet bağlantısı ister; anahtar gerekmez.")
        shutil.rmtree(work, ignore_errors=True)
        return 1
    tts.to_wav(narration.audio_path, work / "narration.wav")
    words = tts.shift(narration.words, config.LEAD_SILENCE)

    total = round(
        config.LEAD_SILENCE + narration.duration + config.TAIL_SILENCE, 3
    )
    if total < 30.0:
        print(f"  uyarı: toplam süre {total:.1f} sn, 30 sn altında.")
    scriptgen.save_script(script, out_dir / "script.txt")

    # 2) Altyazı
    print("[2/6] Altyazı (ASS)...")
    captions = subtitles.group_words(words)
    ass_file = work / "subs.ass"
    subtitles.build_ass(captions, ass_file)
    print(f"  {len(captions)} altyazı grubu")

    # 3) Görseller
    print("[3/6] Arka plan görselleri (yerel üretim)...")
    durations = render.plan_scenes(total)
    seed = args.seed if args.seed is not None else abs(hash(slug)) % 100000
    images = visuals.make_scene_set(frames_dir, len(durations), seed)
    print(f"  {len(images)} görsel, sahne süresi {durations[0]:.2f} sn")

    # 4) Sahneler (Ken Burns)
    print("[4/6] Sahneler ve zoom...")
    clips: list[Path] = []
    for index, (image, duration) in enumerate(zip(images, durations)):
        clip = clips_dir / f"clip_{index:02d}.mp4"
        render.scene_clip(image, duration, clip, index)
        clips.append(clip)

    # 5) Müzik
    music_path: Path | None = None
    if not args.no_music:
        print("[5/6] Arka plan müziği...")
        music_path = music.build_music(total, work / "music.wav")

    # 6) Birleştirme
    print("[6/6] Birleştirme ve altyazı yakma...")
    video_path = out_dir / "video.mp4"
    render.assemble(
        clips=clips,
        durations=durations,
        ass_file=ass_file,
        narration_wav=work / "narration.wav",
        music_wav=music_path,
        out=video_path,
        lead=config.LEAD_SILENCE,
        total=total,
        log=print,
    )

    # Doğrulama
    info = render.probe(video_path)
    duration = float(info["format"]["duration"])
    stream = next(s for s in info["streams"] if s["codec_type"] == "video")
    size_mb = video_path.stat().st_size / (1024 * 1024)
    meta = metadata.build(script, duration, voice)
    metadata.save(meta, out_dir / "metadata.json")

    if not args.keep_temp:
        shutil.rmtree(work, ignore_errors=True)

    ok_duration = 30.0 <= duration <= 45.0
    print("")
    print(f"Bitti: {video_path}")
    print(f"  süre     : {duration:.2f} sn {'(30-45 aralığında)' if ok_duration else '(ARALIK DIŞI)'}")
    print(f"  boyut    : {size_mb:.1f} MB")
    print(f"  çözünürlük: {stream['width']}x{stream['height']}")
    print(f"  konu     : {script.topic}")
    print(f"  işlem    : {time.time() - started:.1f} sn")
    print("  dosyalar : video.mp4, script.txt, metadata.json")
    if not ok_duration:
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
