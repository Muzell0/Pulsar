"""Your own files after they moved: likes, playlists, stars, notes, plays and the trash follow them."""
import shutil
import time

from pulsar import keep
from pulsar.models import Track
from pulsar.sources import local


def test_everything_follows_a_file_that_moved(client, music_dir, tmp_path):
    st, db = client.app.state, client.app.state.db
    one = next(t for t in db.local_tracks() if t.title == "First Light")
    two = next(t for t in db.local_tracks() if t.title == "Second Wind")
    db.like(one, 1000.0)
    pid, binned = db.create_playlist("Mine", tracks=[one, two]), db.create_playlist("Old", tracks=[one])
    sealed = db.create_playlist("Later", tracks=[two])
    db.delete_playlist(binned)
    st.capsules.seal(sealed, time.time() + 9e6)
    st.songs.set(one, {"stars": 4.5, "note": "the bridge"})
    st.songs.tag([one], add=["gym"])
    db.add_history(one)
    mia = st.people.create(name="Mia")
    hers = st.people.all[mia["id"]].db
    hers.like(one, 5.0)
    assert hers.is_liked(one)

    new = tmp_path / "another user" / "Songs"
    shutil.move(music_dir / "Artist A", new / "Artist A")
    shutil.move(music_dir / "Artist B" / "two.flac", new / "renamed.flac")  # the tags still tell
    st.settings.music_dirs = [new]
    assert client.post("/api/library/rescan").json()["moved"] == 2
    now = {t.title: t for t in db.local_tracks()}
    a, b = now["First Light"], now["Second Wind"]
    assert a.id != one.id and b.id != two.id
    assert db.liked_dates() == {a.id: 1000.0} and hers.liked_dates() == {a.id: 5.0} and hers.is_liked(a)
    assert [t.id for t in db.playlist(pid)["tracks"]] == [a.id, b.id] and db.playlist(pid)["tracks"][0].cover == a.cover
    assert st.songs.get(a.id)["stars"] == 4.5 and st.songs.get(a.id)["tags"] == ["gym"] and db.recent()[0].id == a.id
    keep.put_back(db, binned)
    st.capsules.open_due(now=time.time() + 1e7)
    assert db.playlist(binned)["tracks"][0].id == a.id and db.playlist(sealed)["tracks"][0].id == b.id
    assert client.post("/api/library/rescan").json()["moved"] == 0


def test_another_song_with_the_same_file_name_isnt_it(client, music_dir):
    from tests.conftest import make_tone
    db = client.app.state.db
    one = next(t for t in db.local_tracks() if t.title == "First Light")
    db.like(one)
    (music_dir / "Artist A" / "one.mp3").unlink()
    make_tone(music_dir / "Somewhere" / "one.mp3", "Other Song", "Artist Z", "Else")
    assert local.scan(db, [music_dir])["moved"] == 0
    assert db.liked_ids() == {one.id} and isinstance(db.likes()[0], Track)


def test_track_one_of_another_album_isnt_it(client, music_dir):
    """01.mp3 in a folder CD1, about as long, is somebody else's song."""
    from tests.conftest import make_tone
    db = client.app.state.db
    for album, title, who in (("Kid", "Creeping", "Band A"), ("Nineteen", "Hi There", "Band B")):
        make_tone(music_dir / album / "CD1" / "01.mp3", title, who, album)
    local.scan(db, [music_dir])
    one = next(t for t in db.local_tracks() if t.title == "Creeping")
    db.like(one)
    shutil.rmtree(music_dir / "Kid")
    assert local.scan(db, [music_dir])["moved"] == 0 and db.liked_ids() == {one.id}
