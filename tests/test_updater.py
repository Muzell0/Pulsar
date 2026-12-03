import asyncio
import subprocess

import pytest

from pulsar.updater import Updater, UpdateError


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def repos(tmp_path):
    """A fake GitHub (bare repo), your installed copy, and a dev copy that pushes updates."""
    origin = tmp_path / "origin.git"
    git(tmp_path, "init", "--bare", "-q", "-b", "main", str(origin))
    dev = tmp_path / "dev"
    git(tmp_path, "clone", "-q", str(origin), str(dev))
    for d in (dev,):
        git(d, "config", "user.email", "t@t"); git(d, "config", "user.name", "t")
    (dev / "app.py").write_text("v1\n")
    (dev / "requirements.txt").write_text("fastapi\n")
    git(dev, "add", "."); git(dev, "commit", "-q", "-m", "first"); git(dev, "push", "-q", "origin", "main")
    installed = tmp_path / "installed"
    git(tmp_path, "clone", "-q", str(origin), str(installed))

    def push(msg, files):
        for name, text in files.items():
            (dev / name).write_text(text)
        git(dev, "add", "."); git(dev, "commit", "-q", "-m", msg); git(dev, "push", "-q", "origin", "main")

    return installed, push


def test_check_and_apply_update(repos, monkeypatch):
    installed, push = repos
    up = Updater(installed)
    assert up.status.mode == "git" and up.status.branch == "main"

    asyncio.run(up.check())
    assert up.status.behind == 0 and up.status.error is None

    push("Add lyrics", {"app.py": "v2\n"})
    push("Fix SoundCloud", {"app.py": "v3\n"})
    asyncio.run(up.check())
    assert up.status.behind == 2 and up.status.incoming == ["Fix SoundCloud", "Add lyrics"]

    installs = []
    monkeypatch.setattr(up, "_install_requirements", lambda: installs.append(1))
    r = asyncio.run(up.apply())
    assert r["updated"] and r["installed_packages"] is False and not installs
    assert (installed / "app.py").read_text() == "v3\n" and up.status.behind == 0

    push("New dependency", {"requirements.txt": "fastapi\nqrcode\n"})
    asyncio.run(up.check())
    r = asyncio.run(up.apply())
    assert r["installed_packages"] is True and installs == [1]


def test_hand_edits_block_update(repos):
    installed, push = repos
    push("Change", {"app.py": "v2\n"})
    (installed / "app.py").write_text("my own edit\n")
    up = Updater(installed)
    with pytest.raises(UpdateError, match="edited by hand"):
        asyncio.run(up.apply())


def test_not_a_git_install(tmp_path):
    up = Updater(tmp_path)
    assert up.status.mode == "none"
    with pytest.raises(UpdateError, match="install.bat"):
        asyncio.run(up.apply())


def test_update_api(client, repos, monkeypatch):
    installed, push = repos
    up = Updater(installed)
    restarts = []
    up.restart = lambda: restarts.append(1)
    client.app.state.updater = up
    push("Lyrics!", {"app.py": "v2\n"})
    assert client.post("/api/update/check").json()["behind"] == 1
    r = client.post("/api/update/apply").json()
    assert r["updated"] and r["will_restart"]
    assert client.get("/api/update").json()["behind"] == 0
    assert client.get("/api/info").json()["update_available"] is False
