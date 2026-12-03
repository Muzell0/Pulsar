from fastapi.testclient import TestClient

from pulsar.config import load_settings


def test_settings_roundtrip(client, settings, tmp_path, music_dir):
    s = client.get("/api/settings").json()
    assert s["editable"] and s["music_dirs"] == [str(music_dir)] and s["share"] is False

    assert client.put("/api/settings", json={"music_dirs": [str(tmp_path / "nope")]}).status_code == 400
    assert client.put("/api/settings", json={"audio_quality": "loud"}).status_code == 400

    r = client.put("/api/settings", json={"audio_quality": "best", "share": True}).json()
    assert r["restart_needed"] is True  # switching to other devices needs a restart
    saved = load_settings(settings.path)
    assert saved.audio_quality == "best" and saved.host == "0.0.0.0" and len(saved.token) >= 12
    old = saved.token

    tok = {"X-Pulsar-Token": saved.token}
    svg = client.get("/api/settings/pair.svg", headers=tok)
    assert svg.status_code in (200, 404)  # 404 only when the machine has no network address
    if svg.status_code == 200:
        assert svg.headers["content-type"].startswith("image/svg")

    client.put("/api/settings", json={"new_token": True}, headers=tok)
    assert load_settings(settings.path).token != old
    # the new token works immediately for other devices
    assert client.get("/api/player").status_code == 401
    assert client.get("/api/player", headers={"X-Pulsar-Token": load_settings(settings.path).token}).status_code == 200


def test_this_computer_never_needs_the_token(client, settings):
    settings.token = "secret-token"
    local = TestClient(client.app, client=("127.0.0.1", 50000))
    assert local.get("/api/player").status_code == 200
    assert client.get("/api/player").status_code == 401  # another device
    # and only this computer may change settings, even with the token
    remote = TestClient(client.app, client=("100.64.0.7", 50000))
    r = remote.put("/api/settings", json={"audio_quality": "best"}, headers={"X-Pulsar-Token": "secret-token"})
    assert r.status_code == 403
