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


def test_phone_pairing_with_code(client, settings):
    local = TestClient(client.app, client=("127.0.0.1", 50000))
    phone = TestClient(client.app, client=("192.168.1.50", 50000))
    # no sharing yet: no code, pairing refused
    assert local.get("/api/settings").json()["pair_code"] is None
    assert phone.post("/api/pair", json={"code": "123456"}).status_code == 403

    local.put("/api/settings", json={"share": True})
    code = local.get("/api/settings").json()["pair_code"]
    assert len(code) == 6 and code.isdigit()
    assert phone.get("/api/settings").status_code == 401  # a phone can't even read settings without the token
    assert phone.get("/api/player").status_code == 401

    wrong = "000000" if code != "000000" else "111111"
    r = phone.post("/api/pair", json={"code": wrong})
    assert r.status_code == 403 and "4 tries left" in r.json()["detail"]
    token = phone.post("/api/pair", json={"code": code}).json()["token"]
    assert token == settings.token
    assert phone.get("/api/player", headers={"X-Pulsar-Token": token}).status_code == 200
    # one use only
    assert phone.post("/api/pair", json={"code": code}).status_code == 403


def test_pair_code_locks_after_five_misses(client):
    local = TestClient(client.app, client=("127.0.0.1", 50000))
    phone = TestClient(client.app, client=("192.168.1.50", 50000))
    local.put("/api/settings", json={"share": True})
    code = local.get("/api/settings").json()["pair_code"]
    wrong = "000000" if code != "000000" else "111111"
    for _ in range(5):
        phone.post("/api/pair", json={"code": wrong})
    assert phone.post("/api/pair", json={"code": code}).status_code == 403  # burned, guessing is pointless
    fresh = local.get("/api/settings").json()["pair_code"]
    assert phone.post("/api/pair", json={"code": fresh}).status_code == 200  # the PC hands out a new one


def test_manifest_opens_home_screen_app_unlocked(client, settings):
    plain = client.get("/manifest.webmanifest").json()
    assert plain["start_url"] == "./#/home" and plain["name"] == "Pulsar"
    settings.token = "tok-123"
    assert client.get("/manifest.webmanifest?token=wrong").json()["start_url"] == "./#/home"
    assert client.get("/manifest.webmanifest?token=tok-123").json()["start_url"] == "./?token=tok-123#/home"


def test_a_broken_settings_file_from_windows_keeps_every_good_setting(tmp_path):
    f = tmp_path / "pulsar.toml"
    f.write_bytes(b'host = "0.0.0.0"\r\ntoken = "abc"\r\nport = 9000\r\ndata_dir = "here"\r\n  "left/over",\r\n]\r\n')
    s = load_settings(f)
    assert (s.host, s.token, s.port, s.data_dir) == ("0.0.0.0", "abc", 9000, tmp_path / "here")


def test_a_broken_settings_file_never_stops_pulsar(tmp_path):
    f = tmp_path / "pulsar.toml"
    text = 'host = "0.0.0.0"\ntoken = "abc"\nport = 9000\nmusic_dirs = ["C:\\Music", "D:\\New"]\naudio_quality = best\ndata_dir = "here"\n  "left/over",\n]\n'
    f.write_text(text)
    s = load_settings(f)
    assert (s.host, s.token, s.port, s.audio_quality) == ("0.0.0.0", "abc", 9000, "compat")
    assert [d.name for d in s.music_dirs] == ["Music", "New"]
    assert s.data_dir == tmp_path / "here" and (tmp_path / "pulsar.toml.broken").read_text() == text
    f.write_text('host = "0.0.0.0"\ntoken = oops\n')
    assert load_settings(f).host == "127.0.0.1"  # without its secret it isn't open to everyone
    f.write_bytes(b"\xef\xbb\xbf" + b'port = 9001\nwhisper_model = "huge"\n')  # saved by Notepad
    assert load_settings(f).port == 9001 and load_settings(f).whisper_model == "small"
