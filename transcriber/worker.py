"""Разгребает pending/: распознаёт, размечает спикеров, пишет Markdown."""
from __future__ import annotations

import copy
import json
import logging
import shutil
import tempfile
import time
import zlib
from datetime import datetime, timedelta
from functools import partial
from pathlib import Path

from . import cancellation, speechpack, vocab
from .atomic import write_text
from .capture.session import Session, session_started
from .capture.vad import NOISE_FLOOR, voiced_frames, voiced_seconds
from .capture.writer import to_opus
from .cleanup import clean_segments, drop_echo, keep_voiced_segments
from .config import load_config
from .journal import parse_frontmatter
from .merge import assign_speaker, merge_tracks
from .privacy import is_private, local_only
from .store.obsidian import labels, render, target_path
from .work_queue import (
    CLEANUP,
    RESULT,
    find_transcript,
    finish_completed,
    pending_sessions,
    queue_lock,
    read_queue_meta,
    read_result,
    record_completion,
    write_json,
)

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
# Второй голос в микрофоне короче этого — оговорка диаризации, а не собеседник.
MIN_SECOND_VOICE_SEC = 2.0
# Временный звук лежит внутри записи: после обрыва процесса он не останется в %TEMP%
# и удалится вместе с ней.
WORK = ".work-"
# Пока связи нет вовсе, повторы ничего не стоят, поэтому попытки не тратим.
OFFLINE_BACKOFF_MIN = 15
# Вырезать паузы есть смысл, когда звук станет заметно короче.
PACK_GAIN = 0.95


def _put_away(session: Session, cfg, tries: int = 5) -> bool:
    """Аудио готовой встречи — в архив или удалить.

    Антивирус может на миг занять файл. Не вышло — запись остаётся в очереди
    с пометкой done, и перенос повторится при следующем обходе.
    """
    discard = cfg.always_on.audio_retention_days <= 0
    archive = session.dir.parent / CLEANUP if discard else cfg.always_on.archive_dir
    target = archive / session.dir.name
    for path in (session.dir / RESULT, *session.dir.glob("*.track.json"),
                 *session.dir.glob("*.part[0-9]*.json")):
        try:
            path.unlink(missing_ok=True)
        except OSError as exc:
            log.info("не удалось очистить кэш записи %s: %s", session.dir.name, exc)
    _drop_work(session)
    for i in range(tries):
        try:
            archive.mkdir(parents=True, exist_ok=True)
            session.dir.rename(target)
            if discard:
                Session(target).discard()
            return True
        except OSError as e:
            log.info("не удалось убрать запись %s: %s", session.dir.name, e)
            if i + 1 < tries:
                time.sleep(0.3)
    return False


def _drop_work(session: Session) -> None:
    for left in session.dir.glob(f"{WORK}*"):
        shutil.rmtree(left, ignore_errors=True)


def prune_audio_archive(cfg, now: datetime | None = None) -> None:
    """Доносит готовое в архив и удаляет из него просроченное."""
    pending = cfg.always_on.pending_dir
    with queue_lock(pending) as acquired:
        if not acquired and pending.is_dir():
            return
        for session in pending_sessions(pending):
            meta = read_queue_meta(session, warn=False)
            if meta is not None and meta["state"] == "done":
                _put_away(session, cfg, tries=1)
        cleanup = pending / CLEANUP
        if cleanup.is_dir() and not cleanup.is_symlink() and not cleanup.is_junction():
            for path in cleanup.iterdir():
                try:
                    session_started(path.name)
                except ValueError:
                    continue
                if path.is_dir() and not path.is_symlink() and not path.is_junction():
                    Session(path).discard()
        archive = cfg.always_on.archive_dir
        cutoff = (now or datetime.now()) - timedelta(
            days=max(0, cfg.always_on.audio_retention_days))
        for session in pending_sessions(archive):
            try:
                started = session_started(session.dir.name)
                if (started < cutoff
                        and session.read_meta()["started"] == started.isoformat()):
                    session.discard()
            except (ValueError, KeyError, TypeError, OSError):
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


