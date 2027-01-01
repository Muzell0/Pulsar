"""Debugging: the flight recorder, what devices send in, the report, and that no secrets end up in it."""
import io
import json
import logging
import time
import zipfile

from pulsar import trace as tr


def test_secrets_are_taken_out():
    said = tr.hide(r'token=abcd1234efgh key: "sk-ant-999999" me@mail.com C:\Users\someone\Music /home/someone/x 93.184.216.34 Authorization: Bearer abcdefgh12345')
    for bad in ("abcd1234", "sk-ant", "me@mail", "someone", "93.184", "abcdefgh12345"):
        assert bad not in said, said
    assert "127.0.0.1" in tr.hide("at 127.0.0.1")


def test_a_home_folder_with_a_space_in_it_is_taken_out_whole():
    for path in (r"C:\Users\Mary O'Brien\Music\a.mp3", r"C:\\Users\\Mary O'Brien\\Music", "C:/Users/Mary O'Brien/Music", "file:///C:/Users/Mary%20O'Brien/Music", "/Users/Mary O'Brien/Music", r'"D:\Users\Mary"'):
        said = tr.hide(f"Couldn't open {path} today")
        assert "Mary" not in said and "Brien" not in said and "•••" in said and said.startswith("Couldn't open"), said
    assert "Music" in tr.hide(r"C:\Users\Mary Jones\Music")
    assert tr.hide("GET /api/users/list 200") == "GET /api/users/list 200"


def test_every_kind_of_network_address_is_taken_out():
    for ip in ("fd7a:115c:a1e0::1234:5678", "fe80::1c2d:3e4f:5a6b:7c8d%12", "2001:0db8:85a3:0000:0000:8a2e:0370:7334", "[2a00:1450:400e:80f::200e]:443", "::ffff:192.168.1.44", "a4:83:e7:11:22:33", "studio.tail1234.ts.net"):
        said = tr.hide(f"asked {ip} twice")
        assert not any(bit in said.lower() for bit in ("115c", "3e4f", "8a2e", "200e", "168", "e7:11", "studio", "tail1234")) and said.startswith("asked ") and said.endswith(" twice"), said
    for fine in ("08:53:25", "at ::1 and [::1]:8765", "2027-01-01 08:53:25", "std::move", "a: b: c: d: e: f: g: h: i", "01:02:03:04"):
        assert tr.hide(fine) == fine


def test_your_own_names_are_taken_out(monkeypatch):
    home = r"E:\Profiles\Mary Jones"
    monkeypatch.setattr(tr.getpass, "getuser", lambda: "mjones")
    monkeypatch.setattr(tr.socket, "gethostname", lambda: "MARYS-TOWER")
    monkeypatch.setattr(tr, "_mine", tr._own_names(home))
    monkeypatch.setattr(tr, "_home", tr._home_pattern(home))
    monkeypatch.setattr(tr, "_names", None)
    tr.know(["Zoë", "Al", "", None, "Music"])
    assert tr.hide(r"E:\Profiles\Mary Jones\Pulsar\x.db and e:/profiles/mary jones/x") == r"~\Pulsar\x.db and ~/x"
    assert tr.hide("Mary's iPhone, mjones on marys-tower, Zoë sent a song, Jones_backup") == "•••'s iPhone, ••• on •••, ••• sent a song, •••_backup"
    assert tr.hide("Music from Also Maryland") == "Music from Also Maryland"


def test_friends_and_profiles_stay_out_of_the_report(client, monkeypatch):
    st = client.app.state
    monkeypatch.setattr(tr, "_names", tr._names)
    st.trace.note("error", "Kasimira's song didn't start", "error", device="Tobiasz phone")  # before anyone knew the name
    monkeypatch.setattr(st.friends, "_all", lambda *states: [{"name": "Kasimira"}])
    st.people.profiles.all[0]["name"] = "Tobiasz"
    text = client.get("/api/debug/report").text
    assert "song didn't start" in text and "Kasimira" not in text and "Tobiasz" not in text
    z = zipfile.ZipFile(io.BytesIO(client.get("/api/debug/report.zip").content))
    for name in ("report.md", "events.jsonl"):
        assert b"Kasimira" not in z.read(name) and b"Tobiasz" not in z.read(name), name


