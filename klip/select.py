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


def _sentence_spans(words: list) -> list[tuple[float, float]]:
    """Kelime zamanlarından cümle aralıklarını çıkar."""
    spans: list[tuple[float, float]] = []
    current: list = []
    for word in words:
        current.append(word)
        text = str(word.text).strip()
        if text.endswith((".", "!", "?", ":", ";")) or len(current) >= 12:
            spans.append((float(current[0].start), float(current[-1].end)))
            current = []
    if current:
        spans.append((float(current[0].start), float(current[-1].end)))
    return spans


def _snap_to_words(
    start: float, end: float, words: list, min_s: float, max_s: float
) -> tuple[float, float]:
    """Cümle ortasında kesmemek için başlangıcı/bitişi cümleye yasla.

    Klip cümle başında başlar (konuşmadan 0,3 sn önce) ve cümle sonunda
    biter (konuşmadan 0,5 sn sonra). Toplam süre hedef aralıkta kalır.
    """
    if not words:
        return start, end
    spans = _sentence_spans(words)
    if not spans:
        return start, end
    # Sesin bittiği yer videonun sonu değildir; pencere sonunu da kapsa.
    duration = max(float(words[-1].end) if hasattr(words[-1], "end") else end, end)
    # En yakın cümle başlangıcını bul.
    start_span = min(spans, key=lambda span: abs(span[0] - start))
    new_start = max(0.0, start_span[0] - 0.3)
    # Hedef aralıkta kalan en uygun cümle sonunu bul.
    best_end = None
    best_diff = None
    for span in spans:
        if span[1] <= new_start:
            continue
        candidate_end = min(duration, span[1] + 0.5)
        candidate_dur = candidate_end - new_start
        if candidate_dur < min_s - 1e-6 or candidate_dur > max_s + 1e-6:
            continue
        diff = abs(candidate_end - end)
        if best_diff is None or diff < best_diff:
            best_diff = diff
            best_end = candidate_end
    if best_end is None:
        # Aralıktan taşmayan en uzun cümleyi seç.
        for span in spans:
            if span[1] <= new_start:
                continue
            candidate_end = min(duration, span[1] + 0.5)
            candidate_dur = candidate_end - new_start
            if candidate_dur <= max_s + 1e-6 and candidate_dur > 0:
                if best_end is None or candidate_dur > (best_end - new_start):
                    best_end = candidate_end
    if best_end is None:
        best_end = min(duration, new_start + max_s)
    # Alt sınıfa düşmesin.
    if best_end - new_start < min_s:
        best_end = min(duration, new_start + min_s)
    return round(new_start, 2), round(best_end, 2)


def extra_parts(
    track: ScoreTrack,
    main: tuple[float, float],
    max_total: float,
    limit: int = 3,
    min_len: float = 3.5,
    max_len: float = 8.0,
    gap: float = 1.5,
    overlap: float = 0.15,
    accept=None,
) -> list[tuple[float, float]]:
    """Ana aralığa ek "güzel anlar" seçer: 3-8 sn, çakışmayan, yüksek puanlı.

    Toplam süre (geçişler dahil) max_total sınırını aşmaz.
    """
    span = float(track.duration)
    if span <= 0:
        return []
    prefix = [0.0]
    for value in track.total:
        prefix.append(prefix[-1] + value)

    def mean_score(a: float, b: float) -> float:
        first, last = track.index(a), track.index(b)
        if last <= first:
            return 0.0
        return (prefix[last] - prefix[first]) / (last - first)

    lengths = (4.0, 5.0, 6.0, 7.0)
    candidates: list[tuple[float, float, float]] = []
    t = 2.0
    while t + min_len <= span - 1.0:
        for length in lengths:
            end = t + length
            if length < min_len or length > max_len or end > span - 1.0:
                continue
            if not (end <= main[0] - gap or t >= main[1] + gap):
                continue
            score = mean_score(t, end)
            if score > 0:
                if accept is not None and not accept(t, end):
                    continue
                candidates.append((score, t, end))
        t += 1.0
    candidates.sort(key=lambda item: item[0], reverse=True)

    chosen: list[tuple[float, float]] = []
    total = main[1] - main[0]
    for _score, start, end in candidates:
        if len(chosen) >= limit:
            break
        if any(not (end <= other[0] - gap or start >= other[1] + gap) for other in chosen):
            continue
        if total + (end - start) - overlap > max_total + 1e-6:
            continue
        chosen.append((round(start, 2), round(end, 2)))
        total += (end - start) - overlap
    return chosen


