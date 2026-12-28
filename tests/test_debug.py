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
