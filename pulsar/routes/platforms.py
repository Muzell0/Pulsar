"""Your music apps in one library: what comes in by itself, copies going out, files, dates and the timeline."""
from __future__ import annotations

import json
import re
import webbrowser
from collections import Counter
from datetime import datetime

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, Field

from ..config import save_settings
from ..platforms import NAMES, PlatformError, parse_deezer, platform_of, to_csv
from ..tidal import TidalError
from .settings import _is_local
from .spotify import _page

router = APIRouter(prefix="/api")


def _st(request: Request):
    return request.app.state


def _local_only(request: Request) -> None:
    if not _is_local(request):
        raise HTTPException(403, "Connect TIDAL from the computer running Pulsar.")


@router.get("/platforms")
def status(request: Request):
    return _st(request).platforms.status()


class FollowIn(BaseModel):
    who: str = Field(default="", max_length=300)
    keep: bool = True  # look again by itself, every six hours


@router.post("/platforms/{platform}/follow")
async def follow(platform: str, body: FollowIn, request: Request):
    """Bring in that app's library now, and (keep) keep bringing in what's new."""
    from ..sources.soundcloud import parse_profile

    st, who = _st(request), body.who.strip()
    if platform == "soundcloud":
        who = parse_profile(who) or ""
        if not who:
            raise HTTPException(400, "Paste a SoundCloud profile link, like soundcloud.com/yourname.")
    elif platform == "deezer":
        found = parse_deezer(who)
        if not found or found[0] != "user":
            raise HTTPException(400, "Paste your Deezer profile link, like deezer.com/profile/123456.")
        who = found[1]
    elif platform == "youtube":
        who = ""
        if not st.platforms.status()["youtube_signed_in"]:
            raise HTTPException(400, "Sign in to YouTube first (Settings > YouTube sign-in), then Pulsar can read your library.")
    elif platform == "tidal":
        who = ""
        if not st.platforms.tidal.connected:
            raise HTTPException(400, "Connect TIDAL first.")
    else:
        raise HTTPException(400, "Pulsar can't read that app by itself. Use a file for it.")
    job = st.platforms.bring_in(platform, who)
    if body.keep:
        st.platforms.follow(platform, who)
    return {"job": job.public(), "who": who}


@router.delete("/platforms/{platform}/follow")
def unfollow(platform: str, request: Request):
    _st(request).platforms.unfollow(platform)
    return {"ok": True}


# ---- TIDAL's login, and music you download yourself ----
class ClientIn(BaseModel):
    client_id: str = Field(max_length=100)


@router.put("/tidal/client")
def tidal_client(body: ClientIn, request: Request):
    _local_only(request)
    cid = body.client_id.strip()
    if cid and not re.fullmatch(r"[A-Za-z0-9_-]{8,100}", cid):
        raise HTTPException(400, "That doesn't look like a Client ID. Copy it from your app on developer.tidal.com.")
    st = _st(request)
    st.settings.tidal_client_id = cid
    save_settings(st.settings)
    return st.platforms.tidal.status()


@router.post("/tidal/connect")
def tidal_connect(request: Request):
    _local_only(request)
    try:
        url = _st(request).platforms.tidal.login_url()
    except TidalError as e:
        raise HTTPException(400, str(e))
    try:
        webbrowser.open(url)
    except Exception:
        pass
    return {"url": url}


@router.get("/tidal/callback", response_class=HTMLResponse)
async def tidal_callback(request: Request, code: str = "", state: str = "", error: str = ""):
    pl = _st(request).platforms
    if error:
        return _page("Not connected", "You said no on TIDAL's page, so nothing was connected." if error == "access_denied" else f"TIDAL said: {error}")
    try:
        user = await pl.tidal.finish(code, state)
    except TidalError as e:
        return _page("Not connected", str(e))
    pl.bring_in("tidal", "")
    pl.follow("tidal", "")
    return _page(f"Connected as {user}", "Pulsar is copying your TIDAL library now. You can close this tab and go back to Pulsar.")


@router.post("/tidal/disconnect")
def tidal_disconnect(request: Request):
    pl = _st(request).platforms
    pl.tidal.disconnect()
    pl.unfollow("tidal")
    return {"ok": True}


class IncomingIn(BaseModel):
    on: bool


@router.get("/incoming")
def incoming(request: Request):
    return _st(request).incoming.settings()


