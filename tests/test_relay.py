"""Посредник: настоящий сервер из tools/relay и настоящий мост, вместо Groq — эхо."""
import asyncio
import importlib.util
import shutil
import socket
import subprocess
import threading
import time
from pathlib import Path

import pytest

from transcriber import relay
from transcriber.config import Config, seed_access

spec = importlib.util.spec_from_file_location(
    "relay_server", Path(__file__).parent.parent / "tools" / "relay" / "relay.py")
server = importlib.util.module_from_spec(spec)
spec.loader.exec_module(server)
CODE = "itogo-" + __import__("base64").urlsafe_b64encode(
    b'["127.0.0.1",9,"0123456789abcdef0","' + b"a" * 64 + b'"]').decode().rstrip("=")


def certificate(folder):
    exe = shutil.which("openssl") or "C:/Program Files/Git/usr/bin/openssl.exe"
    if not Path(exe).exists():
        pytest.skip("нет openssl")
    subprocess.run([exe, "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes",
                    "-days", "2", "-subj", "//CN=relay" if "Git" in exe or "mingw" in exe else "/CN=relay",
                    "-keyout", str(folder / "key.pem"), "-out", str(folder / "cert.pem")],
                   check=True, capture_output=True)


@pytest.fixture
def running(tmp_path, monkeypatch):
    import ssl
    if "truststore" in ssl.SSLContext.__module__:     # pip_system_certs в среде разработки ломает TLS-серверы
        import _ssl
        ts = __import__(ssl.SSLContext.__module__, fromlist=["x"])
        monkeypatch.setattr(ssl, "SSLContext", ts._original_SSLContext)
        assert issubclass(ssl.SSLContext, _ssl._SSLContext)
    certificate(tmp_path)
    users = server.Users(tmp_path / "users.json")
    users.save({"Анна": server.digest("token-token-token-1")})
    loop, ready, box = asyncio.new_event_loop(), threading.Event(), {}

    async def echo(reader, writer):
        while data := await reader.read(65536):
            writer.write(data)
            await writer.drain()
        writer.close()

    async def up():
        target = await asyncio.start_server(echo, "127.0.0.1", 0)
        port = target.sockets[0].getsockname()[1]
        box["dialed"] = []

        async def dial(name):
            box["dialed"].append(name)
            return await asyncio.open_connection("127.0.0.1", port)
        box["relay"] = server.Relay(users, dial)
        front = socket.create_server(("127.0.0.1", 0))
        front.setblocking(False)
        box["port"] = front.getsockname()[1]
        box["task"] = asyncio.create_task(box["relay"].listen(front, server.server_tls(tmp_path)))
        ready.set()

    def run():
        loop.create_task(up())
        loop.run_forever()
    threading.Thread(target=run, daemon=True).start()
    assert ready.wait(5)
    box.update(users=users, folder=tmp_path,
               code=server.access_code(tmp_path, "127.0.0.1", box["port"], "token-token-token-1"))
    yield box
    loop.call_soon_threadsafe(loop.stop)


def through(url, target="api.groq.com:443"):
    s = socket.create_connection(("127.0.0.1", int(url.rsplit(":", 1)[1])), timeout=10)
    s.sendall(f"CONNECT {target} HTTP/1.1\r\nHost: {target}\r\n\r\n".encode())
    head = b""
    while b"\r\n\r\n" not in head:
        part = s.recv(4096)
        if not part:
            break
        head += part
    return s, head.split(b" ")[1].decode()


def test_bytes_go_both_ways_and_whole(running):
    b = relay.Bridge(relay.parse(running["code"]))
    s, status = through(b.url)
    assert status == "200" and running["dialed"] == ["api.groq.com:443"]
    data = bytes(range(256)) * 8000
    threading.Thread(target=s.sendall, args=(data,), daemon=True).start()
    got = bytearray()
    while len(got) < len(data):
        part = s.recv(65536)
        assert part, "оборвалось"
        got += part
    assert bytes(got) == data
    s.close()
    end = time.monotonic() + 5
    while running["relay"].tasks and time.monotonic() < end:
        time.sleep(.02)
    assert not running["relay"].tasks and not running["relay"].busy["Анна"] and not running["relay"].waiting
    b.close()


def test_only_our_services_even_with_a_code(running):
    b = relay.Bridge(relay.parse(running["code"]))
    assert through(b.url, "example.com:443")[1] == "403"          # не пускает сама программа
    relay_hosts, relay.HOSTS = relay.HOSTS, {"example.com:443"}
    try:
        assert through(b.url, "example.com:443")[1] == "403"      # и посредник, если программу подменили
    finally:
        relay.HOSTS = relay_hosts
    assert running["dialed"] == []


