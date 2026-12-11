"""Разгребает pending/: распознаёт, размечает спикеров, пишет Markdown."""
from __future__ import annotations

import copy
import json
import logging
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path

from . import speechpack, vocab
from .capture.session import META, Session
from .capture.vad import NOISE_FLOOR, voiced_frames, voiced_seconds
from .capture.writer import to_opus
from .cleanup import clean_segments, drop_echo, keep_voiced_segments
from .config import load_config
from .merge import merge_tracks
from .store.obsidian import labels, render, target_path

MAX_ATTEMPTS = 6
# Groq берёт файл до 25 МБ (~2 ч Opus). Длинное режем: так и лимит не упрёмся,
# и уже распознанные части не пропадают, если на следующей кончилась квота.
SPLIT_OVER_SEC = 40 * 60
PART_SEC = 30 * 60
MAX_BACKOFF_MIN = 60
log = logging.getLogger("worker")
# Меньше этого на дорожке — считаем, что там никто не говорил. Отправлять такое
# в Whisper нельзя: на тишине он выдумывает текст и засоряет транскрипт.
MIN_VOICED_SEC = 1.0
# Звук компьютера в паузах — цифровой ноль, поэтому порог ниже, чем у
# микрофона: тихий собеседник не должен попасть в «тишину».
SYS_NOISE_FLOOR = 40.0
# Вырезать паузы есть смысл, когда звук станет заметно короче.
PACK_GAIN = 0.95


def _put_away(session: Session, cfg, tries: int = 5) -> bool:
    """Аудио готовой встречи — в архив или удалить.

    Антивирус может на миг занять файл. Не вышло — запись остаётся в очереди
    с пометкой done, и перенос повторится при следующем обходе.
    """
    if cfg.always_on.audio_retention_days <= 0:
        session.discard()
        return not session.dir.exists()
    archive = cfg.always_on.archive_dir
    archive.mkdir(parents=True, exist_ok=True)
    for i in range(tries):
        try:
            session.dir.rename(archive / session.dir.name)
            return True
        except OSError as e:
            log.info("архив занят, попытка %s: %s", i + 1, e)
            time.sleep(0.3)
    return False


def prune_audio_archive(cfg, now: datetime | None = None) -> None:
    """Доносит готовое в архив и удаляет из него просроченное."""
    pending = cfg.always_on.pending_dir
    for d in pending.iterdir() if pending.is_dir() else ():
        try:
            if (d / META).exists() and Session(d).read_meta().get("state") == "done":
                _put_away(Session(d), cfg, tries=1)
        except (ValueError, OSError):
            continue
    archive = cfg.always_on.archive_dir
    if not archive.is_dir():
        return
    cutoff = (now or datetime.now()) - timedelta(
        days=max(0, cfg.always_on.audio_retention_days))
    for path in archive.iterdir():
        if not path.is_dir() or path.is_symlink() or path.is_junction():
            continue
        try:
            started = datetime.strptime(path.name, "%Y-%m-%d_%H-%M-%S")
            session = Session(path)
            if started < cutoff and session.read_meta()["started"] == started.isoformat():
                session.discard()
        except (ValueError, KeyError, OSError):
            continue


def _wav_seconds(path: Path) -> float:
    import wave

    with wave.open(str(path), "rb") as f:
        return f.getnframes() / float(f.getframerate())


def _split_wav(src: Path, dst_dir: Path, part_sec: float) -> list[tuple[Path, float]]:
    """WAV на части по part_sec. Возвращает (файл, смещение в секундах)."""
    import wave

    parts = []
    with wave.open(str(src), "rb") as f:
        params, rate = f.getparams(), f.getframerate()
        per = int(part_sec * rate)
        i = 0
        while True:
            frames = f.readframes(per)
            if not frames:
                break
            out = dst_dir / f"{src.stem}.part{i}.wav"
            with wave.open(str(out), "wb") as w:
                w.setparams(params)
                w.writeframes(frames)
            parts.append((out, i * part_sec))
            i += 1
    return parts


def _seg_to_dict(seg) -> dict:
    from dataclasses import asdict

    return asdict(seg)


def _seg_from_dict(d: dict):
    from .transcribe import Segment, Word

    d = dict(d)
    d["words"] = [Word(**w) for w in d.get("words") or []]
    return Segment(**d)


def _shift(seg, offset: float):
    from dataclasses import replace

    from .transcribe import Word

    return replace(seg, start=seg.start + offset, end=seg.end + offset,
                   words=[Word(w.start + offset, w.end + offset, w.text) for w in seg.words])


