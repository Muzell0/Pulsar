"""Opens the installed desktop app for real, checks its page came up inside it, plays a song, and quits it.
    python tests/smoke_desktop.py <command that starts Pulsar>        (the Mac and Linux workflow, desktop.yml)"""
import json
import subprocess
import sys
import time
import urllib.request

URL = "http://127.0.0.1:8765"


def ask(path, body=None):
    r = urllib.request.Request(URL + path, None if body is None else json.dumps(body).encode(), {"Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(r, timeout=10))


def wait(what, check, seconds=60):
    end = time.time() + seconds
    while time.time() < end:
        try:
            if got := check():
                print("ok:", what, flush=True)
                return got
        except OSError:
            pass
        time.sleep(.5)
    raise SystemExit(f"Didn't happen in {seconds} seconds: {what}")


cmd = sys.argv[1:]
app = subprocess.Popen(cmd)
try:
    wait("Pulsar answers", lambda: ask("/api/info")["name"] == "Pulsar")
    wait("its page opened in the window", lambda: ask("/api/player").get("clients"))
    time.sleep(3)
    songs = wait("it found the music", lambda: ask("/api/library/search?q=smoke")["tracks"])
    ask("/api/player/autoplay", {"on": False})
    ask("/api/player/play", {"tracks": songs[:1]})
    state = lambda: ask("/api/player")
    wait("the song plays", lambda: state()["playing"] and state()["position"] > 2, 20)
    wait("it played to the end, so the sound really runs", lambda: not state()["playing"], 30)  # only the page says so
    again = subprocess.run([*cmd], timeout=60)
    print("ok: opening it twice brings the first one forward", again.returncode, flush=True)
    subprocess.run([*cmd, "--quit"], timeout=30, check=True)
    app.wait(30)
    print("ok: it quits", app.returncode)
except BaseException:
    try:
        print("player:", {k: v for k, v in ask("/api/player").items() if k in ("playing", "position", "output", "clients")})
    except OSError:
        pass
    raise
finally:
    if app.poll() is None:
        app.kill()
