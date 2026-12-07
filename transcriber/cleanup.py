"""Чистка распознанного текста: выдумки Whisper на тишине и эхо колонок в микрофоне.

Чистые функции над сегментами — проверяются на синтетических данных.
"""
from __future__ import annotations

import re
from bisect import bisect_left
from dataclasses import replace
from difflib import SequenceMatcher

from .transcribe import Segment, Word

# Whisper обучен на субтитрах YouTube и на тишине «дописывает» их хвосты.
# Сравнение идёт по нормализованным словам, поэтому пунктуация и регистр неважны.
HALLUCINATIONS = [
    "продолжение следует",
    "субтитры сделал",
    "субтитры создавал",
    "субтитры подогнал",
    "субтитры делал",
    "редактор субтитров",
    "корректор",
    "dimatorzok",
    "спасибо за просмотр",
    "спасибо за внимание",
    "подписывайтесь на канал",
    "ставьте лайки",
    "смотрите продолжение",
    "до новых встреч",
]

# Короткие вежливые реплики: настоящие, если модель в них уверена, но это же
# самая частая выдумка на тишине. Отсеиваются только при сомнительной оценке.
FILLERS = {"спасибо", "спасибо большое", "благодарю", "угу", "ага"}

NO_SPEECH_DROP = 0.6        # вместе с низким avg_logprob — тишина
LOGPROB_DROP = -1.0
FILLER_NO_SPEECH = 0.3      # для коротких реплик порог строже
FILLER_LOGPROB = -0.8
COMPRESSION_DROP = 2.4      # текст зациклился («да да да …»)

ECHO_WINDOW_SEC = 2.0       # насколько может разъехаться эхо по времени
ECHO_SHARE = 0.6            # доля слов реплики, найденных в системной дорожке
ECHO_MIN_WORDS = 3          # «да» с обеих сторон — ещё не эхо

_SENT_SPLIT = re.compile(r"(?<=[.!?…])\s+")


def norm(token: str) -> str:
    return re.sub(r"[^\w]", "", token.lower().replace("ё", "е"))


def norm_tokens(text: str) -> list[str]:
    return [t for t in (norm(x) for x in text.split()) if t]


def align(seg: Segment) -> tuple[list[str], list[int], list[int]]:
    """Сопоставляет слова с таймкодами и токены текста сегмента.

    Слова от модели идут без пунктуации, текст сегмента — с ней. Возвращает
    (токены текста, номер слова для каждого токена, номер токена для каждого
    слова). Несовпавшие токены прилипают к предыдущему слову.
    """
    tokens = seg.text.split()
    tok_norm = [norm(t) for t in tokens]
    w_norm = [norm(w.text) for w in seg.words]
    tok_word: list[int | None] = [None] * len(tokens)
    word_tok: list[int | None] = [None] * len(seg.words)
    sm = SequenceMatcher(None, w_norm, tok_norm, autojunk=False)
    for a, b, size in sm.get_matching_blocks():
        for k in range(size):
            word_tok[a + k] = b + k
            tok_word[b + k] = a + k
    last = 0
    for j, w in enumerate(tok_word):
        if w is None:
            tok_word[j] = last
        else:
            last = w
    last = 0
    for i, t in enumerate(word_tok):
        if t is None:
            word_tok[i] = last
        else:
            last = t
    return tokens, tok_word, word_tok  # type: ignore[return-value]


def _is_hallucination_text(text: str) -> bool:
    joined = " ".join(norm_tokens(text))
    return any(p in joined for p in HALLUCINATIONS)


def _strip_hallucinations(seg: Segment) -> Segment | None:
    """Убирает предложения-выдумки, сохраняя настоящий текст вокруг них."""
    sentences = [s for s in _SENT_SPLIT.split(seg.text.strip()) if s]
    bad = [_is_hallucination_text(s) for s in sentences]
    if not any(bad):
        return seg
    if all(bad):
        return None
    if not seg.words:
        text = " ".join(s for s, b in zip(sentences, bad) if not b)
        return replace(seg, text=text)

    # номера токенов, попавших в выброшенные предложения
    dropped_tok: set[int] = set()
    pos = 0
    for s, b in zip(sentences, bad):
        n = len(s.split())
        if b:
            dropped_tok.update(range(pos, pos + n))
        pos += n
    tokens, _, word_tok = align(seg)
    words = [w for w, t in zip(seg.words, word_tok) if t not in dropped_tok]
    text = " ".join(t for j, t in enumerate(tokens) if j not in dropped_tok)
    if not words or not text:
        return None
    return replace(seg, text=text, words=words,
                   start=words[0].start, end=words[-1].end)


