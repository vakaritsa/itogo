"""Локальные инструменты: модели, которые владелец скачивает кнопкой.

Движки уже есть в программе, не хватает только больших файлов. Адреса, размеры
и отпечатки записаны здесь: подменённый или недокачанный файл не установится.
Скачивание ничего о владельце не отправляет, поэтому возможно и в приватном режиме.
"""
from __future__ import annotations

import ctypes
import hashlib
import http.client
import logging
import os
import shutil
import ssl
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from importlib.util import find_spec
from pathlib import Path
from typing import NamedTuple

from . import offline_mt
from .atomic import move
from .cloud import open_download

STAGE = "whisper-"               # недокачанное; после сбоя убираем при следующей загрузке
SPARE = 300 * 2 ** 20            # столько места на диске оставляем свободным
TRIES = 5                        # обрывов подряд без единого нового байта


class ToolError(RuntimeError):
    """Причина человеческими словами: показывается в настройках."""


class Whisper(NamedTuple):
    title: str
    repo: str
    revision: str
    ram: float                   # ГБ памяти на время распознавания, примерно
    about: str
    files: dict                  # имя → (размер, sha256)

    @property
    def size(self) -> int:
        return sum(size for size, _ in self.files.values())


WHISPER = {
    "small": Whisper(
        "Быстрое (Whisper Small)", "Systran/faster-whisper-small",
        "536b0662742c02347bc0e980a01041f333bce120", 1.5,
        "Для обычного ноутбука. Ошибок больше, чем в облаке, особенно в именах и терминах.", {
            "config.json": (2370, "b55496ac7940a7ae47d2c01eab40edfd8701feec1229d9cce3b40014383fb828"),
            "tokenizer.json": (2203239, "fb7b63191e9bb045082c79fd742a3106a12c99513ab30df4a0d47fa6cb6fd0ab"),
            "vocabulary.txt": (459861, "34ce3fe1c5041027b3f8d42912270993f986dbc4bb34cf27f951e34a1e453913"),
            "model.bin": (483546902, "3e305921506d8872816023e4c273e75d2419fb89b24da97b4fe7bce14170d671")}),
    "large-v3-turbo": Whisper(
        "Точное (Whisper Large Turbo)", "dropbox-dash/faster-whisper-large-v3-turbo",
        "0a363e9161cbc7ed1431c9597a8ceaf0c4f78fcf", 2.5,
        "Заметно точнее Small, но считает дольше.", {
            "config.json": (2263, "b0253ea6c0d3bea6b1e19e91a02acfd3b53f4467362efcb5a3e6b16c9b3a9b7e"),
            "preprocessor_config.json": (340, "7ccc62c6f2765af1f3b46c00c9b5894426835a05021c8b9c01eecb6dfb542711"),
            "tokenizer.json": (2710337, "297b13372ac43916285644fb9687add3cc62ee2a1adb60da3dc25cc94c1871fd"),
            "vocabulary.json": (1068114, "c69260f2ab26d659b7c398f9a2b2b48ed0df16c3b47d7326782fd9cba71690c1"),
            "model.bin": (1617884929, "e76620f83d5f5b69efd3d87e3dc180c1bd21df9fbebacfd4335e5e1efcc018da")}),
    "large-v3": Whisper(
        "Полное (Whisper Large)", "Systran/faster-whisper-large-v3",
        "edaa852ec7e145841d8ffdb056a99866b5f0a478", 4,
        "Самая большая модель. Без мощного процессора встреча считается дольше, чем шла.", {
            "config.json": (2394, "a9306624f5ec14270a014b647e5c316b6e03a662c369758d1b90697a7b0655b9"),
            "preprocessor_config.json": (340, "7ccc62c6f2765af1f3b46c00c9b5894426835a05021c8b9c01eecb6dfb542711"),
            "tokenizer.json": (2480617, "6d8cbd7cd0d8d5815e478dac67b85a26bbe77c1f5e0c6d76d1ce2abc0e5f21ca"),
            "vocabulary.json": (1068114, "c69260f2ab26d659b7c398f9a2b2b48ed0df16c3b47d7326782fd9cba71690c1"),
            "model.bin": (3087284237, "69f74147e3334731bc3a76048724833325d2ec74642fb52620eda87352e3d4f1")}),
}
VOICE = Whisper(
    "Узнавание по голосу (WeSpeaker)", "Wespeaker/wespeaker-voxceleb-resnet34-LM",
    "f0c48c298fd835726c27956a5d617bad7115627e", 0.3, "Работает на любом компьютере.",
    {"voxceleb_resnet34_LM.onnx": (26530309, "7bb2f06e9df17cdf1ef14ee8a15ab08ed28e8d0ef5054ee135741560df2ec068")})
