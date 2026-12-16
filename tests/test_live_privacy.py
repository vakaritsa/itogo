import io
import json
import sys
import urllib.error
from functools import partial
from types import ModuleType, SimpleNamespace

import pytest

from transcriber import diarize, keys, quota, transcribe, voices
from transcriber.ai import enhance, llm
from transcriber.config import Config
from transcriber.privacy import CloudBlocked
from transcriber.stt import deepgram_client, groq_client, router
from transcriber.transcribe import Segment


def _http_error(code, *, headers=None, detail=""):
    return urllib.error.HTTPError("https://example.test", code, "", headers or {},
                                  io.BytesIO(detail.encode()))


def _no_request(*args, **kwargs):
    pytest.fail("Запрос запрещён в приватном режиме")


def test_chat_created_before_private_mode_cannot_send(monkeypatch):
    cfg = Config(groq_api_key="llm-key")
    monkeypatch.setattr(llm, "chat_json", partial(llm.chat_json, opener=_no_request))
    chat = enhance.make_chat(cfg)

    cfg.always_on.privacy_mode = True

    with pytest.raises(CloudBlocked):
        chat([{"role": "user", "content": "Приватная расшифровка"}])


@pytest.mark.parametrize("quota_exhausted", [False, True])
def test_started_chat_checks_privacy_before_retry_and_next_model(monkeypatch, quota_exhausted):
    cfg = Config(groq_api_key="llm-key", ai_models=["first", "second"])
    calls = []

    def private():
        cfg.always_on.privacy_mode = True

    def opener(req, timeout):
        assert not cfg.always_on.privacy_mode
        calls.append(json.loads(req.data)["model"])
        if quota_exhausted:
            private()
            raise _http_error(429, detail="per day")
        raise _http_error(503)

    monkeypatch.setattr(llm, "chat_json",
                        partial(llm.chat_json, opener=opener, sleep=lambda _: private()))

    with pytest.raises(CloudBlocked):
        enhance.make_chat(cfg)([])

    assert calls == ["first"]


def test_groq_retry_switches_to_local_when_privacy_is_enabled(tmp_path, monkeypatch):
    path = tmp_path / "audio.ogg"
    path.write_bytes(b"audio")
    cfg = Config(groq_api_key="stt-key", offline_fallback=False)
    calls = []

    def opener(req, timeout):
        assert not cfg.always_on.privacy_mode
        calls.append(req)
        raise _http_error(429, headers={"retry-after": "5"})

    def sleep(_):
        cfg.always_on.privacy_mode = True

    monkeypatch.setattr(router, "transcribe_file",
                        partial(groq_client.transcribe_file, opener=opener, sleep=sleep))

    segments, engine = router.transcribe_segments(
        path, cfg, local_fn=lambda p, m: [Segment(0, 1, "Локальный текст")]
    )
    assert engine == "local"
    assert segments[0].text == "Локальный текст"
    assert len(calls) == 1


def test_deepgram_retry_cannot_send_or_fall_back_to_groq(tmp_path, monkeypatch):
    path = tmp_path / "audio.ogg"
    path.write_bytes(b"audio")
    cfg = Config(groq_api_key="stt-key", deepgram_api_key="deepgram-key")
    calls = []

    def opener(req, timeout):
        assert not cfg.always_on.privacy_mode
        calls.append(req)
        raise _http_error(503)

    def timer(_):
        cfg.always_on.privacy_mode = True

    monkeypatch.setattr(deepgram_client.urllib.request, "urlopen", opener)
    monkeypatch.setattr(deepgram_client, "time", SimpleNamespace(sleep=timer))

    result = router.transcribe_segments(path, cfg, groq_fn=_no_request,
                                        local_fn=lambda p, m: [])
    assert result == ([], "local")
    assert len(calls) == 1


def test_keys_saved_during_privacy_without_http_check():
    cfg = Config()
    cfg.always_on.privacy_mode = True

    result = keys.store(cfg, "groq_api_key", "test-key", _no_request, lambda _: None)

    assert cfg.groq_api_key == "test-key"
    assert result["checked"] is False
    assert keys.check("groq_api_key", "test-key", _no_request, cfg=cfg) is False


def test_private_whisper_requires_a_locally_available_tokenizer(tmp_path, monkeypatch):
    downloads, models = [], []
    package = ModuleType("faster_whisper")
    package.WhisperModel = lambda path, **kw: models.append((path, kw)) or object()
    utils = ModuleType("faster_whisper.utils")
    utils.download_model = lambda model, **kw: downloads.append((model, kw)) or str(tmp_path)
    monkeypatch.setitem(sys.modules, "faster_whisper", package)
    monkeypatch.setitem(sys.modules, "faster_whisper.utils", utils)
    monkeypatch.setattr(transcribe, "_MODEL_CACHE", {})
    cfg = Config()
    cfg.always_on.privacy_mode = True

    with pytest.raises(RuntimeError, match="локальном кэше"):
        transcribe._get_model(cfg)
    assert models == []

    (tmp_path / "tokenizer.json").write_text("{}", encoding="utf-8")
    assert transcribe._get_model(cfg) is transcribe._get_model(cfg)
    assert downloads == [(cfg.model_size, {"local_files_only": True})] * 2
    assert models[0][0] == str(tmp_path)
    assert models[0][1]["local_files_only"] is True


