"""Locked copies somewhere else, moving to a new PC, what takes up space, and going back a version."""
import asyncio
import hashlib
import json
import sqlite3

import pytest

from fastapi.testclient import TestClient

from pulsar import keep, safe
from pulsar.app import create_app
from pulsar.config import Settings, load_settings
from pulsar.updater import Updater, UpdateError
from tests.conftest import FakeSoundCloud, yt_track
from tests.test_updater import repos  # noqa: F401


@pytest.fixture
def fresh(tmp_path, fake_yt):
    """Pulsar on a PC that has nothing yet."""
    app = create_app(Settings(music_dirs=[], data_dir=tmp_path / "fresh", path=tmp_path / "fresh.toml"), youtube=fake_yt, soundcloud=FakeSoundCloud(), scan_on_start=False)
    with TestClient(app) as c:
        yield c


def test_a_file_only_opens_with_its_password():
    salt = b"s" * 16
    blob = safe.lock(b"my library", safe.key_of("correct horse", salt), salt)
    assert b"library" not in blob and safe.unlock(blob, "correct horse") == b"my library"
    with pytest.raises(safe.SafeError, match="doesn't open"):
        safe.unlock(blob, "wrong horse")
    with pytest.raises(safe.SafeError, match="isn't a file"):
        safe.unlock(b"PK whatever", "correct horse")
    with pytest.raises(safe.SafeError, match="6 characters"):
        safe.key_of("abc", salt)


def test_nightly_copies_go_to_the_other_folder(client, tmp_path):
    stick = tmp_path / "stick"
    assert client.put("/api/copies", json={"folder": str(tmp_path / "no" / "where"), "password": "secret1"}).status_code == 400
    r = client.put("/api/copies", json={"folder": str(stick), "password": "secret1"}).json()
    files = list(stick.iterdir())
    assert r["on"] and r["last"] and len(files) == 1 and safe.COPY.match(files[0].name)
    assert "secret1" not in (client.app.state.settings.data_dir / "pc.json").read_text()
    client.post("/api/playlists", json={"name": "Made later"})
    bad = client.post("/api/copies/restore", data={"password": "secret2"}, files={"file": files[0].read_bytes()})
    assert bad.status_code == 400
    assert client.post("/api/copies/restore", data={"password": "secret1"}, files={"file": files[0].read_bytes()}).json() == {"ok": True, "profiles": []}
    assert "Made later" not in [p["name"] for p in client.get("/api/playlists").json()["playlists"]]
    mine = files[0].name[len("Pulsar backup 2026-01-01"):]
    for i in range(1, 20):
        (stick / f"Pulsar backup 2020-01-{i:02}{mine}").write_bytes(b"old")
    (stick / "Pulsar backup 2020-01-01 Laptop 00ff.pulsar").write_bytes(b"another PC's")
    (stick / "Pulsar backup 2020-01-01.pulsar").write_bytes(b"an older Pulsar's")
    (stick / "my thesis.docx").write_bytes(b"keep")
    client.post("/api/backups")
    assert len([f for f in stick.iterdir() if f.name.endswith(mine)]) == safe.KEEP_COPIES and len([f for f in stick.iterdir() if safe.COPY.match(f.name)]) == safe.KEEP_COPIES + 2 and (stick / "my thesis.docx").exists()
    files = [stick / "x"]
    client.app.state.copies.set  # the folder goes away: the backup itself still works, and Settings says so
    for f in stick.iterdir():
        f.unlink()
    stick.rmdir()
    stick.write_text("not a folder now")
    assert client.post("/api/backups").status_code == 200
    assert "couldn't reach" in client.get("/api/copies").json()["error"]
    stick.unlink()  # plugged in again: the next look copies what was missed, once
    b = client.app.state.backups
    b.catch_up()
    assert len(list(stick.iterdir())) == 1 and client.get("/api/copies").json()["error"] is None
    next(stick.iterdir()).unlink()
    b.catch_up()
    assert not list(stick.iterdir())
    assert client.delete("/api/copies").json()["on"] is False