def _read_track(cache: Path) -> tuple[list, str] | None:
    try:
        data = json.loads(cache.read_text(encoding="utf-8"))
        if not isinstance(data["engine"], str) or not isinstance(data["segments"], list):
            raise ValueError("недопустимый формат сегментов")
        return [_seg_from_dict(d) for d in data["segments"]], data["engine"]
    except FileNotFoundError:
        return None
    except (ValueError, KeyError, TypeError) as exc:
        log.warning("пропускаю повреждённый кэш %s: %s", cache, exc)
        return None


def _write_track(cache: Path, segments: list, engine: str, **extra) -> None:
    """Сохранить оплаченный ответ и только потом остановиться, если запись отменили."""
    try:
        write_json(cache, {"engine": engine, "segments": [_seg_to_dict(s) for s in segments],
                           **extra})
    finally:
        cancellation.check()


def _transcribe_diarized(wav: Path, name: str, session: Session, tmp: Path, cfg,
                         diarized_fn, to_opus_fn) -> tuple[tuple | None, Path | None]:
    """Текст со спикерами, один оплаченный запрос на запись. (ответ или None, Opus)."""
    from .diarize import SpeakerTurn

    cache = session.dir / f"{name}.diarized.track.json"
    cached = _read_track(cache)
    if cached is not None:
        try:
            turns = json.loads(cache.read_text(encoding="utf-8"))["turns"]
            return (cached[0], [SpeakerTurn(*t) for t in turns], cached[1]), None
        except (KeyError, TypeError) as exc:
            log.warning("пропускаю повреждённый кэш %s: %s", cache, exc)
    ogg = Path(to_opus_fn(wav, tmp / "sys.ogg"))
    got = diarized_fn(ogg, cfg)
    if got is None:
        cancellation.check()
    else:
        segments, turns, engine = got
        _write_track(cache, segments, engine,
                     turns=[[t.start, t.end, t.speaker] for t in turns])
    return got, ogg


def _transcribe_track(wav: Path, name: str, session: Session, tmp: Path, cfg,
                      stt_fn, to_opus_fn, *, encoded: Path | None = None) -> tuple[list, str]:
    """Распознать дорожку целиком или частями с кэшем готовых частей в сессии."""
    if _wav_seconds(wav) <= SPLIT_OVER_SEC:
        cache = session.dir / f"{name}.track.json"
        cached = _read_track(cache)
        if cached is not None:
            return cached
        ogg = encoded if encoded is not None else to_opus_fn(wav, tmp / f"{name}.ogg")
        segs, engine = stt_fn(Path(ogg), cfg)
        _write_track(cache, segs, engine)
        return segs, engine
    segments: list = []
    engine = "groq"
    for part, offset in _split_wav(wav, tmp, PART_SEC):
        cache = session.dir / f"{name}.{part.stem.rsplit('.', 1)[-1]}.json"
        cached = _read_track(cache)
        if cached is None:
            ogg = to_opus_fn(part, tmp / f"{part.stem}.ogg")
            segs, engine = stt_fn(Path(ogg), cfg)
            _write_track(cache, segs, engine)
        else:
            segs, engine = cached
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
        for a, b in speechpack.find_holes(segs, voiced):
            # имя по месту в дорожке: повтор обработки возьмёт готовый ответ из кэша
            name = f"mic-hole-{round(a * 1000)}-{round(b * 1000)}"
            part = _cut_wav(packed, tmp / f"{name}.wav", a, b)
            try:
                found, _ = _transcribe_track(part, name, session, tmp, plain, stt_fn, to_opus_fn)
            except cancellation.Cancelled:
                raise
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


