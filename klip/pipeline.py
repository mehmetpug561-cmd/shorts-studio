"""Klip kesici akışı: indir → analiz → seç → kes → paketle."""
from __future__ import annotations

import json
import re
import shutil
import time
import zipfile
from pathlib import Path

from . import analyze, config, download, edit, join, quality, select, verify, whisper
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

# Kanca ve kapanış seçiminde "çarpıcı" sayılan ifadeler.
STRIKING = (
    "neden", "niye", "nasıl", "asla", "hiç", "sadece", "en ", "gizem",
    "kayıp", "yasak", "sır", "şaşırtıcı", "büyük", "tehlike", "kimse",
)


def _clean_word(text: str) -> str:
    return re.sub(r"[^\wçğıöşüÇĞİÖŞÜ]", "", text or "")


def _clip_sentences(words: list[Word], spans: list[tuple[float, float]]) -> list[str]:
    """Klibin parçalarındaki konuşmayı cümlelere böler."""
    inside = [
        w for w in words
        if any(a - 0.2 <= w.start <= b + 0.2 for a, b in spans)
    ]
    picked: list[str] = []
    current: list[str] = []
    for word in inside:
        text = (word.text or "").strip()
        if not text:
            continue
        current.append(text)
        if text.rstrip("\"'”’").endswith((".", "!", "?", ":")) or len(current) >= 6:
            picked.append(" ".join(current))
            current = []
    if current:
        picked.append(" ".join(current))
    return picked


def _hook_text(title: str, words: list[Word], spans: list[tuple[float, float]]) -> str:
    """En fazla 5 kelimelik merak cümlesi. Uygun metin yoksa boş döner."""
    best: tuple[float, str] | None = None
    for sentence in _clip_sentences(words, spans):
        plain = [w for w in re.sub(r"[^\wçğıöşüÇĞİÖŞÜ ]", " ", sentence).split() if w]
        if not (2 <= len(plain) <= 8):
            continue
        low = sentence.casefold()
        score = 0.0
        if any(marker in low for marker in STRIKING):
            score += 2.0
        if re.search(r"\d", sentence):
            score += 1.5
        if sentence.rstrip().endswith(("?", "!")):
            score += 1.0
        if best is None or score > best[0]:
            best = (score, " ".join(plain[:5]))
    if best and best[0] > 0:
        return best[1]
    # Konuşma yoksa başlıktan anlamlı kısa bir ifade.
    keywords = [
        w for w in re.split(r"\s+", title or "")
        if len(_clean_word(w)) >= 3
        and _clean_word(w).casefold() not in STOPWORDS
        and not re.search(r"\d{3,}|mp4|webm|video|trailer|final", w, re.IGNORECASE)
    ]
    if len(keywords) >= 2:
        return " ".join(keywords[:4])
    return ""


CLOSINGS = {
    "neden": "SEN NEDEN SANIYORSUN?",
    "dogru": "SENCE BU DOĞRU MU?",
    "gizem": "SEN OLSAYDIN NE YAPARDIN?",
    "sebep": "SENCE SEBEBİ NE?",
}


def _closing_question(
    title: str, words: list[Word], spans: list[tuple[float, float]]
) -> str:
    """Konuya uygun kısa kapanış sorusu. Konuya uymuyorsa boş döner."""
    text = " ".join(
        w.text for w in words
        if any(a - 0.2 <= w.start <= b + 0.2 for a, b in spans)
    )
    low = f"{text} {title}".casefold()
    if any(k in low for k in ("neden", "niye", "nasıl")):
        return CLOSINGS["neden"]
    if re.search(r"\d", text):
        return CLOSINGS["dogru"]
    if any(k in low for k in ("gizem", "kayıp", "antik", "yazma", "çizgi", "çukur", "sır")):
        return CLOSINGS["gizem"]
    if any(k in low for k in ("gemi", "arı", "hayvan", "okyanus", "beyin", "uyku", "vücut", "esneme")):
        return CLOSINGS["sebep"]
    return ""


def _excitement(track, words: list[Word], start: float, end: float) -> float:
    """Parça heyecan puanı: ses enerjisi + değişkenlik + konuşma hızı."""
    low, high = track.index(start), track.index(end)
    levels = list(track.audio[low:high + 1])
    if not levels:
        return 0.0
    mean = sum(levels) / len(levels)
    spread = max(levels) - min(levels)
    rate = sum(1 for w in words if start - 0.1 <= w.start < end) / max(0.1, end - start)
    return round(
        0.55 * mean + 0.25 * min(1.0, spread * 2.0) + 0.20 * min(1.0, rate / 3.5), 3
    )


