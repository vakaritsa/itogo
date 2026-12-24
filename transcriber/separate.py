"""Проверка спикеров по голосу: расклеить двух людей, которых облако слило в одного.

Deepgram иногда отдаёт двух похожих собеседников под одним номером. Речь каждого
номера режется на короткие окна, окна группируются по голосу. Если у одного номера
устойчиво звучат два голоса, он делится; если один голос попал под два номера —
объединяется. Считается на этом компьютере, в отдельном процессе.
"""
from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import wave
from collections import Counter
from pathlib import Path

from .config import ROOT
from .diarize import SpeakerTurn

WINDOW, HOP = 3.0, 1.5
MIN_WINDOW = 1.6
# Замерено на созвоне четырёх человек: голоса в среднем на расстоянии 0.65 и
# дальше, окна одного человека ближе.
DISTANCE = 0.65
RUN = 4                     # окон подряд: голос звучит связно, а не мелькает
MIN_RUNS = 2                # столько таких кусков — или один длинный
LONG_RUN = 8
MAX_WINDOWS = 5000          # память растёт квадратично
QUIET = 0.008
SNAP_SEC = 2.5

log = logging.getLogger("voices")


def windows(turns: list[SpeakerTurn], hop: float = HOP) -> list[tuple[int, float, float]]:
    """(номер реплики, начало, конец) для каждого окна."""
    out = []
    for i, t in enumerate(turns):
        s = t.start
        while True:
            e = min(s + WINDOW, t.end)
            if e - s < MIN_WINDOW:
                break
            out.append((i, s, e))
            if e >= t.end:
                break
            s += hop
    return out


def _runs(labels: list) -> list[tuple[object, int, int]]:
    out, start = [], 0
    for i in range(1, len(labels) + 1):
        if i == len(labels) or labels[i] != labels[start]:
            out.append((labels[start], start, i))
            start = i
    return out


def relabel(turns: list[SpeakerTurn], wins: list[tuple[int, float, float]],
            groups: list[int | None]) -> list[SpeakerTurn]:
    """Новые реплики по голосовым группам окон. Чистая функция."""
    by_turn: dict[int, list[int]] = {}
    for k, (i, _, _) in enumerate(wins):
        by_turn.setdefault(i, []).append(k)
    # голос настоящий, если звучит связными кусками: перебивания и шум мелькают
    solid, longest = Counter(), Counter()
    for ks in by_turn.values():
        for g, a, b in _runs([groups[k] for k in ks]):
            if g is not None and b - a >= RUN:
                solid[g] += 1
                longest[g] = max(longest[g], b - a)
    real = {g for g in solid if solid[g] >= MIN_RUNS or longest[g] >= LONG_RUN}
    share: dict[str, Counter] = {}
    for k, (i, _, _) in enumerate(wins):
        if groups[k] in real:
            share.setdefault(turns[i].speaker, Counter())[groups[k]] += 1
    # у кого узнаваемого голоса не нашлось, остаётся как был
    home = {who: c.most_common(1)[0][0] for who, c in share.items()}
    mixed = {who for who, c in share.items()
             if sum(n >= max(RUN, 0.05 * sum(c.values())) for n in c.values()) > 1}
    if not mixed and len(set(home.values())) == len(home):
        return turns
    marks = [((wins[k][1] + wins[k][2]) / 2, groups[k], turns[wins[k][0]].speaker)
             for k in range(len(wins)) if groups[k] in real]

    def nearest(t: SpeakerTurn) -> int:
        mid = (t.start + t.end) / 2
        own = [m for m in marks if m[2] == t.speaker]
        return min(own, key=lambda m: abs(m[0] - mid))[1]

    out: list[SpeakerTurn] = []
    for i, t in enumerate(turns):
        if t.speaker not in home:
            out.append(t)
            continue
        ks = by_turn.get(i, [])
        labels = [groups[k] if groups[k] in real else None for k in ks]
        if not any(x is not None for x in labels):
            g = nearest(t) if t.speaker in mixed else home[t.speaker]
            out.append(SpeakerTurn(t.start, t.end, f"VOICE_{g}"))
            continue
        # пробелы — от соседа, одиночное окно между одинаковыми — случайность
        for j, x in enumerate(labels):
            if x is None:
                labels[j] = (labels[j - 1] if j and labels[j - 1] is not None
                             else next(y for y in labels[j:] + labels[::-1] if y is not None))
        for j in range(1, len(labels) - 1):
            if labels[j - 1] == labels[j + 1] != labels[j]:
                labels[j] = labels[j - 1]
        start = t.start
        for g, _, b in _runs(labels):
            end = t.end
            if b < len(ks):
                (_, a1, b1), (_, a2, b2) = wins[ks[b - 1]], wins[ks[b]]
                end = (a1 + b1 + a2 + b2) / 4
            out.append(SpeakerTurn(start, end, f"VOICE_{g}"))
            start = end
    return out


