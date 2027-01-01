"""Music you don't have yet: a festival's lineup, the songs in a picture, what a country plays, and albums that are coming."""
from __future__ import annotations

import asyncio
import logging
import os
import re
import shutil
import subprocess
import sys
import time
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path

from .db import _fold, song_key
from .models import Track
from .musicbrainz import MusicBrainzError, quoted

log = logging.getLogger("pulsar.scout")

# ---- a festival's lineup ----
_DAY = re.compile(r"^\W*(?:day\s*\d+|(?:mon|tues?|wed(?:nes)?|thu(?:rs)?|fri|sat(?:ur)?|sun)(?:day)?\b\.?)(?:[\s,:\-–|]*(?:\d{1,2}(?:st|nd|rd|th)?[\s./]*)?(?:of\s+)?(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)?[a-z]*[\s,./]*(?:\d{1,2}(?:st|nd|rd|th)?)?[\s,]*(?:20\d\d)?)\W*$", re.I)
_NOISE = re.compile(r"\b(?:stage|tent|arena|doors?|tickets?|curfew|line[ -]?up|presents|presale|sold out|on sale|www\.|https?:|\.com|headliners?|and (?:many )?more|tba|tbc|t\.b\.a)\b", re.I)
_CLOCK = re.compile(r"\b\d{1,2}[:.]\d{2}\s*(?:[ap]m)?(?:\s*[-–]\s*\d{1,2}[:.]\d{2}\s*(?:[ap]m)?)?\b|\b\d{1,2}\s*[ap]m\b", re.I)


def lineup(text: str) -> list[dict]:
    """[{"name": the day, "acts": [names]}] from a pasted lineup."""
    days, seen = [{"name": "", "acts": []}], set()
    for line in (text or "").splitlines():
        line = line.strip()
        if not line:
            continue
        if _DAY.match(line):
            days.append({"name": re.sub(r"^\W+|\W+$", "", line).title() if line.isupper() else re.sub(r"^\W+|\W+$", "", line), "acts": []})
            continue
        line = _CLOCK.sub(" ", line)
        for part in re.split(r"\s*[,•·|/●▪★*;]\s*|\s{3,}|\t|\s+[-–—]\s+|\s+b2b\s+", line):
            name = re.sub(r"\s*[\(\[](?:live|dj set|dj|uk|us|au|b2b.*?)[\)\]]\s*", "", part, flags=re.I).strip(" .:-–—\"“”")
            if not 1 < len(name) <= 60 or _NOISE.search(name) or not re.search(r"\w", name) or re.fullmatch(r"[\d\s]+", name) and len(name) < 3:
                continue
            k = (len(days), _fold(name))
            if k not in seen:
                seen.add(k)
                days[-1]["acts"].append(name.title() if name.isupper() and len(name) > 4 else name)
    return [d for d in days if d["acts"]]


def who_you_know(st) -> dict[str, dict]:
    """{artist: {"plays" in any app, "songs": [your songs by them, most played first]}}"""
    rows, known = st.past.plays(), set()
    plays, out = Counter(p.key for p in rows), {}
    for t in st.past.songs().values():
        known.add(song_key(t))
        for a in t.get("artists") or []:
            x = out.setdefault(_fold(a), {"plays": 0, "songs": []})
            x["plays"] += plays[song_key(t)]
            x["songs"].append(t)
    for p in rows:
        if p.key not in known and p.artist:  # played somewhere, never in your library
            out.setdefault(_fold(p.artist), {"plays": 0, "songs": []})["plays"] += 1
    for x in out.values():
        x["songs"].sort(key=lambda t: -plays[song_key(t)])
    return out


def by_them(name: str, found: list[Track]) -> list[Track]:
    """Only what's really by this act: a search for a small band also brings bigger ones."""
    want = _fold(name)
    return [t for t in found if want in {_fold(a) for a in t.artists}]


