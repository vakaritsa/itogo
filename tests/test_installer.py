"""Настоящий Setup.cs с крошечной начинкой: обновление, удаление, повторная установка."""
import os
import subprocess
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
CSC = Path(os.environ.get("WINDIR", "")) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
pytestmark = pytest.mark.skipif(os.name != "nt" or not CSC.is_file(), reason="нужен csc.exe")
REFS = ("System.Windows.Forms", "System.Drawing", "System.Core", "Microsoft.CSharp",
        "System.IO.Compression", "System.IO.Compression.FileSystem")


@pytest.fixture(scope="module")
def tools(tmp_path_factory):
    """(установщик, программа удаления). Мьютекс свой: рабочая копия Itogo не мешает."""
    work = tmp_path_factory.mktemp("setup")
    source = (ROOT / "tools/installer/Setup.cs").read_text(encoding="utf-8")
    mutex = r"Local\AgentTranscribator.Tray"
    assert mutex in source
    code = work / "Program.cs"
    code.write_text(source.replace(mutex, rf"Local\ItogoTest{os.getpid()}"), encoding="utf-8-sig")
    payload = work / "payload.zip"
    with zipfile.ZipFile(payload, "w") as z:
        for name in ("Itogo.exe", "Uninstall.exe", "THIRD_PARTY.txt", "transcriber/a.py"):
            z.writestr(name, "new")

    def build(name, *extra):
        out = work / name
        subprocess.run([str(CSC), "/nologo", "/target:winexe", "/codepage:65001",
                        f"/win32manifest:{ROOT / 'tools/installer/app.manifest'}",
                        *[f"/reference:{r}.dll" for r in REFS], *extra, f"/out:{out}", str(code)],
                       check=True, capture_output=True, timeout=60)
        return out
    return build("itg-a.exe", f"/resource:{payload},payload.zip"), build("itg-b.exe")


def _install(tools, folder):
    # /NOLINKS: ни ярлыков, ни реестра, ни переноса профиля
    return subprocess.run([str(tools[0]), "/S", "/NOLINKS", f"/D={folder}"], timeout=60).returncode


def test_reinstall_after_uninstall_keeps_settings(tools, tmp_path):
    folder = tmp_path / "Itogo"
    assert _install(tools, folder) == 0
    (folder / "config.json").write_text('{"groq_api_key": "k"}')     # осталось от 1.3.2
    (folder / "voices.json").write_text("{}")
    assert _install(tools, folder) == 0                               # обновление
    assert subprocess.run([str(tools[1]), "/S", f"/FROM={folder}"], timeout=60).returncode == 0
    assert sorted(p.name for p in folder.iterdir()) == ["config.json", "voices.json"]
    assert _install(tools, folder) == 0
    assert (folder / "Itogo.exe").is_file()
    assert (folder / "config.json").read_text() == '{"groq_api_key": "k"}'


def test_foreign_folder_is_refused(tools, tmp_path):
    (tmp_path / "config.json").write_text("{}")
    (tmp_path / "диплом.docx").write_text("чужое")
    assert _install(tools, tmp_path) == 1
    assert sorted(p.name for p in tmp_path.iterdir()) == ["config.json", "диплом.docx"]


def test_update_waits_for_exit_and_opens_program_again(tools, tmp_path):
    """/UPDATE: программа ещё работает → установщик ждёт, ставит поверх и открывает новую."""
    import ctypes
    import time

    source = tmp_path / "app.cs"
    source.write_text('class A { static void Main() { System.IO.File.WriteAllText(System.IO.Path.Combine('
                      'System.AppDomain.CurrentDomain.BaseDirectory, "opened.txt"), "да"); } }', encoding="utf-8-sig")
    program = tmp_path / "Itogo.exe"
    subprocess.run([str(CSC), "/nologo", "/target:winexe", f"/out:{program}", str(source)], check=True, timeout=60)
    payload = tmp_path / "payload.zip"
    with zipfile.ZipFile(payload, "w") as z:
        z.write(program, "Itogo.exe")
        z.writestr("Uninstall.exe", "new")
        z.writestr("transcriber/a.py", "new")
    setup = tmp_path / "itg-u.exe"
    subprocess.run([str(CSC), "/nologo", "/target:winexe", "/codepage:65001",
                    f"/win32manifest:{ROOT / 'tools/installer/app.manifest'}", *[f"/reference:{r}.dll" for r in REFS],
                    f"/resource:{payload},payload.zip", f"/out:{setup}", str(Path(tools[0]).parent / "Program.cs")],
                   check=True, capture_output=True, timeout=60)
    folder = tmp_path / "Моя папка" / "Itogo"
    (folder / "transcriber").mkdir(parents=True)
    for name in ("Itogo.exe", "Uninstall.exe", "transcriber/a.py"):
        (folder / name).write_text("old")
    (folder / "config.json").write_text("{}")
    mutex = ctypes.windll.kernel32.CreateMutexW(None, False, rf"Local\ItogoTest{os.getpid()}")
    p = subprocess.Popen([str(setup), "/UPDATE", f"/D={folder}"])
    try:
        time.sleep(3)
        assert (folder / "transcriber/a.py").read_text() == "old"         # ждёт
        ctypes.windll.kernel32.CloseHandle(mutex)
        assert p.wait(30) == 0
    finally:
        p.poll() is None and p.kill()
    for _ in range(50):
        if (folder / "opened.txt").exists():
            break
        time.sleep(.1)
    assert (folder / "opened.txt").exists() and (folder / "transcriber/a.py").read_text() == "new"
    assert (folder / "config.json").read_text() == "{}"
