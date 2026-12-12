"""Klip kesici akışı: indir → analiz → seç → kes → paketle."""
from __future__ import annotations

import json
import re
import shutil
import time
import zipfile
from pathlib import Path

from . import analyze, config, download, edit, join, quality, select, whisper
from .progress import publish_progress
from .whisper import Word


def _speech_peaks(track, words, start, end):
    """Konuşma enerjisi yüksek anlar (punch-in için)."""
    peaks = []
    for word in words:
        if not (start - 0.2 <= word.start <= end):
            continue
        text = word.text.strip()
        if text.endswith(("!", "?")) or (text.isupper() and len(text) > 2):
            peaks.append(word.start)
    levels = getattr(track, "audio", [])
    step = getattr(track, "step", 0.25)
    first = track.index(start)
    last = track.index(end)
    for i in range(first + 1, max(first + 2, last)):
        if i <= 0 or i >= len(levels) - 1:
            continue
        if levels[i] > 0.7 and levels[i] >= levels[i - 1] and levels[i] >= levels[i + 1]:
            t = i * step
            if start <= t <= end:
                peaks.append(t)
    peaks = sorted(set(round(p, 2) for p in peaks))
    filtered = []
    for p in peaks:
        if not filtered or p - filtered[-1] >= 1.5:
            filtered.append(p)
    return filtered[:6]


STOPWORDS = {
    "bir", "ve", "bu", "da", "de", "ile", "için", "ama", "çok", "daha", "gibi",
    "olarak", "ne", "ki", "mi", "mı", "mu", "mü", "the", "and", "you", "that",
}


def _hook_from_speech(words: list[Word], start: float, end: float, limit: int = 3) -> str:
    """Klibin açılış cümlesinden kanca: ilk anlamlı kelimeler."""
    picked: list[str] = []
    for word in words:
        if not (start - 0.2 <= word.start <= end):
            continue
        clean = re.sub(r"[^\wçğıöşüÇĞİÖŞÜ]", "", word.text)
        if len(clean) < 3 or clean.casefold() in STOPWORDS:
            continue
        picked.append(clean)
        if len(picked) >= limit or len(" ".join(picked)) >= 24:
            break
    return " ".join(picked)[:32].strip()


def _hook_words(title: str, words: list[Word], start: float, end: float) -> str:
    spoken = _hook_from_speech(words, start, end)
    if spoken:
        return spoken
    candidates = [
        w for w in re.split(r"\s+", title or "")
        if len(re.sub(r"[^\wçğıöşüÇĞİÖŞÜ]", "", w)) >= 4
        and w.casefold() not in STOPWORDS
        and not re.search(r"\d{3,}|mp4|webm|video|trailer|final", w, re.IGNORECASE)
    ]
    return " ".join(candidates[:2]) or "İZLE"


def _unique_dir(base: Path) -> Path:
    path = base
    index = 2
    while path.exists():
        path = base.with_name(f"{base.name}-{index}")
        index += 1
    path.mkdir(parents=True, exist_ok=True)
    return path