# ---- the words in a picture ----
# Windows reads pictures by itself (the same thing the Snipping Tool uses), so nothing is sent out.
_WINDOWS = r"""
$ErrorActionPreference='Stop'; [Console]::OutputEncoding=[Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null=[Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime]
$null=[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
$null=[Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics,ContentType=WindowsRuntime]
$null=[Windows.Storage.Streams.IRandomAccessStream,Windows.Storage.Streams,ContentType=WindowsRuntime]
$as=([System.WindowsRuntimeSystemExtensions].GetMethods()|?{$_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'})[0]
function Wait-For($op,$type){$t=$as.MakeGenericMethod($type).Invoke($null,@($op));$null=$t.Wait(-1);$t.Result}
$file=Wait-For ([Windows.Storage.StorageFile]::GetFileFromPathAsync($env:PULSAR_PICTURE)) ([Windows.Storage.StorageFile])
$stream=Wait-For ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$pic=Wait-For ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bits=Wait-For ($pic.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$eye=[Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if(!$eye){throw 'no language'}
$got=Wait-For ($eye.RecognizeAsync($bits)) ([Windows.Media.Ocr.OcrResult])
$stream.Dispose()
$got.Lines|%{$r=$_.Words[0].BoundingRect;'{0}|{1}|{2}|{3}' -f [int]$r.X,[int]$r.Y,[int]$r.Height,$_.Text}
"""


class CantRead(Exception):
    pass


