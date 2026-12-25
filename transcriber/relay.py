"""Дорога к Groq и Deepgram через посредника (tools/relay), если свои закрыты.

Программа поднимает у себя на 127.0.0.1 маленький прокси. Он оборачивает каждое
соединение в TLS до посредника и называет код доступа. Сертификат посредника
сверяется по отпечатку из кода. Внутри остаётся сквозной TLS до самого сервиса.
"""
from __future__ import annotations

import asyncio
import base64
import binascii
import hashlib
import hmac
import json
import logging
import re
import ssl
import threading
import urllib.request
from typing import NamedTuple
from urllib.parse import urlsplit

HOSTS = {"api.groq.com:443", "api.deepgram.com:443"}
DIAL_SEC, IDLE_SEC, TAIL_SEC = 15, 900, 3
# Место для общего кода; пусто — нужен личный. Общий узнает любой, кто открыл этот файл, поэтому сервер сам ограничивает места и трафик.
# Ключей и разговоров он не открывает. Сменить: relay.py revoke all, relay.py add all АДРЕС.
PUBLIC_CODE = ""
NOWHERE = "http://127.0.0.1:1"     # код испорчен: лучше ошибка связи, чем запрос мимо посредника


class Access(NamedTuple):
    host: str
    port: int
    token: str
    print: str


def parse(code: str) -> Access:
    """Код доступа → адрес, код и отпечаток. ValueError — строка не та."""
    bad = ValueError("Это не код доступа Itogo. Скопируйте его целиком, он начинается с itogo-")
    code = "".join(code.split()) if isinstance(code, str) else ""
    if not code.startswith("itogo-"):
        raise bad
    body = code.removeprefix("itogo-")
    try:
        host, port, token, mark = json.loads(base64.b64decode(body + "=" * (-len(body) % 4), b"-_", validate=True))
        good = (re.fullmatch(r"[A-Za-z0-9.-]{1,253}", host) and type(port) is int and 0 < port < 65536
                and re.fullmatch(r"[\w-]{16,128}", token, re.A) and re.fullmatch(r"[0-9a-f]{64}", mark))
    except (ValueError, TypeError, binascii.Error):
        raise bad from None
    if not good:
        raise bad
    return Access(host, port, token, mark)


def code_of(cfg) -> str:
    """Личный код, если его вставили, иначе общий."""
    return getattr(cfg, "relay_code", "") or PUBLIC_CODE


def _upstream(cfg) -> str:
    """Прокси самой организации, если без него наружу не выйти."""
    value = getattr(cfg, "cloud_proxy", "") or urllib.request.getproxies().get("https", "")
    url = urlsplit(value if "://" in value else f"http://{value}") if value else None
    return f"{url.hostname}:{url.port}" if url and url.scheme == "http" and url.hostname and url.port else ""


async def _connect_line(reader, writer, target: str, extra: str = "") -> str:
    writer.write(f"CONNECT {target} HTTP/1.1\r\nHost: {target}\r\n{extra}\r\n".encode())
    await writer.drain()
    head = await reader.readuntil(b"\r\n\r\n")
    m = re.match(rb"HTTP/1\.[01] (\d{3})", head)
    return m[1].decode() if m else "502"


async def pump(a, b, idle: float = IDLE_SEC) -> None:
    """Байты в обе стороны. a — программа, b — посредник."""
    loop = asyncio.get_running_loop()
    seen = [loop.time()]

    async def one(reader, writer):
        while data := await reader.read(65536):
            seen[0] = loop.time()
            writer.write(data)
            await writer.drain()

    async def watch():
        while (left := seen[0] + idle - loop.time()) > 0:
            await asyncio.sleep(left)
    tasks = [asyncio.create_task(x) for x in (one(a[0], b[1]), one(b[0], a[1]), watch())]
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        if tasks[0].done() and not tasks[0].exception():      # спросили и замолчали: ответ ещё может идти
            await asyncio.wait(tasks[1:], timeout=TAIL_SEC, return_when=asyncio.FIRST_COMPLETED)
        await asyncio.wait_for(asyncio.gather(a[1].drain(), b[1].drain(), return_exceptions=True), 10)
    except asyncio.TimeoutError:
        pass
    finally:
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


