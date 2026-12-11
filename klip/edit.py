"""Dikey klip üretimi: bölünmüş ekran, zoom, kanca yazısı, altyazı, ses normalize."""
from __future__ import annotations

import math
import shutil
from pathlib import Path

from PIL import ImageFont

from . import config
from .whisper import Word

ACCENT = "&H004AD5FF&"
ACCENT_DIM = "&H001E5A78&"
MAX_CAPTION_WORDS = 3
MAX_LINE_WIDTH = 940
FACE_POSITIONS = ("sol-ust", "sol-alt", "sag-ust", "sag-alt")
FACE_PANEL_H = 700
FACE_ZOOM = 1.8
MAX_FACE_KEYS = 8
XFADE = 0.15          # parçalar arası yumuşak geçiş (saniye)
ZOOM_AMOUNT = 0.04    # yavaş içeri yaklaşma (%4)


def _font(size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(config.FONT_FILE), size)


def turkish_upper(text: str) -> str:
    return text.replace("i", "İ").replace("ı", "I").upper()


def _ts(seconds: float) -> str:
    seconds = max(0.0, seconds)
    minutes, secs = divmod(seconds, 60)
    hours, rest = divmod(minutes, 60)
    return f"{int(hours)}:{int(rest):02d}:{secs:05.2f}"


def _looks_like_id(text: str) -> bool:
    """Dosya adından gelen anlamsız kanca (ör. 25Lraxmhkmlh8Lql) ayıklanır."""
    if not text:
        return True
    compact = text.replace(" ", "")
    digits = sum(ch.isdigit() for ch in compact)
    if len(compact) > 8 and digits >= 3 and " " not in text.strip():
        return True
    return any(ch.isdigit() for ch in compact) and len(compact) > 10


def _escape(text: str) -> str:
    return text.replace("\\", "").replace("{", "(").replace("}", ")")


def caption_groups(words: list[Word], start: float, end: float) -> list[list[Word]]:
    clip_words = [w for w in words if w.start >= start - 0.2 and w.end <= end + 0.2]
    groups: list[list[Word]] = []
    current: list[Word] = []
    for word in clip_words:
        current.append(word)
        ends_sentence = word.text.rstrip("\"'”’").endswith((".", "!", "?", ":"))
        if ends_sentence or len(current) >= MAX_CAPTION_WORDS:
            groups.append(current)
            current = []
    if current:
        groups.append(current)
    return groups


def _fit_size(text: str, size: int) -> int:
    width = _font(size).getlength(text)
    if width <= MAX_LINE_WIDTH:
        return size
    return max(int(size * MAX_LINE_WIDTH / max(width, 1)), 50)


def _wrap(text: str, size: int) -> tuple[int, str]:
    words = text.split()
    width = _font(size).getlength(text)
    if width <= MAX_LINE_WIDTH or len(words) < 2:
        return _fit_size(text, size), _escape(text)
    mid = (len(words) + 1) // 2
    first, second = " ".join(words[:mid]), " ".join(words[mid:])
    widest = max(_font(size).getlength(first), _font(size).getlength(second))
    fitted = size if widest <= MAX_LINE_WIDTH else max(
        int(size * MAX_LINE_WIDTH / widest), 50
    )
    return fitted, f"{_escape(first)}\\N{_escape(second)}"


def _karaoke(group: list[Word]) -> str:
    """Kelime kelime dolan altyazı: konuşulan kelime vurgu renginden beyaza döner."""
    parts: list[str] = []
    cursor = group[0].start
    for index, word in enumerate(group):
        begin = max(cursor, word.start)
        centis = max(1, int(round((word.end - begin) * 100)))
        cursor = max(cursor, word.end)
        parts.append(f"{{\\k{centis}}}{_escape(word.text)}")
        if index < len(group) - 1:
            parts.append(" ")
    return "".join(parts)


