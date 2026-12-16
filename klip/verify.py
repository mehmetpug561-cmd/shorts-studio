"""Kare doğrulaması: web sayfası/thumbnail ızgarası mı, gerçek oyun mu?

Uzun videoda analiz bölgelerinden 2 saniyede bir kare alınır. Kare çoğunlukla
web sayfası/thumbnail ızgarasıysa (yoğun ince yazı, düz koyu bloklar) o an
seçilmez. Oyun karesi pusula/HUD gibi belirtiler taşımalıdır. Seçim sırasında
uygun olmayan an atlanır; aynı bölgeden sıradaki uygun an denenir.
"""
from __future__ import annotations

import bisect
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from . import config

SCAN_W, SCAN_H = 960, 540    # sahne taraması kare boyutu
PAGE_W, PAGE_H = 640, 360    # sayfa ölçümü için küçültülmüş boyut
SCAN_INTERVAL = 2.0          # saniye
PAGE_TEXT_MIN = 15           # koyu zemin üstünde küçük parlak yazı parçası
PAGE_DARK_MIN = 0.14         # düz koyu alan oranı
PAGE_EDGE_MIN = 0.27         # kenar yoğunluğu
GAME_COMPASS_MIN = 3         # üst-orta şeritte pusula benzeri beyaz işaret
GAME_FRACTION = 0.75        # uzun aralıkta karelerin en az bu kadarı oyun olmalı
GAME_FRACTION_SHORT = 0.60   # 3-4 örnekli aralık
GAME_FRACTION_TINY = 0.50    # 1-2 örnekli kısa ek parça
GAME_VIDEO_MIN = 0.35        # videonun tamamı oyun karesi değilse yalnız sayfa kontrolü
PAGE_PAD = 0.75              # seçim aralığı sayfa örneğine bu kadar yakınsa reddet


def _cv2():
    import cv2

    return cv2