def test_a_locked_copy_brings_everyone_to_a_fresh_pc(client, tmp_path, fresh):
    st = client.app.state
    st.people.profiles.set_pin("1234", None)
    client.post("/api/profiles", json={"name": "Mia", "kid": True})
    mia = next(p for p in st.people.profiles.all if p["name"] == "Mia")
    st.people.all[mia["id"]].db.create_playlist("Mia's songs")
    cover = "ab" * 8 + ".png"
    (st.settings.data_dir / "covers").mkdir(exist_ok=True)
    (st.settings.data_dir / "covers" / cover).write_bytes(b"cover")
    client.put("/api/copies", json={"folder": str(tmp_path / "stick"), "password": "secret1"})
    blob = next((tmp_path / "stick").iterdir()).read_bytes()

    new = fresh.app.state
    send = lambda: fresh.post("/api/copies/restore", data={"password": "secret1"}, files={"file": blob}).json()  # noqa: E731
    assert send() == {"ok": True, "profiles": ["Mia"]}
    got = next(p for p in new.people.profiles.all if p["id"] == mia["id"])
    assert got["kid"] and got["color"] == mia["color"] and new.people.profiles.has_pin
    assert [p["name"] for p in new.people.all[mia["id"]].db.playlists()] == ["Mia's songs"]
    assert (new.settings.data_dir / "covers" / cover).read_bytes() == b"cover"
    new.people.profiles.set_pin("9999", "1234")
    assert send()["profiles"] == []
    new.people.profiles.check_pin("9999")  # this PC's own PIN stays


def test_a_backup_that_fails_says_so(client, monkeypatch):
    import errno
    st = client.app.state
    real = st.backups.make
    def full(*a):
        raise OSError(errno.ENOSPC, "No space left on device")
    monkeypatch.setattr(st.backups, "make", full)
    assert st.backups.try_make() is None
    assert "disk is full" in client.get("/api/backups").json()["error"]["text"]
    h = client.get("/api/health").json()["health"]
    assert h["light"] == "amber" and h["fix"] == "backup"
    assert "disk is full" in client.post("/api/backups").json()["detail"]
    monkeypatch.setattr(st.backups, "make", real)
    assert client.post("/api/backups").status_code == 200
    assert client.get("/api/backups").json()["error"] is None and client.get("/api/health").json()["health"]["light"] == "ok"


def test_moving_to_a_new_pc(client, tmp_path):
    client.post("/api/playlists", json={"name": "Road trip"})
    data = client.app.state.settings.data_dir
    (data / "covers").mkdir(exist_ok=True)
    (data / "covers" / "a.jpg").write_bytes(b"cover")
    for f in ("friends.json", "claude_key.json", "tidal_token.json", "platforms.json", "concerts.json"):
        (data / f).write_text("{}")
    (data / "plugins.json").write_text('{"on": ["one"]}')
    (data / "dropped").mkdir()
    (data / "dropped" / "bought.flac").write_bytes(b"song")
    client.app.state.db.save_download(yt_track("picked").model_copy(update={"id": "yt:picked"}), "x", 1, True)
    client.app.state.db.save_download(yt_track("list"), "y", 1, True, by_list=True)
    assert b"bought" not in safe.unlock(client.post("/api/move/pack", json={"password": "secret1"}).content, "secret1")
    client.app.state.settings.path.write_text('host = "127.0.0.1"\nmusic_dirs = [\n  "C:/Music",\n  "D:/More",\n]\naudio_quality = "best"\n')
    blob = client.post("/api/move/pack", json={"password": "secret1", "looks": {"pulsar.theme": "dawn"}, "added": True}).content
    new = tmp_path / "new"
    new.mkdir()
    c = sqlite3.connect(new / "pulsar.db")
    c.execute("CREATE TABLE mine (x)")
    c.commit()
    c.close()
    toml = tmp_path / "new.toml"
    toml.write_text('port = 9999\ntoken = "here"\n')
    with pytest.raises(safe.SafeError):
        safe.unpack(blob, "secret2", new)
    assert not safe.arrive(new, toml)
    got = safe.unpack(blob, "secret1", new)
    assert got["playlists"] >= 1 and got["plugins_off"] == 1
    assert safe.arrive(new, toml) and not (new / safe.ARRIVING).exists()
    c = sqlite3.connect(new / "pulsar.db")
    assert "Road trip" in [r[0] for r in c.execute("SELECT name FROM playlists")]
    assert c.execute("SELECT COUNT(*) FROM local_tracks").fetchone()[0] == 0 and c.execute("SELECT COUNT(*) FROM old_files").fetchone()[0] == 2
    assert [r[0] for r in c.execute("SELECT id FROM offline_picks")] == ["yt:picked"]
    c.close()
    here = load_settings(toml)
    assert here.audio_quality == "best" and (new / "friends.json").exists() and (new / "tidal_token.json").exists() and not (new / "claude_key.json").exists() and (new / "dropped" / "bought.flac").exists()
    assert json.loads((new / "plugins.json").read_text()) == {"on": []}  # a program waits until you turn it on here
    assert (new / "covers" / "a.jpg").read_bytes() == b"cover" and json.loads((new / "looks.json").read_text()) == {"pulsar.theme": "dawn"}
    assert here.port == 9999 and here.data_dir == new and here.music_dirs == Settings().music_dirs
    assert len(list(new.glob("before-move-*/pulsar.db"))) == 1  # what was here is kept
    assert not safe.arrive(new, toml)


