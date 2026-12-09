"""Dikey klip üretimi: bölünmüş ekran, zoom, kanca yazısı, altyazı, ses normalize."""
from __future__ import annotations

from pathlib import Path

from PIL import ImageFont

from . import config
from .whisper import Word

ACCENT = "&H004AD5FF&"
MAX_CAPTION_WORDS = 3
MAX_LINE_WIDTH = 940
FACE_POSITIONS = ("sol-ust", "sol-alt", "sag-ust", "sag-alt")


def _font(size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(config.FONT_FILE), size)


def turkish_upper(text: str) -> str:
    return text.replace("i", "İ").replace("ı", "I").upper()


def _ts(seconds: float) -> str:
    seconds = max(0.0, seconds)
    minutes, secs = divmod(seconds, 60)
    hours, rest = divmod(minutes, 60)
    return f"{int(hours)}:{int(rest):02d}:{secs:05.2f}"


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
    hook_size, hook_body = _wrap(turkish_upper(hook), 96)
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
    events = [
        f"Dialogue: 0,{_ts(0)},{_ts(hook_end)},Hook,,0,0,0,,{{\\fs{hook_size}}}"
        f"{{\\1c{ACCENT}}}{hook_body}{{\\1c&H00FFFFFF&}}\n"
    ]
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


def _face_crop(rw: int, rh: int, position: str, panel_h: int) -> tuple[int, int, int, int]:
    """Yüz kamerası bölgesi (content rect içinde): (w, h, x, y)."""
    aspect = config.WIDTH / max(1, panel_h)
    fh = max(64, rh // 3)
    fw = min(int(fh * aspect), rw)
    fh = min(fh, rh)
    if position == "sol-alt":
        fx, fy = 0, rh - fh
    elif position == "sag-ust":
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

    cw, ch, cx, cy = _gameplay_crop(rw, rh, centre)
    zoom = 1.06
    zw = int(config.WIDTH * zoom) // 2 * 2
    zh = int(config.HEIGHT * zoom) // 2 * 2

    graph = (
        f"[0:v]crop={rw}:{rh}:{rx}:{ry},"
        f"crop={cw}:{ch}:{cx}:{cy},"
        f"scale={zw}:{zh}:flags=lanczos,setsar=1,"
        f"crop={config.WIDTH}:{config.HEIGHT}:"
        "x=(in_w-out_w)/2+sin(t*0.35)*10:y=(in_h-out_h)/2+cos(t*0.28)*12,"
        "unsharp=5:5:0.5:5:5:0.0[bg]"
    )

    if face_region in FACE_POSITIONS:
        panel = int(config.HEIGHT * float(face_size)) // 2 * 2
        panel = max(240, min(panel, config.HEIGHT // 2))
        fw, fh, fx, fy = _face_crop(rw, rh, face_region, panel)
        graph += (
            f";[0:v]crop={fw}:{fh}:{fx + rx}:{fy + ry},setsar=1,"
            f"scale={config.WIDTH}:{panel}:force_original_aspect_ratio=increase:flags=lanczos,"
            f"crop={config.WIDTH}:{panel},unsharp=5:5:1.0:5:5:0.0[face]"
        )
        graph += ";[bg][face]overlay=0:0:shortest=0[stacked]"
        base = "[stacked]"
    else:
        base = "[bg]"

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