def _transcribe_track(wav: Path, name: str, session: Session, tmp: Path, cfg,
                      stt_fn, to_opus_fn) -> tuple[list, str]:
    """Распознать дорожку целиком или частями с кэшем готовых частей в сессии."""
    if _wav_seconds(wav) <= SPLIT_OVER_SEC:
        ogg = to_opus_fn(wav, tmp / f"{name}.ogg")
        return stt_fn(Path(ogg), cfg)
    segments: list = []
    engine = "groq"
    for part, offset in _split_wav(wav, tmp, PART_SEC):
        cache = session.dir / f"{name}.{part.stem.rsplit('.', 1)[-1]}.json"
        if cache.exists():
            data = json.loads(cache.read_text(encoding="utf-8"))
            segs, engine = [_seg_from_dict(d) for d in data["segments"]], data["engine"]
        else:
            ogg = to_opus_fn(part, tmp / f"{part.stem}.ogg")
            segs, engine = stt_fn(Path(ogg), cfg)
            cache.write_text(json.dumps({"engine": engine,
                                         "segments": [_seg_to_dict(x) for x in segs]},
                                        ensure_ascii=False), encoding="utf-8")
        segments += [_shift(x, offset) for x in segs]
    return segments, engine


def _cut_wav(src: Path, dst: Path, start: float, end: float) -> Path:
    import wave

    with wave.open(str(src), "rb") as f, wave.open(str(dst), "wb") as w:
        w.setparams(f.getparams())
        first = min(int(start * f.getframerate()), f.getnframes())
        f.setpos(first)
        w.writeframes(f.readframes(int(end * f.getframerate()) - first))
    return dst


def _transcribe_speech(wav: Path, frames: list[float], session: Session, tmp: Path,
                       cfg, stt_fn, to_opus_fn) -> tuple[list, str]:
    """Дорожка микрофона: только речь, с переспросом проглоченных мест."""
    packed = tmp / "mic-speech.wav"
    pieces = speechpack.pack(wav, packed, frames)
    if not pieces:
        return [], "none"
    segs, engine = _transcribe_track(packed, "mic-speech", session, tmp, cfg,
                                     stt_fn, to_opus_fn)
    if engine == "groq":                # локальная модель на CPU — слишком долго
        segs = speechpack.drop_prompt_echo(clean_segments(segs), vocab.stt_prompt(cfg))
        # на коротком куске подсказка сама провоцирует выдумки
        plain = copy.copy(cfg)
        plain.stt_prompt = ""
        plain.use_dictionary = False
        voiced = speechpack.packed_frames(frames, pieces)
        for i, (a, b) in enumerate(speechpack.find_holes(segs, voiced)):
            part = _cut_wav(packed, tmp / f"mic-hole{i}.wav", a, b)
            try:
                found, _ = stt_fn(Path(to_opus_fn(part, tmp / f"mic-hole{i}.ogg")), plain)
            except Exception as e:      # основной текст уже есть — не теряем его
                log.warning("переспрос микрофона прерван: %s", e)
                break
            found = [_shift(x, a) for x in clean_segments(found)]
            segs = speechpack.fill_hole(segs, (a, b), found)
    return speechpack.unpack(segs, pieces), engine


def _pack_talk(wav: Path, frames: list[float], tmp: Path):
    """Звук собеседников без долгих пауз. (файл, карта кусков или None)."""
    packed = tmp / "sys-speech.wav"
    pieces = speechpack.pack(wav, packed, frames, join=speechpack.TALK_JOIN_SEC,
                             pad=speechpack.TALK_PAD_SEC,
                             gap_sec=speechpack.TALK_GAP_SEC)
    if not pieces or _wav_seconds(packed) > PACK_GAIN * _wav_seconds(wav):
        return wav, None
    log.info("паузы вырезаны: %.1f → %.1f мин",
             _wav_seconds(wav) / 60, _wav_seconds(packed) / 60)
    return packed, pieces


def _default_stt(path: Path, cfg, **kw):
    from .stt.router import transcribe_segments

    return transcribe_segments(path, cfg)


def _default_diarized(path: Path, cfg):
    from .stt.router import transcribe_diarized

    return transcribe_diarized(path, cfg)


def _default_diarize(path: Path, cfg):
    from .diarize import DiarizationUnavailable, diarize

    if not getattr(cfg, "enable_diarization", False):
        return []
    try:
        return diarize(path, cfg)
    except DiarizationUnavailable:
        return []
    except Exception:
        return []


