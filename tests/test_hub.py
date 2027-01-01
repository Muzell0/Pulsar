"""What Mission Control asks Pulsar: is it up, and close the one it started."""
import json
from pathlib import Path

from pulsar import desktop

ROOT = Path(__file__).resolve().parent.parent
MINE = {"X-Pulsar-Engine": "secret"}


def test_ping(client):
    got = client.get("/api/ping").json()
    assert got["app"] == "pulsar" and got["version"] and got["mode"] == "browser" and got["busy"] is False
    client.app.state.player.playing = True  # stopping it now would cut a song off
    assert client.get("/api/ping").json()["busy"] is True


def test_only_the_hub_closes_it_and_only_its_own(client, monkeypatch):
    st, closed = client.app.state, []
    st.quit = lambda: closed.append(1)
    monkeypatch.setattr("pulsar.app.threading.Timer", lambda s, f: type("Now", (), {"start": lambda self: f()})())
    st.mode = "engine"
    monkeypatch.delenv("PULSAR_ENGINE_TOKEN", raising=False)
    assert client.post("/api/quit", headers={"X-Pulsar-Engine": ""}).status_code == 403  # no secret set: nobody can
    monkeypatch.setenv("PULSAR_ENGINE_TOKEN", "secret")
    assert client.post("/api/quit").status_code == 403
    assert client.post("/api/quit", headers={"X-Pulsar-Engine": "wrong"}).status_code == 403
    st.mode = "window"
    assert client.post("/api/quit", headers=MINE).status_code == 409  # you opened this one
    assert not closed
    st.mode = "engine"
    assert client.post("/api/quit", headers=MINE).json() == {"ok": True}
    assert closed == [1]


def test_engine_starts_hidden(monkeypatch):
    for args, hidden, engine in (([], False, False), (["--tray"], True, False), (["--engine"], True, True)):
        monkeypatch.setattr("sys.argv", ["Pulsar", *args])
        assert (desktop._hidden(), desktop._engine()) == (hidden, engine)


def test_manifest_matches_the_app():
    m = json.loads((ROOT / "module.json").read_text(encoding="utf-8"))
    assert (m["manifest"], m["id"], m["api"]["app"]) == (1, "pulsar", "pulsar")
    assert (ROOT / m["icon"]).is_file() and m["url"] == "http://127.0.0.1:8765/"
    src = (ROOT / "pulsar" / "app.py").read_text(encoding="utf-8")
    assert all(f'"{m["api"][k]}"' in src for k in ("ping", "quit"))
    assert m["api"]["tokenEnv"] in src and m["api"]["tokenHeader"].lower() in src