def test_revoked_code_stops_working(running):
    b = relay.Bridge(relay.parse(running["code"]))
    assert through(b.url)[1] == "200"
    running["users"].save({})
    assert through(b.url)[1] == "407"


def test_foreign_certificate_never_sees_the_token(running, monkeypatch):
    seen = []
    monkeypatch.setattr(running["users"], "who", lambda token: seen.append(token))
    wrong = relay.parse(running["code"])._replace(print="0" * 64)
    assert through(relay.Bridge(wrong).url)[1] == "502" and seen == []


def test_connection_limit_per_person(running, monkeypatch):
    monkeypatch.setattr(server, "PER_USER", 2)
    b = relay.Bridge(relay.parse(running["code"]))
    held = [through(b.url) for _ in range(2)]
    assert [x[1] for x in held] == ["200", "200"] and through(b.url)[1] == "429"


def test_goes_through_the_company_proxy_first(running):
    asked = []

    def company():
        s, _ = door.accept()
        head = b""
        while b"\r\n\r\n" not in head:
            part = s.recv(4096)
            assert part
            head += part
        asked.append(head.split(b" ")[1].decode())
        out = socket.create_connection(("127.0.0.1", running["port"]))
        s.sendall(b"HTTP/1.1 200 OK\r\n\r\n")

        def move(a, z):
            while data := a.recv(65536):
                z.sendall(data)
        threading.Thread(target=move, args=(out, s), daemon=True).start()
        move(s, out)
    door = socket.create_server(("127.0.0.1", 0))
    threading.Thread(target=company, daemon=True).start()
    b = relay.Bridge(relay.parse(running["code"]), f"127.0.0.1:{door.getsockname()[1]}")
    s, status = through(b.url)
    assert status == "200" and asked == [f"127.0.0.1:{running['port']}"]
    s.sendall(b"hello")
    assert s.recv(10) == b"hello"


@pytest.mark.parametrize("code", ["", None, "itogo-", "itogo-!!!", "itogo-W10", CODE[:-9], "x" + CODE])
def test_bad_codes(code):
    with pytest.raises(ValueError):
        relay.parse(code)


def test_code_survives_line_breaks_from_chat():
    assert relay.parse(f" {CODE[:20]}\n{CODE[20:]} ").port == 9


def test_route_and_settings(tmp_path, monkeypatch):
    monkeypatch.setattr(relay, "PUBLIC_CODE", "")
    from types import SimpleNamespace

    from transcriber import settings
    state = SimpleNamespace(cfg=Config(cloud_proxy="http://own:1"), recorder=None)
    save = {"save_fn": lambda c: None, "autostart_fn": lambda: False}
    with pytest.raises(settings.SettingsError):
        settings.apply(state, {"use_relay": True}, **save)
    with pytest.raises(settings.SettingsError):
        settings.apply(state, {"relay_code": "itogo-нет", "use_relay": True}, **save)
    assert relay.route(state.cfg) == "http://own:1"
    out = settings.apply(state, {"relay_code": CODE, "use_relay": True}, **save)
    assert out["relay_code"] is True and CODE not in str(out)
    first = relay.route(state.cfg)
    assert first.startswith("http://127.0.0.1:") and relay.route(state.cfg) == first
    settings.apply(state, {"use_relay": False}, **save)
    assert relay.route(state.cfg) == "http://own:1"
    settings.apply(state, {"use_relay": True}, **save)
    settings.apply(state, {"relay_code": ""}, **save)
    assert not state.cfg.use_relay


def test_code_from_the_colleague_installer_moves_to_profile(tmp_path):
    saved, file = [], tmp_path / "access.txt"
    assert not seed_access(Config(), file, saved.append).use_relay
    file.write_text("мусор", encoding="utf-8")
    assert not seed_access(Config(), file, saved.append).use_relay and not saved
    file.write_text(CODE + "\n", encoding="utf-8-sig")
    cfg = seed_access(Config(), file, saved.append)
    assert cfg.use_relay and cfg.relay_code == CODE and len(saved) == 1 and not file.exists()


