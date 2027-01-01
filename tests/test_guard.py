"""Who may talk to Pulsar (guard.py): every way in that has to keep working, and every website that doesn't get one."""
import json
import re
import shutil
import socket
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest
import uvicorn
from fastapi.testclient import TestClient

from pulsar import guard
from pulsar.app import create_app
from pulsar.config import Settings, load_settings, save_settings
from pulsar.guard import Guard, own_names, split_host

EVIL = "https://evil.example"


def ask(method="GET", path="/api/player", query="", g=None, **heads):
    """Would this be let in? None when it is, else the status."""
    g = g or Guard(None, token=lambda: "the-key", allowed=["https://music.example.com/"], links=lambda: ("https://studio.tail1.ts.net",),
                   names=lambda: {"studio", "studio.office.example"})
    heads = {k.replace("_", "-"): v for k, v in {"host": "127.0.0.1:8765", **heads}.items() if v is not None}
    no = g.why_not(method, path, heads, query)
    return no and no[0]


@pytest.mark.parametrize("host", ["127.0.0.1:8765", "localhost:8765", "[::1]:8765", "192.168.1.20:8765", "100.101.102.103:8765", "[fd7a:115c:a1e0::1]:8765",
                                  "studio:8765", "Studio.local:8765", "studio.lan", "studio.office.example:8765", "studio.tail1.ts.net", "studio.tail1.ts.net:8443",
                                  "music.example.com", "pulsar:8765", None])
def test_every_name_this_pc_goes_by_gets_in(host):
    assert ask(host=host) is None and ask("POST", "/api/player/next", host=host) is None


@pytest.mark.parametrize("host", ["evil.example:8765", "evil.example", "127.0.0.1.evil.example", "studio.evil.example", "ts.net.evil.example", "evilts.net", "local.evil.example", "", "a@b", "[::1"])
def test_another_name_gets_nothing(host):
    for method, path in (("GET", "/api/settings"), ("POST", "/api/player/next"), ("GET", "/api/cover/x"), ("GET", "/api/deck/state"), ("POST", "/claude/k"), ("GET", "/plugin/a/page.js")):
        assert ask(method, path, host=host) == 421
    assert ask(path="/js/main.js", host=host) is None  # the app's own files have nothing of yours in them


@pytest.mark.parametrize("heads", [dict(origin=EVIL), dict(origin=EVIL, sec_fetch_site="cross-site"), dict(sec_fetch_site="cross-site"), dict(origin="null"),
                                   dict(origin="http://127.0.0.1:3000", sec_fetch_site="same-site"), dict(origin="http://127.0.0.1:3000"), dict(sec_fetch_site="same-site"),
                                   dict(origin="http://localhost:8765", sec_fetch_site="cross-site"), dict(origin="http://127.0.0.1:x"), dict(origin="chrome-extension://abc")])
def test_another_website_cant_change_or_read_anything(heads):
    for method, path in (("POST", "/api/move/unpack"), ("POST", "/api/restart"), ("POST", "/api/sync/merge"), ("DELETE", "/api/plugins/x"), ("GET", "/api/records/scan/1"), ("GET", "/api/events")):
        assert ask(method, path, **heads) == 403, (method, path)


def test_pulsars_own_pages_get_in_however_they_were_opened():
    assert ask("POST", origin="http://127.0.0.1:8765", sec_fetch_site="same-origin") is None
    assert ask("POST", origin="http://192.168.1.20:8765", host="192.168.1.20:8765") is None  # a phone: no Sec-Fetch without https
    assert ask("POST", origin="http://studio.local", host="studio.local") is None
    assert ask("POST", origin="http://[::1]:8765", host="[::1]:8765") is None
    assert ask("POST", origin="https://studio.tail1.ts.net", host="studio.tail1.ts.net") is None  # the secure link: https outside, http inside
    assert ask("POST", origin="https://studio.tail1.ts.net:8443", host="studio.tail1.ts.net:8443") is None
    assert ask("POST", origin="https://music.example.com", host="127.0.0.1:8765") is None  # a reverse proxy that keeps its own name to itself
    assert ask("GET", sec_fetch_site="none", sec_fetch_mode="navigate") is None  # typed in the address bar


def test_apps_and_scripts_say_no_page_and_get_in():
    for method, path in (("GET", "/api/ha"), ("POST", "/api/player/next"), ("POST", "/api/sync/merge"), ("GET", "/api/now-playing")):
        assert ask(method, path) is None


def test_the_key_opens_the_door_from_anywhere():
    assert ask("POST", origin=EVIL, x_pulsar_token="the-key") is None
    assert ask("GET", host="odd.example", query="a=1&token=the-key") is None
    assert ask("POST", origin=EVIL, x_pulsar_token="wrong") == 403
    assert ask("POST", origin=EVIL, x_pulsar_token="ké") == 403
    assert ask("POST", origin=EVIL, x_pulsar_token="", g=Guard(None)) == 403  # no key set: an empty one isn't the right one