def read_picture(path: Path) -> list[str]:
    """The lines of words in a picture, top to bottom."""
    if sys.platform == "win32":
        try:
            p = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", _WINDOWS], capture_output=True, timeout=60,
                               env={**os.environ, "PULSAR_PICTURE": str(path)}, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.TimeoutExpired) as e:
            raise CantRead("Windows didn't read the picture. Try again, or paste the words.") from e
        if p.returncode:
            log.warning("Reading a picture: %s", p.stderr.decode("utf-8", "replace")[:500])
            raise CantRead("Windows couldn't read that picture. A PNG or JPG screenshot works best, or paste the words.")
        rows = [r.split("|", 3) for r in p.stdout.decode("utf-8", "replace").splitlines() if r.count("|") >= 3]
        return in_order([(int(x), int(y), int(h), text) for x, y, h, text in rows])
    if not (tool := shutil.which("tesseract")):
        raise CantRead("Reading pictures works on Windows. On this computer it needs the free program Tesseract, or you can paste the words.")
    try:
        p = subprocess.run([tool, str(path), "-", "--psm", "6"], capture_output=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise CantRead("Couldn't read that picture. Try again, or paste the words.") from e
    return [x.strip() for x in p.stdout.decode("utf-8", "replace").splitlines() if x.strip()]


def in_order(rows: list[tuple[int, int, int, str]]) -> list[str]:
    """Pieces of text on the same height become one line, left to right."""
    lines: list[list] = []
    for x, y, h, text in sorted(rows, key=lambda r: r[1]):
        if lines and abs(lines[-1][0][1] - y) < max(4, min(h, lines[-1][0][2]) * 0.5):
            lines[-1].append((x, y, h, text))
        else:
            lines.append([(x, y, h, text)])
    return ["   ".join(t for *_, t in sorted(row)) for row in lines]


_BUTTONS = re.compile(r"^(?:play|shuffle|download(?:ed)?|search|home|library|your library|create|add|edit|sort|title|album|date added|liked songs|playlist|premium|follow(?:ing)?|find in playlist|\d+ songs?.*|\d+ (?:likes|saves).*|\d+ ?(?:hr?|min|sec|%).*|public playlist|explicit|lyrics|queue|now playing|recommended.*|made for you|see all|show all)$", re.I)


def songs_in(lines: list[str]) -> list[dict]:
    """[{"title", "artist"}] from the words on a picture of a playlist: "Artist - Title" on a line, or a title with its artist under it."""
    clean = []
    for x in lines:
        x = _CLOCK.sub(" ", x)
        x = re.sub(r"^\s*\d{1,3}(?:[.)]|\s{2,})\s*|\s*(?:\.{3}|…|\s[+•vV♡❤✓✔])\s*$|\s{3,}.*$", "", x)
        x = re.sub(r"^\s*(?:[EO©@®☐■•+]\s+)+", "", x).strip(" .•|_~\"")
        if len(x) > 1 and not _BUTTONS.match(x) and re.search(r"[^\W\d_]", x):
            clean.append(x)
    dashed = [re.split(r"\s+[-–—]\s+", x, maxsplit=1) for x in clean]
    if clean and sum(len(d) == 2 for d in dashed) * 2 >= len(clean):
        return [{"title": d[1].strip(), "artist": d[0].strip()} for d in dashed if len(d) == 2]
    return [{"title": a, "artist": re.split(r"\s+[•·]\s+", b)[0]} for a, b in zip(clean[::2], clean[1::2])]


# ---- albums that are coming ----
LOOK_EVERY = 20 * 3600
AT_ONCE = 25        # artists in one question
MORNING = 8


class Coming:
    def __init__(self, st, clock=datetime.now):
        self.st, self.clock = st, clock
        self.looking = False

    def _artists(self) -> list[str]:
        """Who you follow and who you play most."""
        mine = sorted(self.st.facts.artists().values(), key=lambda a: -a["plays"])
        return list({_fold(n): n for n in [*(a["name"] for a in self.st.db.followed_artists()), *(a["name"] for a in mine[:120])]}.values())[:200]

    def list(self) -> dict:
        d, today = self.st.past.get("coming", {}), self.clock().date().isoformat()
        play = self.st.past.get("coming_play", {})
        return {"albums": [{**a, "play": a["id"] in play} for a in d.get("albums", []) if a["date"] >= today], "looked": d.get("at"), "looking": self.looking, "failed": bool(d.get("failed"))}

    async def look(self, force: bool = False) -> None:
        d = self.st.past.get("coming", {})
        if self.looking or (not force and time.time() - d.get("at", 0) < LOOK_EVERY):
            return
        self.looking = True
        try:
            names, today = await asyncio.to_thread(self._artists), self.clock().date()
            wanted, found = {_fold(n) for n in names}, {}
            for i in range(0, len(names), AT_ONCE):
                who = " OR ".join(f"artist:{quoted(n)}" for n in names[i:i + AT_ONCE])
                r = await self.st.musicbrainz.get("release-group", query=f"firstreleasedate:[{today} TO {today + timedelta(days=400)}] AND ({who})", limit=100)
                for g in r.get("release-groups") or []:
                    by = [c.get("name") or (c.get("artist") or {}).get("name") or "" for c in g.get("artist-credit") or [] if isinstance(c, dict)]
                    if len(g.get("first-release-date") or "") == 10 and any(_fold(n) in wanted for n in by) and "Compilation" not in (g.get("secondary-types") or []):
                        found[g["id"]] = {"id": g["id"], "title": g.get("title") or "", "artist": ", ".join(by), "date": g["first-release-date"], "kind": g.get("primary-type") or "Album"}
            self.st.past.put("coming", {"at": time.time(), "albums": sorted(found.values(), key=lambda a: a["date"])})
        except MusicBrainzError as e:
            log.info("Coming soon: %s", e)
            self.st.past.put("coming", {**d, "at": time.time() - LOOK_EVERY + 3600, "failed": True})  # again in an hour
        finally:
            self.looking = False

    def set_play(self, aid: str, on: bool) -> None:
        play = self.st.past.get("coming_play", {})
        a = next((a for a in self.st.past.get("coming", {}).get("albums", []) if a["id"] == aid), None)
        if on and a:
            play[aid] = a
        elif not on:
            play.pop(aid, None)
        self.st.past.put("coming_play", play)

    async def morning(self) -> list[str]:
        """From eight in the morning on the day itself: finds the album and plays it, or lines it up when something is on."""
        now, play, out = self.clock(), self.st.past.get("coming_play", {}), []
        for aid, a in list(play.items()):
            day = date.fromisoformat(a["date"])
            if now.date() < day or (now.date() == day and now.hour < MORNING):
                continue
            if now.date() > day + timedelta(days=3):
                play.pop(aid)  # it never came to YouTube Music
                continue
            try:
                bid = await self.st.youtube.find_album(a["title"], a["artist"].split(", ")[0])
                got = await self.st.youtube.album(bid) if bid else None
            except Exception as e:
                log.info("Coming soon, on the day: %s", e)
                continue
            if not got or not got["tracks"]:
                continue
            tracks, p = [Track(**t) for t in got["tracks"]], self.st.player
            playing = p.playing and p.current is not None
            if playing:
                p.play_next(tracks)
            elif p.clients:
                p.play(tracks, start=0, shuffle=False, source={"href": f"#/album/{bid}", "title": a["title"], "kind": "Album"})
            else:
                continue  # nothing open to play it on yet
            play.pop(aid)
            out.append(a["title"])
            p._broadcast({"type": "out-now", "title": a["title"], "artist": a["artist"], "album": bid, "next": playing})
        self.st.past.put("coming_play", play)
        return out

    async def background(self) -> None:
        while True:
            await asyncio.sleep(600)
            try:
                if self.st.past.get("coming_play"):
                    await self.morning()
                if self.st.past.get("coming"):  # only once you've opened the page
                    await self.look()
            except Exception as e:
                log.warning("Coming soon: %s", e)


