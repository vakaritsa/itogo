"""Перевод английского на русский на этом компьютере: без интернета и лимитов.

Модель Argos Translate (данные OPUS) весит 187 МБ и в установщик не входит:
владелец скачивает её кнопкой. Адрес и отпечаток файла записаны здесь, поэтому
подменённый или недокачанный файл не установится.
"""
from __future__ import annotations

import hashlib
import os
import re
import tempfile
import threading
import urllib.request
import zipfile
from pathlib import Path

from .config import PROFILE
from .atomic import move
from .cloud import open_cloud

URL = "https://argos-net.com/v1/translate-en_ru-1_9.argosmodel"
SIZE = 195_746_693
SHA256 = "591d743ae103752b88ffc38785c50421320f4eff93c8967e0d3d2e14d4e27811"
FOLDER = PROFILE.parent / "models" / "en_ru"
FILES = ("sentencepiece.model", "model.bin", "config.json", "shared_vocabulary.json")
MAX_CHARS = 600                  # длиннее модель начинает терять хвост

_lock = threading.Lock()
_engine = None
_job = {"state": "idle", "percent": 0, "error": ""}      # idle | loading | failed


class ModelError(RuntimeError):
    pass


def installed(folder: Path | None = None) -> bool:
    folder = folder or FOLDER
    return all((folder / name).is_file() for name in FILES)


def status() -> dict:
    return {**_job, "installed": installed(), "megabytes": round(SIZE / 2 ** 20)}


def _unpack(source, folder: Path) -> None:
    """Берём четыре известных файла по имени. Остальное содержимое не трогаем."""
    folder.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(source) as z, tempfile.TemporaryDirectory(dir=folder.parent) as temp:
        names = {n.rsplit("/", 1)[-1]: n for n in z.namelist() if n.rsplit("/", 1)[-1] in FILES}
        if set(names) != set(FILES):
            raise ModelError("В файле модели не хватает частей")
        stage = Path(temp) / "ready"
        stage.mkdir()
        for name, inside in names.items():
            with z.open(inside) as src, open(stage / name, "wb") as dst:
                while chunk := src.read(2 ** 20):
                    dst.write(chunk)
        if folder.exists():
            move(folder, Path(temp) / "old", 20)
        move(stage, folder, 20)


def install(package: Path, folder: Path | None = None, sha256: str = SHA256) -> None:
    """Проверить скачанный файл и положить модель на место."""
    digest = hashlib.sha256()
    with open(package, "rb") as f:
        while chunk := f.read(2 ** 20):
            digest.update(chunk)
        if digest.hexdigest() != sha256:
            raise ModelError("Файл модели повреждён или подменён")
        f.seek(0)                        # тот же открытый файл, а не новый с тем же именем
        _unpack(f, folder or FOLDER)


def _download(cfg, opener) -> None:
    global _job
    try:
        FOLDER.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=FOLDER.parent) as temp:
            package = Path(temp) / "model.zip"
            request = urllib.request.Request(URL, headers={"User-Agent": "Itogo"})
            got = 0
            with opener(request, timeout=30, cloud_proxy=cfg.cloud_proxy) as r, open(package, "wb") as f:
                while chunk := r.read(2 ** 18):
                    got += len(chunk)
                    if got > SIZE:
                        raise ModelError("Файл модели повреждён или подменён")
                    f.write(chunk)
                    _job = {"state": "loading", "percent": got * 100 // SIZE, "error": ""}
            install(package)
        _job = {"state": "idle", "percent": 100, "error": ""}
    except ModelError as exc:
        _job = {"state": "failed", "percent": 0, "error": str(exc)}
    except Exception as exc:
        _job = {"state": "failed", "percent": 0,
                "error": f"Не удалось скачать модель ({type(exc).__name__}). Проверьте связь и место на диске."}


def download(cfg, opener=open_cloud) -> None:
    """Скачать в фоне. Зовётся только по кнопке владельца."""
    global _job
    with _lock:
        if _job["state"] == "loading" or installed():
            return
        _job = {"state": "loading", "percent": 0, "error": ""}
    threading.Thread(target=_download, args=(cfg, opener), daemon=True, name="mt-download").start()


class _Engine:
    def __init__(self, folder: Path):
        import ctranslate2
        import sentencepiece

        # читаем сами: по пути с кириллицей («C:\\Users\\Иван») sentencepiece файл не находит
        self.pieces = sentencepiece.SentencePieceProcessor(
            model_proto=(folder / "sentencepiece.model").read_bytes())
        self.model = ctranslate2.Translator(str(folder), device="cpu", compute_type="int8",
                                            inter_threads=1, intra_threads=min(4, os.cpu_count() or 1))

    def __call__(self, texts: list[str]) -> list[str]:
        got = self.model.translate_batch([self.pieces.encode(t, out_type=str) for t in texts],
                                         beam_size=4, replace_unknowns=True, max_decoding_length=300,
                                         repetition_penalty=1.1)
        return [self.pieces.decode(r.hypotheses[0]).strip() for r in got]


def engine():
    """Модель держим в памяти: загрузка занимает секунды, перевод — доли секунды."""
    global _engine
    with _lock:
        if _engine is None:
            _engine = _Engine(FOLDER)
        return _engine


def release() -> None:
    """Освободить память, когда окно перевода закрыто."""
    global _engine
    with _lock:
        _engine = None


def sentences(text: str) -> list[str]:
    """Модель обучена на отдельных предложениях."""
    out: list[str] = []
    for part in re.split(r"(?<=[.!?])\s+(?=[A-Z\"'(])", text.strip()):
        while len(part) > MAX_CHARS:
            cut = part.rfind(" ", 0, MAX_CHARS)
            cut = cut if cut > 0 else MAX_CHARS
            out.append(part[:cut])
            part = part[cut:].strip()
        if part:
            out.append(part)
    return out


def parse_terms(text: str) -> list[tuple[str, str]]:
    """Строки «ESP = УЭЦН» из настроек, длинные раньше коротких."""
    pairs = []
    for line in (text or "").splitlines():
        left, sep, right = line.partition("=")
        if sep and left.strip() and right.strip():
            pairs.append((left.strip(), right.strip()))
    return sorted(pairs, key=lambda p: -len(p[0]))


def with_terms(text: str, terms: list[tuple[str, str]]) -> str:
    """Свои переводы сокращений: ESP → УЭЦН.

    Меняем только то, что модель оставила латиницей. Русские слова, подставленные
    до перевода, она портит: «станции управления» становились «пенсами».
    """
    if not terms:
        return text
    known = {a.casefold(): b for a, b in terms}
    return re.sub(r"(?<!\w)(?:" + "|".join(re.escape(a) for a, _ in terms) + r")(?!\w)",
                  lambda m: known[m[0].casefold()], text, flags=re.I)


def translate(texts: list[str], terms: list[tuple[str, str]] = (), run=None) -> list[str]:
    run = run or engine()
    parts = [sentences(t) for t in texts]
    flat = [s for group in parts for s in group]
    ready = iter(run(flat) if flat else [])
    return [with_terms(" ".join(next(ready) for _ in group), list(terms)) for group in parts]


def is_english(text: str) -> bool:
    latin, cyrillic = len(re.findall(r"[A-Za-z]", text)), len(re.findall(r"[А-Яа-яЁё]", text))
    return latin > 2 * cyrillic and len(re.findall(r"[A-Za-z]{2,}", text)) > 1
