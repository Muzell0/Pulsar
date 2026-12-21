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
    with pytest.raises(UpdateError, match="Pulsar-Setup.exe"):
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


def test_history_groups_changes_under_their_version(repos):
    installed, push = repos
    dev = installed.parent / "dev"
    (dev / "pulsar").mkdir()
    (dev / "pulsar" / "__init__.py").write_text('__version__ = "0.1.0"\n')
    git(dev, "add", "."); git(dev, "commit", "-q", "-m", "First release"); git(dev, "push", "-q", "origin", "main")
    push("Small fix", {"app.py": "v2\n"})
    (dev / "pulsar" / "__init__.py").write_text('__version__ = "0.2.0"\n')
    git(dev, "add", ".")
    git(dev, "commit", "-q", "-m", "Lyrics (0.2.0)", "-m", "- Synced lyrics\n- A note that is long\n  and wraps\n\nCo-Authored-By: someone")
    git(dev, "push", "-q", "origin", "main")
    up = Updater(installed)
    asyncio.run(up.check()); asyncio.run(up.apply())
    h = up.history()
    assert [(e["subject"], e["version"]) for e in h] == [
        ("Lyrics (0.2.0)", "0.2.0"), ("Small fix", "0.1.0"), ("First release", "0.1.0"), ("first", None)]
    assert h[0]["notes"] == ["Synced lyrics", "A note that is long and wraps"]
    assert h[0]["date"] and h[0]["commit"]


def test_history_follows_merges_into_main(tmp_path):
    """Work done on a branch belongs to the version of the merge that brought it to main,
    even when the version number only changed in that merge."""
    r = tmp_path / "r"
    r.mkdir()
    git(r, "init", "-q", "-b", "main")
    (r / "pulsar").mkdir()
    (r / "pulsar" / "__init__.py").write_text('__version__ = "1.0.0"\n')
    git(r, "add", "."); git(r, "commit", "-q", "-m", "One")
    git(r, "checkout", "-q", "-b", "feature")
    (r / "f.txt").write_text("x")
    git(r, "add", "."); git(r, "commit", "-q", "-m", "Feature", "-m", "- A new thing")
    git(r, "checkout", "-q", "main")
    (r / "g.txt").write_text("y")
    git(r, "add", "."); git(r, "commit", "-q", "-m", "Fix on main")
    git(r, "merge", "-q", "--no-ff", "--no-commit", "feature")
    (r / "pulsar" / "__init__.py").write_text('__version__ = "1.1.0"\n')
    git(r, "add", "."); git(r, "commit", "-q", "-m", "Merge feature")
    h = Updater(r).history()
    assert {e["subject"]: e["version"] for e in h} == {"Feature": "1.1.0", "Fix on main": "1.0.0", "One": "1.0.0"}
    assert next(e for e in h if e["subject"] == "Feature")["notes"] == ["A new thing"]
