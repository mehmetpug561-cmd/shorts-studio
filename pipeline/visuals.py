"""Local, key-free background art drawn with Pillow.

Images are 1440x2560 so the Ken Burns zoom keeps sharp edges.
"""
from __future__ import annotations

import math
import random
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter

IMG_W, IMG_H = 1440, 2560

PALETTES = [
    ((6, 9, 26), (24, 60, 120), (120, 214, 255)),      # gece mavisi
    ((20, 6, 30), (92, 24, 108), (255, 140, 210)),     # mor nebula
    ((4, 18, 18), (14, 82, 74), (140, 255, 200)),      # derin yeşil
    ((26, 10, 6), (120, 50, 20), (255, 190, 110)),     # kehribar
    ((7, 8, 16), (38, 46, 70), (186, 210, 245)),       # slate
    ((6, 14, 30), (28, 66, 110), (150, 226, 255)),     # buz mavisi
]


def _gradient(size: tuple[int, int], top: tuple, mid: tuple, bottom: tuple) -> Image.Image:
    w, h = size
    column = Image.new("RGB", (1, h))
    px = column.load()
    for y in range(h):
        if y < h / 2:
            t = y / (h / 2)
            color = tuple(int(top[i] + (mid[i] - top[i]) * t) for i in range(3))
        else:
            t = (y - h / 2) / (h / 2)
            color = tuple(int(mid[i] + (bottom[i] - mid[i]) * t) for i in range(3))
        px[0, y] = color
    return column.resize((w, h), Image.BILINEAR)


def _glow(img: Image.Image, center: tuple[int, int], radius: int, color: tuple, strength: float) -> None:
    """Soft light blob, screen blended onto the image."""
    layer = Image.new("RGB", img.size, (0, 0, 0))
    draw = ImageDraw.Draw(layer)
    steps = 18
    for i in range(steps):
        r = int(radius * (1 - i / (steps + 2)))
        falloff = (1 - i / steps) ** 2.2
        tint = tuple(min(255, int(c * strength * falloff)) for c in color)
        draw.ellipse(
            [center[0] - r, center[1] - r, center[0] + r, center[1] + r], fill=tint
        )
    layer = layer.filter(ImageFilter.GaussianBlur(radius / 8 + 12))
    img.paste(ImageChops.screen(img, layer))


def _vignette(img: Image.Image) -> Image.Image:
    mask = Image.new("L", img.size, 0)
    draw = ImageDraw.Draw(mask)
    draw.ellipse([-IMG_W * 0.42, -IMG_H * 0.32, IMG_W * 1.42, IMG_H * 1.28], fill=255)
    mask = mask.filter(ImageFilter.GaussianBlur(220))
    black = Image.new("RGB", img.size, (2, 3, 7))
    return Image.composite(img, black, mask)


def _stars(draw: ImageDraw.ImageDraw, rng: random.Random, color: tuple, count: int = 620) -> None:
    for _ in range(count):
        x = rng.randint(0, IMG_W)
        y = rng.randint(0, int(IMG_H * 0.7))
        r = rng.choice([1, 1, 2, 2, 3, 4])
        tint = tuple(int(c * rng.uniform(0.35, 1.0)) for c in color)
        draw.ellipse([x - r, y - r, x + r, y + r], fill=tint)


def _hills(draw: ImageDraw.ImageDraw, rng: random.Random, color: tuple, base_y: int) -> None:
    for layer in range(4):
        y = base_y + layer * 180
        points = [(-40, IMG_H)]
        x = -40
        while x < IMG_W + 40:
            points.append((x, y - rng.randint(0, 150 - layer * 20)))
            x += rng.randint(110, 240)
        points.append((IMG_W + 40, IMG_H))
        tint = tuple(int(c * (0.10 + layer * 0.10)) for c in color)
        draw.polygon(points, fill=tint)


def _rings(draw: ImageDraw.ImageDraw, rng: random.Random, color: tuple) -> None:
    cx = rng.randint(int(IMG_W * 0.35), int(IMG_W * 0.65))
    cy = rng.randint(int(IMG_H * 0.28), int(IMG_H * 0.55))
    for i in range(30):
        r = 50 + i * rng.randint(28, 44)
        alpha = max(0.04, 0.55 - i * 0.018)
        tint = tuple(int(c * alpha) for c in color)
        draw.ellipse(
            [cx - r, cy - r * 0.92, cx + r, cy + r * 0.92],
            outline=tint,
            width=rng.choice([2, 3, 5, 7]),
        )


