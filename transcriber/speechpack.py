"""Дорожка микрофона без пауз: в распознавание уходит только речь.

На созвоне владелец говорит минут десять из сорока, остальное — тишина. Whisper
слушает окнами по 30 секунд и на тишине сочиняет, а сочинённое тащит дальше и
затирает им настоящую речь. Поэтому куски речи склеиваются подряд, а таймкоды
после распознавания возвращаются на место в исходной записи.
"""
from __future__ import annotations

import wave
from bisect import bisect_right
from dataclasses import dataclass, replace
from pathlib import Path

from .cleanup import norm_tokens, split_by_words
from .transcribe import Segment, Word

PAD_SEC = 0.3         # запас вокруг речи: тихие начала и концы слов
JOIN_SEC = 1.0        # паузы короче — часть фразы, их не вырезаем
GAP_SEC = 0.5         # тишина на месте вырезанной паузы
MIN_VOICED_SEC = 0.12  # меньше — щелчок мыши или стук, а не слово

WORD_REACH_SEC = 0.5   # столько речи вокруг слова считается им покрытой
WORD_MAX_SEC = 1.0     # выдуманное слово бывает растянуто на полминуты
HOLE_MIN_SEC = 2.0     # столько речи без единого слова — модель её проглотила
HOLE_JOIN_SEC = 2.0

# Собеседники: режем только долгие паузы — демонстрация экрана, ожидание,
# «секунду, найду файл». Обычные паузы между репликами нужны облаку, чтобы
# различать спикеров, поэтому остаются как есть.
TALK_JOIN_SEC = 3.0
TALK_PAD_SEC = 0.5
TALK_GAP_SEC = 1.0


@dataclass
class Piece:
    src: float        # начало куска в исходной записи
    dst: float        # начало куска в склейке
    length: float


def speech_regions(frames: list[float], total: float,
                   frame_sec: float = 0.03, join: float = JOIN_SEC,
                   pad: float = PAD_SEC) -> list[tuple[float, float]]:
    """Начала речевых кадров → интервалы речи с запасом по краям."""
    groups: list[list[float]] = []            # [начало, конец, секунд речи]
    for t in frames:
        if groups and t - groups[-1][1] <= join:
            groups[-1][1] = t + frame_sec
            groups[-1][2] += frame_sec
        else:
            groups.append([t, t + frame_sec, frame_sec])
    regions: list[tuple[float, float]] = []
    for a, b, voiced in groups:
        if voiced < MIN_VOICED_SEC - 1e-6:
            continue
        a, b = max(0.0, a - pad), min(total, b + pad)
        if regions and a <= regions[-1][1]:     # запасы соседей сошлись
            regions[-1] = (regions[-1][0], b)
        else:
            regions.append((a, b))
    return regions


def pack(src: Path, dst: Path, frames: list[float], join: float = JOIN_SEC,
         pad: float = PAD_SEC, gap_sec: float = GAP_SEC) -> list[Piece]:
    """Пишет в dst только речь из src. Возвращает карту кусков."""
    pieces: list[Piece] = []
    with wave.open(str(src), "rb") as f, wave.open(str(dst), "wb") as out:
        rate = f.getframerate()
        out.setparams(f.getparams())
        gap = b"\0" * (int(gap_sec * rate) * f.getsampwidth() * f.getnchannels())
        pos = 0
        for a, b in speech_regions(frames, f.getnframes() / rate, join=join, pad=pad):
            first, last = round(a * rate), round(b * rate)
            f.setpos(first)
            out.writeframes(f.readframes(last - first) + gap)
            pieces.append(Piece(first / rate, pos / rate, (last - first) / rate))
            pos += last - first + int(gap_sec * rate)
    return pieces


def to_source(t: float, pieces: list[Piece]) -> float:
    """Момент склейки → момент исходной записи (пауза — к концу куска)."""
    i = max(0, bisect_right([p.dst for p in pieces], t) - 1)
    p = pieces[i]
    return p.src + min(max(t - p.dst, 0.0), p.length)


def unpack_turns(turns: list, pieces: list[Piece]) -> list:
    """Реплики спикеров со шкалы склейки — на шкалу исходной записи.

    Реплика через вырезанную паузу делится: между кусками в настоящем
    разговоре была тишина, и она не принадлежит никому.
    """
    out = []
    for t in turns:
        for p in pieces:
            a = max(t.start, p.dst)
            b = min(t.end, p.dst + p.length)
            if b > a:
                out.append(replace(t, start=p.src + a - p.dst, end=p.src + b - p.dst))
    return out