def test_the_things_that_come_from_somewhere_else_on_purpose():
    ext = dict(origin="chrome-extension://abcdef", sec_fetch_site="cross-site")
    assert ask("POST", "/api/send", **ext) is None
    assert ask("POST", "/api/send", origin="moz-extension://1-2") is None
    assert ask("POST", "/api/send", origin=EVIL) == 403
    assert ask("POST", "/api/send/more", **ext) == 403
    assert ask("POST", "/api/deck/do", origin="null", sec_fetch_site="cross-site") is None  # checks a key of its own
    assert ask("POST", "/claude/key", origin="https://claude.ai", host="studio.tail1.ts.net") is None
    cross = dict(sec_fetch_site="cross-site", sec_fetch_dest="image")
    assert ask("GET", "/api/cover/yt:x", **cross) is None and ask("GET", "/api/art", query="u=x", **cross) is None and ask("GET", "/api/speaker/k/a.mp3", **cross) is None
    assert ask("GET", "/api/artists/followed", **cross) == 403 and ask("POST", "/api/cover/yt:x", **cross) == 403
    back = dict(sec_fetch_site="cross-site", sec_fetch_mode="navigate", sec_fetch_dest="document")
    assert ask("GET", "/api/spotify/callback", **back) is None and ask("GET", "/api/tidal/callback", **back) is None
    assert ask("GET", "/api/settings", **back) == 403
    assert ask("GET", "/api/spotify/callback", **{**back, "sec_fetch_dest": "iframe"}) == 403


def test_who_may_show_pulsar_inside_their_page():
    frame = dict(sec_fetch_site="cross-site", sec_fetch_dest="iframe")
    assert ask(path="/panel.html", referer=f"{EVIL}/", **frame) is None  # OBS and Mission Control
    assert ask("GET", "/api/player", sec_fetch_site="same-origin", referer="http://127.0.0.1:8765/panel.html") is None  # and what it asks then
    assert ask(path="/", referer=f"{EVIL}/", **frame) == 403 and ask(path="/", **frame) == 403
    assert ask(path="/", referer="https://someone.tail9.ts.net/", **frame) == 403
    for at in ("http://localhost:5000/", "http://192.168.1.4:8123/", "http://homeassistant.local:8123/", "https://studio.tail1.ts.net/"):
        assert ask(path="/", referer=at, **frame) is None, at
    assert ask(path="/", sec_fetch_site="same-origin", sec_fetch_dest="iframe") is None  # the previews in Customize


def test_this_pcs_own_names(monkeypatch):
    monkeypatch.setattr(socket, "gethostname", lambda: "Studio-PC.corp.example")
    monkeypatch.setattr(guard, "_search_domains", lambda: {"office.example"})
    assert {"studio-pc", "studio-pc.corp.example", "studio-pc.office.example", "studio-pc.local"} <= own_names()
    assert split_host("[::1]:80") == ("::1", "80") and split_host("A.b.:1") == ("a.b", "1") and split_host("a/b") == ("", "")


def test_names_are_looked_up_again_but_not_for_every_stranger():
    looks = []
    g = Guard(None, names=lambda: looks.append(1) or set())
    assert [g.known("a.example") for _ in range(50)] == [False] * 50 and len(looks) == 1


def test_allowed_hosts_is_read_and_kept(tmp_path):
    f = tmp_path / "pulsar.toml"
    f.write_text('allowed_hosts = ["music.example.com"]\n', "utf-8")
    s = load_settings(f)
    assert s.allowed_hosts == ["music.example.com"]
    s.path = f
    save_settings(s)
    assert load_settings(f).allowed_hosts == ["music.example.com"]
    f.write_text('allowed_hosts = "one.example"\n', "utf-8")
    assert load_settings(f).allowed_hosts == ["one.example"]
    f.write_text("", "utf-8")
    assert load_settings(f).allowed_hosts == []


# ---- the whole app ----
@pytest.fixture
def app(tmp_path, fake_yt):
    return create_app(Settings(data_dir=tmp_path / "d", token="the-key"), youtube=fake_yt, scan_on_start=False)


def test_a_website_is_told_no_and_you_can_see_it_once(app):
    with TestClient(app) as c:
        for _ in range(3):
            r = c.post("/api/likes", json={}, headers={"Origin": EVIL})
            assert r.status_code == 403 and "another website" in r.json()["detail"]
        assert c.get("/api/settings", headers={"Host": "evil.example"}).status_code == 421
        told = [e["what"] for e in c.get("/api/debug/events", headers={"X-Pulsar-Token": "the-key"}).json()["events"] if e["kind"] == "guard"]
    assert told == ["A website tried to talk to Pulsar: evil.example, refused"]


