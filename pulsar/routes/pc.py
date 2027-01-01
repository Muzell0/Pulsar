"""This PC's own things: backups, the YouTube light, helper updates, hotkeys, Discord, windows, and plain words."""
from __future__ import annotations

import asyncio
import os
import threading
import time
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .. import calls, hotkeys, pc, say
from ..frame import within
from ..sources import local
from ..sources.youtube import SourceError
from .library import _st
from .settings import _is_local

router = APIRouter(prefix="/api")


def _only_here(request: Request) -> None:
    if not _is_local(request):
        raise HTTPException(403, "Do this on the computer running Pulsar.")


async def _window(what, *args):
    """Ask the app's window, off the server's own thread and never for long: after a crash it may not answer at all."""
    try:
        return await asyncio.to_thread(lambda: within(what, *args, wait=10))
    except TimeoutError:
        raise HTTPException(503, "Pulsar's window doesn't answer. Quit Pulsar and open it again.")


# ---- plain words (the command box, Siri) ----
class SayIn(BaseModel):
    text: str = Field(min_length=1, max_length=300)


@router.post("/say")
async def say_it(body: SayIn, request: Request):
    """{"text": "shuffle gym"} -> {"ok": true, "text": "Shuffling Gym"}. Always answers 200, so Siri can read it out."""
    try:
        return {"ok": True, "text": await say.do(_st(request), body.text, request.headers.get("x-pulsar-client"))}
    except (say.Unclear, ValueError) as e:
        return {"ok": False, "text": str(e)}
    except SourceError as e:
        return {"ok": False, "text": str(e)}


# ---- the focus timer ----
class FocusIn(BaseModel):
    minutes: float = Field(default=25, ge=1, le=180)
    source: str = Field(default="instrumental", pattern=r"^(instrumental|playlist:.{1,100})$")


@router.get("/focus")
def focus(request: Request):
    return {"focus": _st(request).focus.status()}


@router.post("/focus")
async def focus_start(body: FocusIn, request: Request):
    try:
        return {"focus": await _st(request).focus.start(body.minutes, body.source, request.headers.get("x-pulsar-client"))}
    except ValueError as e:
        raise HTTPException(400, str(e))
    except SourceError as e:
        raise HTTPException(502, str(e))


@router.delete("/focus")
async def focus_stop(request: Request):
    _st(request).focus.stop()
    return {"focus": None}


# ---- backups ----
@router.get("/backups")
def backups(request: Request):
    b = _st(request).backups
    return {"backups": b.all(), "error": b.error, "folder": str(b.folder) if _is_local(request) else None, "editable": _is_local(request)}


@router.post("/backups")
async def backup_now(request: Request):
    _only_here(request)
    b = _st(request).backups
    made = await asyncio.to_thread(b.try_make, "by hand")
    if not made:
        raise HTTPException(500, f"That didn't work. {b.error['text']}")
    return made


class RestoreIn(BaseModel):
    name: str = Field(max_length=80)


@router.post("/backups/restore")
async def backup_restore(body: RestoreIn, request: Request):
    _only_here(request)
    st = _st(request)
    try:
        before = await asyncio.to_thread(st.backups.restore, body.name)
    except FileNotFoundError:
        raise HTTPException(404, "That backup isn't there anymore")
    except ValueError as e:
        raise HTTPException(400, str(e))
    st.player._broadcast({"type": "synced"})
    if before["profiles"]:
        st.player._broadcast({"type": "profiles"})
    return {"before": before, "profiles": before.pop("profiles")}


@router.get("/backups/{name}")
def backup_file(name: str, request: Request):
    _only_here(request)
    p = _st(request).backups.path(name)
    if not p:
        raise HTTPException(404)
    return FileResponse(p, filename=f"Pulsar {p.name}")


# ---- the YouTube light and its helpers ----
@router.get("/health")
def health(request: Request):
    st = _st(request)
    return {"health": st.health.light(), "helpers": st.helpers.status(), "can_restart": _is_local(request) and bool(st.updater.restart)}


class HelpersIn(BaseModel):
    auto: bool


@router.put("/helpers")
def helpers_auto(body: HelpersIn, request: Request):
    _only_here(request)
    pc.save(_st(request).settings.data_dir, {"auto_helpers": body.auto})
    return _st(request).helpers.status()


@router.post("/restart")
async def restart(request: Request):
    _only_here(request)
    go = _st(request).updater.restart
    if not go:
        raise HTTPException(409, "Close Pulsar and open it again")
    asyncio.get_running_loop().call_later(0.5, go)
    return {"ok": True}


# ---- the PC app: hotkeys, Discord, its windows ----
@router.get("/pc")
def this_pc(request: Request):
    st = _st(request)
    d = pc.load(st.settings.data_dir)
    keys = hotkeys.clean(d.get("hotkeys"))
    disc = d.get("discord") or {}
    here = _is_local(request)
    return {"app": bool(st.desktop) and here, "editable": here, "actions": hotkeys.ACTIONS, "hotkeys": keys,
            "taken": st.desktop.hotkeys.taken if st.desktop and st.desktop.hotkeys else [],
            "discord": {"on": bool(disc.get("on")), "app_id": disc.get("app_id", "") if here else "", "words": st.discord.words},
            "calls": {**st.calls.settings, "works": os.name == "nt"}, "keys_work": os.name == "nt"}


class KeysIn(BaseModel):
    on: bool | None = None
    keys: dict[str, str] | None = Field(default=None, max_length=20)