def unpack(segments: list[Segment], pieces: list[Piece],
           gap_sec: float = GAP_SEC) -> list[Segment]:
    """Возвращает таймкоды склейки на место в исходной записи.

    Сегмент, захвативший несколько кусков, делится: между ними в настоящем
    разговоре могла пройти минута чужой речи.
    """
    if not pieces:
        return []
    starts = [p.dst for p in pieces]

    def piece_at(t: float) -> int:
        return max(0, bisect_right(starts, t) - 1)

    def back(t: float, p: Piece) -> float:
        return p.src + min(max(t - p.dst, 0.0), p.length)

    total = pieces[-1].dst + pieces[-1].length + gap_sec
    out: list[Segment] = []
    for seg in segments:
        if not seg.words and seg.start == seg.end == 0:
            out.append(seg)                    # движок вернул текст без таймкодов
            continue
        if seg.start > total:
            continue                           # за концом звука речи быть не может
        for part, label in split_by_words(
                seg, lambda w: "" if w.start > total else str(
                    piece_at((w.start + w.end) / 2 if seg.words else w.start))):
            if not label:
                continue
            p = pieces[int(label)]
            words = [Word(back(w.start, p), back(w.end, p), w.text) for w in part.words]
            # у сегмента границы грубее, чем у слов
            start = words[0].start if words else back(part.start, p)
            end = words[-1].end if words else back(part.end, p)
            out.append(replace(part, start=start, end=end, words=words))
    return out


def packed_frames(frames: list[float], pieces: list[Piece]) -> list[float]:
    """Речевые кадры исходной записи на шкале склейки."""
    starts = [p.src for p in pieces]
    out = []
    for t in frames:
        i = bisect_right(starts, t) - 1
        if i >= 0 and t < pieces[i].src + pieces[i].length:
            out.append(pieces[i].dst + t - pieces[i].src)
    return out


def drop_prompt_echo(segments: list[Segment], prompt: str) -> list[Segment]:
    """Убирает сегменты, где модель вместо речи повторила подсказку."""
    hint = " " + " ".join(norm_tokens(prompt)) + " "
    return [s for s in segments
            if len(norm_tokens(s.text)) < 3
            or f" {' '.join(norm_tokens(s.text))} " not in hint]


def find_holes(segments: list[Segment], frames: list[float],
               frame_sec: float = 0.03) -> list[tuple[float, float]]:
    """Места, где речь звучит, а слов в тексте нет."""
    # сегмент без слов в ответе, где слова есть, ничего не подтверждает
    spans = ([] if any(s.words for s in segments)
             else [(s.start, s.end) for s in segments])
    spans += [(w.start - WORD_REACH_SEC,
               min(w.end, w.start + WORD_MAX_SEC) + WORD_REACH_SEC)
              for s in segments for w in s.words]
    spans.sort()
    groups: list[list[float]] = []
    i, reach = 0, float("-inf")
    for t in frames:
        while i < len(spans) and spans[i][0] <= t:
            reach = max(reach, spans[i][1])
            i += 1
        if t <= reach:
            continue
        if groups and t - groups[-1][1] <= HOLE_JOIN_SEC:
            groups[-1][1] = t + frame_sec
            groups[-1][2] += frame_sec
        else:
            groups.append([t, t + frame_sec, frame_sec])
    return [(max(0.0, a - PAD_SEC), b + PAD_SEC)
            for a, b, voiced in groups if voiced >= HOLE_MIN_SEC]


def fill_hole(segments: list[Segment], hole: tuple[float, float],
              found: list[Segment]) -> list[Segment]:
    """Ставит found на место всего, что было в промежутке, если слов стало больше."""
    a, b = hole
    kept: list[Segment] = []
    removed = 0
    for seg in segments:
        for part, where in split_by_words(
                seg, lambda w: "in" if a <= (w.start + w.end) / 2 <= b else "out"):
            if where == "out":
                kept.append(part)
            else:
                removed += len(part.text.split())
    if sum(len(s.text.split()) for s in found) <= removed:
        return segments
    return sorted(kept + found, key=lambda s: s.start)