def test_strangers_do_not_take_all_places(running):
    held = [socket.create_connection(("127.0.0.1", running["port"])) for _ in range(server.WAIT_IP)]
    end = time.monotonic() + 5
    while running["relay"].waiting.total() < server.WAIT_IP and time.monotonic() < end:
        time.sleep(.02)
    extra = socket.create_connection(("127.0.0.1", running["port"]), timeout=5)
    try:
        assert extra.recv(1) == b""                  # лишнего закрыли, не дожидаясь рукопожатия
    except ConnectionResetError:
        pass
    for s in held:
        s.close()
    end = time.monotonic() + 5
    while running["relay"].waiting and time.monotonic() < end:
        time.sleep(.02)
    assert through(relay.Bridge(relay.parse(running["code"])).url)[1] == "200"


def test_answer_after_client_finished_sending_is_not_lost(running):
    s, _ = through(relay.Bridge(relay.parse(running["code"])).url)
    s.sendall(b"x" * 300000)
    s.shutdown(socket.SHUT_WR)
    got = 0
    while part := s.recv(65536):
        got += len(part)
        if got == 300000:
            break
    assert got == 300000


def test_broken_code_never_goes_around_the_relay():
    assert relay.route(Config(use_relay=True, relay_code="itogo-x")) == relay.NOWHERE


def test_unused_bridge_is_closed_with_its_thread():
    cfg = Config(use_relay=True, relay_code=CODE)
    relay.route(cfg)
    bridge = relay._bridges[relay._key(cfg)]
    cfg.use_relay = False
    relay.tidy(cfg)
    bridge.thread.join(5)
    assert not bridge.thread.is_alive() and not relay._bridges


def test_hugging_face_key_is_checked_without_the_relay():
    from transcriber import keys
    asked = []
    original, keys.open_cloud = keys.open_cloud, lambda req, timeout, cloud_proxy: asked.append(cloud_proxy) or open(__file__)
    try:
        cfg = Config(use_relay=True, relay_code=CODE)
        keys.check("hf_token", "k", cfg=cfg)
        keys.check("groq_api_key", "k", cfg=cfg)
    finally:
        keys.open_cloud = original
    assert asked[0] == "" and asked[1].startswith("http://127.0.0.1:")


def test_tray_has_every_name_it_uses():
    import ast
    import builtins

    from transcriber import tray
    tree = ast.parse(Path(tray.__file__).read_text(encoding="utf-8"))
    made = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and not isinstance(n.ctx, ast.Load)}
    made |= {n.name for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.ClassDef, ast.ExceptHandler))}
    made |= {a.arg for n in ast.walk(tree) if isinstance(n, ast.arguments) for a in (
        *n.args, *n.kwonlyargs, *n.posonlyargs, *filter(None, (n.vararg, n.kwarg)))}
    made |= {(a.asname or a.name).split(".")[0] for n in ast.walk(tree)
             if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names}
    used = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)}
    assert used - made - set(dir(builtins)) - {"__file__"} == set()


def test_public_code_needs_no_typing(monkeypatch):
    from types import SimpleNamespace

    from transcriber import settings
    monkeypatch.setattr(relay, "PUBLIC_CODE", CODE)
    state = SimpleNamespace(cfg=Config(), recorder=None)
    out = settings.apply(state, {"use_relay": True}, save_fn=lambda c: None, autostart_fn=lambda: False)
    assert out["use_relay"] and out["relay_ready"] and not out["relay_code"] and CODE not in str(out)
    assert state.cfg.relay_code == "" and relay.route(state.cfg).startswith("http://127.0.0.1:")
    relay.tidy(Config())


def test_public_code_leaves_room_for_personal_ones(running, monkeypatch):
    monkeypatch.setattr(server, "PUBLIC_IP", 2)
    running["users"].save({**running["users"].load(), server.PUBLIC: server.digest("public-public-public")})
    common = relay.Bridge(relay.parse(server.access_code(running["folder"], "127.0.0.1", running["port"], "public-public-public")))
    held = [through(common.url) for _ in range(2)]
    assert [x[1] for x in held] == ["200", "200"] and through(common.url)[1] == "429"
    assert through(relay.Bridge(relay.parse(running["code"])).url)[1] == "200"


def test_public_traffic_ends_for_the_day_and_returns(running, monkeypatch):
    monkeypatch.setattr(server, "DAY_IP", 100_000)
    running["users"].save({server.PUBLIC: server.digest("public-public-public")})
    b = relay.Bridge(relay.parse(server.access_code(running["folder"], "127.0.0.1", running["port"], "public-public-public")))
    s, code = through(b.url)
    assert code == "200"
    got = 0
    try:
        s.sendall(b"x" * 400_000)
        while part := s.recv(65536):
            got += len(part)
    except OSError:
        pass
    assert got < 400_000 and through(b.url)[1] == "429"
    running["relay"].day = "вчера"
    assert through(b.url)[1] == "200"
