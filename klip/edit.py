"""Dikey klip Ã¼retimi: bÃ¶lÃ¼nmÃ¼ÅŸ ekran, zoom, kanca yazÄ±sÄ±, altyazÄ±, ses normalize."""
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
    return text.replace("i", "Ä°").replace("Ä±", "I").upper()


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
        ends_sentence = word.text.rstrip("\"'â€â€™)").endswith((".", "!", "?", ":"))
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
    """Siyah bantlarÄ± bul; dÃ¶ner (src_w, src_h, rect_w, rect_h, rect_x, rect_y)."""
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
    """Merkez hareketine gÃ¶re dikey 9:16 kÄ±rpma (content rect iÃ§inde)."""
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
    """YÃ¼z kamerasÄ± bÃ¶lgesi (content rect iÃ§inde): (w, h, x, y).

    En-boy oranÄ± hedef pane oranÄ± korunur; gerdirme yapÄ±lmaz.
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

  gl, gh, gx, gy = _gameplay_crop(rw, rk‹‹ˆ‚‚‚ˆ˜XÙWÜ™YÚ[ÛˆH
˜XÙWÜ™YÚ[ÛˆÜˆˆŠKœİš\

K›İÙ\Š
Bˆ\ÙWÙ˜XÙHH˜XÙWÜ™YÚ[Ûˆ[ˆPÑWÔÔÒUSÓ”Â‚ˆÈpïˆ[™[H›Ş]]H
ZÜ˜[ˆpïÜÙZÛq'Ú[š[ˆpï™\ÚJBˆ˜XÙWÜÚ^™HHZ[ŠKX^
ŒÍK›Ø]
˜XÙWÜÚ^™HÜˆ
JJBˆ˜XÙWÚH[
ÛÛ™šYË’RQÒ
ˆ˜XÙWÜÚ^™JBˆØ[YWÚHÛÛ™šYË’RQÒH˜XÙWÚ‚ˆÈZÈpí››0ï[ˆ˜^›H	LMH›ÛÛH
]™[YH[ÚÊBˆ›ÛÛWÙ^ˆHˆ›Z[ŠKŒMKKŒ
ÌŒMJŠÛ‹ÊÙ\˜][Û‹ŒÙŸJØÛÛ™šYË‘”ßJJJH‚‚ˆ˜YWÛİ]Üİ\HX^
Œ\˜][ÛˆHŒŠBˆ˜YWÛİ]Ù\ˆHZ[ŠŒ‹\˜][ÛˆÈŠHYˆ\˜][Ûˆˆ[ÙHŒB‚ˆÈ˜\ÙHİ™X[H
LNLŒ
H0ï™][ZBˆYˆ\ÙWÙ˜XÙN‚ˆËšHHÙ˜XÙWØÜ›Ü
Ëš˜XÙWÜ™YÚ[Û‹˜XÙWÚ
Bˆ˜XÙWØXœ×ŞH
Èˆ˜XÙWØXœ×ŞHHH
ÈBˆØ[YWØXœ×ŞH
ÈŞˆØ[YWØXœ×ŞHHH
ÈŞB‚ˆÈpïˆÛİ™\ˆ™^XH[ˆ˜^›H	LML°ïpïYH
ÈÚ^XZÛİK[˜Ş›ÜËYšYˆÙ\ÚÚ[›qgİ\›YBˆ˜XÙWØÛİ™\ˆHX^
ÛÛ™šYË•ÒQÈX^
KÊK˜XÙWÚÈX^
Kš
JBˆYˆ˜XÙWØÛİ™\ˆHKN‚ˆ˜XÙWÙš[\ˆH
ˆˆ–Ì—XÜ›Ü^ÙßNÙšNÙ˜XÙWØXœ×ŞNÙ˜XÙWØXœ×Ş_K‚ˆˆœØØ[O^ØÛÛ™šYË•ÒQNÙ˜XÙWÚN™›Ü˜ÙWÛÜšYÚ[˜[Ø\ÜXİÜ˜][ÏZ[˜Ü™X\ÙN™›YÜÏ[[˜Ş›ÜË‚ˆˆ˜Ü›Ü^ØÛÛ™šYË•ÒQNÙ˜XÙWÚK[œÚ\œMNNŒNNŒÙ˜XÙWNÈ‚ˆ
Bˆ[ÙN‚ˆ˜XÙWÙš[\ˆH
ˆˆ–Ì—XÜ›Ü^ÙßNÙšNÙ˜XÙWØXœ×ŞNÙ˜XÙWØXœ×Ş_K‚ˆˆœØØ[O][˜ÊZ
ŒKKÌŠJŒ[˜ÊZ
ŒKKÌŠJŒ™›YÜÏ[[˜Ş›ÜË‚ˆˆ[œÚ\œMNNŒNNŒ‚ˆˆœY^ØÛÛ™šYË•ÒQNÙ˜XÙWÚNŠİËZ]ÊKÌŠÚZZ
KÌ˜›XÚÖÙ˜XÙWNÈ‚ˆ
BˆÈŞ][ˆÛİ™\‹[ˆ˜^›H	LMHZÈpí››0ï›ÛÛKÚ^XZ›ñgÛZÈ[ÚÂˆØ[YWÙš[\ˆH
ˆˆ–Ì—XÜ›Ü^ÜßNÜšNÜNÜ_KÜ›Ü^ÙİßNÙÚNÙŞNÙŞ_K‚ˆˆœØØ[O^ØÛÛ™šYË•ÒQNÙØ[YWÚN™›Ü˜ÙWÛÜšYÚ[˜[Ø\ÜXİÜ˜][ÏZ[˜Ü™X\ÙN™›YÜÏ[[˜Ş›ÜË‚ˆˆ˜Ü›Ü^ØÛÛ™šYË•ÒQNÙØ[YWÚK‚ˆˆ›ÛÛ\[^IŞŞ›ÛÛWÙ^ŸIÎIÚ]ËÌ‹J]ËŞ›ÛÛKÌŠIÎOIÚZÌ‹JZŞ›ÛÛKÌŠIÎ™LNœÏ^ØÛÛ™šYË•ÒQ^ÙØ[YWÚN™œÏ^ØÛÛ™šYË‘”ßVÙØ[YWNÈ‚ˆ
Bˆš[\—ØÛÛ\^H
ˆ˜XÙWÙš[\ˆ
ÈØ[YWÙš[\ˆ
Âˆˆ–Ù˜XÙWVÙØ[YW]œİXÚÏZ[œ]ÏL‹˜]Ø›Ş^LO^Ù˜XÙWÚH_NÏ^ØÛÛ™šYË•ÒQNšL˜ÛÛÜX›XÚÎYš[Ø˜\ÙWNÈ‚ˆ
Bˆ[ÙN‚ˆš[\—ØÛÛ\^H
ˆˆ–Ì—XÜ›Ü^ÜßNÜšNÜNÜ_KÜ›Ü^ÙİßNÙÚNÙŞNÙŞ_K‚ˆˆœØØ[O^ØÛÛ™šYË•ÒQNØÛÛ™šYË’RQÒN™›Ü˜ÙWÛÜšYÚ[˜[Ø\ÜXİÜ˜][ÏZ[˜Ü™X\ÙN™›YÜÏ[[˜Ş›ÜË‚ˆˆ˜Ü›Ü^ØÛÛ™šYË•ÒQNØÛÛ™šYË’RQÒK‚ˆˆ›ÛÛ\[^IŞŞ›ÛÛWÙ^ŸIÎIÚ]ËÌ‹J]ËŞ›ÛÛKÌŠIÎOIÚZÌ‹JZŞ›ÛÛKÌŠIÎ™LNœÏ^ØÛÛ™šYË•ÒQ^ØÛÛ™šYË’RQÒN™œÏ^ØÛÛ™šYË‘”ßVØ˜\ÙWNÈ‚ˆ
B‚ˆZ[H
ˆˆ–Ø˜\ÙWX\ÜÏYš[[˜[YO^Ø\Ü×Ùš[_N™›ÛÙ\^ØÛÛ™šYË‘“Ó•ßVÜİX—NÈ‚ˆˆ–ÜİX—Y˜YO]Z[œİL™LŒ‹˜YO][İ]œİ^Ù˜YWÛİ]Üİ\‹Œ™ŸN™^Ù˜YWÛİ]Ù\‹Œ™ŸK›Ü›X]^]]ŒÛİ]H‚ˆ
Bˆš[\—ØÛÛ\^
ÏHZ[‚ˆYˆH
ˆˆ›İY›Ü›OROKLM•KLKN“OLLK‚ˆˆ˜Y˜YO]Z[œİL™LŒMKY˜YO][İ]œİ^ÛX^
Œ\˜][ÛˆHŒÍJN‹Œ™ŸN™LŒÍH‚ˆ
BˆÛÛ™šYËœ[ŠˆÂˆÛÛ™šYË™™›\YÊ
K‹^H‹‹]ˆ‹™\œ›Üˆ‹ˆ‹\ÜÈ‹ˆÜİ\‹ŒÙŸH‹‹]‹ˆÙ\˜][Û‹ŒÙŸH‹‹ZH‹İŠÛİ\˜ÙJKˆ‹Yš[\—ØÛÛ\^‹š[\—ØÛÛ\^ˆ‹[X\‹–Ûİ]H‹‹[X\‹Œ˜OÈ‹ˆ‹\ˆ‹İŠÛÛ™šYË‘”ÊKˆ‹XÎˆ‹›X‹‹\™\Ù]‹™\Y˜\İ‹‹XÜ™ˆ‹ŒŒH‹ˆ‹\^Ù›]‹]]Œ‹‹\›Ùš[Nˆ‹šYÚ‹ˆ‹XÎ˜H‹˜XXÈ‹‹X˜H‹ŒMŒÈ‹‹X\ˆ‹‹ˆ‹XYˆ‹Y‹ˆ‹[[İ™›YÜÈ‹ŠÙ˜\İİ\‹ˆİŠİ]
KˆBˆ
B