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
    """Merkez hareketine göre dikey 9:16 kırpma (content rect içinde)."""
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


def _face_crop(
    rw: int, rh: int, position: str, face_panel_h: int
) -> tuple[int, int, int, int]:
    """Yüz kamerası bölgesi (content rect içinde): (w, h, x, y).

    En-boy oranı hedef panel oranına korunur; gerdirme yapılmaz.
    """
    panel_aspect = config.WIDTH / max(1, face_panel_h)
    fh = max(64, rh // 3)
    fw = int(fh * panel_aspect)
    fw = min(fw, rw)
    fh = min(fh, rh)
    if fw <= 0 or fh <= 0:
        return rw, rh, 0, 0
    if position == "sol-ust":
        fx, fy = 0, 0
    elif position == "sol-alt":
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
    peaks = peaks or []
    duration = max(0.5, end - start)
    ass_file = work_dir / f"clip_{index:02d}.ass"
    build_ass(ass_file, start, end, words, hook)

    src_w, src_h, rw, rh, rx, ry = _content_rect(source)
    # content_rect parametresi varsa onu kullan
    if content_rect:
        crw, crh, crx, cry = content_rect
        rw, rh, rx, ry = min(crw, src_w), min(crh, src_h), max(0, min(crx, src_w - crw)), max(0, min(cry, src_h - crh))

    gw, gh, gx, gy = _gameplay_crop(rw, rh, centre)

    face_region = (face_region or "").strip().lower()
    use_face = face_region in FACE_POSITIONS

    # Yüz paneli boyutu (ekran yüksekliğinin yüzdesi)
    face_size = min(0.5, max(0.35, float(face_size or 0.4)))
    face_h = int(config.HEIGHT * face_size)
    game_h = config.HEIGHT - face_h

    # Tek yönlü, en fazla %15 zoom (titreme yok)
    zoom_expr = f"min(1.15,1.0+0.15*(on/({duration:.3f}*{config.FPS})))"

    fade_out_start = max(0.0, duration - 0.2)
    fade_out_dur = min(0.2, duration / 2) if duration > 0.4 else 0.1

    # Base stream (1080x1920) üretimi
    if use_face:
        fw, fh, fx, fy = _face_crop(rw, rh, face_region, face_h)
        face_abs_x = rx + fx
        face_abs_y = ry + fy
        game_abs_x = rx + gx
        game_abs_y = ry + gy

        # Yüz: cover veya en fazla %150 büyütme + siyah dolgu, Lanczos, hafif keskinleştirme
        face_cover = max(config.WIDTH / max(1, fw), face_h / max(1, fh))
        if face_cover <= 1.5:
            face_filter = (
                f"[0:v]crop={fw}:{fh}:{face_abs_x}:{face_abs_y},"
                f"scale={config.WIDTH}:{face_h}:force_original_aspect_ratio=increase:flags=lanczos,"
                f"crop={config.WIDTH}:{face_h},unsharp=5:5:0.6:5:5:0[face];"
            )
        else:
            face_filter = (
                f"[0:v]crop={fw}:{fh}:{face_abs_x}:{face_abs_y},"
                f"scale=trunc(iw*1.5/2)*2:trunc(ih*1.5/2)*2:flags=lanczos,"
                f"unsharp=5:5:0.6:5:5:0,"
                f"pad={config.WIDTH}:{face_h}:(ow-iw)/2:(oh-ih)/2:black[face];"
            )
        # Oyun: cover, en fazla %15 tek yönlü zoom, siyah boşluk yok
        game_filter = (
            f"[0:v]crop={rw}:{rh}:{rx}:{ry},crop={gw}:{gh}:{gx}:{gy},"
            f"scale={config.WIDTH}:{game_h}:force_original_aspect_ratio=increase:flags=lanczos,"
            f"crop={config.WIDTH}:{game_h},"
            f"zoompan=z='{zoom_expr}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=1:s={config.WIDTH}x{game_h}:fps={config.FPS}[game];"
        )
        filter_complex = (
            face_filter + game_filter +
            f"[face][game]vstack=inputs=2,drawbox=x=0:y={face_h - 1}:w={config.WIDTH}:h=2:color=black:t=fill[base];"
        )
    else:
        filter_complex = (
            f"[0:v]crop={rw}:{rh}:{rx}:{ry},crop={gw}:{gh}:{gx}:{gy},"
            f"scale={config.WIDTH}:{config.HEIGHT}:force_original_aspect_ratio=increase:flags=lanczos,"
            f"crop={config.WIDTH}:{config.HEIGHT},"
            f"zoompan=z='{zoom_expr}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=1:s={config.WIDTH}x{config.HEIGHT}:fps={config.FPS}[base];"
        )

    tail = (
        f"[base]ass=filename={ass_file}:fontsdir={config.FONTS}[sub];"
        f"[sub]fade=t=in:st=0:d=0.2,fade=t=out:st={fade_out_start:.2f}:d={fade_out_dur:.2f},format=yuv420p[out]"
    )
    filter_complex += tail

    af = (
        f"loudnorm=I=-16:TP=-1.5:LRA=11,"
        f"afade=t=in:st=0:d=0.15,afade=t=out:st={max(0.0, duration - 0.35):.2f}:d=0.35"
    )
    config.run(
        [
            config.ffmpeg(), "-y", "-v", "error",
            "-ss", f"{start:.3f}", "-t", f"{duration:.3f}", "-i", str(source),
            "-filter_complex", filter_complex,
            "-map", "[out]", "-map", "0:a?",
            "-r", str(config.FPS),
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
            "-pix_fmt", "yuv420p", "-profile:v", "high",
            "-c:a", "aac", "-b:a", "160k", "-ar", "48000",
            "-af", af,
            "-movflags", "+faststart",
            str(out),
        ]
    )
