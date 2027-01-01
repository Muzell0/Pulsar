"""What leaves this PC: who Pulsar talks to, how often, and how much goes each way.

Python makes every encrypted connection through two small classes. Pulsar's versions of those add up the sizes as
the data passes, which costs next to nothing. Totals per day are kept for a month in data/debug/outgoing.json.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import functools
import ipaddress
import json
import ssl
import sys
import time
from pathlib import Path

DAYS = 30
SAVE_EVERY = 600
MOST = 300  # different names a day

# (the name it ends in, who that is, what it's for, what Pulsar sends there)
WHO = [
    ("googlevideo.com", "YouTube", "The songs themselves", "Which song to send"),
    ("music.youtube.com", "YouTube Music", "Searching, artists, albums and radio", "What you search for and open"),
    ("youtube.com", "YouTube", "Looking songs up", "Which song to look up, and your YouTube sign-in if you gave one"),
    ("ytimg.com", "YouTube", "Covers", "Which picture to send"),
    ("googleusercontent.com", "YouTube Music", "Covers", "Which picture to send"),
    ("ggpht.com", "YouTube", "Pictures of artists", "Which picture to send"),
    ("sndcdn.com", "SoundCloud", "Songs and covers", "Which song or picture to send"),
    ("soundcloud.com", "SoundCloud", "Searching and songs", "What you search for and play from there"),
    ("spotify.com", "Spotify", "Your playlists and the Spotify app", "Your Spotify sign-in, and what you change in your playlists"),
    ("scdn.co", "Spotify", "Covers", "Which picture to send"),
    ("lrclib.net", "LRCLIB", "Lyrics", "The title, artist and length of the song"),
    ("musicbrainz.org", "MusicBrainz", "Credits, labels and dates", "The title and artist of the song"),
    ("coverartarchive.org", "Cover Art Archive", "Covers", "Which album"),
    ("ntfy.sh", "ntfy", "Locked notes between you and your friends", "Notes only your friends can open"),
    ("github.com", "GitHub", "Pulsar's own updates", "Nothing about you"),
    ("githubusercontent.com", "GitHub", "Pulsar's own updates", "Nothing about you"),
    ("pypi.org", "PyPI", "YouTube helper updates", "Nothing about you"),
    ("pythonhosted.org", "PyPI", "YouTube helper updates", "Nothing about you"),
    ("audioscrobbler.com", "Last.fm", "Saving your plays", "The songs you play, to your own account"),
    ("listenbrainz.org", "ListenBrainz", "Saving your plays", "The songs you play, to your own account"),
    ("setlist.fm", "setlist.fm", "Setlists", "An artist's name"),
    ("bandsintown.com", "Bandsintown", "Concerts", "An artist's name"),
    ("ticketmaster.com", "Ticketmaster", "Concerts", "An artist's name and your area"),
    ("itunes.apple.com", "Apple", "Finding podcasts and dates", "What you search for"),
    ("deezer.com", "Deezer", "Bringing in playlists", "The address of the playlist"),
    ("push.apple.com", "Apple", "Notifications to your iPhone", "Notifications only your phone can open"),
    ("fcm.googleapis.com", "Google", "Notifications to your phone", "Notifications only your phone can open"),
    ("open-meteo.com", "Open-Meteo", "The weather", "Roughly where you are, if you turned the weather on"),
    ("huggingface.co", "Hugging Face", "The lyrics maker, once", "Nothing about you"),
    ("api.anthropic.com", "Claude", "What you asked, with your own key", "What you asked, and your key"),
    ("wikipedia.org", "Wikipedia", "About artists", "An artist's name"),
    ("tidal.com", "TIDAL", "Your TIDAL library", "Your TIDAL sign-in"),
    ("shazam.com", "Shazam", "Naming a song it heard", "A fingerprint of a few seconds of sound, which can't be turned back into sound"),
    ("ts.net", "Your own devices", "Your other PC, over the secure link", "Your library, if you sync with it"),
]


@functools.lru_cache(2048)
def _name(host: str) -> str | None:
    """What a name is counted under, or None for something in your own home."""
    return None if not host or _private(host) else _who(host)[0]


def _private(host: str) -> bool:
    if "." not in host and ":" not in host or host.endswith((".local", ".lan", ".home.arpa", ".internal", ".localdomain", ".home")):
        return True
    try:
        ip = ipaddress.ip_address(host.strip("[]").split("%")[0])
        return not ip.is_global
    except ValueError:
        return False


def _who(host: str) -> tuple[str, str, str, str]:
    return next((w for w in WHO if host == w[0] or host.endswith("." + w[0])), (host, host, "", ""))


class Calls:
    """{day: {name: [connections, bytes sent, bytes received, last time]}}"""

    def __init__(self, clock=time.time):
        self.clock, self.file, self.since = clock, None, clock()
        self.days: dict[str, dict[str, list]] = {}
        self._day, self._ends, self._today = "", 0.0, {}

    def _now(self) -> dict[str, list]:
        now = self.clock()
        if now >= self._ends:
            d = dt.datetime.fromtimestamp(now)
            self._day = d.date().isoformat()
            self._ends = dt.datetime.combine(d.date() + dt.timedelta(days=1), dt.time()).timestamp()
            self._today = self.days.setdefault(self._day, {})
            for old in sorted(self.days)[:-DAYS]:
                del self.days[old]
        return self._today

    def line(self, host: str) -> list | None:
        """Where the numbers of this name go today, or None when it's something in your own home."""
        if not (name := _name(host)):
            return None
        today = self._now()
        if name not in today:
            if len(today) >= MOST:
                name = "other"
            today.setdefault(name, [0, 0, 0, 0.0])
        return today[name]

    def seen(self, host: str) -> None:
        """Its name was looked up: it counts as someone Pulsar talks to, even if the connection fails."""
        if row := self.line(host):
            row[3] = self.clock()

    def add(self, host: str, count: int = 0, sent: int = 0, got: int = 0) -> None:
        if row := self.line(host):
            row[0] += count
            row[1] += sent
            row[2] += got
            row[3] = self.clock()

    def list(self, days: int = 1) -> list[dict]:
        self._now()
        first = (dt.datetime.fromtimestamp(self.clock()).date() - dt.timedelta(days=days - 1)).isoformat()
        out: dict[tuple, dict] = {}
        for day, names in list(self.days.items()):
            if day < first:
                continue
            for name, (count, sent, got, last) in list(names.items()):
                _, who, why, gives = _who(name)
                g = out.setdefault((who, why), {"who": who, "why": why, "sends": gives, "count": 0, "sent": 0, "got": 0, "last": 0, "hosts": []})
                g["count"] += count
                g["sent"] += sent
                g["got"] += got
                g["last"] = max(g["last"], last)
                if name not in g["hosts"]:
                    g["hosts"].append(name)
        return sorted(out.values(), key=lambda g: (-g["sent"] - g["got"], -g["last"]))

    # ---- kept for a month ----
    def keep(self, folder: Path) -> None:
        """From now on the totals are kept here. What was counted since Python started is added to them."""
        self.file = Path(folder) / "outgoing.json"
        try:
            old = json.loads(self.file.read_text(encoding="utf-8"))["days"]
            for day, names in old.items():
                mine = self.days.setdefault(str(dt.date.fromisoformat(day)), {})
                for name, row in names.items():
                    was = mine.setdefault(str(name), [0, 0, 0, 0.0])
                    was[:] = [*(a + int(b) for a, b in zip(was[:3], row[:3])), max(was[3], float(row[3]))]
        except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError):
            pass
        self._ends = 0.0

    def save(self) -> None:
        if not self.file:
            return
        try:
            self.file.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.file.with_suffix(".tmp")
            tmp.write_text(json.dumps({"days": self.days}), encoding="utf-8")
            tmp.replace(self.file)
        except (OSError, RuntimeError):  # a full disk, or a name was added right now: next time
            pass

    async def background(self) -> None:
        while True:
            await asyncio.sleep(SAVE_EVERY)
            await asyncio.to_thread(self.save)


