"""Settings > Debugging (trace.py), the device check-up, and who Pulsar talks to."""
from __future__ import annotations

import asyncio
import io
import json
import logging
import shutil
import threading
import time
import zipfile
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse, Response
from pydantic import BaseModel, ConfigDict, Field

from .. import checkpc, pc
from .. import report as report_maker
from .. import trace as tr
from ..checkpc import size
from ..outgoing import CALLS
from ..plain import explain
from ..player import crossfade_pref, load_prefs, normalize_pref, save_prefs
from ..sources import tools
from .settings import _is_local

router = APIRouter(prefix="/api/debug")
log = logging.getLogger("pulsar.debug")


def _t(request: Request) -> tr.Trace:
    return request.app.state.trace


def _extra(st) -> dict:
    s = st.settings
    return {"speaker": (st.player.snapshot(False)["output"] or {}).get("name"), "songs_liked": len(st.db.liked_ids()), "playlists": len(st.db.playlists()), "disk_free": size(shutil.disk_usage(s.data_dir).free),
            "helpers": {k: bool(v) for k, v in tools.status().items()}}


def _settings(st) -> dict:
    """The ones that change how things go, and nothing about who you are."""
    s, prefs, mine = st.settings, load_prefs(st.settings.data_dir), pc.load(st.settings.data_dir)
    on = lambda v: "on" if v else "off"  # noqa: E731
    return {"Sound quality": s.audio_quality, "Crossfade": f"{crossfade_pref(prefs):g} s", "Even out volume": normalize_pref(prefs), "Sharing with other devices": on(s.shared),
            "Secure link": on(st.secure.url), "YouTube": st.health.light()["title"], "YouTube sign-in": on(s.youtube_cookies), "YouTube helper": st.helpers.status()["version"],
            "Plays through downloads": on(getattr(st.youtube, "download_mode", False)), "Spotify songs in the Spotify app": on(s.spotify_playback), "Making lyrics": s.whisper_model,
            "Plugins on": ", ".join(sorted(st.plugins.on)) or "none", "Games it watches for": len(st.games.games), "Lights": on((mine.get("lights") or {}).get("on")), "Keyboard lights": on((mine.get("keys") or {}).get("on")),
            "Updates by itself": on(s.auto_update), "Detailed tracking": on(st.trace.detail)}


def _report(request: Request) -> str:
    st = request.app.state
    _know(st)
    who = st.trace.devices.get(request.headers.get("x-pulsar-client", "")[:80], {}).get("name", "")
    return report_maker.make(st.trace, _extra(st), _settings(st), who, st.pulse.summary())


@router.get("")
def overview(request: Request):
    t, here = _t(request), _is_local(request)
    probs = [{**g, **(explain(g["kind"], g["what"], g.get("data")) or {})} for g in t.problems()[:80]]
    return {"detail": t.detail, "system": t.system(), "steps": t.steps, "problems": probs, "speed": t.speed()[:40], "devices": t.device_list(), "update": t.since_update(),
            "checks": sorted(t.checks.values(), key=lambda c: -c["at"]), "events": len(t.events), "local": here, "back": request.app.state.updater.status.back, "folder": str(t.folder) if here else None}


@router.get("/events")
def events(request: Request, after: int = 0, kind: str = "", level: str = "", q: str = "", device: str = ""):
    t = _t(request)
    last, rows = t.n, list(t.events)
    return {"events": t.find(after, kind[:20], level, q[:100], device[:80]), "kinds": sorted({e["kind"] for e in rows}), "last": last,
            "devices": [tr.HERE, *sorted({d for e in rows if (d := (e.get("data") or {}).get("device"))} - {tr.HERE})]}


class Event(BaseModel):
    model_config = ConfigDict(extra="allow")
    kind: str = Field(max_length=20, pattern=r"^[a-z]+$")
    what: str = Field(max_length=600)
    level: Literal["debug", "info", "warn", "error"] = "info"


class Batch(BaseModel):
    name: str = Field(max_length=80)
    about: dict = {}
    now: float | None = None  # its own clock, in milliseconds
    events: list[Event] = Field(max_length=120)