def make_clips(
    url: str,
    count: int,
    min_s: float,
    max_s: float,
    job_id: str,
    progress=print,
    face_region: str | None = None,
    face_size: float = 0.4,
    hook: str | None = None,
) -> dict:
    """Klipleri üret. Hata durumunda Türkçe RuntimeError yükseltir."""
    started = time.time()
    work = config.WORK / job_id
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True, exist_ok=True)

    problem = download.validate(url)
    if problem:
        shutil.rmtree(work, ignore_errors=True)
        raise RuntimeError(problem)

    state = {"last": -100.0}

    def step(percent: float, message: str) -> None:
        """Ekrana yaz ve en az %5 değişimde progress.json'u güncelle."""
        progress(percent, message)
        if percent - state["last"] >= 5 or percent >= 100:
            if publish_progress(percent, message):
                state["last"] = percent

    step(2, "Video indiriliyor...")
    try:
        source, slug = download.download(url, work, progress)
    except download.DownloadError as error:
        raise RuntimeError(str(error)) from error
    except Exception:
        raise RuntimeError(download.BAD_LINK_MSG) from None

    duration = config.duration_of(source)
    if duration < 3:
        raise RuntimeError("Video çok kısa (3 saniyeden az). Başka bir link deneyin.")

    step(28, "Ses analiz ediliyor...")
    words: list[Word] | None = None
    language: str | None = None
    whisper_note = "Whisper yok: altyazı ve konuşma analizi atlandı."
    if whisper.available():
        try:
            words, language = whisper.transcribe(
                source, progress=lambda p, m: progress(30 + p * 0.1, m)
            )
        except Exception as error:
            words = None
            whisper_note = f"Whisper çalışmadı: {error}"
            progress(30, f"Whisper hatası: {error}")
    if words:
        whisper_note = (
            f"Whisper: {len(words)} kelime zamanlandı "
            f"({whisper.language_label(language)})."
        )
    elif whisper.available():
        whisper_note = "Whisper: konuşma bulunamadı, altyazı yok."

    track = analyze.build_track(source, duration, words, work_dir=work)
    content_rect = analyze.detect_content_rect(source)
    step(58, "En çekici anlar seçiliyor...")
    windows = select.pick(track, count, min_s, max_s, words)

    out_dir = _unique_dir(config.OUTPUT / slug)
    clips: list[dict] = []
    total = max(1, len(windows))
    # Klipler birbirine karışmasın: seçilen tüm aralıklar tek havuzda tutulur.
    used: list[tuple[float, float]] = []

    def clashes(start: float, end: float) -> bool:
        return any(start < other_end and end > other_start for other_start, other_end in used)

    for slot, window in enumerate(windows, start=1):
        percent = 62 + (slot - 1) / total * 30
        step(percent, f"Klipler kesiliyor ({slot}/{total})...")
        if window.end - window.start < min_s:
            window.end = min(duration, window.start + min_s, window.start + max_s)
        if clashes(window.start, window.end):
            continue
        index = len(clips) + 1
        clip_hook = (hook or "").strip()[:60] or _hook_words(
            slug.replace("-", " ").title(), words or [], window.start, window.end
        )
        extras = [
            span for span in select.extra_parts(track, (window.start, window.end), max_s)
            if not clashes(span[0], span[1])
        ]
        part_spans = sorted([(window.start, window.end), *extras])
        used.extend(part_spans)
        zoom_index = max(
            range(len(part_spans)),
            key=lambda i: track.mean(part_spans[i][0], part_spans[i][1]),
        )
        clip_path = out_dir / f"clip_{index:02d}.mp4"
        try:
            part_meta = join.render_sequence(
                source=source,
                parts=part_spans,
                out=clip_path,
                words=words or [],
                hook=clip_hook,
                centre=analyze.centre_for(track, window.start, window.end),
                work_dir=work,
                index=index,
                content_rect=content_rect,
                face_region=face_region,
                face_size=face_size,
                zoom_part=zoom_index,
            )
        except Exception as error:
            raise RuntimeError(
                f"{index}. klip kesilemedi: {str(error)[:300]}"
            ) from error
        check = quality.inspect(clip_path, out_dir, index, min_s, max_s)
        if not check["passed"]:
            raise RuntimeError(
                f"{index}. klip kalite kontrolünden geçmedi: "
                + " ".join(check["problems"])
            )
        info = config.probe(clip_path)
        real_duration = float(info["format"]["duration"])
        size_mb = round(clip_path.stat().st_size / (1024 * 1024), 2)
        note = clip_path.with_suffix(".txt")
        note.write_text(
            "\n".join([
                f"Klip: clip_{index:02d}.mp4",
                f"Başlangıç: {window.start:.2f} sn",
                f"Bitiş: {window.end:.2f} sn",
                f"Süre: {real_duration:.2f} sn",
                f"Puan: {window.score:.4f}",
                f"Neden seçildi: {', '.join(window.reasons)}",
                f"Parça sayısı: {len(part_meta)}",
                *[
                    f"Parça {i}: {p['start']:.1f}-{p['end']:.1f} sn"
                    + (" (zoom)" if p["zoom"] else "")
                    for i, p in enumerate(part_meta, start=1)
                ],
                f"Kanca yazısı: {clip_hook}",
                f"Altyazı: {'var' if words else 'yok'}",
                f"Kalite: {'geçti' if check['passed'] else 'geçmedi'}",
                *([f"Kalite notu: {', '.join(check['notes'])}"] if check["notes"] else []),
                "",
                "Puan üç ölçümün ağırlıklı ortalamasıdır: ses enerjisi (ani yükselmeler dahil),",
                "sahne değişimi ve hareket yoğunluğu, varsa konuşma yoğunluğu.",
            ]) + "\n",
            encoding="utf-8",
        )
        clips.append({
            "index": index,
            "file": clip_path.name,
            "note": note.name,
            "start": round(window.start, 2),
            "end": round(window.end, 2),
            "duration": round(real_duration, 2),
            "score": window.score,
            "reasons": window.reasons,
            "parts": part_meta,
            "part_count": len(part_meta),
            "zoom_part": zoom_index + 1,
            "hook": clip_hook,
            "size_mb": size_mb,
            "check": check,
            "frame": check["frame"],
            "url": f"/output/{out_dir.name}/{clip_path.name}",
            "download_url": f"/download-output/{out_dir.name}/{clip_path.name}",
        })

    step(94, "Dosyalar paketleniyor...")
    zip_path = out_dir / "clips.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as archive:
        for clip in clips:
            archive.write(out_dir / clip["file"], clip["file"])
            archive.write(out_dir / clip["note"], clip["note"])
            if clip.get("frame") and (out_dir / clip["frame"]).is_file():
                archive.write(out_dir / clip["frame"], clip["frame"])
    summary = {
        "source_url": url,
        "source_duration": round(duration, 2),
        "clip_count": len(clips),
        "requested_min": min_s,
        "requested_max": max_s,
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "whisper_note": whisper_note,
        "whisper_lang": language,
        "hook_override": bool((hook or "").strip()),
        "clips": clips,
        "elapsed_seconds": round(time.time() - started, 1),
    }
    (out_dir / "info.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    shutil.rmtree(work, ignore_errors=True)
    step(100, "Bitti.")
    summary["folder"] = out_dir.name
    summary["zip_url"] = f"/download-output/{out_dir.name}/clips.zip"
    summary["zip_size_mb"] = round(zip_path.stat().st_size / (1024 * 1024), 2)
    return summary
