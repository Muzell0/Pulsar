"""What this Windows PC is up to, so Pulsar can fit in: a game that fills the screen, a locked PC, headphones
that were unplugged, a song link you copied, and a wallpaper that follows the music.

Every part has its own switch and only looks while it's on. Copied text is only ever checked for a song link;
anything else is forgotten on the spot and never written down or sent anywhere.
"""
from __future__ import annotations

import asyncio
import io
import logging
import os
import re
import time
from pathlib import Path

from . import memory, pc, webfetch

log = logging.getLogger("pulsar.watch")

TICK = 2.0
QUIET = 60            # seconds without music before your own wallpaper comes back
PARTS = {"games": True, "away": False, "copied": False, "paper": False}
LINK = re.compile(r"https?://(?:open\.spotify\.com/(?:intl-\w+/)?(?:track|album|playlist)/\w+|(?:(?:music|www|m)\.)?youtube\.com/(?:watch\?|playlist\?)[^\s]+|youtu\.be/[\w-]{11}"
                  r"|(?:m\.|on\.)?soundcloud\.com/[\w-]+(?:/[^\s]+)?"
                  # from these only songs: what's on an album there can't be read
                  r"|music\.apple\.com/(?:[\w-]+/)?(?:song/|album/[^\s?]+\?(?:[^\s]*&)?i=\d)|(?:www\.)?tidal\.com/(?:browse/)?track/\d+|[\w-]+\.bandcamp\.com/track/[\w-]+)[^\s]*", re.I)
ON_HEAD = re.compile(r"head(?:phone|set)|ear(?:bud|phone|pod)|airpod|buds|hands-free|\bwh-|\bwf-"
                     # what Windows calls them in German, French, Spanish, Portuguese, Italian, Polish, Dutch and Japanese
                     r"|kopfhörer|ohrhörer|casque|écouteur|auricular|audífono|\bfones?\b|auscultador|cuffi[ae]|słuchawk|(?:hoofd|kop)telefoon|oordop|ヘッド(?:ホン|フォン|セット)|イヤ(?:ホン|フォン)", re.I)


def clean(raw) -> dict:
    raw = raw if isinstance(raw, dict) else {}
    return {k: bool(raw.get(k, usual)) for k, usual in PARTS.items()}


