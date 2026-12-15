"""Yüz paneli yardımcıları: siyah bant ölçümü, YuNet yüz örnekleme ve kırpma.

Karar KLİP BAŞINA bir kez verilir (`build_face_plan`). Parçalar aynı planla
render edilir; panel klip içinde açılıp kapanmaz.
"""
from __future__ import annotations

import shutil
import statistics
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from . import config

PANEL_ASPECT = config.WIDTH / 700.0   # 1080x700 panel oranı
WINDOW_W = 2.2                        # kamera penceresi: yüz genişliğinin katı
WINDOW_H = 1.6                        # kamera penceresi: yüz yüksekliğinin katı
# Kamera paneli doğrulaması: yüz, pencereyi belirgin biçimde doldurmalı.
MIN_FACE_H_RATIO = 0.35               # yüz yüksekliği / pencere yüksekliği
MIN_FACE_W_RATIO = 0.18               # yüz genişliği / pencere genişliği
MIN_FACE_AREA_RATIO = 0.08            # yüz alanı / pencere alanı
MIN_FACE_PIXELS = 20                  # kaynak karede en az yüz yüksekliği (px)


@dataclass
class FaceBox:
    """Bir karede bulunan yüz: zaman ve piksel kutusu."""

    t: float
    x: float
    y: float
    w: float
    h: float

    @property
    def cx(self) -> float:
        return self.x + self.w / 2

    @property
    def cy(self) -> float:
        return self.y + self.h / 2


def content_rect(source: Path) -> tuple[int, int, int, int, int, int]:
    """Siyah bantları bul; döner (src_w, src_h, rect_w, rect_h, rect_x, rect_y)."""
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


def _model_path() -> Path | None:
    model = Path(__file__).resolve().parent.parent / "models" / "yunet.onnx"
    if model.exists():
        return model
    try:
        import urllib.request

        model.parent.mkdir(parents=True, exist_ok=True)
        url = (
            "https://github.com/opencv/opencv_zoo/raw/main/models/"
            "face_detection_yunet/face_detection_yunet_2023mar.onnx"
        )
        urllib.request.urlretrieve(url, model)
    except Exception:  # noqa: BLE001
        return None
    return model if model.exists() else None


def sample_frames(
    source: Path, start: float, end: float, rw: int, rh: int, rx: int, ry: int,
    limit: int = 16,
) -> list[list[FaceBox]]:
    """Klip aralığından en çok 16 kare çekip her karedeki tüm yüzleri döndürür.

    Kareler ffmpeg ile alınır (-ss ... -frames:v 1); CAP_PROP_POS_MSEC
    anahtar kareye düşüp yanlış anı okuyabildiği için kullanılmaz.
    """
    try:
        import cv2
    except Exception:  # noqa: BLE001
        return []
    model = _model_path()
    if model is None:
        return []
    span = max(0.5, end - start)
    count = max(4, min(limit, int(span / 4) + 1))
    times = [start + span * (i + 1) / (count + 1) for i in range(count)]
    detector = cv2.FaceDetectorYN.create(str(model), "", (rw, rh), 0.6, 0.3, 5000)
    detector.setInputSize((rw, rh))
    tmp = Path(tempfile.mkdtemp(prefix="yunet_"))
    found: list[list[FaceBox]] = []
    try:
        for stamp in times:
            frame_file = tmp / f"f_{stamp:.2f}.png"
            subprocess.run(
                [
                    config.ffmpeg(), "-v", "error", "-ss", f"{stamp:.3f}",
                    "-i", str(source), "-frames:v", "1",
                    "-vf", f"crop={rw}:{rh}:{rx}:{ry}", "-y", str(frame_file),
                ],
                capture_output=True,
            )
            if not frame_file.exists():
                continue
            image = cv2.imread(str(frame_file))
            if image is None:
                continue
            _ok, faces = detector.detect(image)
            if faces is None:
                found.append([])
                continue
            boxes = [
                FaceBox(stamp, float(f[0]), float(f[1]), float(f[2]), float(f[3]))
                for f in faces
                if float(f[2]) > 8 and float(f[3]) > 8
            ]
            found.append(boxes)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return found


