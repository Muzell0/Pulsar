"""Your day as music: your calendar (its private .ics address) says what's coming, and what plays leans toward it,
calm before an exam, loud before the gym. And the morning show: the weather, your day and new releases, said
between songs by the DJ's voice.

The calendar is read straight from where it lives and stays on this PC. The weather comes from Open-Meteo, which is
only told roughly where you are.
"""
from __future__ import annotations

import asyncio
import json
import logging
import random
import re
import time
from datetime import date, datetime, timedelta, timezone

from . import webfetch
from .db import _fold
from .dj import HELLO, part_of_day
from .models import Track

log = logging.getLogger("pulsar.day")

WEATHER = "https://api.open-meteo.com/v1/forecast"
SHOW = "#/morning"
LEAD = 30                    # minutes before something that the music starts leaning toward it
FRESH = 15 * 60
MAX_SIZE = 8_000_000
DAYS = ("MO", "TU", "WE", "TH", "FR", "SA", "SU")
# What a kind of moment sounds like: where on the mood map (sad to happy, calm to wild), and what to search without one.
FEELS = {"calm": (.5, .12, "calm acoustic"), "focus": (.45, .3, "focus instrumental"), "happy": (.88, .6, "feel good hits"),
         "loud": (.62, .93, "workout hype"), "usual": None}
HINTS = (
    ("loud", "gym workout training practice game match race run running party concert festival tryout tryouts lift crossfit soccer basketball football hockey boxing climbing spin rave"),
    ("calm", "exam test quiz midterm final finals interview dentist doctor appointment therapy yoga meditation flight surgery court presentation speech funeral sleep bed massage hospital"),
    ("focus", "study class lecture lab homework work shift meeting call seminar deadline essay project standup review office school"),
    ("happy", "birthday dinner lunch brunch date wedding friends family movie beach trip vacation picnic bbq drinks holiday"),
)


class DayError(Exception):
    pass


# ---- reading a calendar ----
def _unfold(text: str) -> list[str]:
    return re.sub(r"\r?\n[ \t]", "", text).splitlines()


def _zone(name: str):
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(name)
    except Exception:  # Outlook's own names, or a Windows PC without the list: your own time is the best guess
        return None


def _when(params: dict, value: str) -> tuple[datetime, bool]:
    """(when, all day). With a timezone when the calendar gave one Pulsar knows, otherwise in local time."""
    value = value.strip()
    if m := re.fullmatch(r"(\d{4})(\d\d)(\d\d)", value):
        return datetime(*map(int, m.groups())), True
    m = re.fullmatch(r"(\d{4})(\d\d)(\d\d)T(\d\d)(\d\d)(\d\d)?(Z?)", value)
    if not m:
        raise ValueError(value)
    at = datetime(*(int(x or 0) for x in m.groups()[:6]))
    tz = timezone.utc if m[7] else _zone(params["TZID"].strip('"')) if params.get("TZID") else None
    return at.replace(tzinfo=tz), False


def _local(at: datetime) -> datetime:
    return at.astimezone().replace(tzinfo=None) if at.tzinfo else at


def _length(text: str) -> timedelta:
    m = re.fullmatch(r"P(?:(\d+)W)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?", text)
    w, d, h, mi, s = (int(x or 0) for x in m.groups()) if m else (0, 0, 1, 0, 0)
    return timedelta(weeks=w, days=d, hours=h, minutes=mi, seconds=s)