def test_private_pyannote_replaces_model_ids_with_cached_files(tmp_path, monkeypatch):
    pytest.importorskip("yaml")
    cfg_file = tmp_path / "source.yaml"
    cfg_file.write_text("pipeline:\n  params:\n    segmentation: a\n    embedding: b\n",
                        encoding="utf-8")
    calls = []
    hub = ModuleType("huggingface_hub")

    def download(repo, file, **kw):
        calls.append((repo, file, kw))
        return str(cfg_file if file == "config.yaml" else tmp_path / f"{repo}.bin")

    hub.hf_hub_download = download
    monkeypatch.setitem(sys.modules, "huggingface_hub", hub)

    path = diarize._cached_pipeline(tmp_path / "local.yaml",
                                    {"checkpoint": "plda-model", "subfolder": "plda"})

    assert len(calls) == 5
    assert all(kw["local_files_only"] and kw["token"] is False for _, _, kw in calls)
    assert [(repo, file) for repo, file, _ in calls[-2:]] == [
        ("plda-model", "xvec_transform.npz"), ("plda-model", "plda.npz")]
    assert "a.bin" in path.read_text(encoding="utf-8")
    assert "b.bin" in path.read_text(encoding="utf-8")


def test_explicit_voice_session_with_suffix_has_no_date_fallback(tmp_path):
    original = "2026-12-07_10-07-18"
    suffixed = f"{original}_2"
    (tmp_path / original).mkdir()
    (tmp_path / suffixed).mkdir()

    def transcript(name):
        return f"---\ndate: 2026-12-07 10:07\nsession: {name}\n---\n"

    assert voices.session_dir(tmp_path, transcript(suffixed)) == tmp_path / suffixed
    (tmp_path / suffixed / "meta.json").write_text('{"queue_id": "present"}', encoding="utf-8")
    current = transcript(suffixed).replace("\n---", "\nqueue_id: present\n---")
    assert voices.session_dir(tmp_path, current) == tmp_path / suffixed
    assert voices.session_dir(tmp_path, current.replace("present", "old")) is None
    assert voices.session_dir(tmp_path, transcript(f"{original}_3")) is None
    (tmp_path / suffixed / "meta.json").unlink()
    (tmp_path / suffixed).rmdir()
    assert voices.session_dir(tmp_path, transcript("../wrong")) is None


class _Response(io.BytesIO):
    def __init__(self, body, headers):
        super().__init__(json.dumps(body).encode())
        self.headers = headers


def test_quota_comes_from_provider_headers_and_current_key(tmp_path, monkeypatch):
    cfg = Config(groq_api_key="groq-current", deepgram_api_key="dg-current")
    monkeypatch.setattr(quota, "_observations", {})
    assert quota.snapshot(cfg) == []

    def llm_response(req, timeout):
        return _Response({"choices": [{"message": {"content": "{}"}}]},
                         {"X-RateLimit-Limit-Tokens": "500", "Authorization": "ignored"})

    llm.chat_json([], cfg.groq_api_key, "chat-model", opener=llm_response)

    path = tmp_path / "audio.ogg"
    path.write_bytes(b"audio")

    def groq_response(req, timeout):
        raise _http_error(429, headers={"retry-after": "600", "X-Ratelimit-Remaining": "0"})

    with pytest.raises(groq_client.GroqRateLimited):
        groq_client.transcribe_file(path, cfg.groq_api_key, "stt-model", "ru", opener=groq_response)

    def deepgram_response(req, timeout):
        return _Response({"results": {"channels": [{"alternatives": [{}]}]}},
                         {"RateLimit-Limit": "10"})

    monkeypatch.setattr(deepgram_client.urllib.request, "urlopen", deepgram_response)
    deepgram_client.transcribe_file(path, cfg.deepgram_api_key, "dg-model", "ru")

    rows = quota.snapshot(cfg)
    assert {row["model"]: row["headers"] for row in rows} == {
        "chat-model": {"x-ratelimit-limit-tokens": "500"},
        "stt-model": {"retry-after": "600", "x-ratelimit-remaining": "0"},
        "dg-model": {"ratelimit-limit": "10"},
    }
    assert all(row["observed_at"] > 0 for row in rows)
    rows[0]["headers"].clear()
    assert all(row["headers"] for row in quota.snapshot(cfg))

    cfg.groq_api_key = "replacement-key"
    assert [row["provider"] for row in quota.snapshot(cfg)] == ["deepgram"]