def _doubtful(seg: Segment, no_speech: float, logprob: float) -> bool:
    return seg.no_speech_prob >= no_speech or seg.avg_logprob < logprob


def clean_segments(segments: list[Segment]) -> list[Segment]:
    """Отбрасывает выдумки на тишине и зацикленный текст."""
    out: list[Segment] = []
    for seg in segments:
        if not norm_tokens(seg.text):          # «...» на шуме — ни одного слова
            continue
        if seg.compression_ratio > COMPRESSION_DROP:
            continue
        if (seg.no_speech_prob > NO_SPEECH_DROP
                and seg.avg_logprob < LOGPROB_DROP):
            continue
        cleaned = _strip_hallucinations(seg)
        if cleaned is None:
            continue
        if (" ".join(norm_tokens(cleaned.text)) in FILLERS
                and _doubtful(cleaned, FILLER_NO_SPEECH, FILLER_LOGPROB)):
            continue
        out.append(cleaned)
    return out


def _matched_share(mic_tokens: list[str], sys_tokens: list[str]) -> float:
    if not mic_tokens or not sys_tokens:
        return 0.0
    sm = SequenceMatcher(None, mic_tokens, sys_tokens, autojunk=False)
    matched = sum(size for _, _, size in sm.get_matching_blocks())
    return matched / len(mic_tokens)


def drop_echo(mic: list[Segment], sys_: list[Segment]) -> list[Segment]:
    """Убирает из микрофона реплики, которые на самом деле звук из колонок.

    Без наушников собеседник попадает в микрофон и записывается дважды —
    как «Вы» и как спикер. Чистый источник — системная дорожка, поэтому
    выбрасывается копия на микрофоне.
    """
    kept: list[Segment] = []
    for m in mic:
        tokens = norm_tokens(m.text)
        if len(tokens) < ECHO_MIN_WORDS:
            kept.append(m)
            continue
        near = [s for s in sys_
                if s.end >= m.start - ECHO_WINDOW_SEC
                and s.start <= m.end + ECHO_WINDOW_SEC]
        sys_tokens = [t for s in near for t in norm_tokens(s.text)]
        if _matched_share(tokens, sys_tokens) >= ECHO_SHARE:
            continue
        kept.append(m)
    return kept


def keep_voiced_segments(segments: list[Segment], frames: list[float]) -> list[Segment]:
    """Сохраняет слова микрофона, рядом с таймкодами которых записана речь."""
    padding = 0.3

    def has_speech(w: Word) -> bool:
        i = bisect_left(frames, w.start - padding)
        return i < len(frames) and frames[i] <= w.end + padding

    kept = []
    for seg in segments:
        if not seg.words and seg.start == seg.end == 0:
            kept.append(seg)  # движок вернул текст без таймкодов
            continue
        kept.extend(piece for piece, label in split_by_words(
            seg, lambda w: "speech" if has_speech(w) else "silence")
                    if label == "speech")
    return kept


def split_by_words(seg: Segment, speaker_of) -> list[tuple[Segment, str]]:
    """Делит сегмент на куски по говорящим, определённым для каждого слова.

    speaker_of(word) -> метка. Пунктуация берётся из текста сегмента.
    Без пословных таймкодов сегмент целиком достаётся одному говорящему.
    """
    if not seg.words:
        return [(seg, speaker_of(Word(seg.start, seg.end, seg.text)))]
    word_spk = [speaker_of(w) for w in seg.words]
    if len(set(word_spk)) == 1:
        return [(seg, word_spk[0])]

    tokens, tok_word, _ = align(seg)
    pieces: list[tuple[Segment, str]] = []
    cur_spk: str | None = None
    cur_tokens: list[str] = []
    cur_words: list[int] = []

    def flush():
        if not cur_tokens:
            return
        ws = [seg.words[i] for i in sorted(set(cur_words))]
        pieces.append((Segment(start=ws[0].start, end=ws[-1].end,
                               text=" ".join(cur_tokens), words=ws,
                               no_speech_prob=seg.no_speech_prob,
                               avg_logprob=seg.avg_logprob,
                               compression_ratio=seg.compression_ratio),
                       cur_spk))

    for tok, wi in zip(tokens, tok_word):
        spk = word_spk[wi]
        if spk != cur_spk and cur_tokens:
            flush()
            cur_tokens, cur_words = [], []
        cur_spk = spk
        cur_tokens.append(tok)
        cur_words.append(wi)
    flush()
    return pieces
