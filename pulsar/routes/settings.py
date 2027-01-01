"""Settings page API, plus phone pairing (a QR code your phone can scan).

Changing settings is only allowed from the computer Pulsar runs on, so a phone
(or a leaked token) can play music but can't point Pulsar at other folders.
"""
from __future__ import annotations

import asyncio
import io
import re
import secrets
import socket
import time
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

from ..config import COOKIE_BROWSERS, save_settings
from .. import signin
from ..sources import local, tools
from ..sources.youtube import FORMATS
from ..whisper import MODELS

router = APIRouter(prefix="/api/settings")
_busy: set[asyncio.Task] = set()  # keeps what runs on after an answer alive until it's done
LOCAL_HOSTS = {"127.0.0.1", "::1", "localhost", "testclient"}


def _is_local(request: Request) -> bool:
    return (request.client.host if request.client else "") in LOCAL_HOSTS


def _addresses() -> list[str]:
    """This computer's IPs other devices could use. Tailscale (100.x) first."""
    ips: set[str] = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    try:  # the address used for outgoing traffic (works even when hostname lookup doesn't)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            ips.add(s.getsockname()[0])
    except OSError:
        pass
    ips = {ip for ip in ips if not ip.startswith("127.")}
    return sorted(ips, key=lambda ip: (not ip.startswith("100."), ip))


def _pair_url(request: Request) -> str | None:
    st = request.app.state.settings
    if not st.shared:
        return None
    if request.app.state.secure.url:
        return f"{request.app.state.secure.url}/?token={st.token}#/home"
    ips = _addresses()
    if not ips:
        return None
    return f"http://{ips[0]}:{st.port}/?token={st.token}#/home"


PAIR_CODE_LIFETIME = 10 * 60
PAIR_MAX_TRIES = 5


def pair_code(app_state) -> dict:
    """A short code phones can type instead of the long token. Lasts 10 minutes."""
    p = getattr(app_state, "pairing", None)
    if not p or p["expires"] < time.time() or p["tries"] >= PAIR_MAX_TRIES:
        p = {"code": f"{secrets.randbelow(1_000_000):06d}", "expires": time.time() + PAIR_CODE_LIFETIME, "tries": 0}
        app_state.pairing = p
    return p


@router.get("")
def get_settings(request: Request):
    st = request.app.state.settings
    here = _is_local(request)
    kid = request.app.state.people.profiles.active["kid"]
    return {
        "editable": here,
        "music_dirs": [str(p) for p in st.music_dirs],
        "audio_quality": st.audio_quality,
        "whisper_model": st.whisper_model,
        "auto_update": st.auto_update,
        "youtube_cookies": st.youtube_cookies,
        "whisper_installed": request.app.state.whisper._installed,
        "share": st.shared,
        "port": st.port,
        "config_path": str(st.path) if here and st.path else None,
        "data_dir": str(st.data_dir) if here else None,
        "log_file": str(st.data_dir / "pulsar.log") if here else None,
        "pair_url": _pair_url(request) if here and not kid else None,
        "pair_code": pair_code(request.app.state)["code"] if here and st.shared and not kid else None,
        "addresses": _addresses() if here else [],
        "listening_on": request.app.state.listening_on,
        "tools": {k: bool(v) for k, v in tools.status().items()},
        "youtube_signin": {
            "saved": signin.cookie_path(st.data_dir).is_file() if here else False,
            "window": here and callable(getattr(request.app.state, "open_signin", None)),
        },
    }


class SettingsIn(BaseModel):
    music_dirs: list[str] | None = Field(default=None, max_length=50)
    audio_quality: str | None = None
    whisper_model: str | None = None
    auto_update: bool | None = None
    youtube_cookies: str | None = None
    share: bool | None = None
    new_token: bool = False


@router.put("")
async def put_settings(body: SettingsIn, request: Request):
    if not _is_local(request):
        raise HTTPException(403, "Settings can only be changed on the computer running Pulsar.")
    app = request.app.state
    st = app.settings
    if body.music_dirs is not None:
        dirs = [Path(d.strip().strip('"')).expanduser() for d in body.music_dirs if d.strip()]
        missing = [str(d) for d in dirs if not d.is_dir()]
        if missing:
            raise HTTPException(400, f"Couldn't find this folder: {missing[0]}")
        st.music_dirs = dirs
        asyncio.get_running_loop().run_in_executor(None, local.scan, app.db, local.folders(st))

    if body.audio_quality is not None:
        if body.audio_quality not in FORMATS:
            raise HTTPException(400, "Audio quality must be compat or best")
        st.audio_quality = body.audio_quality
        if hasattr(app.youtube, "format"):
            app.youtube.format = FORMATS[body.audio_quality]
        app.downloads.format = "bestaudio[ext=m4a]/bestaudio" if body.audio_quality == "compat" else "bestaudio/best"

    if body.whisper_model is not None:
        if body.whisper_model not in MODELS:
            raise HTTPException(400, "Whisper model must be off, base, small or medium")
        st.whisper_model = body.whisper_model

    if body.auto_update is not None:
        st.auto_update = body.auto_update
        if body.auto_update:  # one that was found earlier comes in now, ready for when you quit
            later = asyncio.get_running_loop().create_task(app.updater.fetch_ahead())
            _busy.add(later)
            later.add_done_callback(_busy.discard)

    cookies_msg = None
    if body.youtube_cookies is not None:
        b = body.youtube_cookies.lower().strip()
        if b and b not in COOKIE_BROWSERS and b != "pulsar":
            raise HTTPException(400, "Pick Firefox, Chrome, Edge, Brave, Opera or Vivaldi")
        if b == "pulsar":  # the sign-in saved by Sign in here or a cookies file
            text = signin.load(st.data_dir)
            ok, cookies_msg = signin.check_text(text or "")
            if not text or not ok:
                raise HTTPException(400, "Pulsar has no YouTube sign-in saved. Use Sign in here first.")
            tools.set_cookie_text(text)
        else:
            if b:
                ok, cookies_msg = await asyncio.to_thread(tools.check_cookies, b)
                if not ok:
                    raise HTTPException(400, cookies_msg)
            tools.set_cookie_text(None)
            tools.set_cookies_browser(b)
        st.youtube_cookies = b
        if hasattr(app.youtube, "_cache"):
            app.youtube._cache.clear()  # resolve again, this time signed in

    if body.share is not None:
        st.host = "0.0.0.0" if body.share else "127.0.0.1"
    if (st.shared and not st.token) or body.new_token:
        st.token = secrets.token_urlsafe(12)  # takes effect right away

    save_settings(st)
    # Only switching between "this computer only" and "other devices too" needs a restart.
    restart = st.shared != (app.listening_on == "shared")
    return {"ok": True, "restart_needed": restart, "message": cookies_msg}


