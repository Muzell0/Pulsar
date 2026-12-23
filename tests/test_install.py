"""The Windows installer and launchers: a Python Pulsar can't use, or Whisper failing, must not stop an install."""
import subprocess
import sys
from pathlib import Path

from pulsar import updater as up

ROOT = Path(__file__).resolve().parent.parent


def test_whisper_is_optional():
    desktop = (ROOT / "requirements-desktop.txt").read_text()
    assert "faster-whisper" not in desktop  # its packages lag new Pythons (onnxruntime had no 3.15 build)
    assert "faster-whisper" in (ROOT / "requirements-whisper.txt").read_text()


def test_launchers_pick_a_supported_python():
    for name in ("install.bat", "run.bat", "run-app.bat", "build.bat"):
        bat = (ROOT / name).read_text()
        assert "for %%V in (3.13 3.12 3.11 3.14)" in bat, name
        assert "py -3 " not in bat and "py -3.11 -m venv" not in bat, name  # never "whatever is newest"
        assert "requirements-whisper.txt" in bat, name
        assert "\r\n" in (ROOT / name).read_bytes().decode(), f"{name} must keep Windows line endings"
    install = (ROOT / "install.bat").read_text()
    assert "Python.Python.3.13" in install and "rmdir /s /q \"%APP%\\.venv\"" in install


def test_update_survives_whisper_failing(tmp_path, monkeypatch):
    (tmp_path / "requirements-desktop.txt").write_text("fastapi\n")
    (tmp_path / "requirements-whisper.txt").write_text("faster-whisper\n")
    calls = []

    def fake_run(cmd, **kw):
        calls.append(Path(cmd[-1]).name)
        ok = not cmd[-1].endswith("requirements-whisper.txt")
        return subprocess.CompletedProcess(cmd, 0 if ok else 1, "", "" if ok else "ERROR: No matching distribution found for onnxruntime")

    monkeypatch.setattr(up.subprocess, "run", fake_run)
    u = up.Updater.__new__(up.Updater)
    u.root = tmp_path
    u._install_requirements()  # no UpdateError: Whisper is optional
    assert calls == ["requirements-desktop.txt", "requirements-whisper.txt"]

    def broken(cmd, **kw):
        return subprocess.CompletedProcess(cmd, 1, "", "ERROR: ResolutionImpossible")
    monkeypatch.setattr(up.subprocess, "run", broken)
    try:
        u._install_requirements()
        raise AssertionError("the main packages failing should still stop the update")
    except up.UpdateError as e:
        assert "ResolutionImpossible" in str(e)


def test_mac_and_linux():
    sh = (ROOT / "install.sh").read_text()
    assert "(3, 11) <= sys.version_info[:2] <= (3, 14)" in sh and "sudo " not in sh.replace('say "', "").split("sudo apt install python3-venv")[0]
    assert "requirements-desktop.txt" in sh and "requirements-whisper.txt" in sh and "pull --ff-only" in sh
    assert subprocess.run(["sh", "-n", str(ROOT / "install.sh")]).returncode == 0 if sys.platform != "win32" else True
    readme = (ROOT / "README.md").read_text()
    assert "raw.githubusercontent.com/Muzell0/Pulsar/main/install.sh | sh" in readme


def test_quitting_from_outside(client):
    assert client.post("/api/pc/quit").status_code == 409  # started in a terminal
    said = []
    client.app.state.quit = lambda: said.append(1)
    assert client.post("/api/pc/quit").status_code == 200
    import time
    time.sleep(.6)
    assert said == [1]
