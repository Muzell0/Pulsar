"""Syncing two Pulsars (sync.py): your main PC and another PC."""
import asyncio
import time

import httpx
import pytest

from pulsar import keep
from pulsar.backup import Backups
from pulsar.db import Database
from pulsar.models import Track
from pulsar.past import Past
from pulsar.sift import Capsules
from pulsar.sync import PeerStore, SyncError, Syncer, merge, parse_link, snapshot
from pulsar.themes import ThemeStore


def tr(i, title=None):
    return Track(id=f"yt:{i:0>11}", source="youtube", title=title or f"Song {i}", artists=["A"])


@pytest.fixture
def two(tmp_path):
    out = []
    for name in ("main", "other"):
        d = tmp_path / name
        d.mkdir()
        out.append((Database(d / "pulsar.db"), d))
    return out


def names(db):
    return sorted(p["name"] for p in db.playlists())


def test_copy_everything_over_with_the_same_ids(two):
    (a, ad), (b, bd) = two
    a.like(tr(1)); a.like(tr(2))
    fid = a.create_folder("Gym")
    pid = a.create_playlist("Leg day", tracks=[tr(3), tr(4)])
    a.move_playlist(pid, fid)
    ThemeStore(ad).save({"name": "Ocean", "colors": {"night": "#000000", "star": "#ffffff", "beam": "#00aaff"}})

    ch = merge(b, bd, snapshot(a, ad))
    assert (ch.likes, ch.playlists, ch.folders, ch.themes) == (2, 1, 1, 1)
    assert {t.id for t in b.likes()} == {tr(1).id, tr(2).id}
    p = next(p for p in b.playlists() if p["id"] == pid)
    assert p["count"] == 2 and p["folder_id"] == fid
    assert [t["name"] for t in ThemeStore(bd).all()] == ["Ocean"]
    # Nothing new either way now: syncing again changes nothing.
    assert not merge(a, ad, snapshot(b, bd)).any()
    assert not merge(b, bd, snapshot(a, ad)).any()


def test_deleting_on_one_pc_deletes_on_the_other(two):
    (a, ad), (b, bd) = two
    a.like(tr(1))
    pid = a.create_playlist("Old", tracks=[tr(2)])
    fid = a.create_folder("Box")
    tid = ThemeStore(ad).save({"name": "T", "colors": {"night": "#000000", "star": "#ffffff", "beam": "#00aaff"}})["id"]
    merge(b, bd, snapshot(a, ad))

    time.sleep(0.01)
    b.unlike(tr(1).id)
    b.delete_playlist(pid)
    b.delete_folder(fid)
    ThemeStore(bd).delete(tid)
    ch = merge(a, ad, snapshot(b, bd))
    assert ch.unlikes == 1 and ch.playlists_removed == 1
    assert a.likes() == [] and a.playlists() == [] and a.folders() == [] and ThemeStore(ad).all() == []
    # ...and the deletions don't come back from the main PC's old copy.
    assert not merge(b, bd, snapshot(a, ad)).any()


def test_liking_again_after_unliking_wins(two):
    (a, ad), (b, bd) = two
    a.like(tr(1))
    merge(b, bd, snapshot(a, ad))
    b.unlike(tr(1).id)
    time.sleep(0.01)
    a.like(tr(1))  # liked again on the main PC, after the unlike
    merge(b, bd, snapshot(a, ad))
    assert [t.id for t in b.likes()] == [tr(1).id]


def test_newer_playlist_change_wins(two):
    (a, ad), (b, bd) = two
    pid = a.create_playlist("Mix", tracks=[tr(1)])
    merge(b, bd, snapshot(a, ad))
    a.update_playlist(pid, name="Mix (main)")
    time.sleep(0.01)
    b.update_playlist(pid, name="Mix (other)")
    b.add_to_playlist(pid, [tr(2)])
    merge(a, ad, snapshot(b, bd))
    merge(b, bd, snapshot(a, ad))
    for db in (a, b):
        p = next(p for p in db.playlists() if p["id"] == pid)
        assert p["name"] == "Mix (other)" and p["count"] == 2