def _nth(d: date, spec: str) -> bool:
    """Is this day "2TU" (the second Tuesday), "-1FR" (the last Friday) or just "MO"?"""
    m = re.fullmatch(r"([+-]?\d+)?(\w\w)", spec)
    if not m or DAYS[d.weekday()] != m[2]:
        return False
    n = int(m[1] or 0)
    left = ((d.replace(day=28) + timedelta(days=4)).replace(day=1) - d).days  # days to the end of the month
    return n == 0 or (n > 0 and (d.day - 1) // 7 + 1 == n) or (n < 0 and (left - 1) // 7 + 1 == -n)


def _repeats(rule: dict, first: date, d: date) -> bool:
    every, by = max(1, int(rule.get("INTERVAL") or 1)), [x for x in rule.get("BYDAY", "").split(",") if x]
    months, kind = (d.year - first.year) * 12 + d.month - first.month, rule.get("FREQ")
    if rule.get("BYMONTH") and str(d.month) not in rule["BYMONTH"].split(","):
        return False
    if kind == "DAILY":
        return (d - first).days % every == 0 and (not by or any(_nth(d, x) for x in by))
    if kind == "WEEKLY":
        weeks = ((d - timedelta(days=d.weekday())) - (first - timedelta(days=first.weekday()))).days // 7
        return weeks % every == 0 and (DAYS[d.weekday()] in [x[-2:] for x in by] if by else d.weekday() == first.weekday())
    if kind == "MONTHLY" or (kind == "YEARLY" and by):
        if (months % every if kind == "MONTHLY" else (d.year - first.year) % every or (not rule.get("BYMONTH") and d.month != first.month)):
            return False
        if by:
            return any(_nth(d, x) for x in by)
        return str(d.day) in rule["BYMONTHDAY"].split(",") if rule.get("BYMONTHDAY") else d.day == first.day
    return kind == "YEARLY" and (d.year - first.year) % every == 0 and (d.month, d.day) == (first.month, first.day)


def events(text: str, start: datetime, end: datetime) -> list[dict]:
    """What happens between two (local) moments: [{title, start, end, all_day, place}], repeats included."""
    found, moved, now = [], set(), None
    for line in _unfold(text):
        if line == "BEGIN:VEVENT":
            now = {"EXDATE": []}
        elif line == "END:VEVENT" and now is not None:
            found.append(now)
            now = None
        elif now is not None and (m := re.match(r'([\w-]+)((?:;[\w-]+=(?:"[^"]*"|[^;:"]*))*):(.*)', line)):
            params = dict(p.split("=", 1) for p in re.findall(r';([\w-]+=(?:"[^"]*"|[^;:"]*))', m[2]))
            if m[1] == "EXDATE":
                now["EXDATE"] += [(params, v) for v in m[3].split(",")]
            else:
                now.setdefault(m[1], (params, m[3]))
    for e in found:
        if "RECURRENCE-ID" in e:
            try:
                moved.add((e.get("UID", ("", ""))[1], _local(_when(*e["RECURRENCE-ID"])[0])))
            except ValueError:
                pass
    out = []
    say = lambda e, k: re.sub(r"\\([,;\\])", r"\1", re.sub(r"\\[nN]", " ", e[k][1])).strip() if k in e else ""  # noqa: E731
    for e in found:
        try:
            at, whole = _when(*e["DTSTART"])
            long = _when(*e["DTEND"])[0] - at if "DTEND" in e else _length(e["DURATION"][1]) if "DURATION" in e else timedelta(days=1) if whole else timedelta()
            gone = {_local(_when(p, v)[0]) for p, v in e["EXDATE"]}
        except (KeyError, ValueError, TypeError):
            continue
        if e.get("STATUS", ("", ""))[1] == "CANCELLED":
            continue
        starts = [at]
        if "RRULE" in e:
            rule = dict(x.split("=", 1) for x in e["RRULE"][1].split(";") if "=" in x)
            try:
                until = _local(_when({}, rule["UNTIL"])[0]) + (timedelta(days=1) if len(rule["UNTIL"]) == 8 else timedelta()) if rule.get("UNTIL") else None
                count, starts = int(rule.get("COUNT") or 0), []
                d = at.date() if count else max(at.date(), (start - long).date() - timedelta(days=1))
                last = end.date() + timedelta(days=1)
                n = 0
                while d <= last:
                    if _repeats(rule, at.date(), d):
                        n += 1
                        s = datetime.combine(d, at.timetz())
                        if (count and n > count) or (until and _local(s) > until):
                            break
                        starts.append(s)
                    d += timedelta(days=1)
            except ValueError:
                starts = [at]
        for s in starts:
            a = _local(s)
            b = a + long
            if a in gone or ("RRULE" in e and (e.get("UID", ("", ""))[1], a) in moved) or not (a < end and (b > start or a >= start)):
                continue
            out.append({"title": say(e, "SUMMARY")[:200] or "Busy", "start": a, "end": b, "all_day": whole, "place": say(e, "LOCATION")[:200]})
    return sorted(out, key=lambda x: (not x["all_day"], x["start"]))


def feel_of(title: str, own: dict[str, str] | None = None) -> str:
    """What music fits before something: your own choice for it, or what its words say."""
    if f := (own or {}).get(_fold(title)):
        return f
    words = set(re.findall(r"\w+", title.casefold()))
    return next((f for f, hints in HINTS if words & set(hints.split())), "usual")


def plan(evts: list[dict], day: date, own: dict[str, str]) -> list[dict]:
    """The day in pieces, from seven to eleven: what happens, the music before it, and your usual in between."""
    out, at, close = [], datetime(day.year, day.month, day.day, 7), datetime(day.year, day.month, day.day, 23)
    timed = [e for e in evts if not e["all_day"] and e["start"].date() == day]
    if timed:
        at = min(at, timed[0]["start"] - timedelta(minutes=LEAD * 2))
    for e in timed:
        feel, s = feel_of(e["title"], own), max(e["start"], at)
        lead = max(at, e["start"] - timedelta(minutes=LEAD)) if feel != "usual" else s
        if (lead - at).total_seconds() >= 600:
            out.append({"kind": "music", "feel": "usual", "start": at, "end": lead})
        else:
            lead = min(lead, at)
        if s > lead:
            out.append({"kind": "music", "feel": feel, "start": lead, "end": s, "before": e["title"]})
        out.append({"kind": "event", "title": e["title"], "place": e["place"], "feel": feel, "start": e["start"], "end": max(e["end"], e["start"])})
        at = max(at, e["end"], e["start"])
    if (close - at).total_seconds() >= 600:
        out.append({"kind": "music", "feel": "usual", "start": at, "end": close})
    return out


# ---- the weather ----
def spot(geohash: str) -> tuple[float, float]:
    """The middle of a square on the map (concerts.geohash, the other way around)."""
    box, even = [[-90.0, 90.0], [-180.0, 180.0]], True
    for ch in geohash:
        n = "0123456789bcdefghjkmnpqrstuvwxyz".index(ch)
        for bit in (16, 8, 4, 2, 1):
            side = box[1] if even else box[0]
            side[0 if n & bit else 1] = sum(side) / 2
            even = not even
    return tuple(round(sum(b) / 2, 1) for b in box)  # about ten kilometers: close enough for weather


def sky(code: int) -> str:
    return next((w for most, w in ((0, "clear skies"), (2, "some clouds"), (3, "gray skies"), (48, "fog"), (57, "drizzle"), (67, "rain"), (77, "snow"), (82, "showers"), (86, "snow showers"), (99, "thunderstorms")) if code <= most), "")


def weather_line(w: dict) -> str:
    now, d = w["current"], w["daily"]
    high, wet = round(d["temperature_2m_max"][0]), d["precipitation_probability_max"][0] or 0
    code = int(d["weather_code"][0])
    line = f"It's {round(now['temperature_2m'])} degrees now, going up to {high}, with {sky(code)}." if high > round(now["temperature_2m"]) else f"It's {round(now['temperature_2m'])} degrees, with {sky(code)}."
    return line + (" Take an umbrella." if wet >= 50 and 50 < code < 68 or 79 < code < 83 or code > 94 else " Take a coat." if 70 < code < 78 or code in (85, 86) else "")


def _clock(d: datetime) -> str:
    return f"{d.hour % 12 or 12}{f':{d.minute:02}' if d.minute else ''} {'in the morning' if d.hour < 12 else 'in the afternoon' if d.hour < 18 else 'in the evening'}"


def day_line(evts: list[dict], now: datetime) -> str:
    whole, left = [e["title"] for e in evts if e["all_day"]], [e for e in evts if not e["all_day"] and e["start"] > now]
    said = f"Today is {' and '.join(whole[:2])}. " if whole else ""
    if not left:
        return f"{said}Nothing else in your calendar. The day is yours."
    n = len(left)
    first = f"{'One thing' if n == 1 else f'{n} things'} in your calendar{' today' if not whole else ''}: {left[0]['title']} at {_clock(left[0]['start'])}"
    if n == 1:
        return f"{said}{first}."
    more = [f"{e['title']} at {_clock(e['start'])}" for e in left[1:3]]
    return f"{said}{first}, then {' and '.join(more)}{f', and {n - 3} more' if n > 3 else ''}."


class Day:
    def __init__(self, st, clock=datetime.now):
        self.st, self.clock = st, clock
        self.kept: tuple[str, float, str] | None = None  # the address, when it was read, what it said
        self.done: set[str] = set()

    @property
    def set(self) -> dict:
        return {"calendar": "", "place": "", "point": "", "f": None, "auto": False, "feels": {}, **(self.st.past.get("day") or {})}

    def _put(self, **changes) -> None:
        self.st.past.put("day", {**self.set, **changes})

    def status(self) -> dict:
        s = self.set
        return {"calendar": bool(s["calendar"]), "place": s["place"], "f": s["f"] is not False and (s["f"] or s["place"].endswith("US")), "auto": s["auto"]}

    async def setup(self, calendar: str | None = None, place: str | None = None, f: bool | None = None, auto: bool | None = None) -> None:
        if calendar is not None:
            url = re.sub(r"^webcals?://", "https://", calendar.strip())
            if url:
                await self._read(url)
            self._put(calendar=url)
        if place is not None:
            from .concerts import ConcertError
            try:
                name, point = await self.st.concerts._find(place.strip()) if place.strip() else ("", "")
            except ConcertError as e:
                raise DayError(str(e))
            self._put(place=name, point=point)
        if f is not None:
            self._put(f=f)
        if auto is not None:
            self._put(auto=auto)

    def feel(self, title: str, feel: str) -> None:
        self._put(feels={**self.set["feels"], _fold(title): feel})

    async def _read(self, url: str) -> str:
        if self.kept and self.kept[0] == url and time.time() - self.kept[1] < FRESH:
            return self.kept[2]
        try:
            async with asyncio.timeout(20):
                r = await webfetch.get(self.st.http, url)
                try:
                    raw = b""
                    async for part in r.aiter_bytes():
                        raw += part
                        if len(raw) > MAX_SIZE:
                            raise DayError("That calendar is too big")
                finally:
                    await r.aclose()
            if r.status_code != 200 or b"BEGIN:VCALENDAR" not in raw[:2000]:
                raise DayError("That address isn't a calendar. It should end in .ics.")
        except DayError:
            raise
        except Exception as e:
            if self.kept and self.kept[0] == url:
                return self.kept[2]  # offline: what it said last time
            log.info("Couldn't read the calendar: %s", type(e).__name__)  # (the address is a secret)
            raise DayError("Couldn't reach that calendar. Check the address and your internet.")
        self.kept = (url, time.time(), raw.decode("utf-8", "replace"))
        return self.kept[2]

    async def events(self, day: date | None = None) -> list[dict]:
        url = self.set["calendar"]
        if not url:
            return []
        day = day or self.clock().date()
        a = datetime(day.year, day.month, day.day)
        return await asyncio.to_thread(events, await self._read(url), a, a + timedelta(days=1))

    async def plan(self, day: date | None = None) -> dict:
        day = day or self.clock().date()
        evts = await self.events(day)
        return {"day": day.isoformat(), "blocks": plan(evts, day, self.set["feels"]), "whole": [e["title"] for e in evts if e["all_day"]]}

    # ---- the music ----
    async def songs(self, feel: str, minutes: float, skip: set[str] = frozenset()) -> list[Track]:
        """Enough songs of a feeling to fill the time, from your own when Pulsar has heard them."""
        found: list[Track] = []
        if at := FEELS[feel]:
            near = await asyncio.to_thread(self.st.ear.places)
            if len(near) >= 40:
                found = [Track(**{k: v for k, v in t.items() if k in Track.model_fields}) for t in self.st.ear.mood(at[0], at[1], 60)]
            else:
                found = await self.st.youtube.search(at[2], limit=30)
        else:
            found = list(self.st.db.likes())
            random.shuffle(found)
        out, left = [], minutes * 60
        for t in found:
            if left <= 60:
                break
            if t.id not in skip and not self.st.player.blocked(t) and (t.duration or 200) < 1200:
                out.append(t)
                left -= t.duration or 200
        return out

    async def queue(self) -> tuple[list[Track], dict | None]:
        """From now to the next thing in your calendar: your usual, then the half hour that leans toward it."""
        now, tracks, coming = self.clock(), [], None
        for b in (await self.plan())["blocks"]:
            if b["end"] <= now:
                continue
            if b["kind"] == "event":
                if b["start"] <= now:
                    continue  # it's on now: what comes after it
                if tracks:
                    coming = b
                    break
                continue
            minutes = (b["end"] - max(now, b["start"])).total_seconds() / 60
            tracks += await self.songs(b["feel"], min(minutes, 180), {t.id for t in tracks})
        return tracks, coming

    async def tick(self) -> str | None:
        """Every minute: half an hour before something, the next songs lean toward it. Only while music is playing."""
        p, now = self.st.player, self.clock()
        if not self.set["auto"] or not p.playing or not p.current:
            return None
        for b in (await self.plan())["blocks"]:
            if b["kind"] != "music" or not b.get("before") or not b["start"] <= now < b["end"] - timedelta(minutes=5):
                continue
            key = f"{b['start'].isoformat()} {b['before']}"
            if key in self.done:
                continue
            self.done.add(key)
            tracks = await self.songs(b["feel"], (b["end"] - now).total_seconds() / 60, {p.current.id})
            if tracks:
                p.play_next(tracks)
                text = f"{b['feel'].capitalize()} songs up next, before {b['before']}"
                p._broadcast({"type": "day", "text": text})
                return text
        return None

    async def background(self) -> None:
        while True:
            await asyncio.sleep(60)
            try:
                await self.tick()
            except DayError:
                pass
            except Exception as e:
                log.warning("Your day as music: %s", e)

    # ---- the morning show ----
    async def weather(self) -> dict | None:
        s = self.status()
        if not self.set["point"]:
            return None
        lat, lon = spot(self.set["point"])
        try:
            r = await self.st.http.get(WEATHER, params={"latitude": lat, "longitude": lon, "current": "temperature_2m,weather_code", "timezone": "auto", "forecast_days": 1,
                                       "daily": "temperature_2m_max,precipitation_probability_max,weather_code", "temperature_unit": "fahrenheit" if s["f"] else "celsius"}, timeout=8)
            r.raise_for_status()
            w = r.json()
            return {"line": weather_line(w), "now": round(w["current"]["temperature_2m"])}
        except Exception as e:
            log.info("No weather: %s", type(e).__name__)  # the message has your city's place on the map in it
            return None

    def news(self) -> list[dict]:
        """What artists you follow put out in the last day and a half."""
        new = time.time() - 36 * 3600
        return [r for r in self.st.db.releases(20) if r["is_new"] and r["found_at"] > new][:3]

    async def morning(self, tracks: list[Track], quiet_first: bool = False) -> tuple[list[Track], dict]:
        """The show: these songs, with something to say before a few of them. quiet_first: the alarm is still soft,
        so the first words wait a song. (tracks, source) for the player; the lines are with the DJ."""
        async def soon(what, seconds=9):
            try:
                return await asyncio.wait_for(what, seconds)
            except Exception as e:
                log.info("The morning show goes on without it: %s", type(e).__name__)
                return None
        now = self.clock()
        weather, evts = await asyncio.gather(soon(self.weather()), soon(self.events()))
        lines = [f"{HELLO[part_of_day(now.hour)]} It's {now.strftime('%A, %B')} {now.day}." + (f" {weather['line']}" if weather else "")]
        if evts is not None and self.set["calendar"]:
            lines.append(day_line(evts, now))
        tracks, news = [t for t in tracks if not self.st.player.blocked(t)], self.news()
        if news:
            r = news[0]
            line = f"New from someone you follow: {r['title']} by {r['artist']}." + (f" {news[1]['artist']} has something new too." if len(news) > 1 and news[1]["artist"] != r["artist"] else "")
            fresh = None
            if got := await soon(self.st.youtube.album(r["browse_id"])):
                fresh = next((t for t in (Track(**x) if isinstance(x, dict) else x for x in got["tracks"]) if not self.st.player.blocked(t)), None)
            lines.append(line + (" Here it is." if fresh else ""))
            if fresh:
                at = [0, 1, 3][len(lines) - 1] + quiet_first
                tracks = [t for t in tracks if t.id != fresh.id]
                tracks.insert(min(at, len(tracks)), fresh)
        at = [i + quiet_first for i in (0, 1, 3)]
        self.st.dj.shows[SHOW] = {tracks[i].id: line for i, line in zip(at, lines) if i < len(tracks)}
        return tracks, {"href": SHOW, "title": "Your morning show", "kind": "Show"}
