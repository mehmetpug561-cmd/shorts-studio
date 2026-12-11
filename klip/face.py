"""Yüz paneli yardımcıları: siyah bant ölçümü, YuNet yüz takibi ve kırpma.

`klip/edit.py: render_clip` bu modülü kullanır. Fonksiyonlar tek başına
çalışır ve ffmpeg komutu üretmez; konum ifadeleri döner.
"""
from __future__ import annotations

from pathlib import Path

from . import config

FACE_ZOOM = 1.8
MAX_FACE_KEYS = 8


def content_rect(source: Path) -> tuple[int, int, int, int, int, int]:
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


def _pick_face(faces, rw: int, rh: int):
    """En büyük yüz; eşitse kare merkezine en yakın olanı seç."""
    centre_x, centre_y = rw / 2, rh / 2
    scored = []
    for face in faces:
        x, y, w, h = (float(v) for v in face[:4])
        area = max(0.0, w) * max(0.0, h)
        distance = ((x + w / 2) - centre_x) ** 2 + ((y + h / 2) - centre_y) ** 2
        scored.append((area, -distance, face))
    if not scored:
        return None
    top = max(item[0] for item in scored)
    candidates = [item for item in scored if item[0] >= top * 0.99]
    return max(candidates, key=lambda item: item[1])[2]


def detect_face(
    source: Path, start: float, end: float, rw: int, rh: int, rx: int, ry: int
) -> list[tuple[float, float, float, int]]:
    """Klip içinden kareler örnekleyip yüzü bulur.

    Yüz tüm karede aranır; köşe sınırı yoktur (oto mod).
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
            best = _pick_face(faces, rw, rh)
            if best is None:
                continue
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


def face_track(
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


def face_crop(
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