@router.put("/pc/hotkeys")
def set_hotkeys(body: KeysIn, request: Request):
    _only_here(request)
    st = _st(request)
    for k, v in (body.keys or {}).items():
        if k not in hotkeys.ACTIONS or (v and not hotkeys.parse(v)):
            raise HTTPException(400, "Use Ctrl, Alt or the Windows key with another key, like Ctrl+Alt+M")
    now = hotkeys.clean(pc.load(st.settings.data_dir).get("hotkeys"))
    if body.on is not None:
        now["on"] = body.on
    now["keys"].update(body.keys or {})
    pc.save(st.settings.data_dir, {"hotkeys": now})
    if st.desktop and st.desktop.hotkeys:
        st.desktop.hotkeys.set(now)
    return this_pc(request)


class CallsIn(BaseModel):
    on: bool
    how: Literal["lower", "pause"] = "lower"


@router.get("/pc/call")
def call_now(request: Request):
    return _st(request).calls.status()


@router.put("/pc/calls")
def set_calls(body: CallsIn, request: Request):
    _only_here(request)
    st = _st(request)
    pc.save(st.settings.data_dir, {"calls": calls.clean(body.model_dump())})
    st.calls.set(body.model_dump())
    return this_pc(request)


class DiscordIn(BaseModel):
    on: bool
    app_id: str = Field(default="", pattern=r"^(\d{17,20})?$")


@router.put("/pc/discord")
def set_discord(body: DiscordIn, request: Request):
    _only_here(request)
    st = _st(request)
    if body.on and not body.app_id:
        raise HTTPException(400, "Paste your Discord app's Application ID first")
    pc.save(st.settings.data_dir, {"discord": body.model_dump()})
    st.discord.set(body.on, body.app_id)
    return this_pc(request)


class WindowIn(BaseModel):
    page: str = Field(default="", max_length=120)
    play: bool = False


@router.post("/pc/mini")
async def mini(request: Request):
    """Opens (or closes) the small window that stays on top."""
    _only_here(request)
    d = _st(request).desktop
    if not d:
        raise HTTPException(409, "The mini player opens from the Pulsar app on your PC")
    await _window(d.mini)
    return {"ok": True}


class IconIn(BaseModel):
    name: str = Field("", pattern=r"^([a-z]{4,12})?$")


@router.post("/pc/icon")
async def icon(body: IconIn, request: Request):
    """The app window's icon, also after a restart."""
    _only_here(request)
    st = _st(request)
    pc.save(st.settings.data_dir, {"icon": body.name})
    if st.desktop:
        await _window(st.desktop.icon, body.name)
    return {"ok": True}


@router.post("/pc/float/{name}")
async def float_words(name: Literal["lyrics", "taskbar"], request: Request):
    """Opens (or closes) the see-through lyrics: on the desktop, or over the taskbar."""
    _only_here(request)
    d = _st(request).desktop
    if not d:
        raise HTTPException(409, "These open from the Pulsar app on your PC")
    await _window(d.float, name)
    return {"ok": True}


@router.post("/pc/wall")
async def wall(request: Request):
    """Opens (or closes) the window with huge lyrics, on the second screen when there is one."""
    _only_here(request)
    d = _st(request).desktop
    if not d:
        raise HTTPException(409, "The lyrics window opens from the Pulsar app on your PC")
    await _window(d.wall)
    return {"ok": True}


@router.post("/pc/quit")
def quit_pulsar(request: Request):
    """Quit Pulsar in the apps menu (Linux), or `python -m pulsar.desktop --quit`."""
    _only_here(request)
    if not _st(request).quit:
        raise HTTPException(409, "This Pulsar was started in a terminal. Stop it there.")
    threading.Timer(.3, _st(request).quit).start()
    return {"ok": True}


class OpenIn(BaseModel):
    paths: list[str] = Field(min_length=1, max_length=200)


_opened = [0.0]


@router.post("/pc/open")
async def open_files(body: OpenIn, request: Request):
    """Music opened from a folder with "Open with Pulsar". Windows starts Pulsar once for every file you
    picked, so files that come right after each other play one after another."""
    _only_here(request)
    st = _st(request)
    got = await asyncio.to_thread(lambda: [t for p in body.paths if (t := local.open_file(st.db, Path(p)))])
    if got:
        if time.monotonic() - _opened[0] < 3 and st.player.current:
            st.player.add(got)
        else:
            st.player.play(got, start=0, shuffle=False)
        _opened[0] = time.monotonic()
    if not (d := st.desktop):  # it may just be closing
        return {"shown": False, "songs": len(got)}
    await _window(d.show)
    return {"shown": True, "songs": len(got)}


class WatchIn(BaseModel):
    games: bool | None = None
    away: bool | None = None
    copied: bool | None = None
    paper: bool | None = None


@router.get("/pc/watch")
def watch(request: Request):
    return {**_st(request).watch.status(), "editable": _is_local(request)}


@router.put("/pc/watch")
async def set_watch(body: WatchIn, request: Request):
    _only_here(request)
    return {**await _st(request).watch.set(body.model_dump(exclude_none=True)), "editable": True}


@router.post("/pc/show")
async def show(body: WindowIn, request: Request):
    """A taskbar playlist was clicked while Pulsar is open: come forward and play it."""
    from ..jumplist import SAFE
    _only_here(request)
    st = _st(request)
    if body.page and not SAFE.match(body.page):
        raise HTTPException(400, "Unknown page")
    if body.play and body.page:
        kind, _, pid = body.page.partition("/")
        p = st.db.playlist(pid) if kind == "playlist" else None
        tracks = p["tracks"] if p else st.db.likes() if kind == "liked" else []
        if tracks:
            st.player.play(tracks, start=None, source={"href": f"#/{body.page}", "title": p["name"] if p else "Liked Songs", "kind": "Playlist"})
    if not (d := st.desktop):
        return {"shown": False}
    await _window(d.show, body.page)
    return {"shown": True}
