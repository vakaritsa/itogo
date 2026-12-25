#!/usr/bin/env python3
"""Посредник Itogo: пропускает соединения только к Groq и Deepgram.

Снаружи TLS, внутри обычный CONNECT с кодом доступа. Дальше идёт ещё одно, уже
сквозное TLS-соединение программы с сервисом: ключей, речи и текста посредник не
видит и ничего о них не записывает. Только стандартная библиотека.

  relay.py serve            работать (это делает systemd)
  relay.py add ИМЯ АДРЕС    выдать код доступа, печатается один раз
  relay.py revoke ИМЯ       отозвать
  relay.py list             кому выданы коды

Имя all — общий код, вшитый в программу. Его знает кто угодно, поэтому места и
трафик считаются для каждого адреса, а для личных кодов оставлен запас.
"""
from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import socket
import ssl
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

HOSTS = {"api.groq.com:443", "api.deepgram.com:443"}
HOME = Path(os.environ.get("ITOGO_RELAY_HOME", "/etc/itogo-relay"))
PORT = int(os.environ.get("ITOGO_RELAY_PORT", "443"))
HEAD_SEC, DIAL_SEC, IDLE_SEC = 10, 15, 900
PER_USER, TOTAL = 32, 200            # с верным кодом
PUBLIC = "all"
PUBLIC_IP, PUBLIC_ALL = 24, 120      # соединений по общему коду: с адреса и всего
DAY_IP, DAY_ALL = 3 << 30, 60 << 30  # байт в сутки по общему коду: на адрес и всего
WAIT_IP, WAITING = 12, 150           # ещё не назвали код: с одного адреса и всего


def digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class Users:
    """Имя → отпечаток кода. Самих кодов на сервере нет. Файл перечитывается сам."""

    def __init__(self, path: Path):
        self.path, self.stamp, self.data = path, None, {}

    def load(self) -> dict:
        try:
            stat = self.path.stat()
            if (stat.st_mtime_ns, stat.st_ino) != self.stamp:
                self.data = json.loads(self.path.read_text(encoding="utf-8"))
                self.stamp = (stat.st_mtime_ns, stat.st_ino)
        except FileNotFoundError:
            self.data, self.stamp = {}, None
        except (OSError, ValueError) as exc:     # прочитать не вышло: работаем по прежнему списку
            logging.warning("список кодов не прочитан: %s", type(exc).__name__)
        return self.data

    def who(self, token: str) -> str | None:
        got, found = digest(token), None
        for name, known in self.load().items():
            if hmac.compare_digest(got, known):
                found = name
        return found

    @contextlib.contextmanager
    def editing(self):
        """Правки по одной: одновременные add и revoke не вернут отозванный код."""
        import fcntl
        with open(self.path.with_suffix(".lock"), "w") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            self.stamp = None
            yield dict(self.load())

    def save(self, data: dict) -> None:
        fd, tmp = tempfile.mkstemp(dir=self.path.parent)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        owner = self.path.parent.stat()
        if hasattr(os, "chown"):
            os.chown(tmp, owner.st_uid, owner.st_gid)
        os.chmod(tmp, 0o640)
        os.replace(tmp, self.path)


async def pump(a, b, idle: float = IDLE_SEC, allow=lambda n: True) -> None:
    """Перекладывать байты в обе стороны, пока одна не закроется, обе не замолчат или не кончится лимит."""
    seen = [time.monotonic()]

    async def one(reader, writer):
        while data := await reader.read(65536):
            seen[0] = time.monotonic()
            if not allow(len(data)):
                return
            writer.write(data)
            await writer.drain()

    async def watch():
        while (left := seen[0] + idle - time.monotonic()) > 0:
            await asyncio.sleep(left)
    tasks = [asyncio.create_task(x) for x in (one(a[0], b[1]), one(b[0], a[1]), watch())]
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        await asyncio.wait_for(asyncio.gather(a[1].drain(), b[1].drain(), return_exceptions=True), 10)
    except asyncio.TimeoutError:
        pass
    finally:
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