GIVES = {
    "voice": ["Знакомые собеседники подписываются сами, без вопроса",
              "Подсказка «Это Михаил?», когда программа не до конца уверена",
              "После установки программа проверит и встречи за последний месяц"],
    "mt": ["Живой перевод созвона без дневного лимита, русский текст идёт прямо по ходу речи",
           "Перевод английских встреч в журнале"],
    "whisper": ["Режим «Ничего не отправлять в интернет»: встречи и диктовка расшифровываются здесь",
                "Расшифровка и диктовка, когда нет интернета"],
}
LIMITS = {
    "voice": "Голоса сравниваются здесь и никуда не отправляются. Нужно, чтобы встречу расшифровал Deepgram: он делит собеседников, а эта модель их узнаёт.",
    "mt": "Саму английскую речь по-прежнему распознаёт Deepgram, для этого нужны интернет и ключ.",
    "whisper": "Собеседников по отдельности не различает: в тексте будут «Вы» и один «Спикер 1» на всех. Итоги встречи пишет облако.",
}

_lock = threading.Lock()
_stop = threading.Event()
_job = {"id": "", "state": "idle", "percent": 0, "error": ""}        # idle | loading | failed


# --- что есть на диске ---
def _tool(name: str) -> Whisper | None:
    return VOICE if name == "voice" else WHISPER.get(name)


def folder(name: str) -> Path:
    return offline_mt.FOLDER.parent / (name if name == "voice" else f"whisper-{name}")


def _complete(path: Path, name: str) -> bool:
    """Размер сверяем каждый раз, отпечаток — один раз при установке."""
    try:
        return all((path / f).stat().st_size == size for f, (size, _) in _tool(name).files.items())
    except OSError:
        return False


def installed(name: str) -> bool:
    return offline_mt.installed() if name == "mt" else _complete(folder(name), name)


def whisper(name: str) -> Path | None:
    """Папка выбранной модели распознавания, а если её нет — любой скачанной."""
    for one in (name, *WHISPER):
        if one in WHISPER and installed(one):
            return folder(one)
    return None


def voice_model() -> Path | None:
    return folder("voice") / next(iter(VOICE.files)) if installed("voice") else None


def can_voice() -> bool:
    """Есть ли чем узнавать голоса: скачанная модель или pyannote при запуске из кода."""
    from .settings import local_models

    return installed("voice") or local_models()


def can_transcribe() -> bool:
    """Есть ли чем распознать речь без облака."""
    try:
        return find_spec("faster_whisper") is not None and (
            whisper("") is not None or find_spec("pyannote") is not None)   # запуск из кода: модели в кэше
    except ValueError:
        return False


def cached(name: str) -> Path | None:
    """Та же модель, уже скачанная другой программой в общий кэш Hugging Face."""
    home = Path(os.environ.get("HF_HOME") or Path.home() / ".cache" / "huggingface")
    hub = Path(os.environ.get("HF_HUB_CACHE") or home / "hub")
    tool = _tool(name)
    path = hub / f"models--{tool.repo.replace('/', '--')}" / "snapshots" / tool.revision
    return path if _complete(path, name) else None


def memory() -> tuple[float, float] | None:
    """Память компьютера и свободная сейчас, ГБ. None — узнать не удалось."""
    if sys.platform != "win32":
        return None

    class Status(ctypes.Structure):
        _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
            (n, ctypes.c_ulonglong) for n in ("total", "free", "page", "page_free", "virt", "virt_free", "ext")]
    got = Status(length=ctypes.sizeof(Status))
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(got)):
        return None
    return got.total / 2 ** 30, got.free / 2 ** 30


def _disk() -> Path:
    path = offline_mt.FOLDER.parent
    while not path.exists():
        path = path.parent
    return path