class Windows:
    """The questions, asked to Windows itself. Tests bring their own."""

    works = os.name == "nt"
    _over = 0  # the window that had the whole screen last time

    def in_front(self) -> bool:
        """Pulsar is the window you're looking at."""
        return self._own_window() and bool(self._front_shows())

    @staticmethod
    def _front_shows() -> int:
        import ctypes
        u = ctypes.windll.user32
        u.GetForegroundWindow.restype = ctypes.c_void_p
        h = ctypes.c_void_p(u.GetForegroundWindow())
        return u.IsWindowVisible(h) and not u.IsIconic(h)

    def _own_window(self) -> bool:
        import ctypes
        u = ctypes.windll.user32
        u.GetForegroundWindow.restype = ctypes.c_void_p
        pid = ctypes.c_ulong()
        u.GetWindowThreadProcessId(ctypes.c_void_p(u.GetForegroundWindow()), ctypes.byref(pid))
        return pid.value == os.getpid()

    def game(self) -> bool:
        """Something other than Pulsar has a whole screen, also while you look at a window on another one."""
        import ctypes
        u, state = ctypes.windll.user32, ctypes.c_int()
        if self._over and self._fills(self._over):
            return True
        self._over = 0
        if self._own_window():
            return False
        u.GetForegroundWindow.restype = ctypes.c_void_p
        front = u.GetForegroundWindow() or 0
        if self._fills(front):
            self._over = front
            return True
        return not ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(state)) and state.value in (2, 3)

    @staticmethod
    def _fills(window: int) -> bool:
        """A window without a frame over a whole screen, which is how most games run ("borderless")."""
        import ctypes
        from ctypes import wintypes as w

        class Screen(ctypes.Structure):
            _fields_ = [("size", w.DWORD), ("whole", w.RECT), ("work", w.RECT), ("flags", w.DWORD)]
        u, h = ctypes.windll.user32, ctypes.c_void_p(window)
        if not window or not u.IsWindowVisible(h) or u.IsIconic(h):
            return False
        name, box, screen = ctypes.create_unicode_buffer(64), w.RECT(), Screen(size=ctypes.sizeof(Screen))
        u.GetClassNameW(h, name, 64)
        u.MonitorFromWindow.restype = ctypes.c_void_p
        if not u.GetWindowRect(h, ctypes.byref(box)) or not u.GetMonitorInfoW(ctypes.c_void_p(u.MonitorFromWindow(h, 2)), ctypes.byref(screen)):
            return False
        edges = lambda r: (r.left, r.top, r.right, r.bottom)  # noqa: E731
        return covers(edges(box), edges(screen.whole), name.value, bool(u.IsZoomed(h)))

    def locked(self) -> bool:
        import ctypes
        from ctypes import wintypes as w
        wts, buf, size = ctypes.windll.wtsapi32, ctypes.c_void_p(), w.DWORD()
        wts.WTSQuerySessionInformationW.argtypes = [w.HANDLE, w.DWORD, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(w.DWORD)]
        wts.WTSFreeMemory.argtypes = [ctypes.c_void_p]
        if not wts.WTSQuerySessionInformationW(None, 0xFFFFFFFF, 25, ctypes.byref(buf), ctypes.byref(size)):  # 25: WTSSessionInfoEx
            return False
        try:
            return size.value >= 20 and ctypes.c_long.from_address(buf.value + 16).value == 0  # SessionFlags: 0 is locked
        finally:
            wts.WTSFreeMemory(buf)

    def outputs(self) -> list[str]:
        """The names of what sound can come out of, the usual one first."""
        import ctypes
        from ctypes import wintypes as w

        class Caps(ctypes.Structure):
            _fields_ = [("mid", w.WORD), ("pid", w.WORD), ("ver", w.UINT), ("name", w.WCHAR * 32), ("formats", w.DWORD), ("channels", w.WORD), ("pad", w.WORD), ("support", w.DWORD)]
        out, mm = [], ctypes.windll.winmm
        for i in range(mm.waveOutGetNumDevs()):
            c = Caps()
            if not mm.waveOutGetDevCapsW(ctypes.c_size_t(i), ctypes.byref(c), ctypes.sizeof(c)):
                out.append(c.name)
        return out

    def copied(self, since: int | None) -> tuple[int, str]:
        """(a number that changes with every copy, the text when it's new)."""
        import ctypes
        u, k = ctypes.windll.user32, ctypes.windll.kernel32
        n = u.GetClipboardSequenceNumber()
        if since is None or n == since or self._own_window() or not u.IsClipboardFormatAvailable(13) or not u.OpenClipboard(None):
            return n, ""
        try:
            u.GetClipboardData.restype = k.GlobalLock.restype = ctypes.c_void_p
            k.GlobalLock.argtypes = k.GlobalUnlock.argtypes = [ctypes.c_void_p]
            h = u.GetClipboardData(13)
            p = k.GlobalLock(h) if h else None
            try:
                return n, ctypes.wstring_at(p)[:2000] if p else ""
            finally:
                if p:
                    k.GlobalUnlock(h)
        finally:
            u.CloseClipboard()

    def screen(self) -> tuple[int, int]:
        import ctypes
        u = ctypes.windll.user32
        return u.GetSystemMetrics(0) or 1920, u.GetSystemMetrics(1) or 1080

    def paper(self) -> str:
        import ctypes
        b = ctypes.create_unicode_buffer(520)
        ctypes.windll.user32.SystemParametersInfoW(0x73, 520, b, 0)
        return b.value

    def hang(self, path: str) -> None:
        """Change the wallpaper for now. Windows isn't told to remember it, so yours is what comes back after a restart."""
        import ctypes
        ctypes.windll.user32.SystemParametersInfoW(0x14, 0, ctypes.c_wchar_p(path), 0)