def pick(
    track: ScoreTrack,
    count: int,
    min_s: float,
    max_s: float,
    words: list | None = None,
    regions: list[tuple[float, float]] | None = None,
    per_region: int = 0,
    accept=None,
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

    candidates: list[Window] = []
    starts: list[tuple[float, float]] = []
    if regions:
        for first_at, last_at in regions:
            left = max(0.0, float(first_at) + 1.0)
            right = min(duration, float(last_at) - 1.0)
            t = left
            while t + min_s <= right + 1e-6:
                starts.append((t, right))
                t += 1.0 if duration > 240 else 0.5
    else:
        t = 0.0
        while t + min_s <= duration + 1e-6:
            starts.append((t, duration))
            t += 1.0 if duration > 240 else 0.5
    for t, span_end in starts:
        best_end, best_score = t + min_s, -1.0
        end_limit = min(t + max_s, span_end)
        length = min_s
        while length <= end_limit - t + 1e-6:
            score = mean_score(t, t + length)
            if score > best_score:
                best_score, best_end = score, t + length
            length += 1.0 if max_s - min_s > 20 else 0.5
        audio_mean = 0.0
        try:
            chunk = track.audio[track.index(t):track.index(t + min_s) + 1]
            audio_mean = sum(chunk) / len(chunk) if chunk else 0.0
        except Exception:
            audio_mean = 0.0
        window = Window(t, best_end, best_score)
        window._audio_mean = audio_mean  # type: ignore[attr-defined]
        # Sahne doğrulaması: web sayfası içeren ya da oyun belirtisi olmayan anı atla.
        if accept is not None and not accept(window.start, window.end):
            continue
        candidates.append(window)

    if not regions:
        edge = 2.0 if duration > 20 else 0.5
        candidates = [
            w for w in candidates
            if w.start >= edge and w.end <= duration - edge
        ] or candidates
    high_audio = [w for w in candidates if getattr(w, "_audio_mean", 0.0) >= 0.2]
    if len(high_audio) >= count:
        pool = high_audio
    else:
        pool = candidates
    pool.sort(key=lambda w: w.score, reverse=True)

    min_gap = max(min_s, 20.0)
    cap = int(per_region or 0) if regions else 0
    used_regions: dict[int, int] = {}

    def _region_of(window) -> int:
        for i, (first_at, last_at) in enumerate(regions or []):
            if first_at - 0.01 <= window.start <= last_at + 0.01:
                return i
        return -1

    def _region_full(window) -> bool:
        if cap <= 0:
            return False
        return used_regions.get(_region_of(window), 0) >= cap

    def _remember(window) -> None:
        if cap > 0:
            key = _region_of(window)
            used_regions[key] = used_regions.get(key, 0) + 1

    def _too_close(window, chosen_list, gap):
        for c in chosen_list:
            if window.start < c.end + gap and window.end + gap > c.start:
                return True
            if abs(window.start - c.start) < gap:
                return True
        return False

    chosen: list[Window] = []
    for window in pool:
        if len(chosen) >= count:
            break
        if window.end - window.start < min_s:
            continue
        if _region_full(window):
            continue
        if any(window.start < c.end and window.end > c.start for c in chosen):
            continue
        if _too_close(window, chosen, min_gap):
            continue
        chosen.append(window)
        _remember(window)
    if len(chosen) < count:
        for window in pool:
            if len(chosen) >= count:
                break
            if _region_full(window):
                continue
            if any(abs(window.start - c.start) < 1.0 for c in chosen):
                continue
            if any(window.start < c.end and window.end > c.start for c in chosen):
                continue
            chosen.append(window)
            _remember(window)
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
        span = end - start
        if span <= 0:
            span = min_s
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