@router.post("/from")
def from_device(body: Batch, request: Request):
    """What a window or phone noticed about itself (js/trace.js)."""
    who = request.headers.get("x-pulsar-client", "") or "someone"
    events = [e.model_dump() for e in body.events]
    if any(len(json.dumps(e)) > 12_000 for e in events):
        raise HTTPException(413, "That's too much at once")
    _t(request).from_device(who[:80], body.name, body.about, events, body.now)
    return {"detail": _t(request).detail}


class Mark(BaseModel):
    text: str = Field("", max_length=300)
    device: str = Field("", max_length=80)


@router.post("/mark")
def mark(body: Mark, request: Request):
    """"Something's wrong right now": a flag in the list, so the minute before it can be found."""
    st = request.app.state
    s = st.player.snapshot(with_queue=False)
    return {"n": _t(request).note("mark", body.text.strip() or "Something was wrong here", "info", device=body.device,
                                  player={k: s[k] for k in ("playing", "position", "index", "volume", "external", "output", "speed", "crossfade")} | {"song": (s["current"] or {}).get("id")})["n"]}


class Break(BaseModel):
    what: Literal["answer", "thread", "job", "stall", "secret"]


@router.post("/break")
async def break_it(body: Break):
    """Settings > Debugging > Test the recorder: goes wrong on purpose, the way real trouble does."""
    def fail(where: str):
        raise RuntimeError(f"A test error in {where}")
    if body.what == "answer":
        fail("an answer")
    if body.what == "thread":
        threading.Thread(target=fail, args=("the background",), name="A test").start()
    if body.what == "job":
        async def job():
            fail("a job nobody waits for")
        asyncio.get_running_loop().create_task(job())
    if body.what == "stall":
        time.sleep(2.5)  # on purpose not asyncio's: everything waits
    if body.what == "secret":
        log.warning("A test line with a made-up secret: token=pulsar-test-secret-1234 password: hunter2hunter2 someone@example.com")
    return {"ok": True}


class Result(BaseModel):
    name: str = Field(max_length=80)
    state: Literal["ok", "warn", "bad", "skip"]
    detail: str = Field("", max_length=300)


class Checks(BaseModel):
    name: str = Field(max_length=80)
    results: list[Result] = Field(max_length=40)


@router.post("/checkup")
def checkup(body: Checks, request: Request):
    _t(request).checked({"name": body.name, "at": time.time(), "results": [r.model_dump() for r in body.results]})
    return {"ok": True}


@router.post("/pc")
async def check_pc(request: Request):
    """Whether the PC itself has everything Pulsar needs."""
    return await checkpc.run(request.app.state)


class Detail(BaseModel):
    detail: bool


@router.put("")
def detail(body: Detail, request: Request):
    t = _t(request)
    t.detail = body.detail
    save_prefs(request.app.state.settings.data_dir, {"trace_detail": body.detail})
    t.note("start", f"Detailed tracking {'on' if body.detail else 'off'}")
    return {"detail": t.detail}


@router.delete("")
def clear(request: Request):
    _t(request).clear()
    return {"ok": True}


def _know(st) -> None:
    """Whose names stay out of a report."""
    f = st.friends
    tr.know([*(p["name"] for p in st.people.profiles.all), (f.me or {}).get("name"), *(x["name"] for x in f._all("friend", "wants", "asked")), st.spotify.status.user])


@router.get("/report", response_class=PlainTextResponse)
def report(request: Request):
    return _report(request)


@router.get("/report.zip")
def report_zip(request: Request):
    """The report with every event and the log behind it, for a problem that needs digging."""
    t, st = _t(request), request.app.state
    t.flush()
    text = _report(request)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("report.md", text)
        z.writestr("events.jsonl", tr.unname("\n".join(json.dumps(e, ensure_ascii=False) for e in t.rows())))
        try:
            z.writestr("pulsar.log", tr.hide((st.settings.data_dir / "pulsar.log").read_text(encoding="utf-8", errors="replace")[-400_000:]))
        except OSError:
            pass
    return Response(out.getvalue(), media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="pulsar-debug-{time.strftime("%Y-%m-%d-%H%M")}.zip"'})


@router.get("/pulse")
def pulse(request: Request):
    """How much memory and work Pulsar took over the last day."""
    return {"samples": request.app.state.pulse.rows()}


@router.get("/calls")
def calls(days: int = Query(1, ge=1, le=30)):
    return {"days": days, "calls": CALLS.list(days)}
