"""Who was in a band, when, and what else they played in; and an album's booklet: who made it, where and when.
All from MusicBrainz, which people fill in by hand, so some are full and some have nothing."""
from __future__ import annotations

from .credits import ROLES, _fold, _group, _who
from .musicbrainz import MusicBrainz, plain, quoted

GROUPS = ("Group", "Orchestra", "Choir")


def _year(day) -> int | None:
    return int(day[:4]) if day and day[:4].isdigit() else None


def _links(d: dict, way: str) -> list[dict]:
    """The bands someone was in (forward) or the people in a band (backward), first ones first. Someone who left and
    came back is there once, with two spans."""
    out: dict[str, dict] = {}
    for r in d.get("relations") or []:
        a = r.get("artist")
        if r.get("type") != "member of band" or r.get("direction") != way or not a:
            continue
        x = out.setdefault(a["id"], {"id": a["id"], "name": a["name"], "did": [], "spans": []})
        span = {"from": _year(r.get("begin")), "to": _year(r.get("end")), "left": bool(r.get("ended") or r.get("end"))}
        if span not in x["spans"]:
            x["spans"].append(span)
        x["did"] += [w for w in r.get("attributes") or [] if w not in x["did"] and w not in ("original", "eponymous", "additional", "minor")]
        x["first"] = x.get("first") or "original" in (r.get("attributes") or [])
    for x in out.values():
        x["did"] = ", ".join(x["did"][:4])
        x["spans"].sort(key=lambda s: s["from"] or 9999)
    return sorted(out.values(), key=lambda x: (x["spans"][0]["from"] or 9999, not x["first"], x["name"]))


async def band(mb: MusicBrainz, name: str) -> dict:
    """{id, name, group, from, to, people}: a band with its members, or a person with their bands. {} when it isn't clear who's meant."""
    found = (await mb.get("artist", query=f"artist:{quoted(name)}", limit=5)).get("artists") or []
    a = next((x for x in found if int(x.get("score") or 0) >= 90 and _fold(x.get("name") or "") == _fold(name)), None)
    if not a:
        return {}
    d = await mb.get(f"artist/{a['id']}", inc="artist-rels")
    group, span = d.get("type") in GROUPS, d.get("life-span") or {}
    return {"id": a["id"], "name": d.get("name") or name, "group": group, "from": _year(span.get("begin")) if group else None, "to": _year(span.get("end")) if group else None,
            "over": bool(group and span.get("ended")), "people": _links(d, "backward" if group else "forward")[:60]}


async def bands_of(mb: MusicBrainz, mbid: str) -> list[dict]:
    return _links(await mb.get(f"artist/{mbid}", inc="artist-rels"), "forward")


async def booklet(mb: MusicBrainz, album: str, artist: str, count: int) -> dict:
    """{label, day, places, groups: [{title, people: [{id, name, did, songs}]}]}. Songs are track numbers; none means the whole album."""
    q = f"release:{quoted(plain(album))}" + (f" AND artist:{quoted(artist)}" if artist else "")
    found = [r for r in (await mb.get("release", query=q, limit=15)).get("releases") or [] if int(r.get("score") or 0) >= 85]
    if not found:
        return {}
    # The same album is in there once for every country and format. The one with your album's length first, then the oldest.
    found.sort(key=lambda r: (abs(int(r.get("track-count") or 0) - count), r.get("status") != "Official", r.get("date") or "9999"))
    best: dict = {}
    for r in found[:3]:
        d = await mb.get(f"release/{r['id']}", inc="recordings+artist-credits+labels+artist-rels+place-rels+recording-level-rels+work-rels+work-level-rels")
        got = _booklet(d)
        if not best or len(got["groups"]) > len(best["groups"]):
            best = got
        if best["groups"]:
            break
    return best


def _booklet(d: dict) -> dict:
    out: dict[str, dict[str, dict]] = {t: {} for t, _ in ROLES}
    places: list[str] = []

    def add(relations, song: int | None):
        for g in _group(relations):
            for p in g["people"]:
                x = out[g["title"]].setdefault(p["id"], {"id": p["id"], "name": p["name"], "did": [], "songs": [], "all": False})
                x["did"] += [w for w in p["did"].split(", ") if w and w not in x["did"]]
                if song is None:
                    x["all"] = True
                elif song not in x["songs"]:
                    x["songs"].append(song)
        for r in relations:
            where = (r.get("place") or {}).get("name")
            if where and r.get("type") in ("recorded at", "mixed at", "mastered at") and (said := f"{r['type'].capitalize()} {where}") not in places:
                places.append(said)

    add(d.get("relations") or [], None)
    n = 0
    for m in d.get("media") or []:
        for t in m.get("tracks") or []:
            n += 1
            add((t.get("recording") or {}).get("relations") or [], n)
    label = next((x["label"]["name"] for x in d.get("label-info") or [] if x.get("label")), "")
    shape = lambda x: {"id": x["id"], "name": x["name"], "did": ", ".join(x["did"][:6]), "songs": [] if x["all"] or len(x["songs"]) == n else x["songs"]}  # noqa: E731
    return {"label": label, "day": d.get("date") or "", "by": _who(d.get("artist-credit")), "places": places[:6],
            "groups": [{"title": t, "people": [shape(x) for x in sorted(people.values(), key=lambda x: (not x["all"], -len(x["songs"])))]} for t, people in out.items() if people]}
