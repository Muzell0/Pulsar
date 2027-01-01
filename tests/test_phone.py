"""The secure link, notifications, songs saved on the phone, and "What song is this?"."""
import json
import shutil
import struct
import subprocess
from pathlib import Path

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi.testclient import TestClient

from pulsar import push
from pulsar.app import create_app
from pulsar.config import Settings
from pulsar.models import Track
from pulsar.securelink import LinkError, SecureLink

from .conftest import FakeSoundCloud, FakeYouTube

WEB = Path(__file__).parent.parent / "pulsar" / "web"


@pytest.fixture
def make(tmp_path):
    def _make(client=("192.168.1.9", 5000), token="secret-token", headers=None, **kw):
        app = create_app(Settings(host="0.0.0.0", token=token, music_dirs=[], data_dir=tmp_path / "data", path=tmp_path / "p.toml", **kw), youtube=FakeYouTube(), soundcloud=FakeSoundCloud(), scan_on_start=False)
        app.state.secure._find = lambda: None  # never this computer's own Tailscale
        return TestClient(app, client=client, headers=headers or {"X-Pulsar-Token": token}), app
    return _make


# ---------- the secure link ----------
class Tailscale:
    def __init__(self, name="pc.tail1.ts.net.", refuse="", serving=None):
        self.name, self.refuse, self.serving, self.asked = name, refuse, serving or {}, []

    def __call__(self, args):
        self.asked.append(args)
        if args[0] == "status":
            return 0, json.dumps({"BackendState": "Running" if self.name else "NeedsLogin", "Self": {"DNSName": self.name}})
        if args[:2] == ["serve", "status"]:
            return 0, json.dumps(self.serving)
        if args[-1] == "off":
            self.serving = {}
            return 0, ""
        if self.refuse:
            return 1, self.refuse
        port = args[2].split("=")[1]
        self.serving = {"TCP": {port: {"HTTPS": True}}, "Web": {f"{self.name.rstrip('.')}:{port}": {"Handlers": {"/": {"Proxy": args[3]}}}}}
        return 0, "Available within your tailnet"


def test_the_secure_link_turns_on_and_off():
    ts = Tailscale()
    link = SecureLink(lambda: 8777, ts, lambda: "tailscale")
    assert link.status() == {"tailscale": True, "ready": True, "url": None}
    assert link.turn_on()["url"] == link.url == "https://pc.tail1.ts.net"
    assert not any("funnel" in a for a in ts.asked)
    assert link.turn_off()["url"] is None and link.url is None


def test_the_secure_link_leaves_your_other_things_alone():
    ts = Tailscale(serving={"TCP": {"443": {"HTTPS": True}}, "Web": {"pc.tail1.ts.net:443": {"Handlers": {"/": {"Proxy": "http://127.0.0.1:3000"}}}}})
    link = SecureLink(lambda: 8777, ts, lambda: "tailscale")
    assert link.status()["url"] is None and link.turn_on()["url"] == "https://pc.tail1.ts.net:8443"


def test_a_phone_on_your_own_network_counts_as_home(make):
    phones = {"100.64.0.2": "192.168.1.30:41641", "100.64.0.3": "81.2.69.160:3333", "100.64.0.4": "", "100.64.0.5": "[fe80::1%eth0]:41641"}
    asked = []

    def ts(args):
        asked.append(args)
        return 0, json.dumps({"Peer": {ip: {"TailscaleIPs": [ip], "CurAddr": at} for ip, at in phones.items()}})
    link = SecureLink(lambda: 8777, ts, lambda: "tailscale")
    assert [link.near(ip) for ip in (*phones, "100.64.0.9")] == [True, False, None, True, None]
    assert len(asked) == 1, "asked once for all of them"
    assert SecureLink(lambda: 8777, ts, lambda: None).near("100.64.0.2") is None
    c, app = make(client=("127.0.0.1", 1))
    app.state.secure = link
    assert c.get("/api/secure/near", headers={"host": "pc.tail1.ts.net", "x-forwarded-for": "100.64.0.2", "X-Pulsar-Token": "secret-token"}).json() == {"home": True}


