"""Ses, sahne ve hareket ölçümü; ağırlıklı çekicilik puanı."""
from __future__ import annotations

import math
import shutil
import subprocess
import tempfile
from array import array
from dataclasses import dataclass, field
from pathlib import Path

from . import config

AUDIO_STEP = 0.25      # saniye
VIDEO_FPS = 8          # analiz kare hızı
FRAME_W, FRAME_H = 96, 54


@dataclass
class ScoreTrack:
    duration: float
    step: float
    audio: list[float]
    motion: list[float]
    cuts: list[float]
    speech: list[float]
    total: list[float]
    has_speech: bool
    centers: list[float] = field(default_factory=list)

    def index(self, seconds: float) -> int:
        return min(len(self.total) - 1, max(0, int(seconds / self.step)))

    def mean(self, start: float, end: float) -> float:
        first, last = self.index(start), self.index(max(end, start + self.step))
        chunk = self.total[first:last + 1]
        return sum(chunk) / len(chunk) if chunk else 0.0


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(len(ordered) * pct)))
    return ordered[idx]


def _normalise(values: list[float], low_pct: float = 0.10, high_pct: float = 0.95) -> list[float]:
    if not values:
        return []
    low = _percentile(values, low_pct)
    high = _percentile(values, high_pct)
    if high <= low:
        return [0.5 for _ in values]
    return [min(1.0, max(0.0, (v - low) / (high - low))) for v in values]


def _decode_raw(path: Path, work_dir: Path | None = None) -> tuple[bytes, bytes] | None:
    """Tek ffmpeg geçişi: ses (16 kHz mono) ve gri kareler (8 fps, 96x54).

    Video bir kez çözülür; hem ses hem görüntü ölçümü aynı geçişten gelir.
    """
    temp = Path(work_dir) if work_dir else Path(tempfile.mkdtemp(prefix="klip-raw-"))
    temp.mkdir(parents=True, exist_ok=True)
    video_raw = temp / "raw_video.gray"
    audio_raw = temp / "raw_audio.pcm"
    graph = (
        f"[0:v]fps={VIDEO_FPS},scale={FRAME_W}:{FRAME_H},format=gray[v];"
        "[0:a]aresample=16000,aformat=sample_fmts=s16:channel_layouts=mono[a]"
    )
    process = subprocess.run(
        [config.ffmpeg(), "-v", "error", "-i", str(path),
         "-filter_complex", graph,
         "-map", "[v]", "-f", "rawvideo", "-pix_fmt", "gray", "-y", str(video_raw),
         "-map", "[a]", "-f", "s16le", "-y", str(audio_raw)],
        capture_output=True, text=True,
    )
    result = None
    if process.returncode == 0 and video_raw.is_file() and audio_raw.is_file():
        result = (video_raw.read_bytes(), audio_raw.read_bytes())
    for item in (video_raw, audio_raw):
        item.unlink(missing_ok=True)
    if not work_dir:
        shutil.rmtree(temp, ignore_errors=True)
    return result


def _levels_from_pcm(data: bytes) -> list[float]:
    """0,25 sn'lik pencerelerde RMS ses seviyesi (dB)."""
    chunk_bytes = int(16000 * AUDIO_STEP) * 2
    levels: list[float] = []
    for start in range(0, len(data), chunk_bytes):
        piece = data[start:start + chunk_bytes]
        piece = piece[: len(piece) - (len(piece) % 2)]
        samples = array("h")
        samples.frombytes(piece)
        if not samples:
            levels.append(-90.0)
            continue
        energy = sum(s * s for s in samples) / len(samples)
        levels.append(10 * math.log10(energy / 32768 ** 2 + 1e-12))
    return levels


def audio_levels(path: Path, duration: float) -> list[float]:
    """0,25 sn'lik pencerelerde RMS ses seviyesi (dB)."""
    process = __import__("subprocess").Popen(
        [config.ffmpeg(), "-v", "error", "-i", str(path), "-vn", "-ac", "1",
         "-ar", "16000", "-f", "s16le", "-"],
        stdout=__import__("subprocess").PIPE, stderr=__import__("subprocess").DEVNULL,
    )
    assert process.stdout is not None
    chunk_samples = int(16000 * AUDIO_STEP)
    chunk_bytes = chunk_samples * 2
    levels: list[float] = []
    while True:
        data = process.stdout.read(chunk_bytes)
        if not data:
            break
        samples = array("h")
        samples.frombytes(data[: len(data) - (len(data) % 2)])
        if not samples:
            levels.append(-90.0)
            continue
        energy = sum(s * s for s in samples) / len(samples)
        levels.append(10 * math.log10(energy / 32768 ** 2 + 1e-12))
    process.wait()
    return levels