def test_same_import_on_both_pcs_isnt_doubled(two):
    (a, ad), (b, bd) = two
    a.create_playlist("Gym", origin="youtube", origin_url="https://music.youtube.com/playlist?list=PL1", tracks=[tr(1)])
    b.create_playlist("Gym", origin="youtube", origin_url="https://music.youtube.com/playlist?list=PL1", tracks=[tr(1)])
    merge(b, bd, snapshot(a, ad))
    assert names(b) == ["Gym"]


def test_never_pairs_with_itself(two):
    (a, ad), _ = two
    with pytest.raises(SyncError, match="this PC"):
        merge(a, ad, snapshot(a, ad))
    with pytest.raises(SyncError, match="version"):
        merge(a, ad, {"version": 99})


def test_parse_link():
    assert parse_link("http://192.168.1.20:8765/?token=abc#/home") == ("http://192.168.1.20:8765", "abc")
    assert parse_link("192.168.1.20") == ("http://192.168.1.20:8765", None)
    assert parse_link("100.64.0.3:9000") == ("http://100.64.0.3:9000", None)
    with pytest.raises(SyncError):
        parse_link("  ")


def test_pair_and_sync_between_two_running_pulsars(client, tmp_path):
    """The other PC pairs with a running Pulsar (the test app) and syncs both ways."""
    main = client.app.state
    main.db.like(tr(7))
    main.db.create_playlist("From main", tracks=[tr(8)])

    other_dir = tmp_path / "other"
    other_dir.mkdir()
    other = Database(other_dir / "pulsar.db")
    other.create_playlist("From other", tracks=[tr(9)])
    transport = httpx.ASGITransport(app=client.app)
    syncer = Syncer(other, other_dir, client_factory=lambda: httpx.AsyncClient(transport=transport, base_url="http://main"))

    async def go():
        with pytest.raises(SyncError, match="6-digit"):
            await syncer.pair("http://main:8765")
        await syncer.pair("http://main:8765/?token=secret#/home")
        return await syncer.sync_now()

    peer = asyncio.run(go())
    assert peer.last_error is None and peer.last_changes["here"]["playlists"] == 1
    assert names(other) == ["From main", "From other"]
    assert names(main.db) == ["From main", "From other"]
    assert [t.id for t in other.likes()] == [tr(7).id]
    assert PeerStore(other_dir).load().token == "secret"


def test_sync_routes(client):
    s = client.get("/api/sync/peer").json()
    assert s["paired"] is False and s["editable"] is True
    snap = client.get("/api/sync/snapshot").json()
    assert snap["version"] == 1 and snap["instance"]
    assert client.post("/api/sync/merge", json=snap).status_code == 400  # its own library
    assert client.post("/api/sync/now").status_code == 400
    assert client.put("/api/sync/remote", json={"on": True}).status_code == 400
    r = client.post("/api/sync/peer", json={"link": "not a link at all"})
    assert r.status_code == 400