def status(cfg) -> dict:
    ram, disk = memory(), _disk()
    mt = offline_mt.status()
    tools = [{"id": "mt", "title": "С английского на русский (Argos)", "about": "Работает на любом компьютере.",
              "size": offline_mt.SIZE, "ram": 0.4, "tight": False, "installed": mt["installed"], "found": False,
              "state": mt["state"], "percent": mt["percent"], "error": mt["error"], "source": "argos-net.com",
              "gives": GIVES["mt"], "limits": LIMITS["mt"]}]
    with _lock:
        job = dict(_job)
    for name, tool in [*WHISPER.items(), ("voice", VOICE)]:
        kind = "voice" if name == "voice" else "whisper"
        mine, have = job["id"] == name, installed(name)
        tools.append({"id": name, "title": tool.title, "about": tool.about, "size": tool.size, "ram": tool.ram,
                      # половина памяти под одну модель — остальным программам станет тесно
                      "tight": bool(ram and tool.ram * 2 > ram[0]),
                      "installed": have, "found": not have and cached(name) is not None,
                      "state": job["state"] if mine else "idle", "percent": job["percent"] if mine else 0,
                      "error": job["error"] if mine else "", "source": "huggingface.co",
                      "gives": GIVES[kind], "limits": LIMITS[kind]})
    active = whisper(getattr(cfg, "offline_model", ""))
    return {"tools": tools, "active": active.name.removeprefix("whisper-") if active else "",
            "disk": disk.anchor.rstrip("\\"), "free": shutil.disk_usage(disk).free}


# --- скачивание ---
def _set(**changes) -> None:
    global _job
    with _lock:
        _job = {**_job, **changes}


def _gb(size: float) -> str:
    return f"{size / 2 ** 30:.1f}".replace(".", ",") + " ГБ"


def _need_space(size: int) -> None:
    free = shutil.disk_usage(_disk()).free
    if free < size + SPARE:
        raise ToolError(f"На диске {_disk().anchor.rstrip(chr(92))} свободно {_gb(free)}, "
                        f"а нужно {_gb(size + SPARE)}. Освободите место и повторите.")


def _fetch(url: str, target: Path, size: int, sha256: str, opener, proxy: str, tick) -> None:
    """Один файл с проверкой. После обрыва продолжаем с того же места."""
    digest, got, failed = hashlib.sha256(), 0, 0
    with open(target, "wb") as out:
        while got < size:
            before = got
            headers = {"User-Agent": "Itogo", **({"Range": f"bytes={got}-"} if got else {})}
            try:
                with opener(urllib.request.Request(url, headers=headers), timeout=30, cloud_proxy=proxy) as r:
                    if got and getattr(r, "status", None) != 206:       # сервер начал сначала — и мы сначала
                        digest, got = hashlib.sha256(), 0
                        out.seek(0)
                        out.truncate()
                    while chunk := r.read(2 ** 18):
                        if _stop.is_set():
                            raise ToolError("")
                        got += len(chunk)
                        if got > size:
                            raise ToolError("Файл модели повреждён или подменён")
                        out.write(chunk)
                        digest.update(chunk)
                        tick(got)
            except urllib.error.HTTPError as exc:
                if exc.code < 500 and exc.code != 429:
                    raise ToolError(f"Сервер не отдал файл модели (ошибка {exc.code})") from exc
            except (urllib.error.URLError, ConnectionError, TimeoutError, ssl.SSLError, http.client.HTTPException) as exc:
                logging.info("загрузка модели прервалась: %s", type(exc).__name__)
            failed = 0 if got > before else failed + 1
            if failed >= TRIES:
                raise ToolError("Нет связи с сервером моделей. Проверьте интернет и повторите.")
            if got < size and _stop.wait(2 * failed):
                raise ToolError("")
    if digest.hexdigest() != sha256:
        raise ToolError("Файл модели повреждён или подменён")