def detect_content_rect(path: Path) -> tuple[int, int, int, int] | None:
    """Siyah bantları bul: (genişlik, yükseklik, x, y)."""
    process = __import__("subprocess").run(
        [config.ffmpeg(), "-hide_banner", "-ss", "2", "-t", "20", "-i", str(path),
         "-vf", "cropdetect=24:16:0", "-f", "null", "-"],
        capture_output=True, text=True,
    )
    best: tuple[int, int, int, int] | None = None
    for line in process.stderr.splitlines():
        if "crop=" in line:
            try:
                spec = line.split("crop=")[-1].split()[0]
                w, h, x, y = (int(v) for v in spec.split(":"))
                if w > 0 and h > 0:
                    best = (w, h, x, y)
            except ValueError:
                continue
    return best


def _frames_from_raw(data: bytes) -> tuple[list[float], list[float], list[float], list[float], list[float]]:
    """Hareket, kesme zamanları, yatay ilgi merkezi ve düzlük (0-1)."""
    frame_size = FRAME_W * FRAME_H
    prev: bytes | None = None
    motion: list[float] = []
    times: list[float] = []
    cuts: list[float] = []
    centers: list[float] = []
    flat: list[float] = []
    index = 0
    for offset in range(0, len(data) - frame_size + 1, frame_size):
        frame = data[offset:offset + frame_size]
        mean = sum(frame) / frame_size
        sampled = frame[::7]
        variance = sum((v - mean) ** 2 for v in sampled) / len(sampled)
        if index > 0:
            flat.append(1.0 if (mean < 22 or mean > 236 or variance < 18) else 0.0)
        if prev is not None:
            diffs = [abs(a - b) for a, b in zip(frame, prev)]
            mean_diff = sum(diffs) / frame_size / 255.0
            motion.append(min(1.0, mean_diff * 6.0))
            times.append(index / VIDEO_FPS)
            if mean_diff > 0.18:
                cuts.append(index / VIDEO_FPS)
            total = sum(diffs) or 1
            center = sum((i % FRAME_W) * d for i, d in enumerate(diffs)) / total
            centers.append(center / FRAME_W)
        prev = frame
        index += 1
    return motion, times, cuts, centers, flat


def motion_and_center(path: Path, duration: float) -> tuple[list[float], list[float], list[float], list[float], list[float]]:
    """Hareket, kesme zamanları, yatay ilgi merkezi ve düzlük (0-1)."""
    process = __import__("subprocess").Popen(
        [config.ffmpeg(), "-v", "error", "-i", str(path),
         "-vf", f"fps={VIDEO_FPS},scale={FRAME_W}:{FRAME_H},format=gray",
         "-f", "rawvideo", "-pix_fmt", "gray", "-"],
        stdout=__import__("subprocess").PIPE, stderr=__import__("subprocess").DEVNULL,
    )
    assert process.stdout is not None
    frame_size = FRAME_W * FRAME_H
    prev: bytes | None = None
    motion: list[float] = []
    times: list[float] = []
    cuts: list[float] = []
    centers: list[float] = []
    flat: list[float] = []
    index = 0
    while True:
        frame = process.stdout.read(frame_size)
        if len(frame) < frame_size:
            break
        luma = frame
        mean = sum(luma) / frame_size
        variance = sum((v - mean) ** 2 for v in luma[::7]) / len(luma[::7])
        # Logo kartı, siyah ekran, düz duvar gibi boş kareler avantaj almasın.
        if index > 0:
            flat.append(1.0 if (mean < 22 or mean > 236 or variance < 18) else 0.0)
        if prev is not None:
            diffs = [abs(a - b) for a, b in zip(frame, prev)]
            mean_diff = sum(diffs) / frame_size / 255.0
            motion.append(min(1.0, mean_diff * 6.0))
            times.append(index / VIDEO_FPS)
            if mean_diff > 0.18:
                cuts.append(index / VIDEO_FPS)
            total = sum(diffs) or 1
            center = sum((i % FRAME_W) * d for i, d in enumerate(diffs)) / total
            centers.append(center / FRAME_W)
        prev = frame
        index += 1
    process.wait()
    return motion, times, cuts, centers, flat


