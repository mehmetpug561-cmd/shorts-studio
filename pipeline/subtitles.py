"""Sabit altyazı grupları: ASS dosyası, ffmpeg ile videoya gömülür."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PIL import ImageFont

from . import config
from .tts import Word

MAX_GROUP_WORDS = 3
MAX_GROUP_SECONDS = 2.6
MAX_LINE_WIDTH = 900
MIN_FONT_SIZE = 56


@dataclass
class Caption:
    start: float
    end: float
    words: list[Word]


_font_cache: dict[int, ImageFont.FreeTypeFont] = {}


def _font(size: int) -> ImageFont.FreeTypeFont:
    if size not in _font_cache:
        _font_cache[size] = ImageFont.truetype(str(config.FONT_FILE), size)
    return _font_cache[size]


def _width(text: str, size: int) -> float:
    return _font(size).getlength(text)


def group_words(words: list[Word]) -> list[Caption]:
    """Kelimeleri 2-3 kelimelik okunur gruplara böl."""
    groups: list[list[Word]] = []
    current: list[Word] = []
    for index, word in enumerate(words):
        current.append(word)
        ends_sentence = word.text.rstrip("\"'”’)").endswith((".", "!", "?", ":"))
        span = current[-1].end - current[0].start
        if (
            ends_sentence
            or len(current) >= MAX_GROUP_WORDS
            or span >= MAX_GROUP_SECONDS
            or index == len(words) - 1
        ):
            groups.append(current)
            current = []

    captions: list[Caption] = []
    for index, group in enumerate(groups):
        start = max(group[0].start, 0.0)
        if index + 1 < len(groups):
            end = groups[index + 1][0].start
        else:
            end = group[-1].end + 0.4
        end = max(end, group[-1].end + 0.15)
        captions.append(Caption(start=start, end=end, words=group))
    return captions


def _ts(seconds: float) -> str:
    seconds = max(0.0, seconds)
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{int(hours)}:{int(minutes):02d}:{secs:05.2f}"


def _escape(text: str) -> str:
    return text.replace("\\", "").replace("{", "(").replace("}", ")")


def _layout(caption: Caption, size: int) -> tuple[int, str]:
    """Metni güvenli genişliğe sığdır: küçült ya da iki satıra böl."""
    words = [w.text for w in caption.words]
    plain = " ".join(words)
    if _width(plain, size) <= MAX_LINE_WIDTH or len(words) < 2:
        fitted = size
        if _width(plain, size) > MAX_LINE_WIDTH:
            fitted = max(int(size * MAX_LINE_WIDTH / _width(plain, size)), MIN_FONT_SIZE)
        return fitted, _escape(plain)
    mid = (len(words) + 1) // 2
    first, second = " ".join(words[:mid]), " ".join(words[mid:])
    widest = max(_width(first, size), _width(second, size))
    fitted = size
    if widest > MAX_LINE_WIDTH:
        fitted = max(int(size * MAX_LINE_WIDTH / widest), MIN_FONT_SIZE)
    return fitted, f"{_escape(first)}\\N{_escape(second)}"


def _dialogue(caption: Caption) -> str:
    fitted, body = _layout(caption, config.CAPTION_FONT_SIZE)
    effect = f"{{\\fs{fitted}}}"
    return (
        f"Dialogue: 0,{_ts(caption.start)},{_ts(caption.end)},Caption,,0,0,0,,"
        f"{effect}{body}"
    )


def build_ass(captions: list[Caption], path: Path) -> None:
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {config.WIDTH}
PlayResY: {config.HEIGHT}
WrapStyle: 2
ScaledBorderAndShadow: yes
YCbCr Matrix: TV.709

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Caption,Archivo Black,{config.CAPTION_FONT_SIZE},&H00FFFFFF,&H00FFFFFF,&H0010141C,&H00000000,0,0,0,0,100,100,0,0,1,6,0,2,40,40,{config.CAPTION_MARGIN_V},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    body = "".join(_dialogue(caption) + "\n" for caption in captions)
    path.write_text(header + body, encoding="utf-8")