class Bridge:
    """Местный прокси на случайном порту. Живёт в своём потоке до смены настроек."""

    def __init__(self, access: Access, upstream: str = ""):
        self.access, self.upstream = access, upstream
        self.loop = asyncio.new_event_loop()
        self.server = self.loop.run_until_complete(
            asyncio.start_server(self._client, "127.0.0.1", 0))
        self.port = self.server.sockets[0].getsockname()[1]
        self.active, self.closed = 0, False
        self.thread = threading.Thread(target=self._run, daemon=True, name="relay")
        self.thread.start()

    def _run(self) -> None:
        self.loop.run_forever()
        self.loop.close()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def close(self) -> None:
        """Новых не принимать; начатые запросы доработают."""
        def stop():
            self.closed = True
            self.server.close()
            if not self.active:
                self.loop.call_later(.1, self.loop.stop)
        self.loop.call_soon_threadsafe(stop)

    async def _dial(self):
        there = self.access
        if self.upstream:
            host, port = self.upstream.rsplit(":", 1)
            reader, writer = await asyncio.open_connection(host, int(port))
        else:
            reader, writer = await asyncio.open_connection(there.host, there.port)
        try:
            if self.upstream and await _connect_line(reader, writer, f"{there.host}:{there.port}") != "200":
                raise ConnectionError
            tls = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            tls.check_hostname, tls.verify_mode = False, ssl.CERT_NONE   # вместо этого — отпечаток
            await writer.start_tls(tls)
            cert = writer.get_extra_info("ssl_object").getpeercert(True) or b""
            if not hmac.compare_digest(hashlib.sha256(cert).hexdigest(), there.print):
                logging.warning("посредник: чужой сертификат, соединение разорвано")
                raise ConnectionError            # код доступа ещё не назван
            return reader, writer
        except BaseException:
            writer.close()
            raise

    async def _client(self, reader, writer) -> None:
        there = None
        self.active += 1
        try:
            head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), DIAL_SEC)
            m = re.match(rb"CONNECT (\S+) HTTP/1\.[01]\r\n", head)
            target = m[1].decode("latin-1").lower() if m else ""
            if target not in HOSTS:
                status = "403"
            else:
                try:
                    there = await asyncio.wait_for(self._dial(), DIAL_SEC)
                    status = await asyncio.wait_for(_connect_line(
                        *there, target, f"Proxy-Authorization: Bearer {self.access.token}\r\n"), DIAL_SEC)
                except (OSError, asyncio.TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError) as exc:
                    logging.warning("посредник не ответил: %s", type(exc).__name__)
                    status = "502"
            writer.write(f"HTTP/1.1 {status} Relay\r\n\r\n".encode())
            await writer.drain()
            if status == "200":
                await pump((reader, writer), there)
        except (OSError, asyncio.TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            pass
        finally:
            if there:
                there[1].close()
            writer.close()
            self.active -= 1
            if self.closed and not self.active:
                self.loop.call_later(.1, self.loop.stop)      # дать сокетам закрыться


_lock = threading.Lock()
_bridges: dict[tuple, Bridge] = {}       # (доступ, прокси организации) → мост


def _key(cfg) -> tuple | None:
    try:
        return parse(code_of(cfg)), _upstream(cfg)
    except ValueError:
        return None


def route(cfg) -> str:
    """Через какой прокси идти к Groq и Deepgram. Пустая строка — напрямую."""
    if not getattr(cfg, "use_relay", False):
        return getattr(cfg, "cloud_proxy", "")
    key = _key(cfg)
    if key is None:                      # код проверяется при вводе, сюда попадёт только испорченный файл настроек
        logging.warning("посредник: код доступа испорчен")
        return NOWHERE
    with _lock:
        if key not in _bridges:
            _bridges[key] = Bridge(*key)
        return _bridges[key].url


def tidy(cfg) -> None:
    """Настройки сменились: закрыть мосты, которые больше не нужны."""
    keep = _key(cfg) if getattr(cfg, "use_relay", False) else None
    with _lock:
        for key in [k for k in _bridges if k != keep]:
            _bridges.pop(key).close()