def build_track(
    path: Path,
    duration: float,
    words: list | None = None,
    work_dir: Path | None = None,
) -> ScoreTrack:
    """Ses + hareket/sahne + (varsa) konuşma puanlarını birleştir."""
    step = AUDIO_STEP
    bucket_count = max(1, int(math.ceil(duration / step)))

    raw = _decode_raw(path, work_dir)
    if raw is not None:
        levels = _levels_from_pcm(raw[1])
        motion, times, cuts, centers, flat = _frames_from_raw(raw[0])
    else:
        # Tek geçiş başarısız olduysa (ses yok gibi) eski iki geçişe dön.
        levels = audio_levels(path, duration)
        motion, times, cuts, centers, flat = motion_and_center(path, duration)
    audio_norm = _normalise(levels)
    audio = (audio_norm + [0.0] * bucket_count)[:bucket_count]
    # Ani yükselmeler (bağırma, gülme, tepki) için fark sinyali.
    novelty = [0.0]
    for i in range(1, len(audio)):
        novelty.append(max(0.0, audio[i] - audio[i - 1]))
    novelty = _normalise(novelty)
    audio_signal = [
        min(1.0, 0.65 * audio[i] + 0.35 * novelty[i]) for i in range(bucket_count)
    ]

    motion_buckets = [0.0] * bucket_count
    counts = [0] * bucket_count
    for value, t in zip(motion, times):
        idx = min(bucket_count - 1, int(t / step))
        motion_buckets[idx] += value
        counts[idx] += 1
    motion_buckets = [
        motion_buckets[i] / counts[i] if counts[i] else 0.0 for i in range(bucket_count)
    ]
    cut_density = [0.0] * bucket_count
    for t in cuts:
        idx = min(bucket_count - 1, int(t / step))
        for offset in (-4, -2, 0, 2, 4):
            j = idx + offset
            if 0 <= j < bucket_count:
                cut_density[j] += 0.25
    cut_density = _normalise(cut_density)
    motion_norm = _normalise(motion_buckets)
    flat_buckets = [0.0] * bucket_count
    for value, t in zip(flat, times):
        idx = min(bucket_count - 1, int(t / step))
        flat_buckets[idx] = max(flat_buckets[idx], value)
    video_signal = [
        min(1.0, 0.45 * motion_norm[i] + 0.55 * cut_density[i])
        for i in range(bucket_count)
    ]

    speech = [0.0] * bucket_count
    has_speech = False
    if words:
        has_speech = True
        word_counts = [0] * bucket_count
        bonus = [0.0] * bucket_count
        for word in words:
            idx = min(bucket_count - 1, int(word.start / step))
            word_counts[idx] += 1
            if word.text.rstrip().endswith(("!", "?")):
                bonus[idx] += 1.0
            if word.text.isupper() and len(word.text) > 2:
                bonus[idx] += 0.5
        density = [c / 2.0 for c in word_counts]  # 0,25 sn'de ~2 kelime = yoğun
        density = _normalise(density, 0.2, 0.95)
        bonus = _normalise(bonus, 0.3, 1.0)
        speech = [min(1.0, 0.75 * density[i] + 0.25 * bonus[i]) for i in range(bucket_count)]

    if has_speech:
        total = [
            0.40 * audio_signal[i] + 0.30 * video_signal[i] + 0.30 * speech[i]
            - 0.35 * flat_buckets[i]
            for i in range(bucket_count)
        ]
    else:
        total = [
            0.55 * audio_signal[i] + 0.45 * video_signal[i] - 0.35 * flat_buckets[i]
            for i in range(bucket_count)
        ]

    # 3 saniyelik yumuşatma: tekil tepeler yerine bölge puanı.
    window = max(1, int(3.0 / step))
    smoothed = []
    for i in range(bucket_count):
        chunk = total[max(0, i - window // 2): i + window // 2 + 1]
        smoothed.append(sum(chunk) / len(chunk))

    return ScoreTrack(
        duration=duration,
        step=step,
        audio=audio_signal,
        motion=video_signal,
        cuts=cuts,
        speech=speech,
        total=smoothed,
        has_speech=has_speech,
        centers=centers,
    )


def centre_for(track: ScoreTrack, start: float, end: float) -> float:
    """Klipte hareketin yoğun olduğu yatay merkez (0-1)."""
    if not track.centers:
        return 0.5
    rate = VIDEO_FPS
    first = max(0, int(start * rate) - 1)
    last = min(len(track.centers) - 1, int(end * rate))
    chunk = track.centers[first:last + 1]
    if not chunk:
        return 0.5
    chunk = sorted(chunk)
    return chunk[len(chunk) // 2]