@router.put("/incoming")
def set_incoming(body: IncomingIn, request: Request):
    return _st(request).incoming.turn(body.on)


# ---- a playlist in another app ----
def _playlist(request: Request, pid: str) -> dict:
    p = _st(request).db.playlist(pid)
    if not p:
        raise HTTPException(404, "That playlist doesn't exist anymore")
    return p


@router.get("/platforms/copies/{pid}")
def copies(pid: str, request: Request):
    pl = _st(request).platforms
    return {"copies": pl.copies(pid), "jobs": [j.public() for (p, _), j in pl.jobs.items() if p == pid]}


@router.post("/platforms/copies/{pid}/{to}")
async def copy(pid: str, to: str, request: Request):
    _playlist(request, pid)
    try:
        return _st(request).platforms.copy(pid, to).public()
    except PlatformError as e:
        raise HTTPException(409, str(e))


@router.delete("/platforms/copies/{pid}/{to}")
def stop_copy(pid: str, to: str, request: Request):
    _st(request).platforms.stop_copy(pid, to)
    return {"ok": True}


# ---- files ----
def _file(text: str, name: str) -> Response:
    safe = re.sub(r"[^A-Za-z0-9 _-]+", "", name).strip()[:60] or "Pulsar playlist"
    return Response(text.encode("utf-8-sig"), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{safe}.csv"', "Cache-Control": "no-store"})


@router.get("/platforms/file/{pid}")
def playlist_file(pid: str, request: Request):
    p = _playlist(request, pid)
    return _file(to_csv([p]), p["name"])


@router.get("/platforms/file")
def library_file(request: Request):
    db = _st(request).db
    dates = db.liked_dates()
    lists = [db.playlist(p["id"]) for p in db.playlists() if p["count"]]
    return _file(to_csv([p for p in lists if p], [(t, dates.get(t.id)) for t in db.likes()]), "Pulsar library")


# ---- dates ----
def since(p: dict) -> tuple[float | None, str]:
    """(when, 'made' or 'first'): when a playlist was made. An app that doesn't say gets its first song's date."""
    if p.get("made_at"):
        return p["made_at"], "made"
    if platform_of(p["origin"]) == "pulsar":
        return p["created_at"], "made"
    return p.get("first_added"), "first"


@router.get("/platforms/dates")
def song_dates(id: str, request: Request):
    d = _st(request).db.song_dates(id)
    for p in d["playlists"]:
        p["platform"] = NAMES[platform_of(p.pop("origin"))]
    return d


@router.get("/platforms/timeline")
def timeline(request: Request):
    """Year by year, newest first: the songs you found, who you were into, and the playlists you made."""
    from .library import _decorate

    db, years = _st(request).db, {}
    year = lambda at: datetime.fromtimestamp(at).year  # noqa: E731
    slot = lambda y: years.setdefault(y, {"songs": 0, "artists": Counter(), "apps": Counter(), "first": [], "playlists": [], "notes": [], "gigs": []})  # noqa: E731
    for s in db.timeline():
        y, t = slot(year(s["at"])), json.loads(s["track"])
        y["songs"] += 1
        y["artists"].update((t.get("artists") or [])[:1])
        if s["origin"]:
            y["apps"][platform_of(s["origin"])] += 1
        if len(y["first"]) < 6:
            y["first"].append({**t, "added_at": s["at"]})
    for p in db.playlists():
        at, kind = since(p)
        if at and not (p["origin"] == "spotify-sync" and p["owner"] and not p["collaborative"]):
            slot(year(at))["playlists"].append({**{k: p[k] for k in ("id", "name", "image", "covers", "count")},
                                               "at": at, "kind": kind, "platform": platform_of(p["origin"])})
    for n in _st(request).songs.notes():
        slot(year(n["noted_at"]))["notes"].append(n)
    for g in _st(request).gigs.all():
        slot(int(g["day"][:4]))["gigs"].append(g)
    return {"years": [{"year": y, "gigs": v["gigs"][::-1], "notes": _decorate(request, v["notes"]), "songs": v["songs"], "artists": v["artists"].most_common(3), "apps": dict(v["apps"]),
                       "first": _decorate(request, v["first"]), "playlists": sorted(v["playlists"], key=lambda p: p["at"])}
                      for y, v in sorted(years.items(), reverse=True)]}
