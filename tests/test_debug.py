"""Debugging: the flight recorder, what devices send in, the report, and that no secrets end up in it."""
import asyncio
import datetime
import email.utils
import io
import json
import logging
import socket
import ssl
import subprocess
import sys
import threading
import time
import zipfile
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from pulsar import checkpc, diagnostics, outgoing, webengine
from pulsar import trace as tr
from pulsar.outgoing import Calls
from pulsar.plain import KNOWN, explain
from pulsar.pulse import Pulse
from pulsar.sources import tools
from tests.test_out import WEB, node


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


# ---- what leaves this PC ----
def test_who_pulsar_talks_to_and_how_much(tmp_path):
    now = [time.mktime((2027, 1, 20, 12, 0, 0, 0, 0, -1))]
    c = Calls(clock=lambda: now[0])
    for h in ("rr1.googlevideo.com", "rr2.googlevideo.com", "127.0.0.1", "192.168.1.4", "fd7a::1", "tv.local", "nas", "example.org"):
        c.add(h, 1, 100, 5000)
    c.seen("lrclib.net")
    got = {g["who"]: (g["count"], g["sent"], g["got"]) for g in c.list()}
    assert got == {"YouTube": (2, 200, 10000), "example.org": (1, 100, 5000), "LRCLIB": (0, 0, 0)}
    c.keep(tmp_path)
    now[0] += 3 * 86400
    c.add("example.org", 1, 1, 1)
    c.save()
    again = Calls(clock=lambda: now[0])
    again.add("example.org", 1, 1, 1)  # counted before the file was read
    again.keep(tmp_path)
    of = lambda days: {g["who"]: g["sent"] for g in again.list(days)}
    assert of(1) == {"example.org": 2} and of(7) == {"YouTube": 200, "example.org": 102, "LRCLIB": 0}
    now[0] += 29 * 86400
    assert of(30) == {"example.org": 2}
    for i in range(40):
        now[0] += 86400
        again.add("example.org", 1)
    assert len(again.days) == 30
    (tmp_path / "outgoing.json").write_text('{"days": {"x": 3}}')
    Calls().keep(tmp_path)  # a broken file is no reason not to start


def test_the_sizes_are_the_real_ones(tmp_path, monkeypatch):
    """A real encrypted connection on this PC, both ways Python makes them."""
    key, cert = tmp_path / "k.pem", tmp_path / "c.pem"
    _certificate(key, cert)
    monkeypatch.setattr(outgoing, "CALLS", c := Calls())
    there = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    there.load_cert_chain(cert, key)
    here = ssl.create_default_context(cafile=str(cert))
    outgoing.watch()

    async def go():
        async def answer(r, w):
            await r.readexactly(3000)
            w.write(b"y" * 70000)
            await w.drain()
            w.close()
        srv = await asyncio.start_server(answer, "127.0.0.1", 0, ssl=there)
        port = srv.sockets[0].getsockname()[1]
        r, w = await asyncio.open_connection("127.0.0.1", port, ssl=here, server_hostname="songs.example.org")
        w.write(b"x" * 3000)
        assert len(await r.read(-1)) == 70000
        w.close()

        def plainly():
            with socket.create_connection(("127.0.0.1", port)) as s, here.wrap_socket(s, server_hostname="songs.example.org") as t:
                t.sendall(b"x" * 3000)
                n, buf = 0, bytearray(9000)
                while got := t.recv_into(buf):
                    n += got
                return n
        assert await asyncio.to_thread(plainly) == 70000
        srv.close()
    asyncio.run(go())
    g = c.list()[0]
    assert (g["who"], g["count"], g["sent"], g["got"]) == ("songs.example.org", 2, 6000, 140000)