def test_what_the_secure_link_says_when_it_cannot():
    with pytest.raises(LinkError, match="Install Tailscale"):
        SecureLink(lambda: 1, Tailscale(), lambda: None).turn_on()
    with pytest.raises(LinkError, match="sign in"):
        SecureLink(lambda: 1, Tailscale(name=""), lambda: "x").turn_on()
    with pytest.raises(LinkError) as e:
        SecureLink(lambda: 1, Tailscale(refuse="Serve is not enabled on your tailnet.\nTo enable, visit:\n\n  https://login.tailscale.com/f/serve?node=abc\n"), lambda: "x").turn_on()
    assert e.value.url == "https://login.tailscale.com/f/serve?node=abc"


def test_visits_through_tailscale_need_the_token(make):
    c, app = make(client=("127.0.0.1", 5000), headers={"X-Nothing": "1"})
    with c:
        assert c.get("/api/settings").status_code == 200  # this PC itself
        for heads in ({"X-Forwarded-For": "100.1.2.3"}, {"Host": "pc.tail1.ts.net"}, {"Tailscale-User-Login": "a"}):
            assert c.get("/api/settings", headers=heads).status_code == 401
        r = c.get("/api/secure", headers={"X-Forwarded-For": "100.1.2.3", "X-Pulsar-Token": "secret-token"})
        assert r.json() == {"here": False, "url": None}
        assert c.put("/api/secure", json={"on": True}, headers={"Host": "pc.tail1.ts.net", "X-Pulsar-Token": "secret-token"}).status_code == 403
        app.state.secure.url = "https://pc.tail1.ts.net"
        assert c.get("/api/settings").json()["pair_url"].startswith("https://pc.tail1.ts.net/?token=")
        r = c.put("/api/secure", json={"on": True}).json()
        assert "Install Tailscale" in r["error"] and r["fix"].startswith("https://tailscale.com")


def test_the_link_is_no_way_in_once_sharing_is_off(make):
    c, _ = make(client=("127.0.0.1", 5000), token="", headers={"X-Forwarded-For": "100.1.2.3"})
    with c:
        assert c.get("/api/settings").status_code == 403


# ---------- notifications ----------
def test_the_note_locks_the_way_the_standard_says():
    """The worked example in RFC 8291, appendix A."""
    key = lambda t: ec.derive_private_key(int.from_bytes(push.unb64(t), "big"), ec.SECP256R1())
    out = push.lock(b"When I grow up, I want to be a watermelon",
                    push.unb64("BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4"), push.unb64("BTBZMqHH6r4Tts7J_aSIgg"),
                    key("yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"), push.unb64("DGv6ra1nlYgDCS1FRnbzlw"))
    assert push.b64(out) == ("DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A_yl95bQpu6cVPT"
                             "pK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN")


def test_only_real_notification_services():
    ok = ["https://web.push.apple.com/abc", "https://fcm.googleapis.com/fcm/send/x", "https://updates.push.services.mozilla.com/wpush/v2/x", "https://db5p.notify.windows.com/w/?t=1"]
    bad = ["http://web.push.apple.com/a", "https://192.168.1.1/x", "https://evil.example/push.apple.com", "https://web.push.apple.com.evil.example/", "https://web.push.apple.com:8443/x", "https://a@web.push.apple.com/"]
    assert all(map(push.known_service, ok)) and not any(map(push.known_service, bad))


