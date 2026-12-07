"""Connect Spotify: Client ID, login, callback, sync, disconnect."""
from __future__ import annotations

import html
import webbrowser

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from ..config import save_settings
from ..spotify import SpotifyError
from .settings import _is_local

router = APIRouter(prefix="/api/spotify")


def _sp(request: Request):
    return request.app.state.spotify


def _local_only(request: Request) -> None:
    if not _is_local(request):
        raise HTTPException(403, "Connect Spotify from the computer running Pulsar.")


@router.get("")
def status(request: Request):
    sp = _sp(request)
    return {**sp.status.public(), "client_id_set": bool(request.app.state.settings.spotify_client_id),
            "redirect_uri": sp.redirect_uri, "playback": request.app.state.spotify_playback.status()}


class PlaybackIn(BaseModel):
    enabled: bool


@router.put("/playback")
def set_playback(body: PlaybackIn, request: Request):
    """The "Play through Spotify" switch."""
    _local_only(request)
    st = request.app.state
    st.settings.spotify_playback = body.enabled
    save_settings(st.settings)
    pb = st.spotify_playback
    pb.failed.clear()
    pb.note = ""
    st.player._changed()  # the current song may move to (or from) the Spotify app right now
    return pb.status()


class ClientIn(BaseModel):
    client_id: str = Field(min_length=0, max_length=64)


@router.put("/client")
def set_client(body: ClientIn, request: Request):
    _local_only(request)
    cid = body.client_id.strip()
    if cid and (len(cid) != 32 or not cid.isalnum()):
        raise HTTPException(400, "That doesn't look like a Client ID. It's 32 letters and numbers, from your Spotify app's Settings.")
    st = request.app.state.settings
    st.spotify_client_id = cid
    save_settings(st)
    return {"ok": True}


@router.post("/connect")
def connect(request: Request):
    _local_only(request)
    try:
        url = _sp(request).login_url()
    except SpotifyError as e:
        raise HTTPException(400, str(e))
    try:
        webbrowser.open(url)  # Spotify's login page, in your normal browser
    except Exception:
        pass
    return {"url": url}


@router.get("/callback", response_class=HTMLResponse)
async def callback(request: Request, code: str = "", state: str = "", error: str = ""):
    sp = _sp(request)
    if error:
        msg = "You said no on Spotify's page, so nothing was connected." if error == "access_denied" else f"Spotify said: {error}"
        return _page("Not connected", msg)
    try:
        user = await sp.finish_login(code, state)
    except SpotifyError as e:
        return _page("Not connected", str(e))
    sp.start_sync()
    return _page(f"Connected as {user}", "Pulsar is copying your Spotify library now. You can close this tab and go back to Pulsar.")


@router.post("/sync")
async def sync(request: Request):
    sp = _sp(request)
    if not sp.status.connected:
        raise HTTPException(400, "Connect Spotify first.")
    sp.start_sync()
    return sp.status.public()


@router.post("/retry")
async def retry(request: Request):
    """Search YouTube Music again for every song that wasn't found."""
    sp = _sp(request)
    if not sp.status.connected:
        raise HTTPException(400, "Connect Spotify first.")
    return {"forgotten": sp.retry_missing()}


@router.post("/folders")
async def folders(request: Request):
    """Read folders from the Spotify app on this PC right now (no Spotify servers involved)."""
    sp = _sp(request)
    n = await sp.sync_folders_only()
    return {"folders": n, "note": sp.status.folders_note}


@router.post("/load/{pid}")
async def load(pid: str, request: Request):
    """Load the songs of a saved playlist (someone else's) the first time you open it."""
    if not _sp(request).load_playlist(pid):
        raise HTTPException(404, "That isn't a Spotify playlist.")
    return {"loading": True}


@router.post("/disconnect")
def disconnect(request: Request):
    _local_only(request)
    _sp(request).disconnect()
    return {"ok": True}


def _page(title: str, text: str) -> HTMLResponse:
    t, x = html.escape(title), html.escape(text)
    return HTMLResponse(f"""<!doctype html><meta charset="utf-8"><title>{t} · Pulsar</title>
<body style="margin:0;min-height:100vh;display:grid;place-items:center;background:#0e0b20;color:#eeeaff;font-family:'Segoe UI',system-ui,sans-serif">
<main style="max-width:440px;padding:32px;text-align:center"><svg viewBox="0 0 32 32" width="56" height="56" style="color:#7df3ff">
<circle cx="16" cy="16" r="5" fill="currentColor"/><path d="M16 1v8M16 23v8" stroke="currentColor" stroke-width="2.4" stroke-linecap="round"/></svg>
<h1 style="font-size:24px;margin:16px 0 8px">{t}</h1><p style="color:#a39dcf;line-height:1.5">{x}</p></main></body>""")
