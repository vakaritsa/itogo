"""Новые версии: узнать, скачать и поставить поверх. Источник один — выпуски на GitHub.

Сама программа только спрашивает номер последней версии, раз в сутки. Скачивание и
установка — по кнопке. Подлинность: адрес нашего репозитория, https, размер и отпечаток
файла, который GitHub считает сам.
"""
from __future__ import annotations

import hashlib
import http.client
import json
import logging
import re
import shutil
import subprocess
import threading
import urllib.error
import urllib.request
from pathlib import Path

from . import __version__
from .cloud import open_download
from .config import PROFILE, ROOT
from .privacy import enabled

REPO = "vakaritsa/itogo"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
FILES = f"https://github.com/{REPO}/releases/download/"
PAGE = f"https://github.com/{REPO}/releases/latest"
FOLDER = PROFILE.parent / "updates"
SETUP = "ItogoSetup.exe"
FIRST, EVERY, RETRY = 120, 24 * 3600, 3 * 3600   # после запуска; раз в сутки; если не вышло
SPARE = 500 * 2 ** 20            # место на распаковку поверх старой версии
MAX_SIZE = 1024 * 2 ** 20
TRIES = 5


class UpdateError(RuntimeError):
    """Причина человеческими словами."""


_lock = threading.Lock()
_stop = threading.Event()
_found: dict | None = None       # {version, notes, url, size, sha256}
_job = {"state": "idle", "percent": 0, "error": ""}      # idle | loading | ready | installing


def number(text: str) -> tuple[int, int, int]:
    m = re.fullmatch(r"v?(\d{1,4})\.(\d{1,4})(?:\.(\d{1,4}))?", str(text).strip())
    if not m:
        raise UpdateError("Непонятный номер версии на GitHub.")
    return int(m[1]), int(m[2]), int(m[3] or 0)


def parse(data: dict) -> dict:
    """Ответ GitHub → что и откуда качать. Чужой адрес или файл без отпечатка не берём."""
    version = ".".join(map(str, number(data.get("tag_name", ""))))
    file = next((a for a in data.get("assets") or [] if a.get("name") == SETUP), {})
    url, digest, size = (file.get("browser_download_url") or "", file.get("digest") or "", file.get("size"))
    good = (url.startswith(FILES) and re.fullmatch(r"sha256:[0-9a-f]{64}", digest)
            and isinstance(size, int) and 0 < size <= MAX_SIZE)
    return {"version": version, "notes": str(data.get("body") or "")[:6000],
            "url": url if good else "", "size": size if good else 0, "sha256": digest[7:] if good else ""}


def _open_road(cfg) -> None:
    if enabled(cfg):
        raise UpdateError("Включён режим «Ничего не отправлять в интернет». Выключите его, чтобы обновиться.")


def check(cfg, opener=open_download) -> dict:
    """Спросить GitHub. Наружу уходит только обычный запрос страницы, без сведений о человеке."""
    global _found
    _open_road(cfg)
    request = urllib.request.Request(API, headers={"User-Agent": "Itogo", "Accept": "application/vnd.github+json"})
    try:
        with opener(request, timeout=15, cloud_proxy=getattr(cfg, "cloud_proxy", "")) as r:
            found = parse(json.loads(r.read(2 ** 20)))
    except (OSError, http.client.HTTPException, ValueError, AttributeError, TypeError) as exc:
        logging.info("проверка обновлений: %s", type(exc).__name__)
        raise UpdateError("GitHub не отвечает. Проверьте интернет или закрыт ли он в вашей сети.") from exc
    with _lock:
        if _found and _found["sha256"] != found["sha256"] and _job["state"] == "ready":
            _job.update(state="idle", percent=0)         # скачан уже не последний выпуск
        if _job["state"] not in ("loading", "installing"):
            _found = found
    return status()


def newer() -> bool:
    return bool(_found) and number(_found["version"]) > number(__version__)


def installable() -> bool:
    """Поставлена установщиком. Архив и запуск из кода обновляют руками."""
    return (ROOT / "Uninstall.exe").is_file() and (ROOT / "Itogo.exe").is_file()


def status() -> dict:
    with _lock:
        fresh = newer()
        return {"current": __version__, "latest": _found["version"] if _found else "", "newer": fresh,
                "notes": _found["notes"] if fresh else "", "size": _found["size"] if fresh else 0,
                "can_install": bool(fresh and _found["url"] and installable()), **_job}


def _path(found: dict) -> Path:
    return FOLDER / f"ItogoSetup-{found['version']}.exe"


def _matches(path: Path, found: dict) -> bool:
    try:
        if path.stat().st_size != found["size"]:
            return False
        with open(path, "rb") as f:
            return hashlib.file_digest(f, "sha256").hexdigest() == found["sha256"]
    except OSError:
        return False


def get(cfg, opener=open_download) -> None:
    """Скачать в фоне."""
    _open_road(cfg)
    with _lock:
        if _job["state"] != "idle":
            return
        if not newer() or not _found["url"]:
            raise UpdateError("Новой версии нет.")
        found = dict(_found)
        FOLDER.mkdir(parents=True, exist_ok=True)
        need = found["size"] + SPARE
        free = min(shutil.disk_usage(FOLDER).free, shutil.disk_usage(ROOT).free)
        if free < need:
            raise UpdateError(f"Мало места на диске: нужно {need // 2 ** 20} МБ, свободно {free // 2 ** 20} МБ.")
        _stop.clear()
        _job.update(state="loading", percent=0, error="")
    threading.Thread(target=_run, args=(found, cfg, opener), daemon=True, name="update-get").start()