def build_ass(
    path: Path,
    start: float,
    end: float,
    words: list[Word],
    hook: str,
) -> None:
    duration = max(0.5, end - start)
    hook_end = min(duration, 3.6)
    hook = (hook or "").strip()
    if _looks_like_id(hook):
        hook = ""
    hook_size, hook_body = _wrap(turkish_upper(hook) or " ", 96)
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {config.WIDTH}
PlayResY: {config.HEIGHT}
WrapStyle: 2
ScaledBorderAndShadow: yes
YCbCr Matrix: TV.709

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Hook,Archivo Black,96,&H00FFFFFF,&H00FFFFFF,&H00060812,&H00000000,0,0,0,0,100,100,0,0,1,8,0,8,60,60,300,1
Style: Sub,Archivo Black,86,&H00FFFFFF,{ACCENT_DIM},&H00060812,&H00000000,0,0,0,0,100,100,0,0,1,7,0,2,50,50,430,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events = []
    if hook:
        events.append(
            f"Dialogue: 0,{_ts(0)},{_ts(hook_end)},Hook,,0,0,0,,"
            f"{{\\fs{hook_size}\\fad(120,200)\\t(0,260,\\fscx105\\fscy105)}}"
            f"{{\\1c{ACCENT}}}{hook_body}{{\\1c&H00FFFFFF&}}" + "\n"
        )
    for group in caption_groups(words, start, end):
        begin = max(0.0, group[0].start - start - 0.08)
        finish = min(duration, group[-1].end - start + 0.25)
        if finish <= begin:
            continue
        plain = " ".join(w.text for w in group)
        size = _fit_size(plain, 86)
        events.append(
            f"Dialogue: 0,{_ts(begin)},{_ts(finish)},Sub,,0,0,0,,"
            f"{{\\fs{size}}}{_karaoke(group)}\n"
        )
    path.write_text(header + "".join(events), encoding="utf-8")


def _content_rect(source: Path) -> tuple[int, int, int, int, int, int]:
    """Siyah bantları bul; döner (src_w, src_h, rect_w, rect_h, rect_x, rect_y)."""
    import subprocess

    info = config.probe(source)
    video = next(s for s in info["streams"] if s["codec_type"] == "video")
    src_w, src_h = int(video["width"]), int(video["height"])
    process = subprocess.run(
        [config.ffmpeg(), "-hide_banner", "-ss", "2", "-t", "20", "-i", str(source),
         "-vf", "cropdetect=24:16:0", "-f", "null", "-"],
        capture_output=True, text=True,
    )
    best = None
    for line in process.stderr.splitlines():
        if "crop=" in line:
            try:
                spec = line.split("crop=")[-1].split()[0]
                w, h, x, y = (int(v) for v in spec.split(":"))
                if w > 0 and h > 0:
                    best = (w, h, x, y)
            except ValueError:
                continue
    if best:
        rw, rh, rx, ry = best
        rw = min(rw, src_w)
        rh = min(rh, src_h)
        rx = max(0, min(rx, src_w - rw))
        ry = max(0, min(ry, src_h - rh))
    else:
        rw, rh, rx, ry = src_w, src_h, 0, 0
    return src_w, src_h, rw, rh, rx, ry


def _detect_face(
    source: Path, start: float, end: float, rw: int, rh: int, rx: int, ry: int
) -> list[tuple[float, float, float, int]]:
    """Klip içinden kareler örnekleyip yüzü bulur.

    Döner: [(klip içi saniye, merkez_x, merkez_y, yüz yüksekliği), ...]
    """
    try:
        import cv2
    except Exception:
        return []
    model = Path(__file__).resolve().parent.parent / "models" / "yunet.onnx"
    if not model.exists():
        try:
            import urllib.request

            model.parent.mkdir(parents=True, exist_ok=True)
            url = (
                "https://github.com/opencv/opencv_zoo/raw/main/models/"
                "face_detection_yunet/face_detection_yunet_2023mar.onnx"
            )
            urllib.request.urlretrieve(url, model)
        except Exception:
            return []
    cap = cv2.VideoCapture(str(source))
    if not cap.isOpened():
        return []
    detector = cv2.FaceDetectorYN.create(str(model), "", (rw, rh), 0.6, 0.3, 5000)
    detector.setInputSize((rw, rh))
    span = max(0.5, end - start)
    # Kısa klipte az, uzun klipte çok örnek; en çok 16 kare.
    count = max(3, min(16, int(span / 1.2) + 1))
    fractions = [(i + 1) / (count + 1) for i in range(count)]
    points: list[tuple[float, float, float, int]] = []
    try:
        for fraction in fractions:
            cap.set(cv2.CAP_PROP_POS_MSEC, (start + span * fraction) * 1000)
            ok, frame = cap.read()
            if not ok:
                continue
            frame = frame[ry:ry + rh, rx:rx + rw]
            if frame.size == 0:
                continue
            found, faces = detector.detect(frame)
            if faces is None or found == 0:
                continue
            best = max(faces, key=lambda f: float(f[2]) * float(f[3]))
            x, y, w, h = (float(v) for v in best[:4])
            points.append((span * fraction, x + w / 2, y + h / 2, int(h)))
    finally:
        cap.release()
    return points


def _smooth(values: list[float], window: int = 3) -> list[float]:
    if len(values) < 3:
        return values
    half = window // 2
    out = []
    for i in range(len(values)):
        chunk = values[max(0, i - half): i + half + 1]
        out.append(sum(chunk) / len(chunk))
    return out