def _grid(draw: ImageDraw.ImageDraw, color: tuple) -> None:
    horizon = int(IMG_H * 0.56)
    for i in range(1, 18):
        y = horizon + int((IMG_H - horizon) * (i / 18) ** 1.8)
        tint = tuple(int(c * (0.05 + 0.20 * (i / 18))) for c in color)
        draw.line([(0, y), (IMG_W, y)], fill=tint, width=3)
    for i in range(-16, 17):
        tint = tuple(int(c * 0.12) for c in color)
        draw.line([(IMG_W // 2 + i * 20, horizon), (IMG_W // 2 + i * 170, IMG_H)],
                  fill=tint, width=3)


def _topography(draw: ImageDraw.ImageDraw, rng: random.Random, color: tuple) -> None:
    for i in range(20):
        cx = IMG_W // 2 + rng.randint(-300, 300)
        cy = int(IMG_H * 0.44) + rng.randint(-300, 300)
        radius = 100 + i * 76
        points = []
        for a in range(0, 360, 5):
            rad = math.radians(a)
            wobble = 1 + 0.18 * math.sin(rad * (3 + i % 4) + i)
            points.append((cx + math.cos(rad) * radius * wobble,
                           cy + math.sin(rad) * radius * wobble * 0.9))
        tint = tuple(int(c * max(0.06, 0.34 - i * 0.013)) for c in color)
        draw.line(points + [points[0]], fill=tint, width=3, joint="curve")


def _particles(draw: ImageDraw.ImageDraw, rng: random.Random, color: tuple) -> None:
    for _ in range(300):
        x = rng.randint(0, IMG_W)
        y = rng.randint(int(IMG_H * 0.10), IMG_H)
        r = rng.randint(2, 10)
        tint = tuple(int(c * rng.uniform(0.06, 0.42)) for c in color)
        draw.ellipse([x - r, y - r, x + r, y + r], fill=tint)


def _rain(draw: ImageDraw.ImageDraw, rng: random.Random, color: tuple) -> None:
    for _ in range(220):
        x = rng.randint(-100, IMG_W + 100)
        y = rng.randint(-200, IMG_H)
        length = rng.randint(160, 480)
        tint = tuple(int(c * rng.uniform(0.05, 0.20)) for c in color)
        draw.line([(x, y), (x - 70, y + length)], fill=tint, width=rng.choice([2, 3]))


def _beam(img: Image.Image, rng: random.Random, color: tuple) -> None:
    layer = Image.new("RGB", img.size, (0, 0, 0))
    draw = ImageDraw.Draw(layer)
    x = rng.randint(int(IMG_W * 0.15), int(IMG_W * 0.85))
    spread = rng.randint(180, 380)
    tint = tuple(int(c * 0.22) for c in color)
    draw.polygon([(x, -40), (x + spread, IMG_H), (x + spread + 260, IMG_H)], fill=tint)
    layer = layer.filter(ImageFilter.GaussianBlur(120))
    img.paste(ImageChops.screen(img, layer))


def _geometry(draw: ImageDraw.ImageDraw, rng: random.Random, color: tuple) -> None:
    cx, cy = IMG_W // 2, int(IMG_H * 0.42)
    size = rng.randint(320, 480)
    for k in range(3):
        shrink = 1 - k * 0.22
        alpha = 0.30 - k * 0.07
        tint = tuple(int(c * alpha) for c in color)
        pts = [
            (cx, cy - size * shrink),
            (cx + size * 0.9 * shrink, cy + size * 0.62 * shrink),
            (cx - size * 0.9 * shrink, cy + size * 0.62 * shrink),
        ]
        draw.polygon(pts, outline=tint, width=5)


def make_scene(path: Path, palette: tuple, style: str, seed: int) -> None:
    rng = random.Random(seed)
    top, mid, accent = palette
    bottom = tuple(max(0, int(c * 0.20)) for c in top)
    img = _gradient((IMG_W, IMG_H), top, mid, bottom)
    draw = ImageDraw.Draw(img, "RGB")

    if style == "stars":
        _stars(draw, rng, accent)
        _hills(draw, rng, accent, int(IMG_H * 0.66))
        _glow(img, (rng.randint(200, IMG_W - 200), int(IMG_H * 0.26)), 520, accent, 0.95)
    elif style == "rings":
        _rings(draw, rng, accent)
        _glow(img, (int(IMG_W * 0.5), int(IMG_H * 0.42)), 620, accent, 0.55)
        _particles(draw, rng, accent)
    elif style == "grid":
        _grid(draw, accent)
        _glow(img, (int(IMG_W * 0.5), int(IMG_H * 0.56)), 520, accent, 0.85)
        _stars(draw, rng, accent, 320)
    elif style == "topo":
        _topography(draw, rng, accent)
        _particles(draw, rng, accent)
        _glow(img, (int(IMG_W * 0.55), int(IMG_H * 0.30)), 460, accent, 0.5)
    elif style == "rain":
        _rain(draw, rng, accent)
        _hills(draw, rng, accent, int(IMG_H * 0.72))
        _glow(img, (int(IMG_W * 0.38), int(IMG_H * 0.22)), 560, accent, 0.75)
    elif style == "geometry":
        _geometry(draw, rng, accent)
        _stars(draw, rng, accent, 420)
        _glow(img, (int(IMG_W * 0.5), int(IMG_H * 0.42)), 420, accent, 0.7)
    else:  # "orbs"
        _particles(draw, rng, accent)
        _hills(draw, rng, accent, int(IMG_H * 0.78))
        for _ in range(3):
            _glow(
                img,
                (rng.randint(250, IMG_W - 250), rng.randint(350, IMG_H - 600)),
                rng.randint(320, 560),
                accent,
                rng.uniform(0.55, 0.9),
            )
    _beam(img, rng, accent)

    img = _vignette(img)
    img = ImageEnhance.Color(img).enhance(1.12)
    img = ImageEnhance.Contrast(img).enhance(1.15)
    grain = Image.effect_noise((IMG_W, IMG_H), 12).convert("L")
    img = Image.blend(img, Image.merge("RGB", (grain, grain, grain)), 0.045)
    img.save(path, "JPEG", quality=92)


def make_scene_set(out_dir: Path, count: int, seed: int, palettes: int = 3) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed)
    styles = ["stars", "rings", "grid", "topo", "rain", "orbs", "geometry"]
    chosen = [PALETTES[(seed + i) % len(PALETTES)] for i in range(palettes)]
    paths: list[Path] = []
    for i in range(count):
        palette = chosen[i % len(chosen)]
        style = styles[(seed + i * 2) % len(styles)]
        path = out_dir / f"scene_{i:02d}.jpg"
        make_scene(path, palette, style, rng.randint(0, 10**6))
        paths.append(path)
    return paths