def test_party_guests_and_the_secure_link(app):
    with TestClient(app, client=("192.168.1.50", 1)) as c:
        here = {"Host": "192.168.1.20:8765", "Origin": "http://192.168.1.20:8765"}
        assert c.get("/api/guest/wrong", headers=here).status_code not in (401, 403, 421)  # its own code decides
        assert c.post("/api/player/next", headers=here).status_code == 401  # the page is right, the key is missing
        assert c.post("/api/player/next", headers={**here, "X-Pulsar-Token": "the-key"}).status_code == 200
    with TestClient(app, client=("127.0.0.1", 1)) as c:
        link = {"Host": "studio.tail1.ts.net", "Origin": "https://studio.tail1.ts.net", "X-Forwarded-For": "100.1.2.3", "Sec-Fetch-Site": "same-origin"}
        assert c.post("/api/player/next", headers=link).status_code == 401  # through the link is never "this PC"
        assert c.post("/api/player/next", headers={**link, "X-Pulsar-Token": "the-key"}).status_code == 200
        assert c.post("/api/player/next", headers={**link, "Origin": EVIL, "Sec-Fetch-Site": "cross-site"}).status_code == 403


def test_answers_and_pages_say_what_they_are(app):
    with TestClient(app) as c:
        assert c.get("/api/info").headers["x-content-type-options"] == "nosniff"
        for page in ("/", "/panel.html", "/tv.html", "/card.html"):
            rule = c.get(page).headers["content-security-policy"]
            assert "object-src 'none'" in rule and "base-uri 'self'" in rule and "unsafe-inline" not in rule, page
        assert c.get("/").headers["content-security-policy"].count("'sha256-") == 2


def test_with_a_real_server_on_this_pc(tmp_path, fake_yt):
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(create_app(Settings(data_dir=tmp_path / "d", port=port), youtube=fake_yt, scan_on_start=False), log_level="error"))
    t = threading.Thread(target=server.run, kwargs={"sockets": [s]}, daemon=True)
    t.start()

    def go(path, method="GET", **heads):
        req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", method=method, headers={k.replace("_", "-"): v for k, v in heads.items()}, data=b"" if method == "POST" else None)
        try:
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=10) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()
    try:
        end = time.time() + 20
        while not server.started and time.time() < end:
            time.sleep(0.05)
        status, raw = go("/api/info")
        assert status == 200 and json.loads(raw)["name"] == "Pulsar"
        assert go("/api/player/next", "POST")[0] == 200
        assert go("/api/player/next", "POST", Origin=f"http://127.0.0.1:{port}")[0] == 200
        assert go("/api/player/next", "POST", Origin=EVIL)[0] == 403
        assert go("/api/info", Host=f"evil.example:{port}")[0] == 421
        assert go("/api/info", Host="testserver.example")[0] == 421
    finally:
        server.should_exit = True
        t.join(15)


def test_a_cover_is_only_ever_a_picture(monkeypatch, tmp_path):
    from pulsar.sources import local
    for claims, is_now in (("image/png", "image/png"), ("text/html", "image/jpeg"), ("image/svg+xml", "image/jpeg"), ("", "image/jpeg")):
        monkeypatch.setattr(local, "_embedded_cover", lambda p: (b"x", claims))
        assert local.find_cover(tmp_path / "a.mp3") == (b"x", is_now)


# ---- words from outside stay words ----
JS = Path(__file__).resolve().parent.parent / "pulsar" / "web" / "js"


def test_ids_and_addresses_go_into_a_page_escaped():
    ours = {"customize.js", "shell.js", "tour.js"}  # lists written in the file itself
    raw = [f"{f.name}: {m[0]}" for f in JS.glob("*.js") if f.name not in ours
           for m in re.finditer(r"""[\w-]+="[^"$`]*\$\{[\w.?]+\.(?:href|id|url|cover|name|title|artist|album|note|text|look|source)\}""", f.read_text("utf-8"))]
    assert [r for r in raw if "l.href" not in r] == []  # l.href: the design's own menu (shell.js)


@pytest.mark.skipif(not shutil.which("node"), reason="Node is not installed")
def test_a_covers_address_cant_end_the_style_its_in():
    from .test_out import node
    got = node(f"""const {{cssUrl}} = await import({json.dumps((JS / "ui.js").as_uri())});
      console.log(JSON.stringify([cssUrl("https://a/b(1)'.jpg"), cssUrl('https://a/"),url(x)\\\\'), cssUrl("a\\nb")]));""")
    assert got == ['url("https://a/b(1)\'.jpg")', 'url("https://a/%22),url(x)%5C")', 'url("a%0Ab")']


def test_every_page_only_runs_what_its_policy_lets_in():
    """No handlers written into the HTML: the policy would stop them, and they'd do nothing."""
    from pulsar.shell import INLINE
    for f in [*JS.parent.glob("*.html"), *JS.glob("*.js")]:
        assert not re.search(r"""<[a-z][^<>`]*\son[a-z]+=["'$]""", f.read_text("utf-8")), f.name
    for f in JS.parent.glob("*.html"):
        html = f.read_text("utf-8")
        assert len(re.findall(r"<script(?![^>]*\bsrc=)", html)) == len(INLINE.findall(html)), f.name
        assert not re.search(r'<script[^>]*src="(?:https?:)?//', html), f.name