# ---- Pulsar's own YouTube sign-in (signin.py) ----
@router.post("/youtube-signin")
async def youtube_signin_window(request: Request):
    """Open the sign-in window (desktop app only). The result arrives as a "signin" event."""
    if not _is_local(request):
        raise HTTPException(403, "Sign in on the computer running Pulsar.")
    app = request.app.state
    opener = getattr(app, "open_signin", None)
    if not callable(opener):
        raise HTTPException(409, "Sign in here only works in the Pulsar app. Use a cookies file instead.")
    loop = asyncio.get_running_loop()

    def done(text):  # called from the window's thread
        if text is None:
            ok, msg = False, "The sign-in window closed before you finished signing in."
        else:
            ok, msg = signin.save(app, text)
        loop.call_soon_threadsafe(app.player._broadcast, {"type": "signin", "ok": ok, "message": msg})

    opener(done)
    return {"ok": True}


class CookiesIn(BaseModel):
    text: str = Field(max_length=2_000_000)


@router.put("/youtube-cookies")
def youtube_cookies_file(body: CookiesIn, request: Request):
    if not _is_local(request):
        raise HTTPException(403, "Sign in on the computer running Pulsar.")
    ok, msg = signin.save(request.app.state, body.text)
    if not ok:
        raise HTTPException(400, msg)
    return {"ok": True, "message": msg}


@router.delete("/youtube-signin")
def youtube_sign_out(request: Request):
    if not _is_local(request):
        raise HTTPException(403, "Sign out on the computer running Pulsar.")
    app = request.app.state
    signin.sign_out(app)
    if app.settings.youtube_cookies == "pulsar":
        app.settings.youtube_cookies = ""
        save_settings(app.settings)
    return {"ok": True}


@router.get("/pair.svg")
def pair_qr(request: Request):
    if not _is_local(request):
        raise HTTPException(403, "Open Settings on the computer running Pulsar to pair a phone.")
    url = _pair_url(request)
    if not url:
        raise HTTPException(404, "Turn on 'Use Pulsar on other devices' first.")
    import qrcode
    import qrcode.image.svg

    img = qrcode.make(url, image_factory=qrcode.image.svg.SvgPathFillImage, box_size=12, border=2)
    buf = io.BytesIO()
    img.save(buf)
    return Response(buf.getvalue(), media_type="image/svg+xml", headers={"Cache-Control": "no-store"})


pair_router = APIRouter()


class PairIn(BaseModel):
    code: str = Field(min_length=6, max_length=6)


@pair_router.post("/api/pair")
def pair(body: PairIn, request: Request):
    """Trade the 6-digit code from Settings for this Pulsar's token. Works without the token."""
    st = request.app.state.settings
    p = getattr(request.app.state, "pairing", None)
    if not st.shared or not st.token or not p or p["expires"] < time.time() or p["tries"] >= PAIR_MAX_TRIES:
        raise HTTPException(403, "That code expired. Open Settings on your PC for a fresh one.")
    if not secrets.compare_digest(body.code, p["code"]):
        p["tries"] += 1
        left = PAIR_MAX_TRIES - p["tries"]
        raise HTTPException(403, f"Wrong code. {left} tries left." if left else "Too many wrong tries. Open Settings on your PC for a new code.")
    p["tries"] = PAIR_MAX_TRIES  # one use only
    return {"token": st.token}


@pair_router.get("/manifest.webmanifest")
def manifest(request: Request, token: str = "", icon: str = ""):
    """The home-screen app's manifest. With the right token, the icon opens Pulsar already unlocked
    (iPhone home-screen apps don't share Safari's storage)."""
    import json
    from pathlib import Path

    from fastapi.responses import JSONResponse

    data = json.loads((Path(__file__).resolve().parent.parent / "web" / "manifest.webmanifest").read_text(encoding="utf-8"))
    if re.fullmatch(r"[a-z]{4,12}", icon) and (Path(__file__).resolve().parent.parent / "web" / "icons" / icon).is_dir():
        data["icons"] = [{"src": f"icons/{icon}/192.png", "sizes": "192x192", "type": "image/png"},
                         *({"src": f"icons/{icon}/512.png", "sizes": "512x512", "type": "image/png", "purpose": p} for p in ("any", "maskable"))]
    st = request.app.state.settings
    if token and st.token and secrets.compare_digest(token, st.token):
        data["start_url"] = f"./?token={token}#/home"
    return JSONResponse(data, media_type="application/manifest+json", headers={"Cache-Control": "no-store"})
