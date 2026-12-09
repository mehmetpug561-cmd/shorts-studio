"""Dikey klip üretimi: kırpma, zoom, kanca yazısı, altyazı, ses normalize."""
from __future__ import annotations

from pathlib import Path

from PIL import ImageFont

from . import config
from .whisper import Word

ACCENT = "&H004AD5FF&"
MAX_CAPTION_WORDS = 3
MAX_LINE_WIDTH = 940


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
) -> None:
    info = config.probe(source)
    video = next(s for s in info["streams"] if s["codec_type"] == "video")
    width, height = int(video["width"]), int(video["height"])
    rect_w, rect_h, rect_x, rect_y = content_rect or (width, height, 0, 0)
    rect_w = min(rect_w, width)
    rect_h = min(rect_h, height)
    rect_x = max(0, min(rect_x, width - rect_w))
    rect_y = max(0, min(rect_y, height - rect_h))
    width, height = rect_w, rect_h
    target = 9 / 16
    if width / height > target:
        crop_h = height
        crop_w = int(height * target) // 2 * 2
        crop_x = int(min(max(centre * width - crop_w / 2, 0), width - crop_w))
        crop_y = 0
    else:
        crop_w = width
        crop_h = int(width / target) // 2 * 2
        crop_x = 0
        crop_y = int((height - crop_h) / 2)
    duration = max(0.5, end - start)

    ass_file = work_dir / f"clip_{index:02d}.ass"
    build_ass(ass_file, start, end, words, hook)

    zoom = 1.06
    zw, zh = int(config.WIDTH * zoom) // 2 * 2, int(config.HEIGHT * zoom) // 2 * 2
    vf = (
        f"crop={width}:{height}:{rect_x}:{rect_y},"
        f"crop={crop_w}:{crop_h}:{crop_x}:{crop_y},"
        f"scale={zw}:{zh}:flags=lanczos,"
        f"crop={config.WIDTH}:{config.HEIGHT}:"
        "x='(in_w-out_w)/2+sin(t*0.35)*10':y='(in_h-out_h)/2+cos(t*0.28)*12',"
        f"ass=filename={ass_file}:fontsdir={config.FONTS},"
        "format=yuv420p"
    )
    fade_out = max(0.0, duration - 0.4)
    af = (
        f"loudnorm=I=-16:TP=-1.5:LRA=11,"
        f"afade=t=in:st=0:d=0.15,afade=t=out:st={fade_out:.2f}:d=0.35"
    )
    config.run(
        [
            config.ffmpeg(), "-y", "-v", "error",
            "-ss", f"{start:.3f}", "-t", f"{duration:.3f}", "-i", str(source),
            "-vf", vf, "-af", af,
            "-r", str(config.FPS),
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
            "-pix_fmt", "yuv420p", "-profile:v", "high",
            "-c:a", "aac", "-b:a", "160k", "-ar", "48000",
            "-movflags", "+faststart",
            str(out),
        ]
    )