def _snap_part(span: tuple[float, float], words: list[Word]) -> tuple[float, float]:
    """Ek parçayı kelime sınırına yasla; cümle ortasından kesilmesin."""
    if not words:
        return span
    start, end = span
    gap, value = min((abs(w.start - start), w.start) for w in words)
    if gap <= 0.6:
        start = value
    gap, value = min((abs(w.end - end), w.end) for w in words)
    if gap <= 0.6:
        end = value
    if end - start < 1.0:
        return span
    return (round(start, 2), round(end, 2))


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
    # Uzun videoda tüm video yerine baştan sona eşit aralıklı bölgeler analiz edilir.
    regions = analyze.sample_regions(duration) if duration > analyze.LONG_VIDEO_SECONDS else None
    words: list[Word] | None = None
    language: str | None = None
    whisper_note = "Whisper yok: altyazı ve konuşma analizi atlandı."
    if whisper.available():
        try:
            if regions:
                progress(
                    29,
                    f"Uzun video: {len(regions)} bölge örneklendi "
                    f"({sum(b - a for a, b in regions) / 60:.0f} dk / {duration / 60:.0f} dk).",
                )
                words, language = whisper.transcribe_regions(
                    source, regions,
                    progress=lambda p, m: progress(30 + p * 0.1, m),
                )
            else:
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
    if regions:
        whisper_note += (
            f" Uzun video: {len(regions)} bölge "
            f"({sum(b - a for a, b in regions) / 60:.0f} dk) analiz edildi; "
            "klipler farklı bölgelerden seçilir."
        )

    track = analyze.build_track(source, duration, words, work_dir=work, regions=regions)
    content_rect = analyze.detect_content_rect(source)
    # Sahne doğrulaması: web sayfası/thumbnail ızgarası olan anlar seçilmez.
    step(58, "Sahneler doğrulanıyor...")
    scan_ranges = regions if regions else [(0.0, duration)]
    scene = verify.scan_scene(source, scan_ranges, work)
    accept = scene.accept if scene.samples else None
    print(f"[klip] {scene.summary()}", flush=True)
    step(60, "En çekici anlar seçiliyor...")
    windows = select.pick(
        track, count, min_s, max_s, words,
        regions=regions, per_region=1 if regions else 0,
        accept=accept,
    )
    print(
        f"[klip] {len(windows)} klip seçildi (istenen {count}).",
        flush=True,
    )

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
        # Ek parçalar başka kliplerin ana aralığını işgal etmesin.
        others = [w for w in windows if w is not window]
        extras = [
            span for span in select.extra_parts(
                track, (window.start, window.end), max_s, accept=accept
            )
            if not clashes(span[0], span[1])
            and not any(span[0] < w.end and span[1] > w.start for w in others)
        ]
        snapped = [(window.start, window.end)] + [
            _snap_part(span, words or []) for span in extras
        ]
        snapped.sort(key=lambda span: span[0])
        # En heyecanlı parça başa alınır; kalanlar kronolojik kalır.
        scores = [_excitement(track, words or [], a, b) for a, b in snapped]
        lead = max(range(len(snapped)), key=lambda i: scores[i])
        ordered = [snapped[lead]] + [s for i, s in enumerate(snapped) if i != lead]
        if lead:
            print(
                f"[klip] {index}. klip: en heyecanlı parça başa alındı "
                f"{ordered[0][0]:.1f}-{ordered[0][1]:.1f} sn (heyecan {scores[lead]:.2f}); "
                f"diğer parçalar kronolojik.",
                flush=True,
            )
        else:
            print(
                f"[klip] {index}. klip: ana parça zaten en heyecanlı "
                f"({scores[lead]:.2f}).",
                flush=True,
            )
        used.extend(snapped)
        # Zoom yalnız arada bir: açılış parçası hariç en yüksek ses enerjili parça.
        if len(ordered) > 1:
            zoom_index = max(
                range(1, len(ordered)),
                key=lambda i: track.mean(ordered[i][0], ordered[i][1]),
            )
        else:
            zoom_index = 0
        clip_hook = (hook or "").strip()[:60] or _hook_text(
            slug.replace("-", " ").title(), words or [], ordered
        )
        closing = _closing_question(
            slug.replace("-", " ").title(), words or [], ordered
        )
        clip_path = out_dir / f"clip_{index:02d}.mp4"
        try:
            part_meta = join.render_sequence(
                source=source,
                parts=ordered,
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
                closing=closing,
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
                f"Kanca yazısı: {clip_hook or 'yok'}",
                f"Kapanış sorusu: {closing or 'yok'}",
                f"Başa alınan parça: {1} (heyecan {scores[lead]:.2f})",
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
            "closing": closing,
            "lead_part": 1,
            "lead_excitement": scores[lead],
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
        "analysis_regions": regions,
        "scene_check": scene.info(),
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