def _defer(session: Session, meta: dict, e: Exception, now: datetime | None = None) -> None:
    """Сбой — повтор позже, с растущей паузой, чтобы не сжечь попытки за минуту.

    Лимит Groq попыткой не считается: запись просто ждёт его сброса.
    """
    from datetime import timedelta

    from .stt.groq_client import GroqRateLimited

    now = now or datetime.now()
    attempts = int(meta.get("attempts", 0))
    if isinstance(e, GroqRateLimited):
        when = now + timedelta(seconds=max(60.0, e.retry_after))
        error = f"Лимит бесплатного Groq — повторю в {when:%H:%M}"
    else:
        attempts += 1
        when = now + timedelta(minutes=min(MAX_BACKOFF_MIN, 2 ** (attempts - 1)))
        # RuntimeError — наши собственные понятные сообщения
        error = str(e) if type(e) is RuntimeError else f"{type(e).__name__}: {e}"
    session.update_meta(state="failed", attempts=attempts, error=error,
                        retry_at=when.isoformat(timespec="seconds"))


def _due(meta: dict, now: datetime) -> bool:
    at = meta.get("retry_at")
    if not at:
        return True
    try:
        return datetime.fromisoformat(at) <= now
    except ValueError:
        return True


def sessions_to_work(pending_dir: Path, now: datetime | None = None) -> list[Session]:
    """Готовые к обработке плюс упавшие, у которых ещё есть попытки.

    Упавшие обязаны попадать сюда: иначе сессия, не улетевшая из-за обрыва
    связи, осталась бы в очереди навсегда.
    """
    pending_dir = Path(pending_dir)
    if not pending_dir.exists():
        return []
    now = now or datetime.now()
    out: list[Session] = []
    for d in sorted(pending_dir.iterdir()):
        if not d.is_dir() or not (d / META).exists():
            continue
        s = Session(dir=d)
        try:
            meta = s.read_meta()
        except (json.JSONDecodeError, OSError):
            continue
        state = meta.get("state")
        if state == "ready":
            out.append(s)
        elif (state == "failed" and int(meta.get("attempts", 0)) < MAX_ATTEMPTS
              and _due(meta, now)):
            out.append(s)
    return out