def page_features(image) -> dict:
    """Web sayfası/thumbnail ızgarası belirtileri (640x360 gri ölçekte)."""
    cv2 = _cv2()
    small = cv2.resize(image, (PAGE_W, PAGE_H), interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    maxc = small.max(axis=2)
    minc = small.min(axis=2)
    dark = maxc < 38
    dark_flat = float((dark & ((maxc - minc) < 14)).mean())

    mask = ((gray > 140) & (maxc > 170)).astype("uint8")
    count, _labels, stats, centroids = cv2.connectedComponentsWithStats(mask, 8)
    on_dark = 0
    for i in range(1, count):
        area = int(stats[i, cv2.CC_STAT_AREA])
        w = int(stats[i, cv2.CC_STAT_WIDTH])
        h = int(stats[i, cv2.CC_STAT_HEIGHT])
        # İnce yazı harfi boyutunda, koyu zemin üstünde duran parlak parçalar.
        if not (5 <= area <= 220 and 2 <= w <= 55 and 3 <= h <= 16 and w / h >= 0.8):
            continue
        cx, cy = int(centroids[i][0]), int(centroids[i][1])
        y0, y1 = max(0, cy - 8), min(PAGE_H, cy + 8)
        x0, x1 = max(0, cx - 12), min(PAGE_W, cx + 12)
        if dark[y0:y1, x0:x1].mean() > 0.45:
            on_dark += 1

    gx = cv2.Sobel(gray, cv2.CV_32F, 1, 0)
    gy = cv2.Sobel(gray, cv2.CV_32F, 0, 1)
    edges = float((cv2.magnitude(gx, gy) > 80).mean())
    page = (
        on_dark >= PAGE_TEXT_MIN
        and dark_flat >= PAGE_DARK_MIN
        and edges >= PAGE_EDGE_MIN
    )
    return {
        "page": bool(page),
        "on_dark_text": on_dark,
        "dark_flat": round(dark_flat, 3),
        "edges": round(edges, 3),
    }


def game_features(image) -> dict:
    """Oyun alanı belirtileri: pusula şeridi, silah/HUD kutusu, nişangâh."""
    cv2 = _cv2()
    if image.shape[1] != SCAN_W or image.shape[0] != SCAN_H:
        image = cv2.resize(image, (SCAN_W, SCAN_H), interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)

    # Üst-orta pusula şeridi (oyun kırpmasının üstünde kalır): beyaz, ince işaretler.
    y0, y1 = int(SCAN_H * 0.045), int(SCAN_H * 0.10)
    x0, x1 = int(SCAN_W * 0.38), int(SCAN_W * 0.62)
    strip_v = hsv[y0:y1, x0:x1, 2]
    strip_s = hsv[y0:y1, x0:x1, 1]
    tm = ((strip_v > 200) & (strip_s < 80)).astype("uint8")
    count, _labels, stats, _cent = cv2.connectedComponentsWithStats(tm, 8)
    compass = sum(
        1
        for i in range(1, count)
        if 2 <= stats[i, cv2.CC_STAT_AREA] <= 400
        and stats[i, cv2.CC_STAT_HEIGHT] <= 30
        and stats[i, cv2.CC_STAT_WIDTH] <= 60
    )

    # Sağ-alt HUD kutusu (oyun kırpmasının sağ-altı): sarı-yeşil çerçeve.
    wr = hsv[int(SCAN_H * 0.86):, int(SCAN_W * 0.64):int(SCAN_W * 0.78)]
    yellow = 0.0
    if wr.size:
        yellow = float(
            (
                (wr[:, :, 0] >= 18)
                & (wr[:, :, 0] <= 48)
                & (wr[:, :, 1] >= 90)
                & (wr[:, :, 2] >= 110)
            ).mean()
        )

    # Merkez nişangâh: küçük, parlak, düşük doygunluklu pikseller.
    cc = gray[int(SCAN_H * 0.46):int(SCAN_H * 0.54), int(SCAN_W * 0.46):int(SCAN_W * 0.54)]
    ch = hsv[int(SCAN_H * 0.46):int(SCAN_H * 0.54), int(SCAN_W * 0.46):int(SCAN_W * 0.54)]
    cross = float(((cc > 190) & (ch[:, :, 1] < 70)).mean())

    # Pusula şeridi oyun alanının güvenilir HUD işaretidir; menülerde bulunmaz.
    game = compass >= GAME_COMPASS_MIN
    return {
        "game": bool(game),
        "compass": compass,
        "yellow": round(yellow, 3),
        "cross": round(cross, 3),
    }


@dataclass
class SceneSample:
    t: float
    page: bool
    game: bool


def classify(image) -> tuple[bool, bool, dict]:
    """Kare için (web sayfası mı, oyun belirtisi var mı, ölçümler)."""
    try:
        page_info = page_features(image)
        game_info = game_features(image)
    except Exception:  # noqa: BLE001 - cv2 yoksa doğrulama yapılmaz
        return False, True, {"error": "cv2 yok"}
    if page_info["page"]:
        # Sayfa kareleri oyun sayılmaz; oyun ölçümü yalnızca özet için kalır.
        return True, False, {**page_info, **game_info}
    return False, game_info["game"], {**page_info, **game_info}


class SceneMap:
    """Zaman çizelgesindeki web sayfası ve oyun örneklerinden seçim filtresi."""

    def __init__(self, samples: list[SceneSample], interval: float = SCAN_INTERVAL):
        self.samples = sorted(samples, key=lambda s: s.t)
        self.interval = interval
        self._times = [s.t for s in self.samples]
        self._prefix = [0]
        for sample in self.samples:
            self._prefix.append(self._prefix[-1] + (1 if sample.game else 0))
        self._pages = [s.t for s in self.samples if s.page]
        games = sum(1 for s in self.samples if s.game)
        self._game_ratio = games / len(self.samples) if self.samples else 0.0

    def is_game_video(self) -> bool:
        """Kaynak oyun (HUD'lu) görüntüsü mü? Değilse oyun şartı aranmaz."""
        if not self.samples:
            return True
        return self._game_ratio >= GAME_VIDEO_MIN

    def page_in(self, start: float, end: float, pad: float = PAGE_PAD) -> bool:
        i = bisect.bisect_left(self._pages, start - pad)
        return i < len(self._pages) and self._pages[i] <= end + pad

    def game_fraction(self, start: float, end: float) -> float | None:
        lo = bisect.bisect_left(self._times, start - 1e-6)
        hi = bisect.bisect_right(self._times, end + 1e-6)
        if hi <= lo:
            return None
        return (self._prefix[hi] - self._prefix[lo]) / (hi - lo)

    def accept(self, start: float, end: float) -> bool:
        """Aralık web sayfası içermiyor ve çoğunluğu oyun karesi mi?"""
        if not self.samples:
            return True
        if self.page_in(start, end):
            return False
        if not self.is_game_video():
            # Sohbet/yaşam videoları: oyun HUD'u aranmaz, sayfa içermeyen her an uygun.
            return True
        fraction = self.game_fraction(start, end)
        if fraction is None:
            # Kısa aralık örnek ızgarasına düşmediyse en yakın örnek(lere) bak.
            i = bisect.bisect_left(self._times, start)
            near = []
            if i > 0:
                near.append(self.samples[i - 1])
            if i < len(self.samples):
                near.append(self.samples[i])
            if not near:
                return False
            if min(min(abs(s.t - start), abs(s.t - end)) for s in near) > self.interval * 1.5:
                return False
            fraction = sum(1 for s in near if s.game) / len(near)
            count = len(near)
        else:
            count = self._count(start, end)
        if count <= 2:
            limit = GAME_FRACTION_TINY
        elif count <= 4:
            limit = GAME_FRACTION_SHORT
        else:
            limit = GAME_FRACTION
        return fraction >= limit

    def _count(self, start: float, end: float) -> int:
        return bisect.bisect_right(self._times, end + 1e-6) - bisect.bisect_left(self._times, start - 1e-6)

    def page_ranges(self) -> list[tuple[float, float]]:
        if not self._pages:
            return []
        ranges: list[tuple[float, float]] = []
        first = last = self._pages[0]
        for t in self._pages[1:]:
            if t - last <= self.interval * 1.5:
                last = t
            else:
                ranges.append((round(first, 1), round(last, 1)))
                first = last = t
        ranges.append((round(first, 1), round(last, 1)))
        return ranges

    def info(self) -> dict:
        pages = sum(1 for s in self.samples if s.page)
        games = sum(1 for s in self.samples if s.game)
        return {
            "samples": len(self.samples),
            "page_samples": pages,
            "game_samples": games,
            "game_ratio": round(self._game_ratio, 3),
            "game_video": self.is_game_video(),
            "page_ranges": self.page_ranges(),
        }

    def summary(self) -> str:
        data = self.info()
        if not data["samples"]:
            return "Sahne doğrulaması yapılamadı (kare örneği yok)."
        text = (
            f"Sahne doğrulaması: {data['samples']} kare, "
            f"{data['game_samples']} oyun, {data['page_samples']} web sayfası"
        )
        if data["page_ranges"]:
            spans = ", ".join(f"{a:.0f}-{b:.0f} sn" for a, b in data["page_ranges"])
            text += f"; sayfa aralıkları: {spans}"
        return text + "."


def _extract_frames(source: Path, start: float, end: float, pattern: Path, interval: float) -> int:
    command = [
        config.ffmpeg(), "-v", "error",
        "-ss", f"{max(0.0, start):.3f}",
        "-t", f"{max(0.5, end - start):.3f}",
        "-i", str(source),
        "-vf", f"fps=1/{interval},scale={SCAN_W}:{SCAN_H}",
        "-q:v", "4", "-y", str(pattern),
    ]
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode != 0:
        return 0
    return 1


def scan_scene(
    source: Path,
    ranges: list[tuple[float, float]],
    work_dir: Path,
    interval: float = SCAN_INTERVAL,
) -> SceneMap:
    """Aralıklardan 2 saniyede bir kare alıp web sayfası/oyun örneklerini çıkar."""
    try:
        import cv2  # noqa: F401
    except Exception:  # noqa: BLE001
        return SceneMap([])
    temp = Path(tempfile.mkdtemp(prefix="scene-", dir=str(work_dir)))
    samples: list[SceneSample] = []
    try:
        for index, (start, end) in enumerate(ranges):
            pattern = temp / f"r{index:02d}_%05d.jpg"
            _extract_frames(source, float(start), float(end), pattern, interval)
            files = sorted(temp.glob(f"r{index:02d}_*.jpg"))
            for number, path in enumerate(files):
                image = cv2.imread(str(path))
                if image is None:
                    continue
                page, game, _info = classify(image)
                t = float(start) + number * interval
                samples.append(SceneSample(round(t, 2), page, game))
                path.unlink(missing_ok=True)
    finally:
        shutil.rmtree(temp, ignore_errors=True)
    return SceneMap(samples, interval)