def test_only_real_songs_playlists_and_folders_come_over(two):
    (a, ad), _ = two
    song, now = tr(1).model_dump(), time.time()
    bad = '"><img src=x onerror=alert(1)>'
    ch = merge(a, ad, {
        "version": 1, "instance": "other",
        "likes": [{"id": tr(1).id, "track": song, "liked_at": now}, {"id": bad, "track": {**song, "id": bad}, "liked_at": now}, {"id": tr(2).id, "track": "no", "liked_at": now}, "no", None],
        "folders": [{"id": "ok", "name": "Gym", "updated_at": now}, {"id": bad, "name": "x", "updated_at": now}, {"id": 5}],
        "playlists": [{"id": "fine-1", "name": "Fine", "updated_at": now, "folder_id": "ok", "origin_url": "javascript:alert(1)", "image": "data:x",
                       "items": [{"track": {**song, "url": "javascript:alert(1)", "cover": "https://a/b.jpg"}}, {"track": {**song, "id": bad}}, {"track": {"id": tr(3).id}}, 7]},
                      {"id": bad, "name": "Bad", "updated_at": now, "items": []}, {"id": "a\n", "updated_at": now}, {"id": "late", "updated_at": "soon", "items": {}}],
        "themes": [{"id": bad, "name": "T", "colors": {"night": "#000000", "star": "#ffffff", "beam": "#00aaff"}, "updated": now}],
        "gone": [{"kind": "like", "id": bad, "at": now}, {"kind": "what", "id": "x", "at": now}, {"kind": "like"}, {"kind": "playlist", "id": "fine-1", "at": float("nan")}],
    })
    assert (ch.likes, ch.folders, ch.playlists, ch.themes) == (1, 1, 1, 0)
    p = a.playlist("fine-1")
    assert [t.id for t in p["tracks"]] == [tr(1).id] and p["tracks"][0].url is None and p["tracks"][0].cover == "https://a/b.jpg" and not p["origin_url"] and not p["image"]
    assert [t.id for t in a.likes()] == [tr(1).id] and ThemeStore(ad).all() == []
    assert merge(a, ad, {"version": 1, "likes": 3, "playlists": "x", "gone": {}}).any() is False


def test_every_kind_of_song_still_syncs(two):
    (a, ad), (b, bd) = two
    ids = {"yt:dQw4w9WgXcQ": "youtube", "sc:123456": "soundcloud", "local:0a1b2c": "local", "pod:9f8e": "podcast", "plug:my-radio:aGVsbG8_d-": "plugin"}
    a.create_playlist("All", tracks=[Track(id=i, source=s, title="t", cover="/api/cover/x") for i, s in ids.items()])
    merge(b, bd, snapshot(a, ad))
    assert [t.id for t in b.playlist(b.playlists()[0]["id"])["tracks"]] == list(ids)


def test_a_library_has_to_come_as_one(client, monkeypatch):
    lib = '{"version": 1, "instance": "other"}'
    assert client.post("/api/sync/merge", content=lib, headers={"Content-Type": "application/json; charset=utf-8"}).status_code == 200
    for kind in ("text/plain", "application/x-www-form-urlencoded", ""):
        assert client.post("/api/sync/merge", content=lib, headers={"Content-Type": kind}).status_code == 415
    assert client.post("/api/sync/merge", json=[]).status_code == 400 and client.post("/api/sync/merge", content="{", headers={"Content-Type": "application/json"}).status_code == 400
    monkeypatch.setattr("pulsar.routes.sync.BIGGEST", 10)
    assert client.post("/api/sync/merge", content=lib, headers={"Content-Type": "application/json"}).status_code == 413


# ---- a restored backup, and undo, next to another PC -------------------------------------
def backups_of(db, d):
    return Backups(d, lambda: {"me": db})