def process_session(session: Session, cfg, stt_fn=None, diarize_fn=None,
                    to_opus_fn=None, voiced_fn=None, diarized_fn=None,
                    refine_fn=None
                    ) -> Path | None:
    """Обрабатывает одну сессию. Возвращает путь к .md или None при сбое."""
    stt_fn = stt_fn or _default_stt
    if diarized_fn is None and refine_fn is None:
        from .settings import local_models

        if getattr(cfg, "voice_names", True) and local_models():
            from .separate import refine as refine_fn
    diarized_fn = diarized_fn or _default_diarized
    diarize_fn = diarize_fn or _default_diarize
    to_opus_fn = to_opus_fn or to_opus
    scan_mic_frames = voiced_fn is None
    voiced_fn = voiced_fn or voiced_seconds

    meta = session.read_meta()
    # «Только микрофон» — разговор в комнате или телефон на громкой связи:
    # там говорят несколько людей, поэтому дорожка идёт путём собеседников
    # (с разделением по спикерам), а не подписывается целиком как «Вы».
    if meta.get("kind") == "mic":
        own_wav, others_wav = None, session.mic_wav
    else:
        own_wav, others_wav = session.mic_wav, session.sys_wav
    started = datetime.fromisoformat(meta["started"])
    try:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            mic_segments: list = []
            sys_segments: list = []
            sys_turns: list = []
            engines: list[str] = []

            # молчащие дорожки не распознаём — Whisper на тишине выдумывает текст
            if own_wav is not None and own_wav.exists():
                mic_frames = (voiced_frames(
                    own_wav, noise_floor=getattr(cfg.always_on, "noise_floor", NOISE_FLOOR))
                    if scan_mic_frames else None)
                mic_voiced = (len(mic_frames) * 0.03 if mic_frames is not None
                              else voiced_fn(own_wav))
                if mic_voiced >= MIN_VOICED_SEC:
                    if mic_frames is not None:
                        mic_segments, eng = _transcribe_speech(
                            own_wav, mic_frames, session, tmp, cfg, stt_fn, to_opus_fn)
                        mic_segments = keep_voiced_segments(mic_segments, mic_frames)
                    else:
                        mic_segments, eng = _transcribe_track(
                            own_wav, "mic", session, tmp, cfg, stt_fn, to_opus_fn)
                    engines.append(eng)
            talk_frames = None
            if others_wav.exists() and scan_mic_frames:
                floor = getattr(cfg.always_on, "noise_floor", NOISE_FLOOR)
                talk_frames = voiced_frames(
                    others_wav, noise_floor=floor if meta.get("kind") == "mic"
                    else min(floor, SYS_NOISE_FLOOR))
            talk_voiced = (len(talk_frames) * 0.03 if talk_frames is not None
                           else voiced_fn(others_wav) if others_wav.exists() else 0.0)
            if talk_voiced >= MIN_VOICED_SEC:
                # долгие паузы не отправляем: меньше минут — меньше лимитов
                talk_wav, pieces = (_pack_talk(others_wav, talk_frames, tmp)
                                    if talk_frames is not None else (others_wav, None))
                sys_ogg = Path(to_opus_fn(talk_wav, tmp / "sys.ogg"))
                # собеседники: сначала облако со спикерами, иначе текст + pyannote
                diarized = diarized_fn(sys_ogg, cfg)
                if diarized is not None:
                    sys_segments, sys_turns, eng = diarized
                else:
                    # Deepgram только что отказал — второй раз не спрашиваем
                    rest = copy.copy(cfg)
                    rest.diarization_engine = "pyannote"
                    sys_segments, eng = _transcribe_track(
                        talk_wav, "sys-speech" if pieces else "sys", session, tmp,
                        rest, stt_fn, to_opus_fn)
                    sys_turns = diarize_fn(talk_wav, cfg)
                    eng += "+pyannote" if sys_turns else ""
                if pieces:
                    gap = speechpack.TALK_GAP_SEC
                    sys_segments = speechpack.unpack(sys_segments, pieces, gap_sec=gap)
                    sys_turns = speechpack.unpack_turns(sys_turns, pieces)
                if eng == "deepgram" and refine_fn is not None:
                    sys_turns = refine_fn(others_wav, sys_turns, sys_segments, tmp)
                engines.append(eng)
            engine = "+".join(dict.fromkeys(engines)) or "none"

        mic_segments = clean_segments(mic_segments)
        sys_segments = clean_segments(sys_segments)
        mic_segments = drop_echo(mic_segments, sys_segments)
        lines = merge_tracks(mic_segments, sys_segments, sys_turns)
        # словарь: «как слышится → как писать», один проход по готовым репликам
        fix = vocab.Replacer(vocab.current(cfg))
        for ln in lines:
            ln.text = fix(ln.text)
        md = render(lines, started=started,
                    duration_sec=float(meta.get("duration_sec", 0.0)),
                    source_app=meta.get("source_app"), engine=engine,
                    session=session.dir.name)
        out = target_path(cfg.always_on.root, started, meta.get("source_app"))
        out.write_text(md, encoding="utf-8")
        # кто когда говорил — для узнавания голосов
        names, spans = labels(lines), {}
        for t in sys_turns:
            if t.speaker in names:
                spans.setdefault(names[t.speaker], []).append([round(t.start, 2),
                                                               round(t.end, 2)])
        if spans:
            (session.dir / "speakers.json").write_text(
                json.dumps(spans, ensure_ascii=False), encoding="utf-8")
        session.update_meta(state="done")        # текст готов, второй раз не считать
        _put_away(session, cfg)
    except Exception as e:
        _defer(session, meta, e)
        return None

    return out


def _enhance_quietly(path: Path, cfg) -> None:
    from .ai.enhance import ai_allowed, enhance_file, make_chat

    if not ai_allowed(cfg):
        return
    try:
        enhance_file(path, make_chat(cfg), vocab.ai_glossary(cfg),
                     with_summary=cfg.ai_summary)
    except Exception as e:
        print(f"ИИ-обработка не удалась: {type(e).__name__}: {e}")


def run_once(cfg=None) -> int:
    """Обрабатывает всё готовое. Возвращает число успешных."""
    cfg = cfg or load_config()
    prune_audio_archive(cfg)
    done = 0
    for s in sessions_to_work(cfg.always_on.pending_dir):
        out = process_session(s, cfg)
        if out is not None:
            done += 1
            _enhance_quietly(out, cfg)
    return done


def main() -> None:
    cfg = load_config()
    print(f"Слежу за {cfg.always_on.pending_dir}. Ctrl+C — остановить.")
    while True:
        try:
            n = run_once(cfg)
            if n:
                print(f"Обработано сессий: {n}")
            time.sleep(10)
        except KeyboardInterrupt:
            print("\nОстановлено.")
            return
        except Exception as e:
            print(f"Ошибка цикла: {type(e).__name__}: {e}")
            time.sleep(10)


if __name__ == "__main__":
    main()
