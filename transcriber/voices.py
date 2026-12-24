"""Узнавание собеседников по голосу.

Голос превращается в «отпечаток» — вектор чисел (модель wespeaker, считается на
этом компьютере). Подписали спикера — отпечаток запомнился под этим именем, и на
следующих встречах программа предложит то же имя. Сама ничего не переименовывает.

Отпечатки лежат в voices.json в профиле пользователя и никуда не отправляются.
Модель тяжёлая, поэтому считается в отдельном процессе: python -m transcriber.voices
"""
from __future__ import annotations

import json
import math
import os
import re
import subprocess
import sys
import threading
import wave
from pathlib import Path

from .atomic import write_text
from .capture.session import Session, session_started
from .config import PROFILE, ROOT
from .diarize import disable_telemetry
from .journal import parse_frontmatter
from .privacy import enabled, offline_models

STORE = PROFILE / "voices.json"
SPANS = "speakers.json"          # кто когда говорил, пишет worker
PRINTS = "voices.json"           # отпечатки участников этой записи
MODEL = "pyannote/wespeaker-voxceleb-resnet34-LM"

MIN_SPAN_SEC = 2.5               # короче — отпечаток ненадёжен
MAX_SPAN_SEC = 12.0
MAX_TOTAL_SEC = 90.0
KEEP_PRINTS = 8                  # на человека: разные встречи, разная связь
# Замерено на реальной встрече: один человек 0.95–0.97, разные до 0.56.
# Между встречами связь и микрофон меняются, поэтому порог с запасом вниз.
SAME = 0.70
MARGIN = 0.08                    # второй кандидат должен отставать
# Подписать самому: за неделю созвонов знакомые голоса давали 0.79–0.96, чужие —
# не выше 0.56 и почти всегда ниже 0.5.
SURE, SURE_MARGIN = 0.75, 0.2

_lock = threading.Lock()


def is_unnamed(who: str) -> bool:
    return re.fullmatch(r"Спикер \d+", who) is not None


