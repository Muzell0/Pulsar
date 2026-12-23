"""Who made a song, what else they made, and a few facts about an artist, from MusicBrainz."""
from __future__ import annotations

import re

from .musicbrainz import MusicBrainz, plain, quoted

ROLES = (("Written by", {"composer", "lyricist", "writer", "librettist", "translator"}),
         ("Produced by", {"producer", "co-producer", "executive producer"}),
         ("Performed by", {"vocal", "instrument", "performer", "performing orchestra", "conductor", "chorus master", "programming"}),
         ("Arranged by", {"arranger", "instrument arranger", "vocal arranger", "orchestrator"}),
         ("Remixed by", {"remixer", "DJ-mix"}),
         ("Mixed and recorded by", {"mix", "engineer", "recording", "mastering", "sound", "editor", "audio"}))
MBID = re.compile(r"^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$")


def _fold(s: str) -> str:
    from .db import _fold as fold
    return fold(s)


def _who(credit) -> str:
    return "".join(f"{a.get('name', '')}{a.get('joinphrase', '')}" for a in credit or [] if isinstance(a, dict))


def _group(relations: list[dict]) -> list[dict]:
    out = {title: {} for title, _ in ROLES}
    def add(r):
        a = r.get("artist")
        title = next((t for t, kinds in ROLES if r.get("type") in kinds), None)
        if not a or not title:
            return
        did = r["type"] if title != "Performed by" else ", ".join(r.get("attributes") or []) or {"vocal": "vocals"}.get(r["type"], "")
        p = out[title].setdefault(a["id"], {"id": a["id"], "name": a["name"], "did": []})
        if did and did not in p["did"] and did != "producer":
            p["did"].append(did)
    for r in relations:
        add(r)
        for w in (r.get("work") or {}).get("relations") or []:
            add(w)
    return [{"title": t, "people": [{**p, "did": ", ".join(p["did"])} for p in people.values()]} for t, people in out.items() if people]


async def of_song(mb: MusicBrainz, title: str, artist: str) -> list[dict]:
    """[{"title": "Produced by", "people": [...]}]. Empty when nobody has filled it in."""
    q = f"recording:{quoted(plain(title))}" + (f" AND artist:{quoted(artist)}" if artist else "")
    found = (await mb.get("recording", query=q, limit=10)).get("recordings") or []
    close = [r for r in found if int(r.get("score") or 0) >= 85]
    for r in close[:3]:  # the same song is often listed more than once, and only one has its credits
        d = await mb.get(f"recording/{r['id']}", inc="artist-rels+work-rels+work-level-rels")
        if groups := _group(d.get("relations") or []):
            return groups
    return []


async def of_person(mb: MusicBrainz, mbid: str) -> dict:
    """What someone worked on: [{title, artist, did}], songs only."""
    d = await mb.get(f"artist/{mbid}", inc="recording-rels+work-rels")
    songs: dict[str, dict] = {}
    for r in d.get("relations") or []:
        x, kind = r.get("recording"), next((t for t, kinds in ROLES if r.get("type") in kinds), None)
        if not kind:
            continue
        x = x or r.get("work")
        if not x or not x.get("title"):
            continue
        s = songs.setdefault(_fold(x["title"]), {"title": x["title"], "artist": "", "did": [], "rid": None})
        s["rid"] = s["rid"] or (r.get("recording") or {}).get("id")
        if r["type"] not in s["did"]:
            s["did"].append(r["type"])
    songs = sorted(songs.values(), key=lambda s: s["rid"] is None)[:60]
    ids = [s["rid"] for s in songs if s["rid"]]
    if ids:  # whose songs they are comes from one more question
        got = await mb.get("recording", query=" OR ".join(f"rid:{i}" for i in ids), limit=100)
        names = {r["id"]: _who(r.get("artist-credit")) for r in got.get("recordings") or []}
        for s in songs:
            s["artist"] = names.get(s["rid"], "")
    return {"id": mbid, "name": d.get("name") or "", "songs": [{**{k: s[k] for k in ("title", "artist")}, "did": ", ".join(s["did"])} for s in songs]}