def test_notifications_reach_the_phone_that_wants_them(make):
    c, app = make()
    got, answer = [], [201]

    def service(r: httpx.Request):
        got.append(r)
        return httpx.Response(answer[0])
    with c:
        app.state.http = httpx.AsyncClient(transport=httpx.MockTransport(service))
        phone, auth = ec.generate_private_key(ec.SECP256R1()), b"0123456789abcdef"
        me = {"endpoint": "https://web.push.apple.com/one", "p256dh": push.b64(push.point(phone.public_key())), "auth": push.b64(auth), "name": "iPhone", "what": ["releases", "junk"]}
        assert c.put("/api/push", json={**me, "endpoint": "https://evil.example/"}).status_code == 400
        assert c.put("/api/push", json={**me, "p256dh": "AAAA"}).status_code == 400
        assert c.put("/api/push", json=me).json() == {"what": ["releases"]}
        public = c.get("/api/push", params={"endpoint": me["endpoint"]}).json()
        assert public["what"] == ["releases"]

        person = app.state.people.now
        app.state.people._tell(person, lambda: {"type": "releases", "unseen": 1, "found": [{"title": "Blue", "artist": "Mara", "kind": "album", "id": "MP1"}]})
        app.state.people._tell(person, lambda: {"type": "friends", "chat": "x", "from": "Sam", "text": "hey"})  # not asked for
        assert c.post("/api/push/test", json={"endpoint": me["endpoint"]}).status_code == 200
        assert len(got) == 2

        def read(r):
            raw = r.content
            salt, (size, n) = raw[:16], struct.unpack(">IB", raw[16:21])
            theirs, body = raw[21:21 + n], raw[21 + n:]
            shared = phone.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), theirs))
            k = push._hkdf(auth, shared, b"WebPush: info\0" + push.point(phone.public_key()) + theirs, 32)
            text = AESGCM(push._hkdf(salt, k, b"Content-Encoding: aes128gcm\0", 16)).decrypt(push._hkdf(salt, k, b"Content-Encoding: nonce\0", 12), body, None)
            return json.loads(text.rstrip(b"\x02"))
        assert [read(r)["title"] for r in got] == ["New from Mara", "Pulsar"]
        assert read(got[0])["url"] == "#/album/MP1"
        signed, _, sig = got[0].headers["authorization"].split("t=")[1].split(",")[0].rpartition(".")
        raw = push.unb64(sig)
        pub = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), push.unb64(public["key"]))
        pub.verify(encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big")), signed.encode(), ec.ECDSA(hashes.SHA256()))
        assert json.loads(push.unb64(signed.split(".")[1]))["aud"] == "https://web.push.apple.com"

        answer[0] = 410  # turned off on the phone
        assert c.post("/api/push/test", json={"endpoint": me["endpoint"]}).status_code == 502
        assert c.post("/api/push/test", json={"endpoint": me["endpoint"]}).status_code == 404


def test_what_notifications_say():
    say = lambda **m: (lambda w: w and (w[0], w[1]["title"], w[1]["body"]))(push.words(m))
    assert say(type="concerts", found=[{"artist": "Mara", "venue": "The Hall", "city": "Oslo"}, {}], count=2) == ("concerts", "Mara is playing near you", "The Hall, Oslo and 1 more")
    assert say(type="podcasts", count=1, title="Ep 4", show="Night Talk", id="p1") == ("podcasts", "Night Talk", "Ep 4")
    assert say(type="friends", chat="x", **{"from": "Sam", "text": "hey"}) == ("messages", "Sam", "hey")
    assert say(type="friends", chat="x") is None and say(type="synced") is None


# ---------- songs saved on the phone ----------
def test_what_you_played_on_the_phone_counts(make):
    import time
    c, app = make()
    t = Track(id="yt:a", source="youtube", title="Song", artists=["Mara"], duration=200).model_dump()
    with c:
        now = time.time()
        assert c.post("/api/pocket/played", json=[{"track": t, "at": now - 3600}, {"track": t, "at": now - 200 * 86400}, {"track": t, "at": now + 9000}]).json() == {"added": 1}
        with app.state.db.conn() as db:
            assert abs(db.execute("SELECT played_at FROM history").fetchone()[0] - (now - 3600)) < 1


def test_covers_for_the_phone(make, monkeypatch):
    c, app = make()
    with c:
        app.state.http = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, content=b"pic", headers={"content-type": "image/jpeg" if "good" in str(r.url) else "text/html"})))
        assert c.get("/api/pocket/cover", params={"u": "http://127.0.0.1:1/good.jpg"}).status_code == 502
        monkeypatch.setattr("pulsar.webfetch.is_public", lambda *_: True)
        assert c.get("/api/pocket/cover", params={"u": "https://i.example/good.jpg"}).content == b"pic"
        assert c.get("/api/pocket/cover", params={"u": "https://i.example/page"}).status_code == 404


