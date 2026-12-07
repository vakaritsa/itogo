"""Сопоставление текстовых сегментов со спикерами по перекрытию таймкодов.

Чистые функции — легко тестируются на синтетических данных.
"""
from __future__ import annotations

from dataclasses import dataclass

from .transcribe import Segment
from .diarize import SpeakerTurn
from .cleanup import split_by_words


@dataclass
class Line:
    start: float
    end: float
    speaker: str
    text: str


def _overlap(a_start: float, a_end: float, b_start: float, b_end: float) -> float:
    return max(0.0, min(a_end, b_end) - max(a_start, b_start))


def assign_speaker(seg: Segment, turns: list[SpeakerTurn]) -> str:
    """Спикер с наибольшим перекрытием по времени; иначе ближайший по центру."""
    if not turns:
        return "SPEAKER_00"
    best, best_ov = None, 0.0
    for t in turns:
        ov = _overlap(seg.start, seg.end, t.start, t.end)
        if ov > best_ov:
            best_ov, best = ov, t.speaker
    if best is not None:
        return best
    # нет перекрытия — берём говорящего, чей центр ближе к центру сегмента
    center = (seg.start + seg.end) / 2
    nearest = min(turns, key=lambda t: abs((t.start + t.end) / 2 - center))
    return nearest.speaker


def fmt_ts(seconds: float) -> str:
    seconds = max(0, int(seconds))
    m, s = divmod(seconds, 60)
    h, m = divmod(m, 60)
    return f"{h:d}:{m:02d}:{s:02d}" if h else f"{m:d}:{s:02d}"


MIC_SPEAKER = "MIC"         # дорожка микрофона: в транскрипте всегда «Вы»


def merge_tracks(mic_segments: list[Segment], sys_segments: list[Segment],
                 sys_turns: list[SpeakerTurn]) -> list[Line]:
    """Сводит дорожку микрофона и системную в одну ленту реплик по времени.

    Микрофон — это всегда владелец, поэтому диаризация ему не нужна.
    Системной дорожке спикеры назначаются по перекрытию с интервалами pyannote.
    """
    tagged: list[tuple[Segment, str]] = []
    for seg in mic_segments:
        if seg.text:
            tagged.append((seg, MIC_SPEAKER))
    for seg in sys_segments:
        if not seg.text:
            continue
        # Сегменты Whisper бывают по полминуты и захватывают нескольких
        # говорящих — поэтому спикер определяется по каждому слову.
        tagged.extend(split_by_words(
            seg, lambda w: assign_speaker(Segment(w.start, w.end, w.text),
                                          sys_turns)))

    tagged.sort(key=lambda pair: pair[0].start)

    # подряд идущие куски одного говорящего — одна реплика
    lines: list[Line] = []
    for seg, spk in tagged:
        if lines and lines[-1].speaker == spk:
            prev = lines[-1]
            prev.end = seg.end
            prev.text = (prev.text + " " + seg.text).strip()
        else:
            lines.append(Line(start=seg.start, end=seg.end, speaker=spk,
                              text=seg.text))
    return lines