CALLS = Calls()
_hooked = False


class _Counted:
    """Mixed into Python's own two TLS classes."""

    @classmethod
    def _create(cls, *args, **kwargs):
        made = super()._create(*args, **kwargs)
        if not kwargs.get("server_side") and made.server_hostname:
            CALLS.add(made.server_hostname, count=1)
        return made

    def write(self, data):
        n = super().write(data)
        CALLS.add(self.server_hostname, sent=n)
        return n

    def read(self, *args, **kwargs):
        got = super().read(*args, **kwargs)
        CALLS.add(self.server_hostname, got=got if isinstance(got, int) else len(got))
        return got


class CountedObject(_Counted, ssl.SSLObject):
    """What asyncio uses."""


class CountedSocket(_Counted, ssl.SSLSocket):
    """What everything else uses. recv and recv_into go through read, sendall through send."""

    def send(self, data, flags=0):
        n = super().send(data, flags)
        if self._sslobj is not None:
            CALLS.add(self.server_hostname, sent=n)
        return n


def watch() -> None:
    """Counts from now on, in this whole program."""
    global _hooked
    if _hooked:
        return
    _hooked = True
    ssl.SSLContext.sslobject_class, ssl.SSLContext.sslsocket_class = CountedObject, CountedSocket

    def hook(event, args):
        if event == "socket.getaddrinfo":
            try:
                host = args[0]
                CALLS.seen((host.decode() if isinstance(host, bytes) else host or "").lower())
            except Exception:
                pass
    sys.addaudithook(hook)