# ---------- what song is this? ----------
def test_what_song_is_this(make):
    c, app = make()
    asked = []
    reply = {"track": {"title": "Song 1", "subtitle": "Mara", "images": {"coverart": "https://i.example/c.jpg"}, "sections": [{"metadata": [{"title": "Album", "text": "Blue"}]}]}}

    def shazam(r):
        asked.append(json.loads(r.content))
        return httpx.Response(200, json=reply)
    with c:
        app.state.http = httpx.AsyncClient(transport=httpx.MockTransport(shazam))

        async def search(q, kind="songs", limit=20):
            assert q == "Song 1 Mara"
            return [Track(id="yt:other", source="youtube", title="Something else", artists=["Zed"], duration=100), Track(id="yt:one", source="youtube", title="Song 1", artists=["Mara"], duration=200)]
        app.state.youtube.search = search
        uri = "data:audio/vnd.shazam.sig;base64," + "A" * 200
        r = c.post("/api/hear", json={"uri": uri, "ms": 8000}).json()
        assert r["found"] == {"title": "Song 1", "artist": "Mara", "album": "Blue", "cover": "https://i.example/c.jpg"} and r["track"]["id"] == "yt:one"
        assert asked[0]["signature"] == {"uri": uri, "samplems": 8000}
        assert c.post("/api/hear", json={"uri": "https://x", "ms": 8000}).status_code == 502
        reply.clear()
        assert c.post("/api/hear", json={"uri": uri, "ms": 8000}).json() == {"found": None, "track": None}


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_the_fingerprint(tmp_path):
    f = tmp_path / "t.mjs"
    f.write_text(f"""import {{ peaks, fingerprint, resample }} from {json.dumps((WEB / 'js/fingerprint.js').as_uri())};
      const notes = [440, 1000, 2200, 4000];
      const s = Int16Array.from({{ length: 16000 * 8 }}, (_, i) => {{ const t = i / 16000; return 6000 * Math.sin(2 * Math.PI * notes[Math.floor(t * 4) % 4] * t) * Math.exp(-6 * (t * 4 % 1)); }});
      const hz = peaks(s).map((l) => l.map((p) => Math.round(p[2] * 8000 / 65536)));
      const half = resample([Float32Array.from({{ length: 48000 }}, (_, i) => i % 6 < 3 ? 0.5 : 0.5)], 48000);
      console.log(JSON.stringify({{ hz, print: fingerprint(s), quiet: fingerprint(new Int16Array(16000 * 4)).peaks, n: half.length, v: half[9] }}));""")
    d = json.loads(subprocess.run(["node", str(f)], capture_output=True, text=True, check=True).stdout)
    assert [set(b) for b in d["hz"]] == [{440}, {1000}, {2200}, {4000}] and all(len(b) >= 7 for b in d["hz"])
    assert d["quiet"] == 0 and d["n"] == 16000 and d["v"] == 16384
    import base64
    import zlib
    raw = base64.b64decode(d["print"]["uri"].split(",")[1])
    head = struct.unpack("<12I", raw[:48])
    assert head[0] == 0xCAFE2580 and head[1] == zlib.crc32(raw[8:]) and head[2] == len(raw) - 48 and head[3] == 0x94119C00 and head[7] == 3 << 27
    assert head[10] == 16000 * 8 + 3840 and struct.unpack("<2I", raw[48:56]) == (0x40000000, len(raw) - 48)
