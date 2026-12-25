"""Два языка. Источник — русский текст в коде, английский лежит рядом в locales/en.json.

Окна: из шаблона вынимаются русские куски между кавычками и тегами и заменяются целиком.
Сообщения программы: переводятся на выходе, по точному тексту или по образцу с {}.
Чего в словаре нет, остаётся по-русски: tests/test_i18n.py следит, чтобы такого не было.

Формат файлов встреч один на оба языка: заголовки «## Решения», подписи «Вы» и «Спикер 1».
По ним программа ищет и переименовывает, поэтому переводятся они только при показе.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

RU, EN = "ru", "en"
CYR = re.compile("[А-Яа-яЁё]")
RUN = re.compile(r"[^<>'\"`\n]*[А-Яа-яЁё][^<>'\"`\n]*")
_COMMENTS = (re.compile(r"/\*.*?\*/", re.S), re.compile(r"<!--.*?-->", re.S),
             re.compile(r"(?m)(^|(?<=[\s;{}]))//[^\n]*$"))
LABELS = {"Вы": "You", "Кратко": "Summary", "Решения": "Decisions", "Задачи": "Tasks", "Разговор": "Conversation",
          "Участники": "Participants", "Собеседник": "Other side", "Телемост": "Yandex Telemost",
          "Битрикс24": "Bitrix24", "Контур.Толк": "Kontur.Talk"}
# здесь внутри {} стоит другое сообщение программы; в остальных — слова человека, их не трогаем
NESTED = {"{} Удалите её и скачайте снова.", "Ключа нет. Он нужен, чтобы {}.", "ИИ обработал часть записи. Повторю через {}.", "по {}"}
_language = RU


def windows_language() -> str:
    """Русский — для русской Windows и соседей, где им обычно пользуются. Остальным английский."""
    try:
        import ctypes

        return RU if ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF in (0x19, 0x22, 0x23, 0x3F, 0x40) else EN
    except (AttributeError, OSError):
        return RU


def use(language: str) -> None:
    global _language
    _language = EN if language == EN else RU


def language() -> str:
    return _language


@lru_cache(1)
def words() -> dict:
    return json.loads((Path(__file__).parent / "locales" / "en.json").read_text(encoding="utf-8"))


# --- окна ---
def without_comments(text: str) -> str:
    for c in _COMMENTS:
        text = c.sub(lambda m: "" if CYR.search(m[0]) else m[0], text)
    return text


def fragments(text: str) -> list[str]:
    return list(dict.fromkeys(m[0].strip() for m in RUN.finditer(without_comments(text))))


def english_page(text: str) -> str:
    """Исходник страницы, где русские куски заменены английскими. Данных встреч в нём нет."""
    table = words()["ui"]

    def swap(m):
        key = m[0].strip()
        return m[0].replace(key, table.get(key, key), 1)
    return RUN.sub(swap, without_comments(text)).replace("ru-RU", "en-GB").replace('lang="ru"', 'lang="en"')


# --- сообщения ---
@lru_cache(1)
def _patterns() -> list:
    out = []
    for key, value in words()["app"].items():
        if "{}" in key:
            parts = [re.escape(p) for p in key.split("{}")]
            out.append((key, re.compile("(.*?)".join(parts), re.S), value))
    return sorted(out, key=lambda x: -len(x[0]))


def tr(text):
    """Сообщение программы на её языке. Чужой текст сюда не передавать."""
    if _language != EN or not isinstance(text, str) or not CYR.search(text):
        return text
    return _tr(text)


@lru_cache(2000)
def _tr(text: str) -> str:
    table = words()["app"]
    if text in table:
        return table[text]
    if text in LABELS:
        return LABELS[text]
    for key, pattern, value in _patterns():
        if m := pattern.fullmatch(text):
            args = [tr(g) if key in NESTED else g for g in m.groups()]
            # {} по порядку, {2} — если в английском порядок другой
            i = iter(args)
            return re.sub(r"\{(\d?)\}", lambda x: args[int(x[1]) - 1] if x[1] else next(i), value)
    pieces = re.split(r"(?<=[.!?])(\s+)", text)
    return "".join(tr(p) for p in pieces) if len(pieces) > 1 else text


def deep(value, only: tuple = ()):
    """То же для ответа окну. only — переводить лишь эти поля, если рядом лежат данные человека."""
    if isinstance(value, dict):
        return {k: tr(v) if isinstance(v, str) and (not only or k in only) else
                deep(v, only) if isinstance(v, (dict, list)) else v for k, v in value.items()}
    if isinstance(value, list):
        return [tr(v) if isinstance(v, str) and not only else deep(v, only) for v in value]
    return value


# --- подписи внутри встречи: в файле русские, на экране и в Word — на языке программы ---
def label(text: str) -> str:
    if _language != EN:
        return text
    if text in LABELS:
        return LABELS[text]
    text = re.sub(r"^(\*\*)?Вы(\*\*)? — ", r"\1You\2 — ", text)      # исполнитель в начале задачи
    return re.sub(r"\bСпикер (\d+)", r"Speaker \1", text).replace("(до: ", "(due: ")


def answer_in(prompt: str) -> str:
    """Дополнение к запросу ИИ: на каком языке отвечать."""
    return prompt if _language != EN else prompt.replace("по-русски", "по-английски").replace("на русском языке", "") + (
        "\n\nIMPORTANT: write every text value of the answer in English, whatever language the conversation is in. "
        "Start each item with a capital letter. Keep the JSON keys. Speaker names and labels such as «Вы» and «Спикер 4» stay exactly as written.")


def cleaning(prompt: str) -> str:
    """Чистка английской речи: русская подсказка про «ну» и «вот» её не касается."""
    return prompt if _language != EN else prompt + (
        "\n\nTurns in English must be cleaned by the same rules: remove fillers (um, uh, you know, like, I mean), repetitions "
        "and false starts, fix punctuation. Do not translate, do not change meaning, numbers or names.")