class Relay:
    def __init__(self, users: Users, dial=None):
        self.users, self.dial = users, dial or self._dial
        self.busy: Counter = Counter()       # соединения с верным кодом, по именам
        self.waiting: Counter = Counter()    # ещё без кода, по адресам
        self.tasks: set = set()
        self.spent: Counter = Counter()      # байты общего кода за сутки, по адресам; только в памяти
        self.day = None

    def _left(self, ip: str) -> bool:
        """Остался ли у адреса и у всех вместе трафик на сегодня."""
        if self.day != (today := time.strftime("%Y%m%d", time.gmtime())):
            self.day, self.spent = today, Counter()
        return self.spent[ip] < DAY_IP and self.spent[PUBLIC] < DAY_ALL

    def _spend(self, ip: str, n: int) -> bool:
        if not self._left(ip):
            return False
        self.spent[ip] += n
        self.spent[PUBLIC] += n
        return True

    async def forget(self) -> None:
        """Адреса не живут дольше суток, даже если новых соединений нет."""
        while True:
            self._left("")
            await asyncio.sleep(600)

    def _room(self, name: str, ip: str) -> bool:
        if self.busy.total() >= TOTAL:
            return False
        if name != PUBLIC:
            return self.busy[name] < PER_USER
        everyone = sum(n for who, n in self.busy.items() if isinstance(who, tuple))
        return self.busy[name, ip] < PUBLIC_IP and everyone < PUBLIC_ALL and self._left(ip)

    @staticmethod
    async def _dial(target: str):
        host, port = target.rsplit(":", 1)
        # у Hetzner IPv6 до Deepgram не работает
        return await asyncio.open_connection(host, int(port), family=socket.AF_INET)

    async def listen(self, sock, tls) -> None:
        """Принимаем сами: лимит на адрес должен сработать до рукопожатия TLS."""
        loop = asyncio.get_running_loop()
        while True:
            try:
                conn, addr = await loop.sock_accept(sock)
            except OSError as exc:               # кончились дескрипторы: переждать, не падать
                logging.warning("приём соединений: %s", type(exc).__name__)
                await asyncio.sleep(.5)
                continue
            if self.waiting[addr[0]] >= WAIT_IP or self.waiting.total() >= WAITING:
                conn.close()
                continue
            self.waiting[addr[0]] += 1
            task = asyncio.create_task(self._greet(conn, addr[0], tls))
            self.tasks.add(task)
            task.add_done_callback(self.tasks.discard)

    async def _greet(self, conn, ip, tls) -> None:
        known = False

        def passed():
            nonlocal known
            if not known:
                known = True
                self.waiting[ip] -= 1
                if self.waiting[ip] <= 0:
                    del self.waiting[ip]
        try:
            loop = asyncio.get_running_loop()
            reader = asyncio.StreamReader(limit=65536)
            protocol = asyncio.StreamReaderProtocol(reader)
            transport, _ = await loop.connect_accepted_socket(
                lambda: protocol, conn, ssl=tls, ssl_handshake_timeout=HEAD_SEC)
            await self.client(reader, asyncio.StreamWriter(transport, protocol, reader, loop), passed, ip)
        except (OSError, asyncio.TimeoutError):
            conn.close()
        finally:
            passed()

    async def client(self, reader, writer, passed, ip: str) -> None:
        name = None
        try:
            head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), HEAD_SEC)
            lines = head.decode("latin-1").split("\r\n")
            m = re.fullmatch(r"CONNECT (\S+) HTTP/1\.[01]", lines[0])
            auth = next((x.split(":", 1)[1].strip() for x in lines[1:]
                         if x.lower().startswith("proxy-authorization:")), "")
            name = self.users.who(auth.removeprefix("Bearer ").strip())
            if name is None:
                await self._say(writer, "407 Proxy Authentication Required")
                return
            if not m or m[1].lower() not in HOSTS:
                await self._say(writer, "403 Forbidden")
                return
            passed()
            if not self._room(name, ip):
                await self._say(writer, "429 Too Many Requests")
                return
            common = name == PUBLIC
            slot = (name, ip) if common else name
            self.busy[slot] += 1
            try:
                await self._tunnel(m[1].lower(), reader, writer,
                                   (lambda n: self._spend(ip, n)) if common else (lambda n: True))
            finally:
                self.busy[slot] -= 1
                if self.busy[slot] <= 0:
                    del self.busy[slot]
        except (OSError, asyncio.IncompleteReadError, asyncio.LimitOverrunError, asyncio.TimeoutError):
            pass
        finally:
            writer.close()

    async def _tunnel(self, target, reader, writer, allow) -> None:
        try:
            there = await asyncio.wait_for(self.dial(target), DIAL_SEC)
        except (OSError, asyncio.TimeoutError):
            await self._say(writer, "502 Bad Gateway")
            return
        try:
            await self._say(writer, "200 Connection established")
            await pump((reader, writer), there, allow=allow)
        finally:
            there[1].close()

    @staticmethod
    async def _say(writer, status: str) -> None:
        writer.write(f"HTTP/1.1 {status}\r\n\r\n".encode())
        await writer.drain()


def server_tls(folder: Path) -> ssl.SSLContext:
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.minimum_version = ssl.TLSVersion.TLSv1_2
    tls.load_cert_chain(folder / "cert.pem", folder / "key.pem")
    return tls


def access_code(folder: Path, host: str, port: int, token: str) -> str:
    """Всё, что нужно программе, одной строкой: адрес, код и отпечаток сертификата."""
    cert = ssl.PEM_cert_to_DER_cert((folder / "cert.pem").read_text())
    body = json.dumps([host, port, token, hashlib.sha256(cert).hexdigest()], separators=(",", ":"))
    return "itogo-" + base64.urlsafe_b64encode(body.encode()).decode().rstrip("=")


async def serve() -> None:
    relay = Relay(Users(HOME / "users.json"))
    sock = socket.create_server(("0.0.0.0", PORT), backlog=256)
    sock.setblocking(False)
    logging.info("посредник слушает порт %s", PORT)
    cleaner = asyncio.create_task(relay.forget())
    try:
        await relay.listen(sock, server_tls(HOME))
    finally:
        cleaner.cancel()


def main(args: list[str]) -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    users = Users(HOME / "users.json")
    if args == ["serve"]:
        asyncio.run(serve())
    elif len(args) == 3 and args[0] == "add":
        token = secrets.token_urlsafe(24)
        with users.editing() as data:
            if args[1] in data:
                print("Такое имя уже есть. Сначала отзовите прежний код: revoke", args[1])
                return 1
            users.save({**data, args[1]: digest(token)})
        print(access_code(HOME, args[2], PORT, token))
    elif len(args) == 2 and args[0] == "revoke":
        with users.editing() as data:
            if data.pop(args[1], None) is None:
                print("Такого имени нет")
                return 1
            users.save(data)
        print("Отозван. Уже открытые соединения доработают")
    elif args == ["list"]:
        print("\n".join(sorted(users.load())) or "Кодов нет")
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