def test_a_restored_backup_stays_restored(two, tmp_path):
    (a, ad), (b, bd) = two
    a.like(tr(1), 1000.0); a.like(tr(2), 2000.0)
    pid, fid = a.create_playlist("Summer", tracks=[tr(3), tr(4)]), a.create_folder("Box")
    other = a.create_playlist("Changed", tracks=[tr(5)])
    merge(b, bd, snapshot(a, ad))
    bk = backups_of(a, ad)
    made = bk.make("by hand")
    a.unlike(tr(1).id); a.delete_playlist(pid); a.delete_folder(fid); a.remove_from_playlist(other, 0)
    b.like(tr(9))
    merge(b, bd, snapshot(a, ad))
    merge(a, ad, snapshot(b, bd))
    time.sleep(0.01)
    bk.restore(made["name"])
    old = {**snapshot(b, bd)}
    old.pop("back")  # an older Pulsar on the other PC doesn't send this
    for snap in (old, snapshot(b, bd)):
        merge(a, ad, snap)
        assert {t.id for t in a.likes()} == {tr(1).id, tr(2).id, tr(9).id} and names(a) == ["Changed", "Summer"]
        assert [f["name"] for f in a.folders()] == ["Box"] and a.playlist(other)["count"] == 1
    merge(b, bd, snapshot(a, ad))
    assert b.liked_dates()[tr(1).id] == 1000.0 and names(b) == ["Changed", "Summer"] and b.playlist(other)["count"] == 1
    assert [f["name"] for f in b.folders()] == ["Box"]
    time.sleep(0.01)
    b.unlike(tr(1).id)  # deleting it after that counts again
    merge(a, ad, snapshot(b, bd))
    assert tr(1).id not in a.liked_ids()
    merge(b, bd, snapshot(a, ad))
    assert tr(1).id not in b.liked_ids()


def test_an_undone_unlike_isnt_taken_away_again(two):
    (a, ad), (b, bd) = two
    a.like(tr(1), 1000.0)
    merge(b, bd, snapshot(a, ad))
    gone = a.unlike(tr(1).id)
    merge(b, bd, snapshot(a, ad))
    time.sleep(0.01)
    a.restore_likes(gone)
    merge(a, ad, snapshot(b, bd))
    merge(b, bd, snapshot(a, ad))
    assert a.liked_dates() == b.liked_dates() == {tr(1).id: 1000.0}


def test_a_time_capsule_isnt_in_the_other_pcs_trash(two):
    (a, ad), (b, bd) = two
    pid = a.create_playlist("Secret", tracks=[tr(1)])
    merge(b, bd, snapshot(a, ad))
    cap = Capsules(Past(lambda: a))
    cap.seal(pid, time.time() + 86400)
    merge(b, bd, snapshot(a, ad))
    assert not b.playlists() and not keep.trash(b) and not keep.trash(a)
    assert cap.open_due(time.time() + 2 * 86400)[0]["id"] == pid
    merge(a, ad, snapshot(b, bd))
    merge(b, bd, snapshot(a, ad))
    assert [p["id"] for p in a.playlists()] == [p["id"] for p in b.playlists()] == [pid]


def test_a_file_moved_on_one_pc_keeps_its_like_on_the_other(two):
    """Both have the same file. Moved on a, it gets another id there; b's own copy is still where it was."""
    (a, ad), (b, bd) = two
    was, now = (Track(id=f"local:{x * 16}", source="local", title="Mine", artists=["Me"]) for x in "ab")
    row = "INSERT INTO local_tracks (id, path, mtime, title, artists, track_key) VALUES (?, ?, 1, 'Mine', '[\"Me\"]', 'mine|me')"
    for db, t in ((a, now), (b, was)):
        with db.conn() as c:
            cols = {r[1] for r in c.execute("PRAGMA table_info(local_tracks)")}
            c.execute(row if "track_key" in cols else "INSERT INTO local_tracks (id, path, mtime, title, artists) VALUES (?, ?, 1, 'Mine', '[\"Me\"]')", (t.id, f"/{t.id}.mp3"))
    b.like(was, 100.0)
    a.like(now, 100.0)
    with a.conn() as c:
        c.execute("INSERT INTO sync_gone (kind, id, at) VALUES ('like', ?, 200)", (was.id,))
    merge(b, bd, snapshot(a, ad))
    assert b.liked_ids() == {was.id}
    a.unlike(now.id)
    b2 = Track(id="local:" + "c" * 16, source="local", title="Other", artists=["Me"])
    b.like(b2, 100.0)
    with a.conn() as c:
        c.execute("INSERT INTO sync_gone (kind, id, at) VALUES ('like', ?, 200)", (b2.id,))
    merge(b, bd, snapshot(a, ad))
    assert b2.id not in b.liked_ids()  # unliking still goes across
