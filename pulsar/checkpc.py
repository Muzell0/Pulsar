"""Check this device, for the PC Pulsar runs on: does it have everything it needs, and if not, how to fix it.

The page with the check-up (js/checkup.js) shows it, and it runs by itself once a day so a report always has one.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import email.utils
import logging
import os
import shutil
import subprocess
import sys
import time
import uuid

from .alone import call
from .backup import _whole
from .helpers import IN_USE, numbers
from .sources import local, tools

log = logging.getLogger("pulsar.checkpc")

NAME = "Pulsar on your PC"
LOW, TIGHT = 500e6, 3e9        # bytes free
OLD = 60                       # days a YouTube helper usually keeps working
CLOCK = 90                     # seconds off before secure connections and sign-ins start to fail
WEB = "https://www.youtube.com/generate_204"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def ok(detail: str = "") -> dict:
    return {"state": "ok", "detail": detail}


def warn(detail: str) -> dict:
    return {"state": "warn", "detail": detail}


def bad(detail: str) -> dict:
    return {"state": "bad", "detail": detail}


def skip(detail: str) -> dict:
    return {"state": "skip", "detail": detail}


def size(n: float) -> str:
    return f"{n / 1e9:.0f} GB" if n >= 10e9 else f"{n / 1e9:.1f} GB" if n >= 1e9 else f"{n / 1e6:.0f} MB"


def folder(data_dir) -> dict:
    f = data_dir / f"check-{uuid.uuid4().hex[:8]}.tmp"
    try:
        f.write_bytes(b"pulsar" * 2000)
        f.unlink()
    except OSError as e:
        f.unlink(missing_ok=True) if f.exists() else None
        if shutil.disk_usage(data_dir).free < 1e6:
            return bad("This PC's disk is full, so nothing can be saved. Free up some space.")
        return bad(f"Pulsar can't write in its own folder ({e.strerror or 'refused'}). An antivirus or a cloud folder often does this: leave Pulsar's folder out of it.")
    free = shutil.disk_usage(data_dir).free
    if free < LOW:
        return bad(f"Only {size(free)} free. Songs can't be kept and backups fail. Free up some space.")
    return warn(f"{size(free)} free. That fills up quickly with downloads.") if free < TIGHT else ok(f"{size(free)} free")


def library(paths) -> dict:
    hurt = [p for p in paths if p.exists() and not _whole(str(p))]
    if hurt:
        return bad("Your library file is damaged. In Settings, Updates and help, bring back the newest backup.")
    return ok("Nothing in it is damaged")


def _runs(path: str | None, *args: str) -> str | None:
    """The first line it says, or None when it doesn't run."""
    if not path:
        return None
    try:
        r = subprocess.run([path, *args], capture_output=True, text=True, errors="replace", timeout=20, creationflags=NO_WINDOW)
        return (r.stdout or r.stderr).splitlines()[0] if r.returncode == 0 and (r.stdout or r.stderr) else None
    except (OSError, subprocess.SubprocessError):
        return None


def programs() -> dict:
    missing = [name for name, path, arg in (("ffmpeg", tools.ffmpeg_path(), "-version"), ("Deno", tools.deno_path(), "--version")) if not _runs(path, arg)]
    if not missing:
        return ok("ffmpeg and Deno both run")
    what = {"ffmpeg": "SoundCloud songs, lyrics and evening out the volume need it", "Deno": "YouTube songs need it"}
    fix = "An antivirus may have removed it. Run Pulsar-Setup.exe again: your library stays." if getattr(sys, "frozen", False) else "Run install.bat (or install.sh) again."
    return bad(f"{' and '.join(missing)} won't run. {'. '.join(what[m] for m in missing)}. {fix}")


def helper(health: dict, waiting: str | None, today: dt.date | None = None) -> dict:
    v = IN_USE["version"] or IN_USE["shipped"]
    n = numbers(v)
    try:
        age = ((today or dt.date.today()) - dt.date(*n[:3])).days
    except (TypeError, ValueError):
        age = 0
    if health["light"] != "ok" and health.get("fix") != "backup":
        return (bad if health["light"] == "red" else warn)(f"{health['title']}. {health['text']}")
    if waiting:
        return warn(f"A newer one ({waiting}) is ready. Restart Pulsar to use it.")
    if age > OLD:
        return warn(f"It's {age} days old, and YouTube changes often. Press Update YouTube helpers in Settings, Updates and help.")
    return ok(f"yt-dlp {v}" + (f", {age} days old" if age > 0 else "") if v else "")


async def internet(http) -> tuple[dict, dict]:
    """The internet, and the clock: the answer says what time it really is."""
    began = time.time()
    try:
        r = await http.get(WEB, timeout=8)
    except Exception as e:
        log.debug("No internet: %r", e)
        return bad("This PC couldn't reach YouTube. Is the internet on? A firewall or VPN can also keep Pulsar out."), skip("Needs the internet")
    ms = (time.time() - began) * 1000
    there = email.utils.parsedate_to_datetime(r.headers["date"]).timestamp() if r.headers.get("date") else None
    off = abs(there - (began + time.time()) / 2) if there else 0
    clock = skip("Nobody to compare it with") if there is None else ok("Right") if off < CLOCK else bad(
        f"It's {f'{off / 60:.0f} minutes' if off < 7200 else f'{off / 3600:.0f} hours'} off, and sign-ins and secure connections fail because of it. Turn on Set time automatically in your PC's date and time settings.")
    return ok(f"YouTube answers in {ms:.0f} ms") if r.status_code < 400 else warn(f"YouTube answered {r.status_code}"), clock