def _room_voices(wav: Path, frames: list[float] | None, session: Session, tmp: Path, cfg,
                 diarized_fn, to_opus_fn, refine_fn) -> tuple[list, list, str] | None:
    """Все голоса из микрофона, когда компьютер молчал. None — облако ничего не дало.

    Реплики спикеров пустые, если голос один: тогда это владелец.
    """
    talk, pieces = _pack_talk(wav, frames, tmp) if frames is not None else (wav, None)
    # склейка зависит от настроек: ответ на другую склейку к этой не подходит
    name = "mic-voices" + (f"-{zlib.crc32(repr(pieces).encode()):08x}" if pieces else "")
    got, _ = _transcribe_diarized(talk, name, session, tmp, cfg, diarized_fn, to_opus_fn)
    if got is None or not got[0]:
        return None
    segments, turns, engine = got
    if pieces:
        segments = speechpack.unpack(segments, pieces, gap_sec=speechpack.TALK_GAP_SEC)
        turns = speechpack.unpack_turns(turns, pieces)
    if engine == "deepgram" and refine_fn is not None:
        turns = refine_fn(wav, turns, segments, tmp)
    said: dict[str, float] = {}
    if turns:                           # считаем слова: реплика включает и паузы
        for w in [w for s in segments for w in s.words or [s]]:
            who = assign_speaker(w, turns)
            said[who] = said.get(who, 0.0) + w.end - w.start
    if len(said) < 2 or sorted(said.values())[-2] < MIN_SECOND_VOICE_SEC:
        turns = []
    return segments, turns, engine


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
    attempts, offline = int(meta.get("attempts", 0)), int(meta.get("offline", 0))
    if isinstance(e, GroqRateLimited):
        when = now + timedelta(seconds=max(60.0, e.retry_after))
        error = f"Лимит бесплатного Groq — повторю в {when:%H:%M}"
    else:
        if getattr(e, "sent", True):
            attempts += 1
            pause = min(MAX_BACKOFF_MIN, 2 ** (attempts - 1))
        else:                              # запрос не ушёл: ждём сеть сколько нужно
            offline += 1
            pause = min(OFFLINE_BACKOFF_MIN, 2 ** min(offline - 1, 10))
        when = now + timedelta(minutes=pause)
        # RuntimeError — наши собственные понятные сообщения
        error = str(e) if type(e) is RuntimeError else f"{type(e).__name__}: {e}"
        from .stt.groq_client import GroqUnavailable
        from .stt.deepgram_client import DeepgramUnavailable
        if isinstance(e, (GroqUnavailable, DeepgramUnavailable)) and str(e).startswith("нет связи"):
            error = f"Нет связи с облаком. Проверьте сеть и прокси. Повтор в {when:%H:%M}"
    session.update_meta(state="failed", attempts=attempts, offline=offline, error=error,
                        retry_at=when.isoformat(timespec="seconds"))


def _due(meta: dict, now: datetime) -> bool:
    at = meta.get("retry_at")
    if not at:
        return True
    try:
        return datetime.fromisoformat(at) <= now
    except (ValueError, TypeError):
        return True


def sessions_to_work(pending_dir: Path, now: datetime | None = None) -> list[Session]:
    """Готовые к обработке плюс упавшие, у которых ещё есть попытки.

    Упавшие обязаны попадать сюда: иначе сессия, не улетевшая из-за обрыва
    связи, осталась бы в очереди навсегда.
    """
    now = now or datetime.now()
    out: list[Session] = []
    for session in pending_sessions(Path(pending_dir)):
        meta = read_queue_meta(session)
        if meta is None:
            continue
        state = meta.get("state")
        if cancellation.cancelled(session.dir):
            continue
        if state == "ready" and _due(meta, now):
            out.append(session)
        elif (state == "failed" and int(meta.get("attempts", 0)) < MAX_ATTEMPTS
              and _due(meta, now)):
            out.append(session)
    return out


