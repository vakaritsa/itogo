"""Номер версии один и тот же везде: этого требуют обновления и подпись файлов."""
import re
from pathlib import Path

from tests.test_webapi import client
from transcriber import __version__, brand

ROOT = Path(__file__).resolve().parent.parent


def test_one_version_everywhere():
    def find(file, pattern):
        return set(re.findall(pattern, (ROOT / file).read_text(encoding="utf-8")))
    assert __version__ in find("pyproject.toml", r'(?m)^version = "(.+)"')
    assert find("tools/installer/Setup.cs", r'AssemblyVersion\("(.+?)"\)') == {__version__ + ".0"}
    assert find("tools/installer/Setup.cs", r'Version = "(.+?)"') == {__version__}
    assert find("tools/launcher/Launcher.cs", r'AssemblyVersion\("(.+?)"\)') == {__version__ + ".0"}
    assert f'name = "agent-transcribator"\nversion = "{__version__}"' in (ROOT / "uv.lock").read_text(encoding="utf-8")


def test_support_button_appears_only_with_a_link(tmp_path, monkeypatch):
    c, _ = client(tmp_path)
    opened = []
    monkeypatch.setattr("transcriber.webapi.winshell.open_url", opened.append)
    monkeypatch.setattr(brand, "SUPPORT_URL", "")
    assert c.get("/api/settings").json()["support"] is False
    assert c.post("/api/support", json={}).status_code == 404 and not opened
    monkeypatch.setattr(brand, "SUPPORT_URL", "https://pay.cloudtips.ru/p/demo")
    assert c.get("/api/settings").json()["support"] is True
    assert c.post("/api/support", json={"url": "https://example.com"}).json()["ok"]
    assert opened == ["https://pay.cloudtips.ru/p/demo"]