def soft(picture: bytes, size: tuple[int, int]) -> bytes:
    """The cover as a wallpaper: filling the screen, blurred, and dark enough to read icons on, with the cover itself in the middle."""
    from PIL import Image, ImageEnhance, ImageFilter
    w, h = size
    im = Image.open(io.BytesIO(picture)).convert("RGB")
    small = im.resize((64, 64))
    side = max(w, h) // 8
    back = small.resize((side, side), Image.BICUBIC).filter(ImageFilter.GaussianBlur(side / 14))
    back = back.crop(((side - w // 8) // 2, (side - h // 8) // 2, (side + w // 8) // 2, (side + h // 8) // 2)).resize((w, h), Image.BICUBIC)
    back = ImageEnhance.Brightness(ImageEnhance.Color(back).enhance(1.25)).enhance(0.6)
    out = io.BytesIO()
    back.save(out, "JPEG", quality=92)
    return out.getvalue()


def covers(box: tuple, screen: tuple, name: str = "", maximized: bool = False) -> bool:
    """Whether a window hides its whole screen. The desktop does too, and so does a maximized window when the
    taskbar hides itself, but neither is a game."""
    return (not maximized and name not in ("Progman", "WorkerW", "Shell_TrayWnd", "XamlExplorerHostIslandWindow")
            and box[0] <= screen[0] and box[1] <= screen[1] and box[2] >= screen[2] and box[3] >= screen[3])


class Watch:
    def __init__(self, app_state, asks=None, clock=time.time):
        self.app, self.ask, self.clock = app_state, asks or Windows(), clock
        self.dir = Path(app_state.settings.data_dir)
        self.on = clean(pc.load(self.dir).get("watch"))
        self.gaming = False
        self._games = 0
        self._stopped_for = ""         # "lock" or "headphones": why it paused, until you're back
        self._head: str | None = None  # the headphones that are in
        self._copy: int | None = None
        self._song: str | None = None  # the song on the wallpaper
        self._last_music = 0.0

    def status(self) -> dict:
        return {**self.on, "works": self.ask.works, "gaming": self.gaming}

    async def set(self, changes: dict) -> dict:
        self.on = clean({**self.on, **changes})
        pc.save(self.dir, {"watch": self.on})
        if not self.on["games"]:
            self._game(False)
        if not self.on["paper"]:
            await asyncio.to_thread(self.put_back)
        if not self.on["copied"]:
            self._copy = None
        return self.status()

    def _tell(self, msg: dict) -> None:
        self.app.player._broadcast(msg)

    def _offer(self, msg: dict, title: str, text: str, do: str) -> None:
        """The page says it with its buttons. While you're looking at something else, or Pulsar is only an icon by the clock, a
        notification says it too, and clicking that does it."""
        self._tell(msg)
        desk = getattr(self.app, "desktop", None)
        if desk and not self.gaming and not self.ask.in_front():
            desk.offer(title, text, do)

    def _game(self, on: bool) -> None:
        if on != self.gaming:
            self.gaming = on
            memory.game(on)
            self._tell({"type": "gaming", "on": on})

    # ---- walking away ----
    def _here(self, locked: bool, outputs: list[str]) -> None:
        p = self.app.player
        first = outputs[0] if outputs else ""
        gone = self._head and self._head not in outputs
        if first and ON_HEAD.search(first):
            self._head = first
        if self._stopped_for:
            if p.playing:
                self._stopped_for = ""
            elif (self._stopped_for == "lock" and not locked) or (self._stopped_for == "headphones" and self._head in outputs):
                self._stopped_for = ""
                if p.current:
                    self._offer({"type": "back", "title": p.current.title}, "Welcome back", f"Click to keep playing {p.current.title}", "resume")
            return
        why = "lock" if locked else "headphones" if gone else ""
        if gone and why != "headphones":
            self._head = None
        if why and p.playing and self._plays_here():
            p.pause()
            self._stopped_for = why
        elif gone:
            self._head = None

    def _plays_here(self) -> bool:
        """The sound comes out of this PC, not a phone or a TV."""
        p = self.app.player
        c = p.clients.get(p.output)
        return not p.external() and bool(c and c.local)

    # ---- the wallpaper ----
    async def _paper(self) -> None:
        p, now = self.app.player, self.clock()
        if p.playing and p.current:
            self._last_music = now
            if p.current.id != self._song and p.current.cover:
                raw = await self._cover(p.current.cover)
                if raw:
                    await asyncio.to_thread(self._hang, raw)
                self._song = p.current.id
        elif self._song and now - self._last_music > QUIET:
            await asyncio.to_thread(self.put_back)

    async def _cover(self, url: str) -> bytes:
        try:
            if url.startswith("/api/"):
                return (await self.app.http.get(f"http://127.0.0.1:{self.app.settings.port}{url}", timeout=8)).content
            r = await webfetch.get(self.app.http, url, {})
            raw = await r.aread()
            await r.aclose()
            return raw
        except Exception as e:
            log.info("No cover for the wallpaper: %s", e)
            return b""

    def _hang(self, raw: bytes) -> None:
        if not pc.load(self.dir).get("paper_before"):
            now = self.ask.paper()
            if "pulsar-paper-" not in now:
                pc.save(self.dir, {"paper_before": now or "none"})
        path = self.dir / f"pulsar-paper-{int(self.clock() * 10) % 2}.jpg"
        path.write_bytes(soft(raw, self.ask.screen()))
        self.ask.hang(str(path))

    def put_back(self) -> None:
        """Your own wallpaper again."""
        self._song = None
        was = pc.load(self.dir).get("paper_before")
        if was:
            self.ask.hang("" if was == "none" else was)
            pc.save(self.dir, {"paper_before": ""})

    # ---- every two seconds ----
    async def look(self) -> None:
        a, on = self.ask, self.on
        if on["games"]:
            self._games = min(2, self._games + 1) if await asyncio.to_thread(a.game) else 0
            self._game(self._games >= 2)
        if on["away"]:
            self._here(*await asyncio.gather(asyncio.to_thread(a.locked), asyncio.to_thread(a.outputs)))
        if on["copied"]:
            self._copy, text = await asyncio.to_thread(a.copied, self._copy)
            if m := LINK.fullmatch(text.strip()):
                self._offer({"type": "copied", "url": m.group(0)}, "You copied a song link", "Click to play or save it in Pulsar", "show")
        if on["paper"]:
            await self._paper()

    async def background(self) -> None:
        if not self.ask.works:
            return
        try:
            await asyncio.to_thread(self.put_back)  # Pulsar was closed by force last time
        except Exception as e:
            log.info("Wallpaper: %s", e)
        while True:
            await asyncio.sleep(TICK)
            try:
                await self.look()
            except Exception as e:
                log.debug("Watching this PC: %r", e)
