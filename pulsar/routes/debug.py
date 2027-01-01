"""Settings > Debugging (trace.py), the device check-up, and who Pulsar talks to."""
from __future__ import annotations

import io
import json
import time
import zipfile
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import PlainTextResponse, Response
from pydantic import BaseModel, ConfigDict, Field

from .. import trace as tr
from ..outgoing import CALLS
from ..player import save_prefs
from ..sources import tools
from .settings import _is_local

router = APIRouter(prefix="/api/debug")


def _t(request: Request) -> tr.Trace:
    return request.app.state.trace


def _extra(st) -> dict:
    s = st.settings
    return {"youtube": st.health.light()["title"], "helpers": tools.status(), "shared": s.shared, "quality": s.audio_quality, "youtube_signin": bool(s.youtube_cookies),
            "speaker": (st.player.snapshot(False)["output"] or {}).get("name"), "songs_liked": len(st.db.liked_ids()), "playlists": len(st.db.playlists())}


@router.get("")
def overview(request: Request):
    t = _t(request)
    probs = t.problems()
    return {"detail": t.detail, "system": t.system(), "steps": t.steps, "problems": probs[:80], "speed": t.speed()[:40], "devices": t.device_list(),
            "checks": sorted(t.checks.values(), key=lambda c: -c["at"]), "events": len(t.events), "local": _is_local(request), "folder": str(t.folder) if _is_local(request) else None}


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


class Result(BaseModel):
    name: str = Field(max_length=80)
    state: Literal["ok", "warn", "bad", "skip"]
    detail: str = Field("", max_length=300)


class Checks(BaseModel):
    name: str = Field(max_length=80)
    results: list[Result] = Field(max_length=40)


@router.post("/checkup")
def checkup(body: Checks, request: Request):
    t = _t(request)
    t.checks[body.name] = {"name": body.name, "at": time.time(), "results": [r.model_dump() for r in body.results]}
    bad = [r.name for r in body.results if r.state == "bad"]
    t.note("checkup", f"{body.name}: {sum(r.state == 'ok' for r in body.results)} things work" + (f", not working: {', '.join(bad)}" if bad else ""), "warn" if bad else "info")
    return {"ok": True}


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
    _know(request.app.state)
    return _t(request).report(_extra(request.app.state))


@router.get("/report.zip")
def report_zip(request: Request):
    """The report with every event and the log behind it, for a problem that needs digging."""
    t, st = _t(request), request.app.state
    t.flush()
    _know(st)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("report.md", t.report(_extra(st)))
        z.writestr("events.jsonl", tr.unname("\n".join(json.dumps(e, ensure_ascii=False) for e in list(t.events))))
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
def calls(days: Literal[1, 7, 30] = 1):
    return {"days": days, "calls": CALLS.list(days)}
