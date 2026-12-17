"""The installed app (PulsarSetup.exe): updates from GitHub releases, moving an old install's data."""
from __future__ import annotations

import asyncio
import hashlib
import json
from pathlib import Path

import pytest

from pulsar import __version__, config, updater
from pulsar.updater import UpdateError, Updater, newer

ROOT = Path(__file__).resolve().parent.parent
SETUP_BYTES = b"MZ pretend installer" * 100


def release(version: str, digest: str | None = "good", with_asset: bool = True) -> dict:
    if digest == "good":
        digest = "sha256:" + hashlib.sha256(SETUP_BYTES).hexdigest()
    asset = {"name": "PulsarSetup.exe", "browser_download_url": "https://example.test/PulsarSetup.exe", "digest": digest}
    return {"tag_name": f"v{version}", "assets": [asset] if with_asset else [],
            "body": "- Themes you can download\n- A faster import\n\n**Install:** download it"}


@pytest.fixture
def up(monkeypatch, tmp_path):
    u = Updater(tmp_path)
    u.status.mode = "exe"
    monkeypatch.setattr(updater.tempfile, "gettempdir", lambda: str(tmp_path))
    return u


class FakeStream:
    def __init__(self, body: bytes, status: int = 200):
        self.body, self.status_code = body, status

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def iter_bytes(self, size):
        for i in range(0, len(self.body), size):
            yield self.body[i:i + size]


def test_versions_compare_as_numbers():
    assert newer("0.12.0", "0.11.1") and newer("0.10.0", "0.9.9") and newer("v1.0", "0.99.99")
    assert not newer("0.11.1", "0.11.1") and not newer("0.11.0", "0.11.1")


def test_check_finds_a_newer_release(up, monkeypatch):
    monkeypatch.setattr(up, "_get_json", lambda url: release("99.0.0"))
    st = asyncio.run(up.check())
    assert st.error is None and st.latest == "99.0.0" and st.behind == 2
    assert st.incoming == ["Themes you can download", "A faster import"]


def test_check_on_the_newest_version(up, monkeypatch):
    monkeypatch.setattr(up, "_get_json", lambda url: release(__version__))
    st = asyncio.run(up.check())
    assert st.behind == 0 and st.incoming == [] and st.error is None


def test_release_without_installer_yet(up, monkeypatch):
    monkeypatch.setattr(up, "_get_json", lambda url: release("99.0.0", with_asset=False))
    st = asyncio.run(up.check())
    assert st.error and "still being built" in st.error


def test_update_downloads_checks_and_waits_for_quit(up, monkeypatch):
    monkeypatch.setattr(up, "_get_json", lambda url: release("99.0.0"))
    monkeypatch.setattr(updater.httpx, "stream", lambda *a, **k: FakeStream(SETUP_BYTES))
    up.restart = lambda: None
    asyncio.run(up.check())
    r = asyncio.run(up.apply())
    assert r["will_restart"] and r["commit"] == "v99.0.0"
    assert up.pending_installer.read_bytes() == SETUP_BYTES

    setup = up.pending_installer
    started = []
    monkeypatch.setattr(updater.subprocess, "Popen", lambda args, **k: started.append(args))
    assert up.run_pending_installer(reopen=True)
    assert started[0][0] == str(setup)
    assert "/VERYSILENT" in started[0] and "/NOLAUNCH" not in started[0]
    assert not up.run_pending_installer(reopen=True)  # only once


def test_quitting_installs_without_reopening(up, monkeypatch, tmp_path):
    setup = tmp_path / "PulsarSetup-1.exe"
    setup.write_bytes(b"x")
    up.pending_installer = setup
    started = []
    monkeypatch.setattr(updater.subprocess, "Popen", lambda args, **k: started.append(args))
    up.run_pending_installer(reopen=False)
    assert "/NOLAUNCH" in started[0]


@pytest.mark.parametrize("digest,message", [
    ("sha256:" + "0" * 64, "doesn't match"),
    (None, "fingerprint"),
])
def test_bad_or_missing_fingerprint_is_refused(up, monkeypatch, tmp_path, digest, message):
    monkeypatch.setattr(up, "_get_json", lambda url: release("99.0.0", digest=digest))
    monkeypatch.setattr(updater.httpx, "stream", lambda *a, **k: FakeStream(SETUP_BYTES))
    asyncio.run(up.check())
    with pytest.raises(UpdateError, match=message):
        asyncio.run(up.apply())
    assert up.pending_installer is None
    assert not list(tmp_path.glob("PulsarSetup-*"))


def test_installed_app_reads_its_bundled_history(up, monkeypatch, tmp_path):
    f = tmp_path / "history.json"
    f.write_text(json.dumps([{"commit": "abc", "date": "2026-12-17", "subject": "Installer", "notes": ["x"], "version": "0.12.0"}]))
    monkeypatch.setattr(updater, "HISTORY_FILE", f)
    assert up.history()[0]["subject"] == "Installer"
    monkeypatch.setattr(updater, "HISTORY_FILE", tmp_path / "missing.json")
    assert up.history() == []


def test_old_install_moves_over(monkeypatch, tmp_path):
    roaming, local = tmp_path / "Roaming", tmp_path / "Local"
    old = local / "Pulsar" / "app"
    (old / "data").mkdir(parents=True)
    (old / "data" / "pulsar.db").write_text("library")
    (old / "pulsar.toml").write_text(f'port = 9000\ndata_dir = "{(old / "data").as_posix()}"\n')
    monkeypatch.setenv("APPDATA", str(roaming))
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    monkeypatch.delenv("PULSAR_CONFIG", raising=False)
    monkeypatch.setattr(config, "FROZEN", True)

    assert config.move_old_install() == "library and downloads and settings"
    home = roaming / "Pulsar"
    assert (home / "data" / "pulsar.db").read_text() == "library" and not (old / "data").exists()
    s = config.load_settings(home / "pulsar.toml")
    assert s.port == 9000 and s.data_dir == home / "data"
    assert (old / "MOVED.txt").exists()
    assert config.move_old_install() is None  # only once


def test_old_install_without_data_dir_line(monkeypatch, tmp_path):
    old = tmp_path / "Local" / "Pulsar" / "app"
    (old / "data").mkdir(parents=True)
    (old / "pulsar.toml").write_text("port = 9001\n")
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    monkeypatch.delenv("PULSAR_CONFIG", raising=False)
    monkeypatch.setattr(config, "FROZEN", True)
    config.move_old_install()
    assert (tmp_path / "Roaming" / "Pulsar" / "data").is_dir()


def test_nothing_to_move_from_source(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "FROZEN", False)
    assert config.move_old_install() is None


def test_installer_and_workflow_fit_together():
    iss = (ROOT / "installer" / "pulsar.iss").read_text()
    assert "PrivilegesRequired=lowest" in iss and "OutputBaseFilename=PulsarSetup" in iss
    assert "/NOLAUNCH" in iss and "ReopenAfterUpdate" in iss
    wf = (ROOT / ".github" / "workflows" / "release.yml").read_text()
    assert "installer\\pulsar.iss" in wf and "dist/PulsarSetup.exe" in wf and "make_history.py" in wf
    assert "secrets." not in wf  # the workflow's own token is enough
    assert updater.SETUP_NAME == "PulsarSetup.exe"
    assert "pulsar/history.json" in (ROOT / ".gitignore").read_text()