def test_a_file_from_a_newer_pulsar_waits(client, tmp_path, monkeypatch):
    monkeypatch.setattr(safe, "__version__", "99.0.0")
    blob = client.post("/api/move/pack", json={"password": "secret1"}).content
    monkeypatch.undo()
    with pytest.raises(safe.SafeError, match="Update Pulsar here first"):
        safe.unpack(blob, "secret1", tmp_path)
    assert not (tmp_path / safe.ARRIVING / "ready").exists()


def test_space_adds_up_and_cleans(client):
    data = client.app.state.settings.data_dir
    (data / "tmp").mkdir(exist_ok=True)
    (data / "tmp" / "half.webm").write_bytes(b"x" * 5000)
    parts = {p["key"]: p for p in client.get("/api/space").json()["parts"]}
    assert parts["scraps"]["size"] >= 5000 and parts["scraps"]["clean"] and parts["library"]["size"] and not parts["library"]["clean"]
    after = {p["key"]: p for p in client.delete("/api/space/scraps").json()["parts"]}
    assert after["scraps"]["size"] == 0
    assert client.delete("/api/space/library").status_code == 400 and client.delete("/api/space/x").status_code == 400


def test_cleaning_backups_and_covers(client):
    import os
    import time
    st, db = client.app.state, client.app.state.db
    covers = st.settings.data_dir / "covers"
    covers.mkdir(exist_ok=True)
    name = lambda c: f"{c * 16}.png"  # noqa: E731
    for c in "abcdef":
        (covers / name(c)).write_bytes(b"x" * 100)
        if c != "f":
            os.utime(covers / name(c), (1e9, 1e9))
    ids = {c: db.create_playlist(c, tracks=[yt_track(c)]) for c in "abc"}
    for c, pid in ids.items():
        keep.set_cover(db, pid, f"/api/playlist-cover/{name(c)}")
    db.delete_playlist(ids["b"])
    st.capsules.seal(ids["c"], time.time() + 9e6)
    other = st.people.create(name="Mia")
    st.people.all[other["id"]].db.like(yt_track("z").model_copy(update={"cover": f"/api/playlist-cover/{name('d')}"}))
    parts = {p["key"]: p for p in client.get("/api/space").json()["parts"]}
    assert parts["pictures"]["clean"] and not parts["backups"]["clean"]
    after = {p["key"]: p for p in client.delete("/api/space/pictures").json()["parts"]}
    assert sorted(p.name[0] for p in covers.iterdir()) == ["a", "b", "c", "d", "f"] and not after["pictures"]["clean"]
    for d in range(1, 6):
        (st.backups.folder).mkdir(exist_ok=True)
        (st.backups.folder / f"2026-01-0{d}.zip").write_bytes(b"x")
        os.utime(st.backups.folder / f"2026-01-0{d}.zip", (1e9 + d, 1e9 + d))
    client.delete("/api/space/backups")
    assert [b["day"] for b in st.backups.all()] == ["2026-01-05", "2026-01-04", "2026-01-03"]