def _certificate(key, cert):
    import datetime
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    k, name, now = ec.generate_private_key(ec.SECP256R1()), x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "test")]), datetime.datetime.now(datetime.timezone.utc)
    c = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(k.public_key()).serial_number(7).not_valid_before(now - datetime.timedelta(days=1))
         .not_valid_after(now + datetime.timedelta(days=2)).add_extension(x509.SubjectAlternativeName([x509.DNSName("songs.example.org")]), False)
         .add_extension(x509.BasicConstraints(True, None), True).sign(k, hashes.SHA256()))
    key.write_bytes(k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    cert.write_bytes(c.public_bytes(serialization.Encoding.PEM))


# ---- speed over time ----
def test_a_day_of_samples_goes_on_after_a_restart(tmp_path):
    now, t = [1_800_000_000.0], tr.Trace(tmp_path)
    p = Pulse(t, lambda: 200, clock=lambda: now[0], work=lambda: 0)
    for i in range(26 * 60):
        now[0] += 60
        t.late = 2.5 if i == 1000 else 0.01
        p.sample(window=500 if i % 5 == 0 else None)
    assert len(p.samples) == 1440 and t.late == 0
    rows = p.rows()
    assert len(rows) <= 288 and max(r[4] for r in rows) == 2500 and rows[0][0] > now[0] - 86400 and rows[5][1:3] == [200, 500]
    assert "program 200 to 200 MB, highest 200" in p.summary() and "longest wait 2500 ms" in p.summary()
    tmp_path.mkdir(exist_ok=True)
    p.save()
    now[0] += 3600
    q = Pulse(t, lambda: 210, clock=lambda: now[0], work=lambda: 0)
    q.sample()
    q.load()
    assert q.samples[-1][1] == 210 and q.samples[0][1] == 200 and len(q.samples) < 1440
    (tmp_path / "pulse.json").write_text("[[1,")
    Pulse(t, lambda: 1).load()
    assert Pulse(t, lambda: 1).summary() == ""


def test_the_app_measures_itself(client):
    client.app.state.pulse.sample()
    assert len(client.get("/api/debug/pulse").json()["samples"][0]) == 5


# ---- one timeline ----
def test_what_a_phone_tells_later_lands_where_it_happened(client):
    """The phone's clock is an hour ahead, and it was out of reach for five minutes."""
    t, now = client.app.state.trace, time.time()
    t._put("log", "the PC was busy", "warn", {}, now - 200)
    t.note("log", "just now", "warn")
    phone = (now + 3600) * 1000
    client.post("/api/debug/from", json={"name": "iPhone", "now": phone, "events": [
        {"kind": "network", "what": "early on", "level": "warn", "when": phone - 300_000}, {"kind": "network", "what": "a minute ago", "level": "warn", "when": phone - 60_000}]})
    got = [e for e in client.get("/api/debug/events").json()["events"] if e["what"] in ("the PC was busy", "just now", "early on", "a minute ago")]
    assert [e["what"] for e in got] == ["early on", "the PC was busy", "a minute ago", "just now"]
    assert abs(got[0]["at"] - (now - 300)) < 5 and "when" not in got[0]["data"] and [e["n"] for e in got] != sorted(e["n"] for e in got)
    client.post("/api/debug/from", json={"name": "Old page", "events": [{"kind": "page", "what": "from before this update", "late_s": 120, "when": phone}]})
    assert abs(next(e for e in t.events if "before this update" in e["what"])["at"] - (now - 120)) < 5
    text = client.get("/api/debug/report").text
    assert text.rindex("early on") < text.rindex("the PC was busy") < text.rindex("just now")


def test_only_one_devices_lines(client):
    t = client.app.state.trace
    t.note("log", "on the PC", "warn")
    client.post("/api/debug/from", json={"name": "iPhone", "events": [{"kind": "page", "what": "on the phone", "level": "warn"}]})
    r = client.get("/api/debug/events", params={"device": "iPhone"}).json()
    assert [e["what"] for e in r["events"]] == ["on the phone"] and r["devices"] == ["This PC", "iPhone"]
    assert "on the phone" not in [e["what"] for e in client.get("/api/debug/events", params={"device": "This PC"}).json()["events"]]


# ---- the steps before ----
def test_the_steps_before_a_problem_are_there_with_detail_off(client):
    t, asked = client.app.state.trace, []
    t.clear()
    client.get("/api/player")
    assert not [e for e in t.events if e["kind"] == "request"] and t.just
    t.just.appendleft((t.clock() - 200, "request", "long before", {}))
    t.ask = lambda: asked.append(1)
    t.note("error", "It broke", "error")
    said = [e["what"] for e in t.rows()]
    assert said[-1] == "It broke" and any("/api/player answered 200" in s for s in said[:-1]) and "long before" not in said and asked == [1]
    n = len(t.events)
    client.get("/api/player")
    t.note("log", "nothing much", "warn")  # not a reason to write everything down
    assert len(t.events) == n + 1
    client.post("/api/debug/mark", json={"text": "here"})
    assert len(asked) == 2 and sum("/api/player answered" in e["what"] for e in t.events) == 2


def test_a_problem_that_repeats_doesnt_write_everything_down(client):
    t = client.app.state.trace
    t.clear()
    for i in range(40):
        t.note("request", f"step {i}", "debug")
        t.note("error", f"again {i}", "error")
    assert sum(e["what"].startswith("step") for e in t.events) == 10


def test_a_window_keeps_its_own_steps_until_something_goes_wrong():
    a = node(f"""const sent = []; document.getElementsByTagName = () => []; Object.assign(globalThis, {{ innerWidth: 1, innerHeight: 1, devicePixelRatio: 1, isSecureContext: true }});
globalThis.fetch = async (u, o) => {{ sent.push(...JSON.parse(o.body).events.map((e) => e.what)); return {{ ok: true, json: async () => ({{ detail: false }}) }}; }};
const t = await import("{(WEB / 'js/trace.js').as_uri()}");
t.note("page", "Opened #/library", "debug"); t.note("network", "odd", "warn");
await t.send();
const before = [...sent];
const real = Date.now; Date.now = () => real() - 100000; t.note("click", "Pressed something long ago", "debug"); Date.now = real;
t.note("click", "Pressed play", "debug"); t.note("freeze", "The page froze", "warn");
await t.send();
const frozen = sent.slice(before.length);
t.note("click", "Pressed next", "debug"); t.keep(); await t.send();
console.log(JSON.stringify([before, frozen, sent.slice(before.length + frozen.length)])); process.exit(0);""")
    assert a == [["odd"], ["Opened #/library", "Pressed play", "The page froze"], ["Pressed next"]]


def test_a_window_that_only_grows_is_noticed():
    assert node(f"""const {{ grows }} = await import("{(WEB / 'js/trace.js').as_uri()}");
const up = Array.from({{ length: 12 }}, (_, i) => 100 + i * 12), dips = up.map((n, i) => (i === 6 ? 90 : n));
console.log(JSON.stringify([grows(up), grows(up.slice(1)), grows(dips), grows(up.map((n) => n / 4))])); process.exit(0);""") == [True, False, False, False]


# ---- errors nobody sees ----
@pytest.fixture
def hooks(monkeypatch):
    for where, name in ((sys, "excepthook"), (threading, "excepthook"), (sys, "unraisablehook")):
        monkeypatch.setattr(where, name, getattr(where, name))
    diagnostics._hear_everything()


def test_errors_outside_every_answer_are_written_down(client, hooks):
    t = client.app.state.trace
    th = threading.Thread(target=lambda: 1 / 0, name="a-helper")
    th.start(), th.join()
    try:
        raise KeyError("the main program")
    except KeyError as e:
        sys.excepthook(type(e), e, e.__traceback__)

    class Bad:
        def __del__(self):
            raise ValueError("while tidying")
    b = Bad()
    del b
    said = " | ".join(p["what"] for p in t.problems())
    assert "a-helper stopped: ZeroDivisionError" in said and "the main program" in said and "while tidying" in said


def test_the_servers_own_errors_reach_the_log():
    """uvicorn has a log of its own unless it's told not to."""
    here = Path(tr.__file__).parent
    for name in ("__main__.py", "desktop.py"):
        for line in (here / name).read_text(encoding="utf-8").splitlines():
            if "uvicorn.run(" in line or "uvicorn.Config(" in line:
                assert "log_config=None" in line, line


def test_an_error_that_was_caught_isnt_told_twice(client):
    t = client.app.state.trace
    try:
        1 / 0
    except ZeroDivisionError as e:
        t.caught("A job stopped", e)
        logging.getLogger("uvicorn.error").error("Exception in ASGI application", exc_info=e)
    assert sum("ZeroDivisionError" in e["what"] for e in t.events) == 1


def test_a_song_that_cant_be_sent_says_why(client):
    client.app.state.youtube.resolve = lambda *a, **k: (_ for _ in ()).throw(httpx.ConnectError("no"))
    client.get("/api/stream/yt:gone0000000")
    assert any(p["kind"] in ("request", "error") and "/api/stream/" in p["what"] for p in client.app.state.trace.problems())


def test_youtube_trouble_is_in_the_list(client):
    for _ in range(3):
        client.app.state.health.note("bad", "nope")
    p = next(p for p in client.app.state.trace.problems() if p["what"] == "Songs from YouTube aren't starting")
    assert p["level"] == "error" and "Update the YouTube helpers" in p["data"]["fix"]


def test_the_web_engines_crash_is_written_down_and_mended(tmp_path):
    t, did = tr.Trace(tmp_path), []
    assert webengine.Mender(t.note, lambda: did.append("reload"), lambda: did.append("restart")).failed(webengine.PAGE, "Crashed", 5) == "reload"
    assert did == ["reload"] and t.problems()[0]["what"] == "The web engine crashed" and t.problems()[0]["data"]["kind"] == webengine.PAGE


# ---- crashes ----
START = """import os, sys, time
from pathlib import Path
from pulsar import trace
t = trace.Trace(Path(sys.argv[1]), sys.argv[2])
t.opened()
print("up", flush=True)
sys.stdin.readline()
if sys.argv[3] == "crash":
    import ctypes
    ctypes.string_at(0)
t.closed()
"""


def test_two_starts_close_together_keep_each_others_crash(tmp_path):
    go = lambda v, how: subprocess.Popen([sys.executable, "-c", START, str(tmp_path), v, how], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    first = go("1.0", "crash")
    assert first.stdout.readline() == "up\n"
    second = go("1.1", "close")
    assert second.stdout.readline() == "up\n"
    first.communicate("\n")
    assert first.returncode
    second.communicate("\n")
    t = tr.Trace(tmp_path, "1.2")
    assert not [e for e in t.events if e["kind"] == "crash"]  # the second saw the first was still going
    t.opened()
    e = [e for e in t.events if e["kind"] == "crash"]
    assert len(e) == 1 and "Pulsar 1.0" in e[0]["what"] and "it crashed" in e[0]["what"] and "string_at" in e[0]["data"]["stack"]
    t.closed()
    assert not list(tmp_path.glob("running*")) and not list(tmp_path.glob("crash*"))


def test_trouble_since_the_last_update(tmp_path):
    a = tr.Trace(tmp_path, "1.0")
    a.note("error", "old trouble", "error")
    a.opened(), a.closed()
    assert a.since_update() is None
    b = tr.Trace(tmp_path, "1.1")
    b.opened()
    b.note("error", "old trouble", "error"), b.note("error", "new trouble", "error"), b.closed()
    for t in (b, tr.Trace(tmp_path, "1.1")):
        if t is not b:
            t._which_version()
        u = t.since_update()
        assert (u["from"], u["to"], [n["what"] for n in u["new"]]) == ("1.0", "1.1", ["new trouble"])


# ---- the report ----
def test_the_report_starts_with_what_matters(client):
    st, t = client.app.state, client.app.state.trace
    t.clear()
    t.updated = {"from": "0.1", "to": "0.2", "at": time.time() - 60}
    client.post("/api/debug/from", json={"name": "iPhone", "events": []}, headers={"X-Pulsar-Client": "ph"})
    for _ in range(3):
        t.note("error", "Saving broke: OperationalError: database or disk is full", "error")
    t.checked({"name": "Pulsar on your PC", "at": time.time(), "results": [{"name": "This PC's clock", "state": "bad", "detail": "It's 9 minutes off"}]})
    st.pulse.sample(), st.pulse.sample()
    text = client.get("/api/debug/report", headers={"X-Pulsar-Client": "ph"}).text
    short = text[text.index("## In short"):text.index("## Problems")]
    for said in ("made on: iPhone", "Updated from 0.1 to 0.2", "First new error after it", "3x Saving broke", "This PC's disk is full", "This PC's clock: It's 9 minutes off", "Speed over"):
        assert said in short, said
    assert "- Crossfade: 0 s" in text and "- Sharing with other devices: off" in text
    assert text.index("## Problems") < text.index("## Settings that matter") < text.index("## Last events")


def test_the_report_stays_small_enough_to_paste(client):
    t = client.app.state.trace
    for i in range(60):
        t.note("error", f"Trouble of kind {chr(65 + i % 26)}{chr(97 + i // 26)}", "error", stack="x = 1\n" * 900)
    for i in range(3000):
        t.note("request", f"GET /api/something/{i} answered 404 in 3 ms: {'why ' * 40}", "info")
    client.post("/api/debug/mark", json={"text": "right here"})
    text = client.get("/api/debug/report").text
    assert 30_000 < len(text) < 61_000 and "more left out" in text and "Marked: right here" in text and "## Settings that matter" in text
    last = text[text.index("## Last events"):]
    assert "something/2999" in last and "something/2800" not in last
    from pulsar import report
    assert len(report.make(t, room=8000)) < 8100


def test_problems_come_with_everyday_words(client):
    say = lambda *a: (explain(*a) or {}).get("plain")
    assert say("log", "x", {"stack": "Traceback\nOSError: [Errno 28] No space left on device"}) == "This PC's disk is full"
    assert "couldn't get through" in say("log", "sources.youtube: Search failed: <urlopen error [Errno -2] Name or service not known>")
    assert "damaged" in say("error", "Saving: DatabaseError: database disk image is malformed")
    assert "allowed" in say("error", "PermissionError: [WinError 5] Access is denied")
    assert "fetched" in say("request", "GET /api/stream/{track_id} answered 502 in 9 ms: gone")
    assert say("log", "something odd") is None
    for kinds, looks, plain, fix in KNOWN:
        assert plain[0].isupper() and not plain.endswith(".") and fix.endswith("."), plain
    client.app.state.trace.note("error", "Saving: OperationalError: database or disk is full", "error")
    p = client.get("/api/debug").json()["problems"][0]
    assert p["plain"] == "This PC's disk is full" and "until there's room" in p["fix"] and "OperationalError" in p["what"]


# ---- the PC's own check-up ----
def test_the_pc_checks_itself(client, monkeypatch):
    st = client.app.state
    at = email.utils.format_datetime(datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(minutes=10), usegmt=True)
    st.http = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(204, headers={"date": at})))
    monkeypatch.setattr(tools, "deno_path", lambda: None)
    r = client.post("/api/debug/pc").json()
    by = {x["name"]: x for x in r["results"]}
    assert by["Pulsar's folder"]["state"] in ("ok", "warn") and by["Your library"]["state"] == "ok" and by["Internet"]["state"] == "ok"
    assert by["This PC's clock"]["state"] == "bad" and "10 minutes off" in by["This PC's clock"]["detail"]
    assert by["Helper programs"]["state"] == "bad" and "Deno won't run" in by["Helper programs"]["detail"] and "ffmpeg won't" not in by["Helper programs"]["detail"]
    assert by["Other devices"]["state"] == "skip" and by["Your other PC"]["state"] == "skip"
    assert client.get("/api/debug").json()["checks"][0]["name"] == checkpc.NAME
    assert "bad: This PC's clock" in client.get("/api/debug/report").text

    def gone(r):
        raise httpx.ConnectError("no")
    st.http = httpx.AsyncClient(transport=httpx.MockTransport(gone))
    by = {x["name"]: x for x in client.post("/api/debug/pc").json()["results"]}
    assert by["Internet"]["state"] == "bad" and by["This PC's clock"]["state"] == "skip"