def snap(turns: list[SpeakerTurn], words: list) -> list[SpeakerTurn]:
    """Граница между голосами — на конец фразы или паузу, а не посреди слова."""
    for a, b in zip(turns, turns[1:]):
        if abs(a.end - b.start) > 0.01 or a.speaker == b.speaker:
            continue
        best = None
        for w, nxt in zip(words, words[1:]):
            gap = (w.end + nxt.start) / 2
            if abs(gap - a.end) > SNAP_SEC or not a.start < gap < b.end:
                continue
            cost = abs(gap - a.end) - min(nxt.start - w.end, 1.0) * 1.5
            cost -= 2.0 if w.text.rstrip("»\"").endswith((".", "?", "!", "…")) else 0.0
            if best is None or cost < best[0]:
                best = (cost, gap)
        if best:
            a.end = b.start = best[1]
    return turns


def _analyze(wav: Path, turns: list[SpeakerTurn],
             checkpoint: Path | None = None) -> list[SpeakerTurn]:
    import numpy as np
    import torch
    from scipy.cluster.hierarchy import fcluster, linkage

    from .voices import voice_inference

    wins = windows(turns)
    if len(wins) > MAX_WINDOWS:
        wins = windows(turns, HOP * len(wins) / MAX_WINDOWS)
    infer = voice_inference(checkpoint)
    vectors, kept = [], []
    with wave.open(str(wav), "rb") as f:
        rate = f.getframerate()
        for k, (_, a, b) in enumerate(wins):
            if int(a * rate) >= f.getnframes():
                continue
            f.setpos(int(a * rate))
            pcm = np.frombuffer(f.readframes(int((b - a) * rate)), np.int16) / 32768
            if len(pcm) < rate or np.sqrt((pcm ** 2).mean()) < QUIET:
                continue
            v = infer({"waveform": torch.from_numpy(pcm.astype(np.float32))[None],
                       "sample_rate": rate})
            if np.isfinite(v).all() and np.linalg.norm(v) > 0:
                vectors.append(v / np.linalg.norm(v))
                kept.append(k)
    if len(vectors) < 2 * RUN:
        return turns
    tree = linkage(np.array(vectors), "average", metric="cosine")
    groups: list[int | None] = [None] * len(wins)
    for k, g in zip(kept, fcluster(tree, DISTANCE, "distance")):
        groups[k] = int(g)
    return relabel(turns, wins, groups)


def refine(wav: Path, turns: list[SpeakerTurn], segments: list, tmp: Path, *,
           cfg=None) -> list[SpeakerTurn]:
    """Проверить спикеров. При любом сбое остаётся то, что прислало облако."""
    if not turns:
        return turns
    from .voices import voice_checkpoint

    job = Path(tmp) / "turns.json"
    job.write_text(json.dumps([[t.start, t.end, t.speaker] for t in turns]), encoding="utf-8")
    exe = Path(sys.executable).with_name("python.exe")
    try:
        checkpoint = voice_checkpoint(cfg)
        r = subprocess.run([str(exe if exe.exists() else sys.executable), "-m",
                            "transcriber.separate", str(wav), str(job), str(checkpoint)],
                           cwd=ROOT, capture_output=True, timeout=1800,
                           env={**os.environ, "HF_HUB_OFFLINE": "1"},   # модель уже на диске
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if r.returncode:
            raise RuntimeError(r.stderr.decode("utf-8", "replace")[-300:])
        new = [SpeakerTurn(*t) for t in json.loads(job.read_text(encoding="utf-8"))]
    except (ImportError, OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as e:
        log.warning("спикеры не проверены по голосу: %s", e)
        return turns
    was, now = len({t.speaker for t in turns}), len({t.speaker for t in new})
    log.info("спикеры по голосу: было %s, стало %s", was, now)
    return snap(new, [w for s in segments for w in s.words])


if __name__ == "__main__":
    _job = Path(sys.argv[2])
    _turns = [SpeakerTurn(*t) for t in json.loads(_job.read_text(encoding="utf-8"))]
    _checkpoint = Path(sys.argv[3]) if len(sys.argv) > 3 else None
    _job.write_text(json.dumps([[t.start, t.end, t.speaker]
                                for t in _analyze(Path(sys.argv[1]), _turns, _checkpoint)]), encoding="utf-8")
