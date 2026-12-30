"""Music per game: Pulsar notices when a game you picked opens, starts its playlist, and goes back to what was on
when you quit. It only looks at the names of the programs that are running, and only while you have a game set up.
"""
from __future__ import annotations

import asyncio
import logging
import os

from . import pc
from .models import Track

log = logging.getLogger("pulsar.gaming")

TICK = 4.0
# Always open, so never a game to offer.
NOT_GAMES = {"explorer.exe", "pulsar.exe", "python.exe", "pythonw.exe", "searchhost.exe", "startmenuexperiencehost.exe", "applicationframehost.exe", "textinputhost.exe", "shellexperiencehost.exe", "lockapp.exe", "taskmgr.exe", "systemsettings.exe"}


class Programs:
    """The questions, asked to Windows. Tests bring their own."""
    works = os.name == "nt"

    def running(self) -> set[str]:
        """The file names of every program that's running, in small letters."""
        import ctypes
        from ctypes import wintypes as w

        class Entry(ctypes.Structure):
            _fields_ = [("size", w.DWORD), ("usage", w.DWORD), ("pid", w.DWORD), ("heap", ctypes.c_size_t), ("module", w.DWORD), ("threads", w.DWORD),
                        ("parent", w.DWORD), ("pri", ctypes.c_long), ("flags", w.DWORD), ("exe", w.WCHAR * 260)]
        k = ctypes.WinDLL("kernel32")
        k.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
        k.Process32FirstW.argtypes = k.Process32NextW.argtypes = [ctypes.c_void_p, ctypes.POINTER(Entry)]
        k.CloseHandle.argtypes = [ctypes.c_void_p]
        snap = k.CreateToolhelp32Snapshot(2, 0)
        if snap in (None, ctypes.c_void_p(-1).value):
            return set()
        e, out = Entry(size=ctypes.sizeof(Entry)), set()
        try:
            more = k.Process32FirstW(snap, ctypes.byref(e))
            while more:
                out.add(e.exe.lower())
                more = k.Process32NextW(snap, ctypes.byref(e))
        finally:
            k.CloseHandle(snap)
        return out

    def windows(self) -> list[dict]:
        """Programs with a window you can see: [{"exe", "title"}], to pick a game from."""
        import ctypes
        from ctypes import wintypes as w
        u, k = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")
        k.OpenProcess.restype = ctypes.c_void_p
        k.QueryFullProcessImageNameW.argtypes = [ctypes.c_void_p, w.DWORD, w.LPWSTR, ctypes.POINTER(w.DWORD)]
        k.CloseHandle.argtypes = [ctypes.c_void_p]
        out: dict[str, str] = {}

        @ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
        def each(hwnd, _):
            n = u.GetWindowTextLengthW(hwnd)
            if n and u.IsWindowVisible(hwnd):
                title, pid = ctypes.create_unicode_buffer(n + 1), w.DWORD()
                u.GetWindowTextW(hwnd, title, n + 1)
                u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                h = k.OpenProcess(0x1000, False, pid.value)  # only its name
                if h:
                    path, size = ctypes.create_unicode_buffer(1024), w.DWORD(1024)
                    if k.QueryFullProcessImageNameW(h, 0, path, ctypes.byref(size)):
                        out.setdefault(os.path.basename(path.value).lower(), title.value[:80])
                    k.CloseHandle(h)
            return True
        u.EnumWindows(each, 0)
        return [{"exe": e, "title": t} for e, t in out.items() if e not in NOT_GAMES]


def clean(raw) -> list[dict]:
    out = {}
    for g in raw if isinstance(raw, list) else []:
        exe = str((g or {}).get("exe") or "").strip().lower()[:120] if isinstance(g, dict) else ""
        if exe and "/" not in exe and "\\" not in exe and g.get("playlist"):
            out[exe] = {"exe": exe, "name": str(g.get("name") or exe)[:80], "playlist": str(g["playlist"])[:100], "shuffle": bool(g.get("shuffle", True))}
    return list(out.values())[:60]


class GameMusic:
    def __init__(self, app_state, asks=None):
        self.app, self.ask = app_state, asks or Programs()
        self.games = clean(pc.load(app_state.settings.data_dir).get("game_music"))
        self.on: dict | None = None      # the game that's open now
        self._kept: dict | None = None   # what was on before it
        self._was_playing = False
        self._mine: str | None = None    # the source of the list Pulsar started for it

    def status(self) -> dict:
        names = {p["id"]: p["name"] for p in self.app.db.playlists()} | {"liked": "Liked Songs"}
        return {"works": self.ask.works, "games": [{**g, "list": names.get(g["playlist"], "A playlist that's gone")} for g in self.games], "now": self.on["exe"] if self.on else None}

    def set(self, games: list) -> dict:
        self.games = clean(games)
        pc.save(self.app.settings.data_dir, {"game_music": self.games})
        return self.status()

    def _songs(self, pid: str) -> tuple[str, list[Track]]:
        if pid == "liked":
            return "Liked Songs", [Track(**t) if isinstance(t, dict) else t for t in self.app.db.likes()]
        d = self.app.db.playlist(pid)
        return (d or {}).get("name", ""), [t if isinstance(t, Track) else Track(**t) for t in (d or {}).get("tracks", [])]

    def look(self, running: set[str]) -> None:
        p = self.app.player
        if self.on:
            if self.on["exe"] in running:
                return
            game, self.on = self.on, None
            still = p._source and (p._source[0] or {}).get("href") == self._mine
            if self._kept is not None and still:  # you didn't put on something else yourself meanwhile
                kept, was, self._kept = self._kept, self._was_playing, None
                p.bring_back(kept if kept["queue"] else None)
                if was and p.current:
                    p.resume(None)
                p._broadcast({"type": "game", "on": False, "text": f"{game['name']} closed. Back to {p.current.title}" if p.current else f"{game['name']} closed"})
            self._kept = None
            return
        game = next((g for g in self.games if g["exe"] in running), None)
        if not game:
            return
        self.on = game
        name, tracks = self._songs(game["playlist"])
        if not tracks:
            return
        self._was_playing = p.playing
        self._kept = p.put_away()
        self._mine = "#/liked" if game["playlist"] == "liked" else f"#/playlist/{game['playlist']}"
        try:
            p.play(tracks, None if game["shuffle"] else 0, None, game["shuffle"] or None, {"href": self._mine, "title": name, "kind": "Playlist"})
        except ValueError:  # nothing in it may play right now
            p.bring_back(self._kept)
            self._kept = None
            return
        p._broadcast({"type": "game", "on": True, "text": f"{game['name']} is open, so here's {name}"})

    async def background(self) -> None:
        if not self.ask.works:
            return
        while True:
            await asyncio.sleep(TICK)
            if self.games or self.on:
                try:
                    self.look(await asyncio.to_thread(self.ask.running))
                except Exception as e:
                    log.warning("Music per game: %r", e)