def _pick_keys(
    times: list[float], values: list[float], limit: int = MAX_FACE_KEYS
) -> tuple[list[float], list[float]]:
    if len(times) <= limit:
        return times, values
    step = (len(times) - 1) / (limit - 1)
    keep = sorted({int(round(i * step)) for i in range(limit)})
    return [times[i] for i in keep], [values[i] for i in keep]


def _expr(times: list[float], values: list[float]) -> str:
    """Zamanla değişen kırpma konumu için ffmpeg ifadesi (parça parça doğru)."""
    if not times:
        return "0"
    if len(times) == 1:
        return f"{values[0]:.2f}"
    pieces = []
    for i in range(len(times) - 1):
        t0, t1 = times[i], times[i + 1]
        gain = max(0.05, t1 - t0)
        v0, v1 = values[i], values[i + 1]
        pieces.append(f"({v0:.2f}+({v1 - v0:.2f})*(t-{t0:.2f})/{gain:.2f})")
    expr = f"{values[-1]:.2f}"
    for i in range(len(times) - 2, -1, -1):
        expr = f"if(lt(t,{times[i + 1]:.2f}),{pieces[i]},{expr})"
    return expr


def _face_track(
    samples: list[tuple[float, float, float, int]],
    duration: float,
    rw: int,
    rh: int,
    panel_h: int,
    face_size: float,
) -> tuple[int, int, str, str] | None:
    """Yüz panelinin kırpması: (w, h, x_ifadesi, y_ifadesi).

    Kırpma boyu klibin tamamında sabit; yeri yüzü izleyerek değişir.
    """
    if not samples:
        return None
    aspect = config.WIDTH / max(1, panel_h)
    zoom = FACE_ZOOM * (0.4 / max(0.2, float(face_size or 0.4)))
    heights = sorted(s[3] for s in samples)
    median_h = heights[len(heights) // 2]
    fh = max(80, min(int(median_h * zoom), rh // 2))
    fw = min(max(16, int(fh * aspect)), rw)
    if fw < 16 or fh < 16:
        return None
    xs: list[float] = []
    ys: list[float] = []
    times: list[float] = []
    for t, cx, cy, _h in samples:
        if t > duration:
            continue
        xs.append(float(min(max(cx - fw / 2, 0), max(0, rw - fw))))
        ys.append(float(min(max(cy - fh / 2, 0), max(0, rh - fh))))
        times.append(max(0.0, t))
    if not times:
        return None
    xs, ys = _smooth(xs), _smooth(ys)
    key_t, key_x = _pick_keys(times, xs)
    _, key_y = _pick_keys(times, ys)
    # Klip başı ve sonu sabit kalsın diye uçları ekle.
    if key_t[0] > 0.01:
        key_t.insert(0, 0.0)
        key_x.insert(0, key_x[0])
        key_y.insert(0, key_y[0])
    if key_t[-1] < duration - 0.01:
        key_t.append(duration)
        key_x.append(key_x[-1])
        key_y.append(key_y[-1])
    return fw, fh, _expr(key_t, key_x), _expr(key_t, key_y)


def _face_crop(
    rw: int, rh: int, position: str, panel_h: int,
) -> tuple[int, int, int, int]:
    """Yüz bulunamazsa seçilen köşeden sabit kırpma: (w, h, x, y)."""
    aspect = config.WIDTH / max(1, panel_h)
    fh = max(64, rh // 3)
    fw = min(max(16, int(fh * aspect)), rw)
    if position == "sol-alt":
        fx, fy = 0, rh - fh
    elif position == "sag-ust":
        fx, fy = rw - fw, 0
    elif position == "sag-alt":
        fx, fy = rw - fw, rh - fh
    else:
        fx, fy = 0, 0
    fx = max(0, min(fx, max(0, rw - fw)))
    fy = max(0, min(fy, max(0, rh - fh)))
    return fw, fh, fx, fy


def render_clip(
    source: Path,
    start: float,
    end: float,
    out: Path,
    words: list[Word],
    hook: str,
    centre: float,
    work_dir: Path,
    index: int,
    content_rect: tuple[int, int, int, int] | None = None,
    face_region: str | None = None,
    peaks: list[float] | None = None,
    face_size: float = 0.4,
    zoom: float = 0.0,
) -> None:
    """Bir klibi dikey (1080x1920) üretir. İsteğe bağlı üstte yüz kamerası paneli.

    zoom > 0 ise klip boyunca yavaş içeri yaklaşır (ör. 0.04 = %4).
    """
    peaks = peaks or []
    duration = max(0.5, end - start)
    ass_file = work_dir / f"clip_{index:02d}.ass"
    build_ass(ass_file, start, end, words, hook)

    if content_rect:
        info = config.probe(source)
        video = next(s for s in info["streams"] if s["codec_type"] == "video")
        src_w, src_h = int(video["width"]), int(video["height"])
        crw, crh, crx, cry = content_rect
        rw = min(int(crw), src_w)
        rh = min(int(crh), src_h)
        rx = max(0, min(int(crx), src_w - rw))
        ry = max(0, min(int(cry), src_h - rh))
    else:
        src_w, src_h, rw, rh, rx, ry = _content_rect(source)

    panel = 0
    if face_region in FACE_POSITIONS:
        panel = FACE_PANEL_H
    game_h = config.HEIGHT - panel

    # Oyun alanı: sadece siyah boşluk kalmasın diye gerektiği kadar kırpılır.
    aspect_needed = config.WIDTH / max(1, game_h)
    gc_w = min(rw, max(16, int(rh * aspect_needed) // 2 * 2))
    gc_h = min(rh, max(16, int(gc_w / aspect_needed) // 2 * 2))
    if gc_w >= rw:
        gc_x = 0
    else:
        gc_x = int(min(max(centre * rw - gc_w / 2, 0), rw - gc_w))
    gc_y = int((rh - gc_h) / 2)

    zoom_chain = ""
    if zoom and zoom > 0:
        frames = max(2, int(round(duration * config.FPS)))
        top = 1.0 + float(zoom)
        zoom_chain = (
            f"zoompan=z='min(1+{zoom:.4f}*on/{frames},{top:.4f})'"
            f":x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=1"
            f":s={config.WIDTH}x{config.HEIGHT}:fps={config.FPS},"
        )

    def base_graph() -> tuple[str, str]:
        graph = (
            f"[0:v]crop={rw}:{rh}:{rx}:{ry},split=2[fgsrc][facesrc]"
            f";[fgsrc]crop={gc_w}:{gc_h}:{gc_x}:{gc_y},"
            f"scale={config.WIDTH}:{game_h}:flags=lanczos,setsar=1[game]"
        )
        base = "[game]"
        if panel:
            fw, fh, fx, fy = _face_crop(rw, rh, face_region or "sol-ust", panel)
            graph += (
                f";[facesrc]crop={fw}:{fh}:{fx}:{fy},setsar=1,"
                f"scale={config.WIDTH}:{panel}:force_original_aspect_ratio=increase:flags=lanczos,"
                f"crop={config.WIDTH}:{panel},unsharp=5:5:1.0:5:5:0.0[face]"
                f";[face][game]vstack=inputs=2[stacked]"
            )
            base = "[stacked]"
        graph += (
            f";{base}{zoom_chain}ass=filename={ass_file}"
            f":fontsdir={config.FONTS},format=yuv420p[vout]"
        )
        return graph, base

    graph, base = base_graph()
    moving = False
    if panel:
        samples = _detect_face(source, start, end, rw, rh, rx, ry)
        track = _face_track(samples, duration, rw, rh, panel, face_size)
        if track:
            fw, fh, xexpr, yexpr = track
            graph = (
                f"[0:v]crop={rw}:{rh}:{rx}:{ry},split=2[fgsrc][facesrc]"
                f";[fgsrc]crop={gc_w}:{gc_h}:{gc_x}:{gc_y},"
                f"scale={config.WIDTH}:{game_h}:flags=lanczos,setsar=1[game]"
                f";[facesrc]crop=w={fw}:h={fh}:x='{xexpr}':y='{yexpr}',setsar=1,"
                f"scale={config.WIDTH}:{panel}:force_original_aspect_ratio=increase:flags=lanczos,"
                f"crop={config.WIDTH}:{panel},unsharp=5:5:1.0:5:5:0.0[face]"
                f";[face][game]vstack=inputs=2[stacked]"
                f";[stacked]{zoom_chain}ass=filename={ass_file}"
                f":fontsdir={config.FONTS},format=yuv420p[vout]"
            )
            moving = True

    fade_out = max(0.0, duration - 0.4)
    af = (
        f"loudnorm=I=-16:TP=-1.5:LRA=11,"
        f"afade=t=in:st=0:d=0.15,afade=t=out:st={fade_out:.2f}:d=0.35"
    )

    def encode(graph_text: str) -> None:
        config.run(
            [
                config.ffmpeg(), "-y", "-v", "error",
                "-ss", f"{start:.3f}", "-t", f"{duration:.3f}", "-i", str(source),
                "-filter_complex", graph_text, "-map", "[vout]", "-map", "0:a?",
                "-af", af,
                "-r", str(config.FPS),
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
                "-pix_fmt", "yuv420p", "-profile:v", "high",
                "-c:a", "aac", "-b:a", "160k", "-ar", "48000",
                "-movflags", "+faststart",
                str(out),
            ]
        )

    try:
        encode(graph)
    except RuntimeError:
        if not moving:
            raise
        # Hareketli kırpma bazı ffmpeg sürümlerinde reddedilirse sabit kırpmaya dön.
        static_graph, _ = base_graph()
        encode(static_graph)


def _has_audio(path: Path) -> bool:
    try:
        info = config.probe(path)
    except Exception:  # noqa: BLE001
        return False
    return any(s.get("codec_type") == "audio" for s in info.get("streams", []))


def _join_parts(files: list[Path], durations: list[float], out: Path) -> None:
    """Parçaları 0,15 sn xfade ve ses geçişi ile arka arkaya birleştirir."""
    if len(files) == 1:
        shutil.copy2(files[0], out)
        return
    d = XFADE
    args = [config.ffmpeg(), "-y", "-v", "error"]
    for item in files:
        args += ["-i", str(item)]
    filters: list[str] = []
    previous = "[0:v]"
    total = durations[0]
    for i in range(1, len(files)):
        offset = max(0.0, total - d)
        label = f"[vx{i}]"
        filters.append(
            f"{previous}[{i}:v]xfade=transition=fade:duration={d}:offset={offset:.3f}{label}"
        )
        previous = label
        total += durations[i] - d
    audio = _has_audio(files[0])
    audio_label = ""
    if audio:
        audio_label = "[0:a]"
        for i in range(1, len(files)):
            label = f"[ax{i}]"
            filters.append(f"{audio_label}[{i}:a]acrossfade=d={d}:c1=tri:c2=tri{label}")
            audio_label = label
    args += ["-filter_complex", ";".join(filters), "-map", previous]
    if audio:
        args += ["-map", audio_label, "-c:a", "aac", "-b:a", "160k", "-ar", "48000"]
    else:
        args += ["-an"]
    args += [
        "-r", str(config.FPS),
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
        "-pix_fmt", "yuv420p", "-profile:v", "high",
        "-movflags", "+faststart",
        str(out),
    ]
    config.run(args)


def render_sequence(
    source: Path,
    parts: list[tuple[float, float]],
    out: Path,
    words: list[Word],
    hook: str,
    centre: float,
    work_dir: Path,
    index: int,
    content_rect: tuple[int, int, int, int] | None = None,
    face_region: str | None = None,
    face_size: float = 0.4,
    zoom_part: int = 0,
) -> list[dict]:
    """Birden çok aralığı ayrı ayrı üretip yumuşak geçişle birleştirir.

    zoom_part: yalnız bu parça yavaş içeri yaklaşır (0 tabanlı).
    Döner: her parça için {start, end, duration, zoom} listesi.
    """
    clean = [(float(a), float(b)) for a, b in parts if float(b) - float(a) >= 0.6]
    if not clean:
        raise RuntimeError("Birleştirilecek parça yok.")
    meta: list[dict] = []
    if len(clean) == 1:
        start, end = clean[0]
        zoomed = zoom_part == 0
        render_clip(
            source=source, start=start, end=end, out=out, words=words,
            hook=hook, centre=centre, work_dir=work_dir, index=index,
            content_rect=content_rect, face_region=face_region,
            face_size=face_size, zoom=ZOOM_AMOUNT if zoomed else 0.0,
        )
        meta.append({
            "start": round(start, 2), "end": round(end, 2),
            "duration": round(end - start, 2), "zoom": zoomed,
        })
        return meta

    files: list[Path] = []
    durations: list[float] = []
    for i, (start, end) in enumerate(clean):
        segment = work_dir / f"seq_{index:02d}_{i:02d}.mp4"
        zoomed = i == zoom_part
        render_clip(
            source=source, start=start, end=end, out=segment, words=words,
            hook=hook if i == 0 else "", centre=centre, work_dir=work_dir,
            index=index * 10 + i, content_rect=content_rect,
            face_region=face_region, face_size=face_size,
            zoom=ZOOM_AMOUNT if zoomed else 0.0,
        )
        files.append(segment)
        durations.append(end - start)
        meta.append({
            "start": round(start, 2), "end": round(end, 2),
            "duration": round(end - start, 2), "zoom": zoomed,
        })
    _join_parts(files, durations, out)
    for item in files:
        item.unlink(missing_ok=True)
    return meta