async def facts(mb: MusicBrainz, name: str) -> dict:
    """Where an artist is from, since when, and what they play. {} when it isn't clear who's meant."""
    found = (await mb.get("artist", query=f"artist:{quoted(name)}", limit=5)).get("artists") or []
    a = next((x for x in found if int(x.get("score") or 0) >= 90 and _fold(x.get("name") or "") == _fold(name)), None)
    if not a:
        return {}
    span, area, begin = a.get("life-span") or {}, a.get("area") or {}, a.get("begin-area") or {}
    group = a.get("type") in ("Group", "Orchestra", "Choir")
    places = [p for p in (begin.get("name"), area.get("name")) if p]
    tags = sorted((t for t in a.get("tags") or [] if int(t.get("count") or 0) > 0), key=lambda t: -int(t["count"]))
    return {"from": ", ".join(dict.fromkeys(places)), "group": group, "begin": (span.get("begin") or "")[:4], "end": (span.get("end") or "")[:4],
            "tags": [t["name"] for t in tags[:4]]}


async def kin(mb: MusicBrainz, title: str, artist: str) -> dict:
    """{samples, sampled_by, covers, original}: what a song borrowed, who borrowed it, and who else recorded it.
    Each one is {title, artist, year}."""
    q = f"recording:{quoted(plain(title))}" + (f" AND artist:{quoted(artist)}" if artist else "")
    found = [r for r in (await mb.get("recording", query=q, limit=10)).get("recordings") or [] if int(r.get("score") or 0) >= 85][:3]
    out: dict[str, dict[str, dict]] = {"samples": {}, "sampled_by": {}, "covers": {}}
    works: dict[str, bool] = {}   # the written song, and whether this recording is a cover of it
    mine = {_fold(artist)}
    for r in found:
        d = await mb.get(f"recording/{r['id']}", inc="recording-rels+work-rels+artist-credits")
        for x in d.get("relations") or []:
            if x.get("type") == "samples material" and x.get("recording"):
                other = x["recording"]
                side = "samples" if x.get("direction") == "forward" else "sampled_by"
                out[side].setdefault(_fold(other["title"]), {"title": other["title"], "artist": _who(other.get("artist-credit")), "rid": other["id"], "year": ""})
            elif x.get("type") == "performance" and x.get("work"):
                works[x["work"]["id"]] = works.get(x["work"]["id"], False) or "cover" in (x.get("attributes") or [])
        if works:
            break
    original = None
    for wid, is_cover in list(works.items())[:2]:
        d = await mb.get(f"work/{wid}", inc="recording-rels")
        rels = [x for x in d.get("relations") or [] if x.get("type") == "performance" and x.get("recording")]
        covers = [x["recording"]["id"] for x in rels if "cover" in (x.get("attributes") or [])]
        first = [x["recording"]["id"] for x in rels if not set(x.get("attributes") or []) & {"cover", "live", "instrumental", "karaoke", "medley"}] if is_cover else []
        ids = list(dict.fromkeys([*first[:25], *covers[:75]]))
        if not ids:
            continue
        got = (await mb.get("recording", query=" OR ".join(f"rid:{i}" for i in ids), limit=100)).get("recordings") or []
        for r in sorted(got, key=lambda r: r.get("first-release-date") or "9999"):
            who = _who(r.get("artist-credit"))
            item = {"title": r["title"], "artist": who, "year": (r.get("first-release-date") or "")[:4]}
            if r["id"] in first:
                if original is None and _fold(who) not in mine:
                    original = item
            elif _fold(who) not in mine:
                out["covers"].setdefault(_fold(who), item)
    missing = [x for side in ("samples", "sampled_by") for x in out[side].values() if not x["artist"]][:80]
    if missing:
        got = (await mb.get("recording", query=" OR ".join(f"rid:{x['rid']}" for x in missing), limit=100)).get("recordings") or []
        by = {r["id"]: r for r in got}
        for x in missing:
            if r := by.get(x["rid"]):
                x["artist"], x["year"] = _who(r.get("artist-credit")), (r.get("first-release-date") or "")[:4]
    keys = ("title", "artist", "year")
    return {**{side: [{k: x[k] for k in keys} for x in items.values()][:60] for side, items in out.items()}, "original": original}
