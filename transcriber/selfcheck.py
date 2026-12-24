"""«Проверить всё»: по-настоящему попробовать каждую часть программы и сказать, что делать.

Модели не просто ищем на диске, а запускаем: файл может лежать на месте и не открываться.
В облако уходит только проверка ключей, без звука и текста.
"""
from __future__ import annotations

import logging
import shutil
from concurrent.futures import ThreadPoolExecutor

from . import keys, local_tools, quota
from .privacy import enabled

LOW_DISK = 2 * 2 ** 30


def _row(name: str, state: str, text: str, tab: str = "") -> dict:
    return {"name": name, "state": state, "text": text, "tab": tab}      # state: ok | warn | bad | off


def sound(state) -> dict:
    rec, name = state.recorder, "Звук"
    if rec is None:
        return _row(name, "bad", "Звук ещё не подключён. Подождите несколько секунд и проверьте снова.")
    if getattr(rec, "device_error", None):
        return _row(name, "bad", "Звук пропал, программа переподключает устройства. Проверьте колонки и микрофон в Windows.")
    if getattr(getattr(rec, "source", None), "mic_dev", True) is None:
        return _row(name, "warn", "Микрофон не найден: запишутся только собеседники. Подключите его и проверьте снова.")
    return _row(name, "ok", "Микрофон и звук компьютера подключены.")


def key(cfg, field: str, name: str, need: str) -> dict:
    if not getattr(cfg, field, ""):
        return _row(name, "warn", f"Ключа нет. Он нужен, чтобы {need}.", "cloud")
    if enabled(cfg):
        return _row(name, "off", "Не проверяли: включён режим «Ничего не отправлять в интернет».")
    try:
        if keys.check(field, getattr(cfg, field), cfg=cfg):
            return _row(name, "ok", "Ключ работает.")
    except keys.KeyRejected as exc:
        return _row(name, "bad", str(exc), "cloud")
    return _row(name, "bad", f"{name} не отвечает. Проверьте интернет и блок «Если сервисы не открываются» в «Доступах».", "cloud")


def limit(cfg) -> dict | None:
    if not cfg.groq_api_key or enabled(cfg):
        return None
    left = [n for m in cfg.ai_models if (n := quota.left("groq", "llm", m, cfg.groq_api_key)) is not None]
    if not left:
        return _row("Лимит Groq", "off", "Остаток станет известен после первого итога встречи.")
    if max(left) < 5:
        return _row("Лимит Groq", "warn", "Бесплатные запросы на сегодня почти кончились. Итоги встреч дождутся новых.", "cloud")
    return _row("Лимит Groq", "ok", f"Осталось примерно {int(max(left))} запросов на итоги встреч.")


def translator() -> dict:
    from . import offline_mt

    name = "Перевод на этом компьютере"
    if not offline_mt.installed():
        return _row(name, "off", "Не скачан. Живой перевод идёт через Groq, пока хватает лимита.", "local")
    loaded = offline_mt._engine is not None
    try:
        if any("а" <= c <= "я" for c in offline_mt.translate(["Good morning, how are you?"])[0].lower()):
            return _row(name, "ok", "Пробная фраза переведена.")
        why = "Модель отвечает не по-русски."
    except Exception as exc:                 # фраза своя, в журнал попадёт только причина
        logging.warning("проверка перевода: %s: %s", type(exc).__name__, exc)
        why = "Модель не запускается."
    finally:
        if not loaded:
            offline_mt.release()
    return _row(name, "bad", f"{why} Удалите её и скачайте снова.", "local")


def speech(cfg) -> dict:
    from . import transcribe
    from .config import Config

    name = "Распознавание на этом компьютере"
    path = local_tools.whisper(cfg.offline_model)
    if path is None:
        return _row(name, "bad" if enabled(cfg) else "off", "Не скачано. Режим «Ничего не отправлять в интернет» без него не работает.", "local")
    tool = local_tools.WHISPER[path.name.removeprefix("whisper-")]
    ram, held = local_tools.memory(), bool(transcribe._MODEL_CACHE)
    if ram and not held and ram[1] < tool.ram:
        need, free = f"{tool.ram:g}".replace(".", ","), f"{ram[1]:.1f}".replace(".", ",")
        return _row(name, "warn", f"Модель на месте, но свободной памяти {free} ГБ, а ей нужно около {need} ГБ. "
                                  "Закройте лишние программы или выберите модель поменьше.", "local")
    try:
        transcribe._get_model(Config(model_size=cfg.offline_model))
        return _row(name, "ok", f"Модель запускается: {tool.title.split('(')[1].rstrip(')')}.")
    except Exception as exc:
        logging.warning("проверка распознавания: %s: %s", type(exc).__name__, exc)
        return _row(name, "bad", "Модель не запускается. Удалите её и скачайте снова.", "local")
    finally:
        if not held:
            transcribe.release()


def voice(cfg) -> dict | None:
    from .voices import known

    name, path = "Узнавание голосов", local_tools.voice_model()
    if path is None:
        if local_tools.can_voice():
            return None                      # запуск из кода: работает pyannote
        n = len(known())
        return _row(name, "warn" if n else "off", "Модель не скачана, поэтому собеседники не подписываются сами."
                    + (f" Знакомых голосов сохранено: {n}." if n else ""), "local")
    try:
        import numpy as np

        from .voice_print import load
        if load(path)(np.random.default_rng(1).integers(-3000, 3000, 16000, np.int16)).shape == (256,):
            return _row(name, "ok", "Модель запускается.")
    except Exception as exc:
        logging.warning("проверка голосов: %s: %s", type(exc).__name__, exc)
    return _row(name, "bad", "Модель не запускается. Удалите её и скачайте снова.", "local")


def disk(cfg) -> dict:
    name = "Место для записей"
    try:
        free = shutil.disk_usage(cfg.always_on.pending_dir if cfg.always_on.pending_dir.exists() else cfg.always_on.root).free
    except OSError:
        return _row(name, "bad", "Папка с записями недоступна. Проверьте, подключён ли диск.", "record")
    text = f"Свободно {free / 2 ** 30:.1f} ГБ.".replace(".", ",", 1)
    return _row(name, "ok", text) if free > LOW_DISK else _row(name, "warn", text + " Освободите место, чтобы запись не прервалась.")


def run(state) -> list[dict]:
    cfg = state.cfg
    with ThreadPoolExecutor(2) as pool:      # ключи ждут сеть, остальное в это время считается
        deepgram = pool.submit(key, cfg, "deepgram_api_key", "Deepgram", "различать собеседников и включать живой перевод")
        groq = pool.submit(key, cfg, "groq_api_key", "Groq", "диктовать и получать итоги встреч")
        local = [translator(), speech(cfg), voice(cfg)]
        rows = [sound(state), deepgram.result(), groq.result(), limit(cfg), *local, disk(cfg)]
    return [r for r in rows if r]