def cancel() -> None:
    _stop.set()


def _run(found: dict, cfg, opener) -> None:
    done, error = False, ""
    try:
        _download(found, opener, cfg)
        done = True
    except UpdateError as exc:
        error = str(exc)
    except Exception as exc:
        logging.exception("загрузка обновления")
        error = f"Не удалось скачать ({type(exc).__name__}). Проверьте место на диске и повторите."
    with _lock:
        _job.update(state="ready" if done else "idle", percent=100 if done else 0, error=error)


def _download(found: dict, opener, cfg) -> None:
    target, part = _path(found), FOLDER / "download.part"
    clean()
    got = failed = 0
    with open(part, "wb") as out:
        while got < found["size"]:
            _open_road(cfg)
            before = got
            headers = {"User-Agent": "Itogo", **({"Range": f"bytes={got}-"} if got else {})}
            try:
                with opener(urllib.request.Request(found["url"], headers=headers), timeout=30, cloud_proxy=getattr(cfg, "cloud_proxy", "")) as r:
                    if got and getattr(r, "status", None) != 206:        # начали сначала — и мы сначала
                        got = 0
                        out.seek(0)
                        out.truncate()
                    while chunk := r.read(2 ** 18):
                        if _stop.is_set():
                            raise UpdateError("")
                        _open_road(cfg)
                        got += len(chunk)
                        if got > found["size"]:
                            raise UpdateError("Файл не совпал с выпуском на GitHub. Он удалён, повторите позже.")
                        out.write(chunk)
                        with _lock:
                            _job["percent"] = min(99, got * 100 // found["size"])
            except urllib.error.HTTPError as exc:
                if exc.code < 500 and exc.code != 429:
                    raise UpdateError(f"GitHub не отдал файл (ошибка {exc.code}).") from exc
            except (urllib.error.URLError, ConnectionError, TimeoutError, http.client.HTTPException) as exc:
                logging.info("загрузка обновления прервалась: %s", type(exc).__name__)
            failed = 0 if got > before else failed + 1
            if failed >= TRIES:
                raise UpdateError("Загрузка не идёт. Проверьте интернет и повторите.")
            if got < found["size"] and _stop.wait(2 * failed):
                raise UpdateError("")
    if not _matches(part, found):
        part.unlink(missing_ok=True)
        raise UpdateError("Файл не совпал с выпуском на GitHub. Он удалён, повторите позже.")
    part.replace(target)


def clean() -> None:
    """Убрать прежние установщики. Работающий ещё занят — уберём в другой раз."""
    for path in [*FOLDER.glob("ItogoSetup-*.exe"), FOLDER / "download.part"]:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass


def busy(state) -> str:
    """Чем программа занята: в это время её не закрываем."""
    if state._recorder_status().get("state") in ("recording", "paused") or state._recording():
        return "Идёт запись. Обновите, когда она закончится."
    if state.live is not None and not state.live.stopped.is_set():
        return "Идёт живой перевод. Обновите, когда закончите."
    if state.dictation is not None and state.dictation.status()["phase"] != "idle":
        return "Идёт диктовка. Повторите через пару секунд."
    if any(x["state"] in ("ready", "processing") for x in state._intake()) or state._ai_status()["working"]:
        return "Встреча ещё обрабатывается. Обновите через пару минут."
    return ""


def install(state, run=subprocess.Popen) -> None:
    """Запустить установщик и выйти. Он дождётся выхода, поставит версию и откроет Itogo снова."""
    if state.on_quit is None:
        raise UpdateError("Программа ещё запускается. Повторите через минуту.")
    if reason := busy(state):
        raise UpdateError(reason)
    with _lock:                              # второе нажатие второго установщика не запустит
        if _job["state"] != "ready" or not newer() or not installable():
            raise UpdateError("Сначала скачайте новую версию.")
        _job.update(state="installing", error="")
        found = dict(_found)
    if not _matches(_path(found), found):
        _back("idle")
        raise UpdateError("Скачанный файл повреждён. Скачайте ещё раз.")
    # ответ окну успеет уйти раньше, чем программа закроется
    threading.Timer(0.7, _leave, (state, _path(found), run)).start()


def _back(to: str, error: str = "") -> None:
    with _lock:
        _job.update(state=to, percent=100 if to == "ready" else 0, error=error)


def _leave(state, path: Path, run) -> None:
    """Созвон мог начаться в последнюю секунду, поэтому занятость смотрим ещё раз."""
    try:
        if reason := busy(state):
            return _back("ready", reason)
        run([str(path), "/UPDATE", f"/D={ROOT}"], cwd=str(FOLDER), close_fds=True)
    except Exception:
        logging.exception("запуск обновления")
        return _back("ready", "Windows не дала запустить установщик. Скачайте его со страницы на GitHub.")
    state.on_quit()


def watch(state, stop: threading.Event) -> None:
    """Раз в сутки, тихо. В приватном режиме и при выключенной настройке в сеть не ходим."""
    clean()
    wait = FIRST
    while not stop.wait(wait):
        wait = RETRY
        if not getattr(state.cfg, "check_updates", True) or enabled(state.cfg):
            continue
        try:
            check(state.cfg)
            wait = EVERY
        except UpdateError:
            pass
        except Exception:
            logging.exception("проверка обновлений")