def test_what_the_check_up_says_when_things_are_wrong(tmp_path, monkeypatch):
    use = lambda free: monkeypatch.setattr(checkpc.shutil, "disk_usage", lambda p: SimpleNamespace(free=free))
    use(100e6)
    assert checkpc.folder(tmp_path)["state"] == "bad" and "100 MB" in checkpc.folder(tmp_path)["detail"]
    use(2e9)
    assert checkpc.folder(tmp_path)["state"] == "warn"
    use(0)
    monkeypatch.setattr(Path, "write_bytes", lambda *a: (_ for _ in ()).throw(OSError(28, "No space left on device")))
    assert "disk is full" in checkpc.folder(tmp_path)["detail"]
    monkeypatch.undo()
    (tmp_path / "me.db").write_bytes(b"SQLite format 3\0" + b"junk" * 2000)
    assert checkpc.library([tmp_path / "me.db"])["state"] == "bad" and checkpc.library([tmp_path / "none.db"])["state"] == "ok"
    monkeypatch.setitem(checkpc.IN_USE, "version", "2026.10.1")
    fine = {"light": "ok", "title": "", "text": ""}
    assert checkpc.helper(fine, None, datetime.date(2026, 10, 20))["state"] == "ok" and "92 days" in checkpc.helper(fine, None, datetime.date(2027, 1, 1))["detail"]
    assert checkpc.helper({"light": "red", "title": "Songs from YouTube aren't starting", "text": "x", "fix": "helpers"}, None)["state"] == "bad"
    assert checkpc.network(True, 1, [])["state"] == "bad" and checkpc.network(True, 1, ["127.0.0.1"])["state"] == "bad" and checkpc.network(False, 1, [])["state"] == "skip"
    link = lambda **s: SimpleNamespace(status=lambda: {"tailscale": True, "ready": True, "url": None, **s})
    assert [checkpc.secure(link(**s), True)["state"] for s in ({"url": "https://x"}, {"tailscale": False}, {"ready": False}, {})] == ["ok", "skip", "warn", "warn"]
    peer = SimpleNamespace(paired=True, url="http://127.0.0.1:1", token="x", last_sync=1, last_error=None)
    assert "doesn't answer" in checkpc.other_pc(peer)["detail"]