def network(shared: bool, port: int, addresses: list[str]) -> dict:
    if not shared:
        return skip("Off. Turn on Use Pulsar on other devices in Settings to open it on your phone.")
    if not addresses:
        return bad("This PC isn't on a network, so no phone can reach it. Connect it to your Wi-Fi.")
    for ip in addresses[:3]:
        try:
            if call("GET", f"http://{ip}:{port}/api/info", timeout=3, headers={"host": f"{ip}:{port}"}).status_code in (200, 401):
                return ok("Answers on your network. If a phone still can't open it, let Pulsar through Windows Firewall.")
        except Exception as e:
            log.debug("Not at that address: %r", e)
    return bad("Pulsar doesn't answer on your network, only on this PC. Restart Pulsar. If it stays, let it through Windows Firewall.")


def secure(link, shared: bool) -> dict:
    s = link.status()
    if s["url"]:
        return ok("On. Your phone can open Pulsar from anywhere.")
    if not s["tailscale"]:
        return skip("Not set up. Settings, Apps and devices, has the steps if you want Pulsar away from home.")
    if not s["ready"]:
        return warn("Tailscale is on this PC but not signed in or turned off. Open it and sign in.")
    return warn("Tailscale works, but the secure link is off. Turn it on in Settings, Apps and devices.") if shared else skip("Off")


def other_pc(peer) -> dict:
    if not peer.paired:
        return skip("None")
    try:
        r = call("GET", f"{peer.url}/api/info", timeout=5, headers={"x-pulsar-token": peer.token})
    except Exception as e:
        log.debug("The other PC: %r", e)
        return warn("It doesn't answer. It has to be on, with Pulsar open and sharing turned on." + (" Your library still synced before that." if peer.last_sync else ""))
    if r.status_code == 401:
        return bad("It doesn't know this PC anymore. Pair them again with its new link.")
    return warn(str(peer.last_error)) if peer.last_error else ok("Answers, and your library syncs")


def web_engine() -> dict | None:
    """Windows: WebView2 draws the window."""
    if os.name != "nt":
        return None
    import winreg
    at = r"Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
    for root, path in ((winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\WOW6432Node\{at}"), (winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\{at}"), (winreg.HKEY_CURRENT_USER, rf"Software\{at}")):
        try:
            with winreg.OpenKey(root, path) as k:
                v = winreg.QueryValueEx(k, "pv")[0]
            if v and v != "0.0.0.0":
                return ok(f"WebView2 {v}")
        except OSError:
            continue
    return bad("WebView2 is missing, so Pulsar's window can't open properly. Install Microsoft Edge WebView2 Runtime from microsoft.com.")


def music(settings) -> dict:
    gone = [d for d in settings.music_dirs if not d.is_dir()]
    if gone:
        return warn(f"{'A folder' if len(gone) == 1 else f'{len(gone)} folders'} with your own music can't be found. Is the drive plugged in? Settings has the list.")
    return ok() if local.folders(settings) else skip("None added")


async def check(st) -> list[dict]:
    """Everything side by side: [{"name", "state", "detail"}]"""
    from .routes.settings import _addresses
    s = st.settings

    async def one(work, *args):
        try:
            return await asyncio.wait_for(asyncio.to_thread(work, *args), 30)
        except Exception as e:
            log.info("Couldn't check %s: %r", work.__name__, e)
            return warn("Couldn't be checked this time")
    backup = st.backups.error
    dbs = [p.db.path for p in st.people.all.values()]
    (web, clock), disk, lib, progs, ips = await asyncio.gather(internet(st.http), one(folder, s.data_dir), one(library, dbs), one(programs), asyncio.to_thread(_addresses))
    net, link, peer, engine, files = await asyncio.gather(one(network, s.shared, s.port, ips), one(secure, st.secure, s.shared), one(other_pc, st.syncer.peer), one(web_engine), one(music, s))
    rows = [("Pulsar's folder", disk), ("Your library", lib), ("Backups", warn(backup["text"]) if backup else ok()), ("Your music folders", files), ("Helper programs", progs),
            ("YouTube", helper(st.health._youtube(), st.helpers.waiting)), ("Internet", web), ("This PC's clock", clock), ("Other devices", net), ("Secure link", link), ("Your other PC", peer), ("The window", engine)]
    return [{"name": name, **r} for name, r in rows if r]


async def run(st) -> dict:
    got = {"name": NAME, "at": time.time(), "results": await check(st)}
    st.trace.checked(got)
    return got


async def background(st) -> None:
    await asyncio.sleep(180)  # not while Pulsar is starting
    while True:
        await run(st)
        await asyncio.sleep(86400)