def _read(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(path: Path, data: dict) -> None:
    write_text(path, json.dumps(data, ensure_ascii=False))


def session_dir(archive: Path, md: str) -> Path | None:
    """Папка с аудио этой встречи, если оно ещё хранится."""
    fm = parse_frontmatter(md)
    name = fm.get("session", "")
    archive = Path(archive)
    if name:
        try:
            session_started(name)
        except ValueError:
            return None
        path = archive / name
        if not path.is_dir():
            return None
        if "queue_id" in fm:
            try:
                if Session(path).read_meta().get("queue_id") != fm["queue_id"]:
                    return None
            except (OSError, ValueError):
                return None
        return path
    # записи до появления поля session: по дате с точностью до минуты
    date = fm.get("date", "").replace(" ", "_").replace(":", "-")
    if not re.fullmatch(r"\d{4}-\d\d-\d\d_\d\d-\d\d", date):
        return None
    found = [d for d in archive.glob(f"{date}-*") if d.is_dir()]
    return found[0] if len(found) == 1 else None


def track(session: Path) -> Path:
    """Дорожка собеседников: у записи «только микрофон» и телефонного разговора это микрофон."""
    sys_wav = session / "sys.wav"
    if not sys_wav.exists() or _read(session / "meta.json").get("voices_in") == "mic":
        return session / "mic.wav"
    return sys_wav


def spans_from_text(md: str) -> dict[str, list[list[float]]]:
    """Примерно, кто когда говорил, — по таймкодам и длине реплик."""
    turns = []
    for who, ts, text in re.findall(r"^\*\*(.+?)\*\* \(([\d:]+)\)\s*\n+(.*)$", md, re.M):
        if who == "Вы":
            continue                       # ваш голос на другой дорожке
        sec = 0
        for x in ts.split(":"):
            sec = sec * 60 + int(x)
        turns.append((who, sec, len(text)))
    out: dict[str, list[list[float]]] = {}
    for i, (who, at, n) in enumerate(turns):
        stop = turns[i + 1][1] if i + 1 < len(turns) else math.inf
        out.setdefault(who, []).append([at + 0.5, min(at + n / 15, stop)])
    return out


def spans(session: Path, md: str) -> dict[str, list[list[float]]]:
    return _read(session / SPANS) or spans_from_text(md)


def _longest(parts: list[list[float]]) -> list[tuple[float, float]]:
    out, total = [], 0.0
    for a, b in sorted(parts, key=lambda p: p[0] - p[1]):
        b = min(b, a + MAX_SPAN_SEC)
        if b - a < MIN_SPAN_SEC or total >= MAX_TOTAL_SEC:
            break
        out.append((a, b))
        total += b - a
    return out


def sample(session: Path, md: str, who: str, dst) -> bool:
    """Кусочек голоса для прослушивания."""
    parts = sorted(spans(session, md).get(who, []), key=lambda p: p[0] - p[1])
    if not parts or not track(session).exists():
        return False
    a, b = parts[0]
    with wave.open(str(track(session)), "rb") as f, wave.open(dst, "wb") as out:
        rate = f.getframerate()
        out.setparams(f.getparams())
        first = min(int(a * rate), f.getnframes())
        f.setpos(first)
        out.writeframes(f.readframes(int(min(max(b - a, 2.0), 8.0) * rate)))
    return True


def prints(session: Path) -> dict[str, list[float]]:
    return _read(session / PRINTS)


# --- знакомые голоса ---
def similarity(a: list[float], b: list[float]) -> float:
    if len(a) != len(b):
        return 0.0
    norm = math.sqrt(sum(x * x for x in a) * sum(x * x for x in b))
    return sum(x * y for x, y in zip(a, b)) / norm if norm else 0.0


def known(store: Path = None) -> list[str]:
    return sorted(_read(store or STORE))


def guess(vector: list[float], store: Path = None, exclude=(), sure: bool = False) -> str | None:
    """Имя знакомого голоса или None, если уверенности нет.

    sure — строгий порог: с ним имя ставится само, без вопроса.
    """
    scores = sorted(((max(similarity(vector, v) for v in prints), name)
                     for name, prints in _read(store or STORE).items()
                     if prints and name not in exclude), reverse=True)
    need, gap = (SURE, SURE_MARGIN) if sure else (SAME, MARGIN)
    if not scores or scores[0][0] < need:
        return None
    if len(scores) > 1 and scores[0][0] - scores[1][0] < gap:
        return None
    return scores[0][1]


def remember(session: Path, md: str, old: str, new: str, store: Path = None) -> None:
    """Участника подписали: запомнить голос и переименовать его в файлах записи."""
    store = store or STORE
    with _lock:
        prints = _read(session / PRINTS)
        vector = prints.pop(old, None)
        if vector:
            people = _read(store)
            if not is_unnamed(old) and old in people:
                # исправили имя: этот отпечаток был записан не на того
                people[old] = [v for v in people[old] if v != vector]
                if not people[old]:
                    del people[old]
            if not is_unnamed(new) and new != "Вы":
                people[new] = [*people.get(new, []), vector][-KEEP_PRINTS:]
            _write(store, people)
            prints.setdefault(new, vector)
            _write(session / PRINTS, prints)
        parts = _read(session / SPANS) or spans_from_text(md)
        if old in parts:
            parts[new] = parts.get(new, []) + parts.pop(old)
            _write(session / SPANS, parts)


def learn(session: Path, names, store: Path = None) -> list[str]:
    """Запомнить тех, кого подписали руками, пока считать голоса было нечем.

    Только новых и ни на кого не похожих: ошибочная подпись не должна испортить знакомый голос.
    «Спикер 1 · часть 2» из старых версий — тоже не имя.
    """
    store, new = store or STORE, []
    with _lock:
        people, got = _read(store), _read(session / PRINTS)
        for name in names:
            if name in got and name != "Вы" and not re.match(r"Спикер \d", name) and name not in people \
                    and all(similarity(got[name], v) < SAME for p in people.values() for v in p):
                people[name] = [got[name]]
                new.append(name)
        if new:
            _write(store, people)
    return new


def forget_all(store: Path = None) -> None:
    (store or STORE).unlink(missing_ok=True)


# --- расчёт отпечатков ---
def voice_checkpoint(cfg=None) -> Path:
    from .local_tools import voice_model

    if own := voice_model():
        return own
    from huggingface_hub import hf_hub_download
    from huggingface_hub.errors import HfHubHTTPError

    try:
        with offline_models():
            return Path(hf_hub_download(MODEL, "pytorch_model.bin", local_files_only=True))
    except FileNotFoundError:
        if cfg is None or enabled(cfg):
            raise
    try:
        return Path(hf_hub_download(MODEL, "pytorch_model.bin"))
    except HfHubHTTPError as e:
        raise OSError("Модель отпечатков голоса недоступна") from e


def voice_inference(checkpoint: Path | None = None):
    """Функция: звук int16, 16 кГц → вектор голоса."""
    path = checkpoint if checkpoint is not None else voice_checkpoint()
    if not path.is_file():
        raise FileNotFoundError(path)
    if path.suffix == ".onnx":
        from .voice_print import load

        return load(path)
    disable_telemetry()
    import numpy as np
    import torch
    from pyannote.audio import Inference, Model

    infer = Inference(Model.from_pretrained(str(path)), window="whole")
    return lambda pcm: infer({"waveform": torch.from_numpy(pcm.astype(np.float32) / 32768)[None],
                              "sample_rate": 16000})


def compute(session: Path, md: str, checkpoint: Path | None = None) -> dict[str, list[float]]:
    import numpy as np

    infer = voice_inference(checkpoint)
    out: dict[str, list[float]] = {}
    with wave.open(str(track(session)), "rb") as f:
        rate = f.getframerate()
        for who, parts in spans(session, md).items():
            total = None
            for a, b in _longest(parts):
                if int(a * rate) >= f.getnframes():
                    continue
                f.setpos(int(a * rate))
                pcm = np.frombuffer(f.readframes(int((b - a) * rate)), np.int16)
                if len(pcm) < rate:
                    continue
                v = infer(pcm)
                v = v / (np.linalg.norm(v) or 1)
                total = v if total is None else total + v
            if total is not None and np.isfinite(total).all():
                total = total / np.linalg.norm(total)
                out[who] = [round(float(x), 5) for x in total]
    return out


def analyze(session: Path, transcript: Path, *, cfg=None) -> bool:
    """Отпечатки записи в отдельном процессе. False — модель не установлена или сбой."""
    if (session / PRINTS).exists():
        return True
    exe = Path(sys.executable).with_name("python.exe")
    try:
        checkpoint = voice_checkpoint(cfg)
        r = subprocess.run([str(exe if exe.exists() else sys.executable), "-m",
                            "transcriber.voices", str(session), str(transcript), str(checkpoint)],
                           cwd=ROOT, capture_output=True, timeout=600,
                           env={**os.environ, "HF_HUB_OFFLINE": "1"},   # модель уже на диске
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (ImportError, OSError, subprocess.TimeoutExpired):
        return False
    return r.returncode == 0


if __name__ == "__main__":
    _session = Path(sys.argv[1])
    _checkpoint = Path(sys.argv[3]) if len(sys.argv) > 3 else None
    _prints = compute(_session, Path(sys.argv[2]).read_text(encoding="utf-8"), _checkpoint)
    _write(_session / PRINTS, _prints)
