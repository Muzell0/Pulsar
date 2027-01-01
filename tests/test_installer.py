"""The installed app (Pulsar-Setup.exe): updates from the rolling "Latest build" release, moving an old install's data."""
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


def release(version: str, digest: str | None = "good") -> dict:
    """latest.json on the "Latest build" release (installer/make_history.py --latest)."""
    if digest == "good":
        digest = hashlib.sha256(SETUP_BYTES).hexdigest()
    return {"version": version, "sha256": digest, "notes": ["Themes you can download", "A faster import"]}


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
    asked = []
    monkeypatch.setattr(up, "_get_json", lambda url: asked.append(url) or release("99.0.0"))
    st = asyncio.run(up.check())
    assert st.error is None and st.latest == "99.0.0" and st.behind == 2
    assert st.incoming == ["Themes you can download", "A faster import"]
    assert asked == ["https://github.com/Muzell0/Pulsar/releases/download/latest/latest.json"]
    assert up._release["url"].endswith("/releases/download/latest/Pulsar-Setup.exe")


def test_check_on_the_newest_version(up, monkeypatch):
    monkeypatch.setattr(up, "_get_json", lambda url: release(__version__))
    st = asyncio.run(up.check())
    assert st.behind == 0 and st.incoming == [] and st.error is None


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
    setup = tmp_path / "Pulsar-Setup-1.exe"
    setup.write_bytes(b"x")
    up.pending_installer = setup
    started = []
    monkeypatch.setattr(updater.subprocess, "Popen", lambda args, **k: started.append(args))
    up.run_pending_installer(reopen=False)
    assert "/NOLAUNCH" in started[0]


def test_install_when_i_quit_only_uses_what_is_already_here(up, monkeypatch, tmp_path):
    """Closing Pulsar never waits for a download, and an older setup isn't thrown away for one that only waits."""
    up.keep = tmp_path / "versions"
    up.build = {"built": 500}
    for v in ("0.1.0", f"{__version__}-500"):
        up.keep.mkdir(exist_ok=True)
        (up.keep / f"Pulsar-Setup-{v}.exe").write_bytes(b"x")
        (up.keep / f"Pulsar-Setup-{v}.sha256").write_text("x")
    monkeypatch.setattr(up, "_get_json", lambda url: release("99.0.0"))
    loads = []
    monkeypatch.setattr(updater.httpx, "stream", lambda *a, **k: loads.append(1) or FakeStream(SETUP_BYTES))
    asyncio.run(up.check())
    assert not up.install_waiting() and not loads  # it didn't come in yet: next time
    asyncio.run(up.fetch_ahead())
    asyncio.run(up.fetch_ahead())
    assert len(loads) == 1 and not up.pending_installer and up.status.back == "0.1.0"
    monkeypatch.setattr(up, "_get_json", lambda url: pytest.fail("no internet while closing"))
    assert up.install_waiting() and len(loads) == 1
    started = []
    monkeypatch.setattr(updater.subprocess, "Popen", lambda args, **k: started.append(args))
    assert up.run_pending_installer(reopen=False)
    assert any(a.startswith("/LOG=") for a in started[0]) and any(a.startswith("/OLDPID=") for a in started[0])
    up.status.held = True  # you went back from this one
    assert not up.install_waiting()


def test_quitting_a_git_copy_takes_what_was_fetched(up, monkeypatch):
    ran = []
    up.status.mode, up.status.behind = "git", 2
    monkeypatch.setattr(up, "_run", lambda *a, **k: ran.append(a) or ("" if a[0] == "status" else "abc"))
    up.install_waiting()
    assert ("merge", "--ff-only", "--quiet", "@{u}") in ran and not any(a[0] in ("pull", "fetch") for a in ran)


def test_a_sign_in_page_instead_of_github(up, monkeypatch):
    """Hotel Wi-Fi answers everything with its own page. That used to end the update checks until a restart."""
    import httpx
    for body in ({"text": "<html>Sign in</html>"}, {"json": ["x"]}):
        monkeypatch.setattr(updater.httpx, "get", lambda url, **k: httpx.Response(200, **body))
        assert "Check that your internet" in asyncio.run(up.check()).error


def _site(monkeypatch, up, builds):
    """GitHub, where each look at latest.json shows the next build. The setup is always the newest one's."""
    left = list(builds)
    monkeypatch.setattr(up, "_get_json", lambda url: release(left[0][0], hashlib.sha256((left.pop(0) if len(left) > 1 else left[0])[1]).hexdigest()))
    monkeypatch.setattr(updater.httpx, "stream", lambda *a, **k: FakeStream(builds[-1][1]))