def _recognize(session: Session, cfg, meta: dict, started: datetime,
               stt_fn, diarize_fn, to_opus_fn, voiced_fn, diarized_fn, refine_fn) -> dict:
    stt_fn = stt_fn or _default_stt
    if diarized_fn is None:
        from .settings import local_models
        from .stt.router import _deepgram_first

        if _deepgram_first(cfg):
            diarized_fn = _default_diarized
            if refine_fn is None and getattr(cfg, "voice_names", True) and local_models():
                from .separate import refine

                refine_fn = partial(refine, cfg=cfg)
    diarize_fn = diarize_fn or _default_diarize
    to_opus_fn = to_opus_fn or to_opus
    stt_fn = cancellation.guarded(stt_fn, after=False)
    diarize_fn = cancellation.guarded(diarize_fn)
    to_opus_fn = cancellation.guarded(to_opus_fn)
    if diarized_fn:
        diarized_fn = cancellation.guarded(diarized_fn, after=False)
    if refine_fn:
        refine_fn = cancellation.guarded(refine_fn)
    scan_mic_frames = voiced_fn is None
    voiced_fn = voiced_fn or voiced_seconds

    # «Только микрофон» — разговор в комнате или телефон на громкой связи:
    # там говорят несколько людей, поэтому дорожка идёт путём собеседников
    # (с разделением по спикерам), а не подписывается целиком как «Вы».
    if meta.get("kind") == "mic":
        own_wav, others_wav = None, session.mic_wav
    else:
        own_wav, others_wav = session.mic_wav, session.sys_wav
    _drop_work(session)
    with tempfile.TemporaryDirectory(dir=session.dir, prefix=WORK,
                                     ignore_cleanup_errors=True) as directory:
        tmp = Path(directory)
        mic_segments: list = []
        sys_segments: list = []
        sys_turns: list = []
        engines: list[str] = []

        talk_frames = None
        if others_wav.exists() and scan_mic_frames:
            floor = getattr(cfg.always_on, "noise_floor", NOISE_FLOOR)
            talk_frames = voiced_frames(
                others_wav, noise_floor=floor if meta.get("kind") == "mic"
                else min(floor, SYS_NOISE_FLOOR))
        talk_voiced = (len(talk_frames) * 0.03 if talk_frames is not None
                       else voiced_fn(others_wav) if others_wav.exists() else 0.0)
        # Компьютер молчал: разговор шёл рядом или по телефону, и собеседник тоже
        # в микрофоне. Делим голоса; облако не ответило — дорожка идёт как «Вы».
        alone = own_wav is not None and talk_voiced < MIN_VOICED_SEC and diarized_fn is not None
        room = None

        # молчащие дорожки не распознаём — Whisper на тишине выдумывает текст
        if own_wav is not None and own_wav.exists():
            mic_frames = (voiced_frames(
                own_wav, noise_floor=getattr(cfg.always_on, "noise_floor", NOISE_FLOOR))
                if scan_mic_frames else None)
            mic_voiced = (len(mic_frames) * 0.03 if mic_frames is not None
                          else voiced_fn(own_wav))
            if mic_voiced >= MIN_VOICED_SEC and alone:
                room = _room_voices(own_wav, mic_frames, session, tmp, cfg,
                                    diarized_fn, to_opus_fn, refine_fn)
            if room is not None:
                heard, sys_turns, eng = room
                if sys_turns:
                    sys_segments = heard
                else:
                    mic_segments = heard
                engines.append(eng)
            elif mic_voiced >= MIN_VOICED_SEC:
                if alone:               # Deepgram уже ответил: второй раз не платим
                    cfg = copy.copy(cfg)
                    cfg.diarization_engine = "pyannote"
                if mic_frames is not None:
                    mic_segments, eng = _transcribe_speech(
                        own_wav, mic_frames, session, tmp, cfg, stt_fn, to_opus_fn)
                    mic_segments = keep_voiced_segments(mic_segments, mic_frames)
                else:
                    mic_segments, eng = _transcribe_track(
                        own_wav, "mic", session, tmp, cfg, stt_fn, to_opus_fn)
                engines.append(eng)
        if talk_voiced >= MIN_VOICED_SEC:
            # долгие паузы не отправляем: меньше минут — меньше лимитов
            talk_wav, pieces = (_pack_talk(others_wav, talk_frames, tmp)
                                if talk_frames is not None else (others_wav, None))
            sys_name = "sys-speech" if pieces else "sys"
            sys_ogg = None
            diarized = None
            if diarized_fn is not None:
                diarized, sys_ogg = _transcribe_diarized(
                    talk_wav, sys_name, session, tmp, cfg, diarized_fn, to_opus_fn)
            if diarized is not None:
                sys_segments, sys_turns, eng = diarized
            else:
                # Если Deepgram не ответил, сразу пробуем следующий движок.
                rest = copy.copy(cfg)
                rest.diarization_engine = "pyannote"
                sys_segments, eng = _transcribe_track(
                    talk_wav, sys_name, session, tmp,
                    rest, stt_fn, to_opus_fn, encoded=sys_ogg)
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

    # по этой пометке голоса слушают в той дорожке, где они звучат
    voices_in = "mic" if room is not None and sys_turns else None
    if meta.get("voices_in") != voices_in:
        session.update_meta(voices_in=voices_in)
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
                session=session.dir.name, queue_id=meta.get("queue_id"),
                private=bool(meta.get("private")))
    names, spans = labels(lines), {}
    for t in sys_turns:
        if t.speaker in names:
            spans.setdefault(names[t.speaker], []).append([round(t.start, 2), round(t.end, 2)])
    return {"markdown": md, "speakers": spans}