def test_a_broken_answer_is_written_down_and_named(client, monkeypatch):
    monkeypatch.setattr(client.app.state.db, "playlists", lambda: 1 / 0)
    r = client.get("/api/library/summary")
    assert r.status_code == 500 and "ZeroDivisionError" in r.json()["detail"]
    client.get("/api/library/summary")
    monkeypatch.undo()
    p = client.get("/api/debug").json()["problems"][0]
    assert p["count"] == 2 and "test_debug.py" in p["data"]["stack"] and p["level"] == "error"
    assert client.get("/api/debug/events", params={"level": "error"}).json()["events"]


def test_devices_marks_and_the_report(client):
    batch = {"name": "iPhone", "about": {"browser": "Safari", "secure": True}, "events": [
        {"kind": "sound", "what": "Sound after 1.2 s", "ms": 1200, "song": "yt:x"}, {"kind": "page", "what": "It broke at main.js:1", "level": "error", "stack": "main.js:1 token=supersecret1"}]}
    assert client.post("/api/debug/from", json=batch, headers={"X-Pulsar-Client": "phone-1"}).json() == {"detail": False}
    assert client.post("/api/debug/from", json={"name": "x", "events": [{"kind": "a", "what": "y", "big": "z" * 20000}]}).status_code == 413
    client.post("/api/debug/mark", json={"text": "The music stopped", "device": "iPhone"})
    client.post("/api/debug/checkup", json={"name": "iPhone", "results": [{"name": "Notifications", "state": "bad", "detail": "Off"}]})
    d = client.get("/api/debug").json()
    assert d["devices"][0]["starts"] == {"count": 1, "usual": 1200, "worst": 1200}
    text = client.get("/api/debug/report").text
    assert "Marked: The music stopped" in text and "bad: Notifications (Off)" in text and "supersecret1" not in text
    with zipfile.ZipFile(io.BytesIO(client.get("/api/debug/report.zip").content)) as z:
        assert {"report.md", "events.jsonl"} <= set(z.namelist())


def test_detail_logs_and_starting_over(client, tmp_path):
    t = client.app.state.trace
    logging.getLogger("pulsar.somewhere").warning("odd thing")
    assert any("odd thing" in e["what"] for e in t.events)
    client.get("/api/player")
    assert not [e for e in t.events if e["kind"] == "request" and "/api/player" in e["what"]]
    client.put("/api/debug", json={"detail": True})
    client.get("/api/player")
    assert [e for e in t.events if e["kind"] == "request" and "/api/player" in e["what"]]
    t.flush()
    again = tr.Trace(t.folder)
    assert any("odd thing" in e["what"] and e["before"] for e in again.events)
    client.delete("/api/debug")
    assert client.get("/api/debug").json()["problems"] == [] and not t.path.exists()


def test_a_crash_is_noticed_the_next_time(tmp_path):
    a = tr.Trace(tmp_path, "1")
    a.opened()
    b = tr.Trace(tmp_path, "2")
    b.opened()
    assert any(e["kind"] == "crash" for e in b.events)
    b.closed()
    c = tr.Trace(tmp_path, "3")
    n = len([e for e in c.events if e["kind"] == "crash"])
    c.opened()
    assert len([e for e in c.events if e["kind"] == "crash"]) == n
    c.closed()


def test_who_pulsar_talks_to():
    c = tr.Calls()
    for h in ("rr1.googlevideo.com", "rr2.googlevideo.com", "127.0.0.1", "192.168.1.4", "example.org"):
        c.seen(h)
    got = {g["who"]: g["count"] for g in c.list()}
    assert got == {"YouTube": 2, "example.org": 1}