def test_a_build_that_was_replaced_since_the_last_check_still_installs(up, monkeypatch):
    _site(monkeypatch, up, [("98.0.0", b"MZ old"), ("99.0.0", b"MZ new")])
    asyncio.run(up.check())
    assert up.status.latest == "98.0.0"
    assert asyncio.run(up.apply())["commit"] == "v99.0.0"
    assert up.pending_installer.read_bytes() == b"MZ new"


def test_a_build_that_goes_up_during_the_download_is_looked_at_again(up, monkeypatch):
    _site(monkeypatch, up, [("97.0.0", b"MZ older"), ("98.0.0", b"MZ old"), ("99.0.0", b"MZ new")])
    asyncio.run(up.check())
    assert asyncio.run(up.apply())["commit"] == "v99.0.0"
    assert up.pending_installer.read_bytes() == b"MZ new"


@pytest.mark.parametrize("digest,message", [
    ("0" * 64, "doesn't match"),
    (None, "no fingerprint"),
])
def test_bad_or_missing_fingerprint_is_refused(up, monkeypatch, tmp_path, digest, message):
    monkeypatch.setattr(up, "_get_json", lambda url: release("99.0.0", digest=digest))
    monkeypatch.setattr(updater.httpx, "stream", lambda *a, **k: FakeStream(SETUP_BYTES))
    asyncio.run(up.check())
    with pytest.raises(UpdateError, match=message):
        asyncio.run(up.apply())
    assert up.pending_installer is None
    assert not list(tmp_path.glob("Pulsar-Setup-*"))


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
    for need in ("PrivilegesRequired=lowest", "OutputBaseFilename=Pulsar-Setup", "DefaultDirName={userpf}\\Pulsar",
                 "UsePreviousAppDir=yes", 'Name: "desktopicon"', 'Name: "startup"', "Flags: unchecked", "--tray",
                 "Open Pulsar now", "/NOLAUNCH", "{userappdata}\\Pulsar", "MB_DEFBUTTON2",
                 "{param:OLDPID|}", "_internal\\'", "$env:PULSAR_DIR"):
        assert need in iss, need
    assert "6F3A8C1E-2B7D-4E59-9A1C-5D2E8B4F7A30" in iss  # same AppId: installs over 0.12.0
    icons = iss.split("[Icons]")[1].split("[Registry]")[0]
    assert icons.count('Filename: "{app}') == icons.count('AppUserModelID: "Pulsar.Player"') == 3  # one taskbar button for the window and the shortcut
    wf = (ROOT / ".github" / "workflows" / "setup.yml").read_text()
    assert "installer/build.ps1 -Ci" in wf and "dist/Pulsar-Setup.exe dist/latest.json" in wf
    assert "gh release delete latest --yes --cleanup-tag" in wf and "--prerelease" in wf
    assert "actions/upload-artifact" not in wf and "tags:" not in wf
    assert wf.count("secrets.") == 3 and "if: env.SIGN_ACCOUNT != '' && github.ref" in wf  # signing: only with your own Azure account, only on main
    assert not (ROOT / ".github" / "workflows" / "release.yml").exists()
    ps = (ROOT / "installer" / "build.ps1").read_text()
    assert "pulsar.iss" in ps and "--latest dist\\Pulsar-Setup.exe" in ps
    assert updater.SETUP_NAME == "Pulsar-Setup.exe"
    assert "pulsar/history.json" in (ROOT / ".gitignore").read_text()
    readme = (ROOT / "README.md").read_text()
    assert readme.splitlines()[2].startswith("**Download:** [Pulsar-Setup.exe](https://github.com/Muzell0/Pulsar/releases/download/latest/Pulsar-Setup.exe) (installer)")


def test_latest_json_is_what_the_updater_reads(tmp_path):
    import subprocess
    import sys
    setup = tmp_path / "Pulsar-Setup.exe"
    setup.write_bytes(SETUP_BYTES)
    r = subprocess.run([sys.executable, str(ROOT / "installer" / "make_history.py"), "--latest", str(setup)],
                       capture_output=True, text=True, timeout=60)
    if "git clone" in r.stderr:
        pytest.skip("needs the git history")
    assert r.returncode == 0, r.stderr
    info = json.loads((tmp_path / "latest.json").read_text())
    assert info["version"] == __version__ and info["sha256"] == hashlib.sha256(SETUP_BYTES).hexdigest()
    assert isinstance(info["notes"], list)


def test_tray_start_option():
    src = (ROOT / "pulsar" / "desktop.py").read_text()
    assert '"--tray" in sys.argv' in src