def process_session(session: Session, cfg, stt_fn=None, diarize_fn=None,
                    to_opus_fn=None, voiced_fn=None, diarized_fn=None,
                    refine_fn=None, *, scheduled: bool = False) -> Path | None:
    """Публикует транскрипт, возобновляя обработку после последнего сохранённого этапа."""
    pending = cfg.always_on.pending_dir
    with queue_lock(pending) as acquired:
        if not acquired:
            return None
        meta = read_queue_meta(session)
        if meta is None or meta["state"] not in ("ready", "failed"):
            return None
        if cancellation.cancelled(session.dir) or (scheduled and not _due(meta, datetime.now())):
            return None
        if scheduled and meta["state"] == "failed" and int(meta.get("attempts", 0)) >= MAX_ATTEMPTS:
            return None
        started = datetime.fromisoformat(meta["started"])
        root = cfg.always_on.root
        queue_id = meta.get("queue_id")
        folder = root / started.strftime("%Y-%m")
        try:
            result = read_result(session, queue_id)
            output_name = result.get("output") if result is not None else None
            preferred = folder / output_name if output_name is not None else None
            out = (find_transcript(folder, session.dir.name, queue_id, preferred)
                   if preferred is not None or queue_id is None else None)
            if out is None and result is None:
                with cancellation.processing(session.dir):
                    run = local_only(cfg) if meta.get("private") else copy.copy(cfg)
                    if meta.get("language") == "multi":
                        run.language = "multi"
                    result = _recognize(session, run, meta, started, stt_fn, diarize_fn,
                                        to_opus_fn, voiced_fn, diarized_fn, refine_fn)
                # После фиксации результата распознавание уже закончено.
                with queue_lock(session.dir) as publishing:
                    if not publishing or cancellation.cancelled(session.dir):
                        return None
                    write_json(session.dir / RESULT, result)
            if result is not None and result["speakers"]:
                write_json(session.dir / "speakers.json", result["speakers"])
            if out is None:
                if preferred is not None and not preferred.exists() and not preferred.is_symlink():
                    folder.mkdir(parents=True, exist_ok=True)
                    out = preferred
                else:
                    out = target_path(root, started, meta.get("source_app"))
                if out.name != output_name:
                    result["output"] = out.name
                    write_json(session.dir / RESULT, result)
                write_text(out, result["markdown"])
            record_completion(pending, session, out, queue_id)
            session.update_meta(state="done", error=None, retry_at=None)
        except cancellation.Cancelled:
            return None
        except Exception as exc:
            if cancellation.cancelled(session.dir):
                return None
            try:
                _defer(session, meta, exc)
            except Exception:
                log.exception("не удалось сохранить сбой записи %s", session.dir.name)
            return None

        _put_away(session, cfg)
        return out


def _enhance_quietly(path: Path, cfg) -> None:
    from .ai.enhance import ai_allowed, enhance_file, make_chat

    text = path.read_text(encoding="utf-8")
    if not ai_allowed(cfg) or is_private(text) or parse_frontmatter(text).get("ai"):
        return
    enhance_file(path, make_chat(cfg), vocab.ai_glossary(cfg), with_summary=cfg.ai_summary)


def run_once(cfg=None) -> int:
    """Обрабатывает всё готовое. Возвращает число успешных."""
    cfg = cfg or load_config()
    prune_audio_archive(cfg)
    enhance = partial(_enhance_quietly, cfg=cfg)
    finish_completed(cfg, enhance)
    done = 0
    for s in sessions_to_work(cfg.always_on.pending_dir):
        try:
            if process_session(s, cfg, scheduled=True) is not None:
                done += 1
        except Exception:
            log.exception("не удалось обработать запись %s", s.dir.name)
    if done:
        finish_completed(cfg, enhance)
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