def _adopt(source: Path, target: Path, sha256: str, tick) -> None:
    """Взять готовый файл из кэша. Жёсткая ссылка места на диске не занимает."""
    digest, done = hashlib.sha256(), 0
    source = source.resolve()
    try:
        os.link(source, target)
    except OSError:
        shutil.copyfile(source, target)
    with open(target, "rb") as f:
        while chunk := f.read(2 ** 20):
            if _stop.is_set():
                raise ToolError("")
            digest.update(chunk)
            done += len(chunk)
            tick(done)
    if digest.hexdigest() != sha256:
        raise ToolError("Файл модели повреждён или подменён")


def _install(name: str, cfg, opener) -> None:
    tool, place = _tool(name), folder(name)
    place.parent.mkdir(parents=True, exist_ok=True)
    for old in place.parent.glob(f".{STAGE}*"):
        shutil.rmtree(old, ignore_errors=True)
    ready = cached(name)
    with tempfile.TemporaryDirectory(dir=place.parent, prefix=f".{STAGE}", ignore_cleanup_errors=True) as temp:
        stage, before = Path(temp) / "ready", 0
        stage.mkdir()
        for file, (size, sha256) in tool.files.items():
            def tick(done, before=before):
                _set(percent=min(99, (before + done) * 100 // tool.size))
            if ready:
                _adopt(ready / file, stage / file, sha256, tick)
            else:
                _fetch(f"https://huggingface.co/{tool.repo}/resolve/{tool.revision}/{file}",
                       stage / file, size, sha256, opener, getattr(cfg, "cloud_proxy", ""), tick)
            before += size
        if place.exists():
            move(place, Path(temp) / "old", 20)
        move(stage, place, 20)


def _run(name: str, cfg, opener, ready) -> None:
    try:
        _install(name, cfg, opener)
        _set(state="idle", percent=100, error="")
        if ready:
            ready()
    except ToolError as exc:                 # пустая причина — остановил сам владелец
        _set(state="failed" if str(exc) else "idle", percent=0, error=str(exc))
    except Exception as exc:
        logging.exception("установка модели %s", name)
        _set(state="failed", percent=0,
             error=f"Не удалось установить модель ({type(exc).__name__}). Проверьте место на диске и повторите.")


def get(name: str, cfg, opener=open_download, ready=None) -> None:
    """Скачать в фоне. Зовётся только по кнопке владельца. ready — что сделать, когда модель встанет."""
    global _job
    if name == "mt":
        if not offline_mt.installed():
            _need_space(offline_mt.SIZE * 2)         # архив и распакованная модель рядом
        return offline_mt.download(cfg)
    if _tool(name) is None:
        raise ToolError("Нет такого инструмента")
    if installed(name):
        return
    if not cached(name):
        _need_space(_tool(name).size)
    with _lock:
        if _job["state"] == "loading":
            if _job["id"] == name:
                return
            raise ToolError("Уже скачивается другая модель. Дождитесь её или отмените.")
        _job = {"id": name, "state": "loading", "percent": 0, "error": ""}
        _stop.clear()
    threading.Thread(target=_run, args=(name, cfg, opener, ready), daemon=True, name="tool-get").start()


def cancel() -> None:
    _stop.set()


def remove(name: str, cfg, live: bool = False) -> None:
    """Удалить модель и вернуть место. Чужой кэш не трогаем."""
    if name == "mt":
        if live:
            raise ToolError("Сейчас идёт живой перевод. Закройте его окно и повторите.")
        offline_mt.release()
        place = offline_mt.FOLDER
    elif name == "voice":
        place = folder(name)
    elif name in WHISPER:
        from . import transcribe
        from .privacy import enabled

        if enabled(cfg) and [n for n in WHISPER if installed(n)] == [name]:
            raise ToolError("Без этой модели в режиме «Ничего не отправлять в интернет» распознавать нечем. "
                            "Сначала выключите режим.")
        if not transcribe.release():
            raise ToolError("Модель сейчас распознаёт запись. Повторите, когда закончит.")
        place = folder(name)
    else:
        raise ToolError("Нет такого инструмента")
    if not place.exists():
        return
    with tempfile.TemporaryDirectory(dir=place.parent, prefix=f".{STAGE}", ignore_cleanup_errors=True) as temp:
        try:
            move(place, Path(temp) / "old", 5)       # сначала с глаз: половина модели хуже, чем никакой
        except OSError as exc:
            raise ToolError("Файлы модели заняты. Перезапустите программу и повторите.") from exc