def test_going_back_with_git(repos, tmp_path, monkeypatch):  # noqa: F811
    installed, push = repos
    up = Updater(installed, keep=tmp_path / "keep")
    with pytest.raises(UpdateError, match="no earlier"):
        up.go_back()
    push("Break it", {"app.py": "v2\n"})
    asyncio.run(up.check())
    asyncio.run(up.apply())
    up.go_back()
    assert (installed / "app.py").read_text() == "v1\n"
    asyncio.run(up.check())
    assert up.status.behind == 1 and up.status.held  # offered, but not by itself
    push("Fix it", {"app.py": "v3\n"})
    asyncio.run(up.check())
    assert not up.status.held


def test_going_back_and_test_builds_in_the_installed_app(tmp_path, monkeypatch):
    from pulsar import updater
    monkeypatch.setattr(updater, "FROZEN", True)
    monkeypatch.setattr(updater, "__version__", "0.19.0")
    monkeypatch.setattr(updater, "BUILD_FILE", tmp_path / "build.json")
    (tmp_path / "build.json").write_text('{"built": 100, "early": false}')
    keep = tmp_path / "keep"
    keep.mkdir()
    old = keep / "Pulsar-Setup-0.18.1.exe"
    old.write_bytes(b"old setup")
    old.with_suffix(".sha256").write_text(hashlib.sha256(b"old setup").hexdigest())
    (keep / "Pulsar-Setup-0.19.0-100.exe").write_bytes(b"this one")
    up = Updater(tmp_path, keep=keep)
    assert up.status.back == "0.18.1"
    up.go_back()
    assert up.pending_installer == old
    builds = {updater.LATEST: {"version": "0.19.0", "built": 100, "sha256": "a"}, updater.EARLY: {"version": "0.19.0", "built": 200, "sha256": "b", "notes": ["New"]}}
    monkeypatch.setattr(up, "_get_json", lambda url: builds[url.rsplit("/", 1)[0]])
    asyncio.run(up.check())
    assert up.status.behind == 0
    up.set_early(True)
    asyncio.run(up.check())
    assert up.status.behind == 1 and "early" in up._release["url"]
    # Someone on a test build gets the finished one, even with the same number.
    up.build = {"built": 200, "early": True}
    builds[updater.LATEST]["built"] = 300
    asyncio.run(up.check())
    assert up.status.behind == 1 and "/latest/" in up._release["url"]
    old.write_bytes(b"changed")
    with pytest.raises(UpdateError, match="damaged"):
        up.go_back()


def setups(folder, *names):
    import os
    for i, n in enumerate(names):
        p = folder / f"Pulsar-Setup-{n}.exe"
        p.write_bytes(n.encode())
        p.with_suffix(".sha256").write_text(hashlib.sha256(n.encode()).hexdigest())
        os.utime(p, (1e9 + i, 1e9 + i))


def test_going_back_never_leads_to_a_version_you_left(tmp_path, monkeypatch):
    from pulsar import updater
    monkeypatch.setattr(updater, "FROZEN", True)
    monkeypatch.setattr(updater, "BUILD_FILE", tmp_path / "none.json")
    folder = tmp_path / "versions"
    folder.mkdir()
    monkeypatch.setattr(updater, "__version__", "0.20.0")
    setups(folder, "0.20.0", "0.19.0", "0.21.0")  # its own file is the oldest
    up = Updater(tmp_path, keep=folder)
    up._tidy_versions()
    assert sorted(p.stem[13:] for p in folder.glob("*.exe")) == ["0.20.0", "0.21.0"]
    up._release = {"version": "0.21.0", "digest": "sha256:x", "url": "x"}
    monkeypatch.setattr(up, "_check_release", lambda: None)
    monkeypatch.setattr(up, "_download_release", lambda: folder / "Pulsar-Setup-0.21.0.exe")
    up._apply_release()

    monkeypatch.setattr(updater, "__version__", "0.21.0")
    up = Updater(tmp_path, keep=folder)
    assert up.status.back == "0.20.0"
    up.go_back()
    # a later one still doesn't offer the one you left, and frees space without forgetting that
    monkeypatch.setattr(updater, "__version__", "0.22.0")
    up = Updater(tmp_path, keep=folder)
    assert up.status.back == "0.20.0"
    up.forget_setups()
    assert not list(folder.glob("*.exe")) and up._notes()["rejected"] == ["0.21.0"] and up.status.back is None
