import http.server
import io
import json
import urllib.error
import urllib.request
from threading import Thread

import pytest

from transcriber import keys
from transcriber.ai.enhance import make_chat
from transcriber.cloud import open_cloud, validate_proxy
from transcriber.config import Config
from transcriber.stt.router import transcribe_segments


@pytest.mark.parametrize("value", [
    "https://proxy:8080", "http://proxy", "http://proxy:0",
    "http://proxy:65536", "http://user:password@proxy:8080",
    "http://proxy:8080/", "http://proxy:8080?", "http://proxy:8080#",
    "http://pro\nxy:8080", "http://proxy%2eexample:8080",
])
def test_invalid_proxy(value):
    with pytest.raises(ValueError):
        validate_proxy(value)


def test_proxy_validation_accepts_empty_hostname_and_ipv6():
    assert validate_proxy(" ") == ""
    assert validate_proxy(" http://proxy.example:3128 ") == "http://proxy.example:3128"
    assert validate_proxy("http://[::1]:3128") == "http://[::1]:3128"


def test_empty_proxy_uses_default_opener(monkeypatch):
    req = urllib.request.Request("https://example.test")

    def default_opener(request, *, timeout):
        assert request is req
        assert timeout == 15
        return "response"

    monkeypatch.setattr(urllib.request, "urlopen", default_opener)
    assert open_cloud(req, timeout=15) == "response"


def test_proxy_routes_keys_stt_and_llm(tmp_path, monkeypatch):
    seen = []

    def https_open(self, request):
        origin = request._tunnel_host
        assert request.host == "proxy.example:3128"
        assert request.type == "https"
        assert request.get_header("User-agent").startswith("AgentTranscribator/")
        assert request.has_header("Authorization")
        seen.append((origin, request.selector.split("?")[0]))
        if request.selector.startswith("/v1/listen?"):
            return io.BytesIO(b'{"results":{"channels":[{"alternatives":[{}]}]}}')
        if request.selector.endswith("/audio/transcriptions"):
            return io.BytesIO(b'{"text":"test"}')
        if request.selector.endswith("/chat/completions"):
            return io.BytesIO(json.dumps({
                "choices": [{"message": {"content": '{"ok": true}'}}]
            }).encode())
        return io.BytesIO()

    # Return test responses at the HTTPS handler and bypass HTTP status processing.
    monkeypatch.setattr(urllib.request.HTTPSHandler, "https_open", https_open)
    monkeypatch.setattr(urllib.request.HTTPErrorProcessor, "https_response",
                        lambda _, request, response: response)
    monkeypatch.setenv("NO_PROXY", "*")
    cfg = Config(groq_api_key="test-key", deepgram_api_key="test-key",
                 cloud_proxy="http://proxy.example:3128")
    for service in keys.SERVICES:
        assert keys.check(service, "test-key", cfg=cfg)

    path = tmp_path / "test.wav"
    path.write_bytes(b"audio")
    assert transcribe_segments(path, cfg)[1] == "deepgram"
    cfg.deepgram_api_key = ""
    assert transcribe_segments(path, cfg)[1] == "groq"
    assert make_chat(cfg)([]) == {"ok": True}
    assert seen == [
        ("api.deepgram.com", "/v1/auth/token"),
        ("api.groq.com", "/openai/v1/models"),
        ("huggingface.co", "/api/whoami-v2"),
        ("api.deepgram.com", "/v1/listen"),
        ("api.groq.com", "/openai/v1/audio/transcriptions"),
        ("api.groq.com", "/openai/v1/chat/completions"),
    ]


def test_key_proxy_error_never_uses_default_opener(monkeypatch):
    seen = []

    def direct(*args, **kwargs):
        pytest.fail("A failed configured proxy must not be bypassed")

    class RejectingProxy(http.server.BaseHTTPRequestHandler):
        def do_CONNECT(self):
            seen.append((self.path, self.headers.get("Authorization")))
            self.send_response(403)
            self.end_headers()

    with http.server.HTTPServer(("127.0.0.1", 0), RejectingProxy) as proxy:
        thread = Thread(target=proxy.serve_forever)
        thread.start()
        try:
            monkeypatch.setattr(urllib.request, "urlopen", direct)
            cfg = Config(cloud_proxy=f"http://127.0.0.1:{proxy.server_port}")
            assert keys.check("groq_api_key", "test-key", cfg=cfg) is False
        finally:
            proxy.shutdown()
            thread.join()
    assert seen == [("api.groq.com:443", None)]


@pytest.mark.parametrize("status", [400, 401, 403])
def test_key_rejection_from_service_after_proxy(monkeypatch, status):
    def rejected(self, request):
        assert request.host == "proxy.example:3128"
        raise urllib.error.HTTPError(request.full_url, status, "", {}, None)

    monkeypatch.setattr(urllib.request.HTTPSHandler, "https_open", rejected)
    cfg = Config(cloud_proxy="http://proxy.example:3128")
    with pytest.raises(keys.KeyRejected, match=str(status)):
        keys.check("groq_api_key", "test-key", cfg=cfg)


def test_proxy_redirect_stays_on_supported_protocols(monkeypatch):
    class Redirect(io.BytesIO):
        code = 302
        msg = "Found"
        headers = {"location": "ftp://example.test/keys"}

        def info(self):
            return self.headers

    def ftp_open(*args, **kwargs):
        pytest.fail("A redirect must not bypass the configured proxy")

    monkeypatch.setattr(urllib.request.HTTPSHandler, "https_open",
                        lambda _, request: Redirect())
    monkeypatch.setattr(urllib.request.FTPHandler, "ftp_open", ftp_open)
    cfg = Config(cloud_proxy="http://proxy.example:3128")
    assert keys.check("groq_api_key", "test-key", cfg=cfg) is False


def test_settings_upgrade(tmp_path):
    from types import SimpleNamespace
    from transcriber import settings
    from transcriber.config import load_config, save_config
    path = tmp_path / "config.json"
    old = dict(groq_api_key="fake-one", deepgram_api_key="fake-two", hf_token="fake-three",
               keyterms=["Лаборатория"], always_on={"output_dir": str(tmp_path)})
    path.write_text(json.dumps(old), encoding="utf-8")
    state = SimpleNamespace(cfg=load_config(path), recorder=None)
    def apply(value):
        return settings.apply(state, {"cloud_proxy": value}, save_fn=lambda cfg: save_config(cfg, path),
                              autostart_fn=lambda: False)
    with pytest.raises(settings.SettingsError):
        apply("http://user:password@proxy:80")
    assert state.cfg.cloud_proxy == ""
    assert apply(" http://proxy.local:18080 ")["cloud_proxy"] == "http://proxy.local:18080"
    assert load_config(path).cloud_proxy == "http://proxy.local:18080"
    apply("")
    cfg = load_config(path)
    assert cfg.cloud_proxy == ""
    for key in ("groq_api_key", "deepgram_api_key", "hf_token", "keyterms"):
        assert getattr(cfg, key) == old[key]


def test_cloud_queue_status():
    from unittest.mock import Mock
    from transcriber.worker import _defer
    from transcriber.stt.groq_client import GroqUnavailable
    session = Mock()
    _defer(session, {}, GroqUnavailable("нет связи: timeout"))
    assert "Нет связи с облаком" in session.update_meta.call_args.kwargs["error"]
