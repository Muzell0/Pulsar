"""Syncing two Pulsars (sync.py): your main PC and another PC."""
import asyncio
import time

import httpx
import pytest

from pulsar.db import Database
from pulsar.models import Track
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