def choose_camera(frames: list[list[FaceBox]]) -> tuple[FaceBox, int] | None:
    """En çok karede tekrar eden, boyutu tutarlı yüzü seç.

    Sabit kamera yüzü aynı boyutta ve yerde kalır; oyun ekranındaki yüzler
    birkaç karede belirir. Bu yüzden "en büyük" değil "en çok tekrar eden"
    yüz kazanır.
    """
    flat = [box for boxes in frames for box in boxes]
    if not flat:
        return None
    best: tuple[FaceBox, int] | None = None
    for candidate in flat:
        support = [
            box for box in flat
            if 0.4 * candidate.h <= box.h <= 1.6 * candidate.h
            and abs(box.cx - candidate.cx) <= 1.5 * candidate.w
            and abs(box.cy - candidate.cy) <= 1.5 * candidate.h
        ]
        frames_seen = len({round(box.t, 2) for box in support})
        if best is None or frames_seen > best[1]:
            best = (candidate, frames_seen)
    if best is None or best[1] < 2:
        return None
    candidate = best[0]
    support = [
        box for box in flat
        if 0.4 * candidate.h <= box.h <= 1.6 * candidate.h
        and abs(box.cx - candidate.cx) <= 1.5 * candidate.w
        and abs(box.cy - candidate.cy) <= 1.5 * candidate.h
    ]
    median_h = statistics.median(box.h for box in support)
    centre_x = statistics.median(box.cx for box in support)
    centre_y = statistics.median(box.cy for box in support)
    average_w = statistics.median(box.w for box in support)
    chosen = FaceBox(0.0, centre_x - average_w / 2, centre_y - median_h / 2, average_w, median_h)
    return chosen, best[1]


def camera_window(face: FaceBox, rw: int, rh: int) -> tuple[int, int, int, int]:
    """Yüzün çevresinden sabit kamera penceresi: (w, h, x, y)."""
    height = max(float(face.h) * WINDOW_H, float(face.w) * WINDOW_W / PANEL_ASPECT)
    width = height * PANEL_ASPECT
    if width > rw:
        width = float(rw)
        height = width / PANEL_ASPECT
    if height > rh:
        height = float(rh)
        width = height * PANEL_ASPECT
    width = int(round(width)) // 2 * 2
    height = int(round(height)) // 2 * 2
    x = int(round(face.cx - width / 2))
    y = int(round(face.cy - height / 2))
    x = max(0, min(x, max(0, rw - width)))
    y = max(0, min(y, max(0, rh - height)))
    return width, height, x, y


def build_face_plan(
    source: Path,
    start: float,
    end: float,
    content_rect_value: tuple[int, int, int, int] | None,
    face_region: str | None,
    log=print,
) -> dict:
    """Klip için tek yüz planı: {"panel": bool, "rect": (w,h,x,y)} veya köşe."""
    if not face_region or face_region == "kapali":
        return {"panel": False}
    if face_region != "oto":
        return {"panel": True, "corner": face_region}

    if content_rect_value:
        info = config.probe(source)
        video = next(s for s in info["streams"] if s["codec_type"] == "video")
        src_w, src_h = int(video["width"]), int(video["height"])
        crw, crh, crx, cry = content_rect_value
        rw = min(int(crw), src_w)
        rh = min(int(crh), src_h)
        rx = max(0, min(int(crx), src_w - rw))
        ry = max(0, min(int(cry), src_h - rh))
    else:
        _sw, _sh, rw, rh, rx, ry = content_rect(source)

    frames = sample_frames(source, start, end, rw, rh, rx, ry)
    chosen = choose_camera(frames)
    if chosen is None:
        log(
            "[klip] oto: klipte yüz bulunamadı; tüm klip tam kare (panel yok).",
            flush=True,
        )
        return {"panel": False}
    face, seen = chosen
    rect = camera_window(face, rw, rh)
    # Kamera bölgesi doğrulaması: yüz kare alanının belirgin bir kısmını kaplamalı.
    window_area = max(1.0, float(rect[0] * rect[1]))
    face_area = float(face.w * face.h)
    height_ratio = face.h / max(1.0, float(rect[1]))
    width_ratio = face.w / max(1.0, float(rect[0]))
    area_ratio = face_area / window_area
    if (
        face.h < MIN_FACE_PIXELS
        or height_ratio < MIN_FACE_H_RATIO
        or width_ratio < MIN_FACE_W_RATIO
        or area_ratio < MIN_FACE_AREA_RATIO
    ):
        log(
            "[klip] oto: yüz kamera alanını dolduramadı "
            f"(yüz {face.w:.0f}x{face.h:.0f} px, pencere {rect[0]}x{rect[1]}); panel yok.",
            flush=True,
        )
        return {"panel": False}
    log(
        f"[klip] oto: kamera yüzü seçildi (yükseklik {face.h:.0f} px, "
        f"{seen} karede görüldü); pencere {rect[0]}x{rect[1]}+{rect[2]}+{rect[3]}.",
        flush=True,
    )
    return {"panel": True, "rect": rect}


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
