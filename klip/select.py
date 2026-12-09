"""En yüksek puanlı, çakışmayan klipleri seç."""
from __future__ import annotations

from dataclasses import dataclass, field

from .analyze import ScoreTrack

REASON_NAMES = {
    "audio": "ses enerjisi yüksek",
    "video": "sahne değişimi ve hareket yoğun",
    "speech": "konuşma yoğun",
}


@dataclass
class Window:
    start: float
    end: float
    score: float
    reasons: list[str] = field(default_factory=list)

    @property
    def duration(self) -> float:
        return self.end - self.start


def _clamp_range(duration: float, min_s: float, max_s: float) -> tuple[float, float]:
    min_s = max(2.0, min(min_s, duration))
    max_s = max(min_s + 0.5, min(max_s, duration))
    return min_s, max_s


def _snap_to_words(
    start: float, end: float, words: list, min_s: float, max_s: float
) -> tuple[float, float]:
    """Cümle ortasında kesmemek için başlangıcı/bitişi kelimeye yasla."""
    if not words:
        return start, end
    starts = [w.start for w in words]
    ends = [w.end for w in words]
    best_start = min(starts, key=lambda s: abs(s - start))
    if abs(best_start - start) <= 2.0:
        start = best_start
    candidates = [e for e in ends if e - start >= min_s and e - start <= max_s]
    if candidates:
        end = min(candidates, key=lambda e: abs(e - end))
    return start, end


def pick(
    track: ScoreTrack,
    count: int,
    min_s: float,
    max_s: float,
    words: list | None = None,
) -> list[Window]:
    duration = track.duration
    min_s, max_s = _clamp_range(duration, min_s, max_s)
    prefix = [0.0]
    for value in track.total:
        prefix.append(prefix[-1] + value)

    def mean_score(a: float, b: float) -> float:
        first = track.index(a)
        last = track.index(b)
        if last <= first:
            return 0.0
        return (prefix[last] - prefix[first]) / (last - first)

    # Her başlangıç için aralık içindeki en iyi bitişi bul.
    candidates: list[Window] = []
    t = 0.0
    while t + min_s <= duration + 1e-6:
        best_end, best_score = t + min_s, -1.0
        end_limit = min(t + max_s, duration)
        length = min_s
        while length <= end_limit - t + 1e-6:
            score = mean_score(t, t + length)
            if score > best_score:
                best_score, best_end = score, t + length
            length += 1.0 if max_s - min_s > 20 else 0.5
        candidates.append(Window(t, best_end, best_score))
        t += 1.0 if duration > 240 else 0.5

    # Açılış ve kapanış kartlarını dışarıda bırak.
    edge = 2.0 if duration > 20 else 0.5
    candidates = [
        w for w in candidates
        if w.start >= edge and w.end <= duration - edge
    ] or candidates
    candidates.sort(key=lambda w: w.score, reverse=True)
    chosen: list[Window] = []
    for window in candidates:
        if len(chosen) >= count:
            break
        if window.end - window.start < min_s:
            continue
        if any(window.start < c.end and window.end > c.start for c in chosen):
            continue
        chosen.append(window)
    # Yeterli klip yoksa: gerekirse küçük çakışmaya izin ver.
    if len(chosen) < count:
        for window in candidates:
            if len(chosen) >= count:
                break
            if any(abs(window.start - c.start) < 1.0 for c in chosen):
                continue
            chosen.append(window)

    result: list[Window] = []
    for window in sorted(chosen, key=lambda w: w.start)[:count]:
        start, end = _snap_to_words(window.start, window.end, words or [], min_s, max_s)
        reasons = []
        audio_part = sum(track.audio[track.index(start):track.index(end) + 1])
        video_part = sum(track.motion[track.index(start):track.index(end) + 1])
        if audio_part > 0 and video_part > 0:
            if audio_part >= video_part:
                reasons.append(REASON_NAMES["audio"])
            else:
                reasons.append(REASON_NAMES["video"])
        if track.has_speech:
            speech_part = sum(track.speech[track.index(start):track.index(end) + 1])
            if speech_part > 0:
                reasons.append(REASON_NAMES["speech"])
        if not reasons:
            reasons.append("en yüksek toplam puan")
        result.append(Window(round(start, 2), round(end, 2), round(track.mean(start, end), 4), reasons))
    return result
