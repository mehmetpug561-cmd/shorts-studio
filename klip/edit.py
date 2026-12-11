"""Dikey klip üretimi: bölünmüş ekran, zoom, kanca yazısı, altyazı, ses normalize."""
from __future__ import annotations

from pathlib import Path

from PIL import ImageFont

from . import config
from .face import content_rect as content_rect_of
from .face import detect_face, face_crop, face_track
from .whisper import Word

ACCENT = "&H004AD5FF&"
ACCENT_DIM = "&H001E5A78&"
MAX_CAPTION_WORDS = 3
MAX_LINE_WIDTH = 940
FACE_POSITIONS = ("sol-ust", "sol-alt", "sag-ust", "sag-alt", "oto")
FACE_PANEL_H = 700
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
    Yüz paneli kapalıyken oyun görüntüsü tüm ekranı kaplar.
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
        src_w, src_h, rw, rh, rx, ry = content_rect_of(source)

    # "oto": yüz tüm karede aranır. Bulunamazsa panel kapanır (tam kare).
    auto_samples = None
    if face_region == "oto":
        auto_samples = detect_face(source, start, end, rw, rh, rx, ry)
        if not auto_samples:
            print(
                "[klip] oto mod: videoda yüz bulunamadı; panel kapalı, tam kare.",
                flush=True,
            )
            face_region = None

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
        if not panel:
            # Panel yok: tek tüketici, split yok. Oyun görüntüsü tam ekran.
            graph = (
                f"[0:v]crop={rw}:{rh}:{rx}:{ry},"
                f"crop={gc_w}:{gc_h}:{gc_x}:{gc_y},"
                f"scale={config.WIDTH}:{game_h}:flags=lanczos,setsar=1[game]"
            )
            base = "[game]"
        else:
            graph = (
                f"[0:v]crop={rw}:{rh}:{rx}:{ry},split=2[fgsrc][facesrc]"
                f";[fgsrc]crop={gc_w}:{gc_h}:{gc_x}:{gc_y},"
                f"scale={config.WIDTH}:{game_h}:flags=lanczos,setsar=1[game]"
            )
            fw, fh, fx, fy = face_crop(rw, rh, face_region or "sol-ust", panel)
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
        samples = auto_samples if auto_samples is not None else detect_face(
            source, start, end, rw, rh, rx, ry
        )
        track = face_track(samples, duration, rw, rh, panel, face_size)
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
