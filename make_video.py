#!/usr/bin/env python3
"""Türkçe YouTube Shorts üretim hattı.

Kullanım:
    python make_video.py --topic "Bermuda Şeytan Üçgeni"
    python make_video.py                 # sıradaki konu topics.json'dan gelir
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
import time
from pathlib import Path

from klip.progress import publish_progress
from pipeline import config, metadata, music, render, scriptgen, scene_images, subtitles, tts, visuals


def mark(percent: float, message: str) -> None:
    """Panel için gerçek ilerleme: progress.json (kind=video)."""
    publish_progress(percent, message, kind="video")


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
        "--out-root", type=Path, default=config.VIDEOS, help="Çıktı klasörü."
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
    try:
        script = scriptgen.build_script(topic)
    except scriptgen.ScriptGenerationError as error:
        print("HATA: Senaryo üretilemedi. Video üretilmedi.")
        print(f"  sebep: {error}")
        return 1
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
    mark(35, "Senaryo hazır")

    # 1) Seslendirme + kelime zamanlaması
    print(f"[1/6] Seslendirme (edge-tts)...")
    mark(42, "Seslendirme hazırlanıyor")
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
    if total > 44.5:
        # Ses kırpılmaz: konuşmanın sonu kesilmesin diye iş burada durur.
        raise RuntimeError(
            f"Ses çok uzun: {total:.1f} sn (üst sınır 44.5 sn). Video yayınlanmadı."
        )
    if total < 30.0:
        print(f"  uyarı: toplam süre {total:.1f} sn, 30 sn altında.")
    scriptgen.save_script(script, out_dir / "script.txt")
    mark(50, "Seslendirme bitti")

    # 2) Altyazı
    print("[2/6] Altyazı (ASS)...")
    captions = subtitles.group_words(words)
    ass_file = work / "subs.ass"
    subtitles.build_ass(captions, ass_file)
    print(f"  {len(captions)} altyazı grubu")
    mark(56, "Altyazı hazır")

    # 3) Görseller (sahne sahne)
    print("[3/6] Sahne görselleri (Pexels/Wikimedia/yerel)...")
    durations = render.plan_scenes(total)
    seed = args.seed if args.seed is not None else abs(hash(slug)) % 100000
    if script.scenes:
        base_kw = list(script.scenes)
    else:
        base_kw = [script.topic]
    keywords = (base_kw * ((len(durations) // len(base_kw)) + 1))[:len(durations)]
    if not keywords:
        keywords = [script.topic] * len(durations)
    images, scene_meta = scene_images.fetch_scene_images(
        keywords, frames_dir, seed, os.environ.get("PEXELS_API_KEY")
    )
    (out_dir / "scenes.json").write_text(
        json.dumps(scene_meta, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    real_count = sum(1 for m in scene_meta if m.get("source") != "local-generated")
    print(f"  {len(images)} görsel, {real_count} gerçek, sahne süresi {durations[0]:.2f} sn")
    mark(66, f"{len(images)} görsel indirildi")

    # 4) Sahneler (Ken Burns)
    print("[4/6] Sahneler ve zoom...")
    clips: list[Path] = []
    for index, (image, duration) in enumerate(zip(images, durations)):
        clip = clips_dir / f"clip_{index:02d}.mp4"
        render.scene_clip(image, duration, clip, index)
        clips.append(clip)
    mark(78, "Sahneler hazır")

    # 5) Müzik
    music_path: Path | None = None
    if not args.no_music:
        print("[5/6] Arka plan müziği...")
        music_path = music.build_music(total, work / "music.wav")

    # 6) Birleştirme
    print("[6/6] Birleştirme ve altyazı yakma...")
    mark(86, "Birleştiriliyor")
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

    # Konuşma boşlukları: 1 sn üstü uyarı, 1.5 sn üstü hata.
    longest_gap = render.longest_silence(video_path)
    print(f"  en uzun boşluk: {longest_gap:.2f} sn")

    # Kalite kapısı (real_count yukarıda bir kez hesaplandı)
    word_count = len(script.full_text.split())
    real_ratio = (real_count / len(scene_meta)) if scene_meta else 0.0
    quality_notes: list[str] = []
    if not (90 <= word_count <= 110):
        quality_notes.append(f"kelime sayısı aralık dışı: {word_count} (hedef 90-110)")
    if real_ratio < 0.7:
        quality_notes.append(f"gerçek görsel oranı düşük: {real_ratio:.0%} (hedef >=70%)")
    if any(not (m.get("keyword") or "").strip() for m in scene_meta):
        quality_notes.append("boş anahtar kelime var")
    if longest_gap > 1.5:
        raise RuntimeError(
            f"Konuşmada {longest_gap:.2f} sn boşluk var; üst sınır 1.5 sn. Video yayınlanmadı."
        )
    if longest_gap > 1.0:
        quality_notes.append(f"uzun sessizlik: {longest_gap:.2f} sn")

    # Nedensellik ve sayı kontrolü (model ile üretilen senaryolar için)
    full_text = script.full_text
    causality_markers = ("çünkü", "bu yüzden", "sayesinde")
    causality_count = sum(full_text.casefold().count(marker) for marker in causality_markers)
    number_count = len(re.findall(r"\d+(?:[.,]\d+)?", full_text))
    if not script.curated:
        if causality_count < 3:
            quality_notes.append(f"nedensellik ifadesi az: {causality_count} (hedef >=3)")
        if number_count < 2:
            quality_notes.append(f"sayısal gerçek az: {number_count} (hedef >=2)")
        topic_low = script.topic.casefold()
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", full_text) if s.strip()]
        if "neden" in topic_low:
            if not any(s.casefold().startswith("çünkü") for s in sentences):
                quality_notes.append("'neden' sorusuna 'çünkü' ile başlayan cevap yok")
        elif "nasıl" in topic_low:
            if causality_count < 1:
                quality_notes.append("'nasıl' sorusuna nedensellik açıklaması yok")

    # altyazı senkronu: son altyazı bitişi ses süresi + lead ile uyumlu olmalı
    try:
        last_caption_end = captions[-1].end if captions else 0.0
        if abs(last_caption_end - (narration.duration + config.LEAD_SILENCE)) > 2.0:
            quality_notes.append("altyazı/ses senkronu uyumsuz")
    except Exception:
        pass
    quality_pass = not quality_notes

    meta = metadata.build(script, duration, voice)
    meta["quality_pass"] = quality_pass
    meta["quality_notes"] = quality_notes
    meta["scene_count"] = len(scene_meta)
    meta["real_image_count"] = real_count
    meta["longest_silence"] = round(longest_gap, 2)
    metadata.save(meta, out_dir / "metadata.json")

    if not args.keep_temp:
        shutil.rmtree(work, ignore_errors=True)

    ok_duration = 30.0 <= duration <= 45.0
    mark(100, "Bitti")
    print("")
    print(f"Bitti: {video_path}")
    print(f"  süre     : {duration:.2f} sn {'(30-45 aralığında)' if ok_duration else '(ARALIK DIŞI)'}")
    print(f"  boyut    : {size_mb:.1f} MB")
    print(f"  çözünürlük: {stream['width']}x{stream['height']}")
    print(f"  konu     : {script.topic}")
    print(f"  boşluk   : en uzun {longest_gap:.2f} sn")
    print(f"  kalite   : {'GEÇTİ' if quality_pass else 'GEÇMEDİ - ' + '; '.join(quality_notes)}")
    print(f"  süre     : {time.time() - started:.1f} sn işlem")
    print(f"  dosyalar : video.mp4, script.txt, metadata.json, scenes.json")
    if not quality_pass or not ok_duration:
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
