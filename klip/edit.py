"""Dikey klip üretimi: bölünmüş ekran, zoom, kanca yazısı, altyazı, ses normalize."""
from __future__ import annotations

import math
from pathlib import Path

from PIL import ImageFont

from . import config
from .whisper import Word

ACCENT = "&H004AD5FF&"
MAX_CAPTION_WORDS = 3
MAX_LINE_WIDTH = 940
FACE_POSITIONS = ("sol-ust", "sol-alt", "sag-ust", "sag-alt")
GAME_MAX_ZOOM = 1.3
FACE_PANEL_H = 700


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
        ends_sentence = word.text.rstrip("\"'”’)").endswith((".", "!", "?", ":"))
        if ends_sentence or len(current) >= MAX_CAPTION_WORDS:
            groups.append(current)
            current = []
    if current:
        groups.append(current)
    return groups


def _wrap(text: str, size: int) -> tuple[int, str]:
    words = text.split()
    width = _font(size).getlength(text)
    if width <= MAX_LINE_WIDTH or len(words) < 2:
        fitted = size if width <= MAX_LINE_WIDTH else max(
            int(size * MAX_LINE_WIDTH / max(width, 1)), 50
        )
        return fitted, _escape(text)
    mid = (len(words) + 1) // 2
    first, second = " ".join(words[:mid]), " ".join(words[mid:])
    widest = max(_font(size).getlength(first), _font(size).getlength(second))
    fitted = size if widest <= MAX_LINE_WIDTH else max(
        int(size * MAX_LINE_WIDTH / widest), 50
    )
    return fitted, f"{_escape(first)}\\N{_escape(second)}"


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
Style: Sub,Archivo Black,86,&H00FFFFFF,&H00FFFFFF,&H00060812,&H00000000,0,0,0,0,100,100,0,0,1,7,0,2,50,50,430,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events = []
    if hook:
        events.append(
        f"Dialogue: 0,{_ts(0)},{_ts(hook_end)},Hook,,0,0,0,,{{\\fs{hook_size}}}"
        f"{{\\1c{ACCENT}}}{hook_body}{{\\1c&H00FFFFFF&}}\n"
        )
    for group in caption_groups(words, start, end):
        begin = max(0.0, group[0].start - start)
        finish = min(duration, group[-1].end - start + 0.25)
        if finish <= begin:
            continue
        text = " ".join(_escape(w.text) for w in group)
        size, body = _wrap(text, 86)
        events.append(
            f"Dialogue: 0,{_ts(begin)},{_ts(finish)},Sub,,0,0,0,,{{\\fs{size}}}{body}\n"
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


def _gameplay_crop(rw: int, rh: int, centre: float) -> tuple[int, int, int, int]:
    """9:16 kırpma (content rect içinde), merkez hareketine göre."""
    target = 9 / 16
    if rw / rh > target:
        crop_h = rh
        crop_w = int(rh * target) // 2 * 2
        crop_x = int(min(max(centre * rw - crop_w / 2, 0), rw - crop_w))
        crop_y = 0
    else:
        crop_w = rw
        crop_h = int(rw / target) // 2 * 2
        crop_x = 0
        crop_y = int((rh - crop_h) / 2)
    return crop_w, crop_h, crop_x, crop_y


def _detect_face(
    source: Path, start: float, end: float, rw: int, rh: int, rx: int, ry: int
) -> tuple[float, float, int] | None:
    """Klip içinden kareler örnekleyip yüzü bulur: (merkez_x, merkez_y, yükseklik)."""
    try:
        import cv2
    except Exception:
        return None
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
            return None
    cap = cv2.VideoCapture(str(source))
    if not cap.isOpened():
        return None
    detector = cv2.FaceDetectorYN.create(str(model), "", (rw, rh), 0.6, 0.3, 5000)
    detector.setInputSize((rw, rh))
    span = max(0.5, end - start)
    points: list[tuple[float, float, int]] = []
    try:
        for fraction in (0.1, 0.25, 0.4, 0.55, 0.7, 0.85):
            cap.set(cv2.CAP_PROP_POS_MSEC, (start + span * fraction) * 1000)
            ok, frame = cap.read()
            if not ok:
                continue
            frame = frame[ry:ry + rh, rx:rx + rw]
            if frame.size == 0:
                continue
            count, faces = detector.detect(frame)
            if faces is None or count == 0:
                continue
            best = max(faces, key=lambda f: float(f[2]) * float(f[3]))
            x, y, w, h = (float(v) for v in best[:4])
            points.append((x + w / 2, y + h / 2, int(h)))
    finally:
        cap.release()
    if not points:
        return None
    xs = sorted(p[0] for p in points)
    ys = sorted(p[1] for p in points)
    hs = sorted(p[2] for p in points)
    mid = len(points) // 2
    return xs[mid], ys[mid], hs[mid]


def _face_crop(
    rw: int, rh: int, position: str, panel_h: int,
    centre: tuple[float, float, int] | None = None,
) -> tuple[int, int, int, int]:
    """Yüz panelinin kaynak bölgesi: (w, h, x, y).

    Yüz bulunduysa yüzün çevresini panel oranında kırpar; bulunamazsa
    seçilen köşeden sabit bir bölge alır.
    """
    aspect = config.WIDTH / max(1, panel_h)
    if centre is not None:
        fcx, fcy, fh_px = centre
        fh = max(80, min(int(fh_px * 1.8), rh // 2))
        fw = min(int(fh * aspect), rw)
        fx = int(fcx - fw / 2)
        fy = int(fcy - fh / 2)
    else:
        fh = max(64, rh // 3)
        fw = min(int(fh * aspect), rw)
        if position == "sol-alt":
            fx, fy = 0, rh - fh
        else:
            if position == "sag-ust":
                fx, fy = rw - fw, 0
            elif position == "sag-alt":
                fx, fy = rw - fw, rh - fh
            else:
                fx, fy = 0, 0
    fx = max(0, min(fx, rw - fw))
    fy = max(0, min(fy, rh - fh))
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
) -> None:
    """Bir klibi dikey (1080x1920) üretir. İsteğe bağlı üstte yüz kamerası paneli."""
    peaks = peaks or []
    duration = max(0.5, end - start)
    ass_file = work_dir / f"clip_{index:02d}.ass"
    build_ass(ass_file, start, end, words, hook)

    src_w, src_h, rw, rh, rx, ry = _content_rect(source)
    if content_rect:
        crw, crh, crx, cry = content_rect
        rw = min(int(crw), src_w)
        rh = min(int(crh), src_h)
        rx = max(0, min(int(crx), src_w - rw))
        ry = max(0, min(int(cry), src_h - rh))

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
    graph = (
        f"[0:v]crop={rw}:{rh}:{rx}:{ry},split=2[fgsrc][facesrc]"
        f";[fgsrc]crop={gc_w}:{gc_h}:{gc_x}:{gc_y},"
        f"scale={config.WIDTH}:{game_h}:flags=lanczos,setsar=1[game]"
    )

    base = "[game]"
    if panel:
        face_centre = _detect_face(source, start, end, rw, rh, rx, ry)
        fw, fh, fx, fy = _face_crop(
            rw, rh, face_region, panel, face_centre
        )
        graph += (
            f";[facesrc]crop={fw}:{fh}:{fx}:{fy},setsar=1,"
            f"scale={config.WIDTH}:{panel}:force_original_aspect_ratio=increase:flags=lanczos,"
            f"crop={config.WIDTH}:{panel},unsharp=5:5:1.0:5:5:0.0[face]"
            f";[face][game]vstack=inputs=2[stacked]"
        )
        base = "[stacked]"

    graph += f";{base}ass=filename={ass_file}:fontsdir={config.FONTS},format=yuv420p[vout]"

    fade_out = max(0.0, duration - 0.4)
    af = (
        f"loudnorm=I=-16:TP=-1.5:LRA=11,"
        f"afade=t=in:st=0:d=0.15,afade=t=out:st={fade_out:.2f}:d=0.35"
    )
    config.run(
        [
            config.ffmpeg(), "-y", "-v", "error",
            "-ss", f"{start:.3f}", "-t", f"{duration:.3f}", "-i", str(source),
            "-filter_complex", graph, "-map", "[vout]", "-map", "0:a?",
            "-af", af,
            "-r", str(config.FPS),
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
            "-pix_fmt", "yuv420p", "-profile:v", "high",
            "-c:a", "aac", "-b:a", "160k", "-ar", "48000",
            "-movflags", "+faststart",
            str(out),
        ]
    )
