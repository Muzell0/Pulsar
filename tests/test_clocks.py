"""Things that happen at a time, in the nights the clocks change and on a PC that was asleep."""
import asyncio
import datetime as dt
import time
from types import SimpleNamespace

import pytest

from pulsar import alarm
from pulsar.alarm import Alarm
from pulsar.countdown import Countdown
from pulsar.focus import Focus
from pulsar.player import Player
from tests.conftest import yt_track
from tests.test_out import WEB, node

EVERY = {"on": True, "days": list(range(7))}


@pytest.fixture
def new_york(monkeypatch):
    if not hasattr(time, "tzset"):
        pytest.skip("Windows has one timezone for everything")
    monkeypatch.setenv("TZ", "America/New_York")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def test_an_alarm_in_the_hour_that_is_skipped(new_york):
    """March 14, 2027: 1:59 is followed by 3:00, so there is no 2:30."""
    a = {**EVERY, "time": "02:30"}
    assert alarm.next_time(a, dt.datetime(2027, 3, 14, 1, 0)) == dt.datetime(2027, 3, 14, 3, 30)
    assert alarm.due(a, dt.datetime(2027, 3, 14, 3, 30, 5)) and not alarm.due(a, dt.datetime(2027, 3, 14, 3, 5))
    assert alarm.due(a, dt.datetime(2027, 3, 15, 2, 30, 5))  # and the day after as usual


def test_an_alarm_in_the_hour_that_comes_twice(new_york):
    a, first, again = {**EVERY, "time": "01:30"}, dt.datetime(2027, 11, 7, 1, 31), dt.datetime(2027, 11, 7, 1, 31, fold=1)
    assert alarm.due(a, first) and not alarm.due(a, again)
    assert alarm.since(first, again) == 3600
    assert alarm.later(dt.datetime(2027, 11, 7, 1, 55), 9) == dt.datetime(2027, 11, 7, 1, 4, fold=1)  # snoozed right before it


@pytest.fixture
def clock(tmp_path):
    now, p = [dt.datetime(2026, 5, 4, 7, 0)], Player()
    p.said = []
    p._broadcast = p.said.append
    a = Alarm(tmp_path, p, SimpleNamespace(likes=lambda: [yt_track("a", "A")]), clock=lambda: now[0])
    a.save({**EVERY, "time": "07:30", "rise_minutes": 0})
    a.now = now
    return a


def _go(a, *times):
    async def go():
        a.player.connect("pc", "PC")
        for t in times:
            a.now[0] = t
            await a.look()
    asyncio.run(go())


def test_an_alarm_the_pc_slept_through_says_so(clock):
    told = []
    clock.notify = lambda title, text: told.append(title)
    d = lambda h, m=0: dt.datetime(2026, 5, 4, h, m)  # noqa: E731
    _go(clock, d(7), d(11), d(11, 1))
    assert not clock.player.playing and told == ["Your alarm didn't go off"]
    assert clock.player.said[-1]["missed"] == clock.status()["missed"] == "2026-05-04T07:30"
    _go(clock, d(7, 30) + dt.timedelta(days=1))  # the next one rings
    assert clock.player.playing and clock.status()["missed"] is None


def test_an_alarm_that_is_a_little_late_still_rings(clock):
    _go(clock, dt.datetime(2026, 5, 4, 7, 0), dt.datetime(2026, 5, 4, 7, 36))
    assert clock.player.playing and clock.missed is None


def test_opening_pulsar_later_is_not_a_missed_alarm(clock):
    _go(clock, dt.datetime(2026, 5, 4, 11, 0), dt.datetime(2026, 5, 4, 11, 1))
    clock.save({"time": "09:00"})  # nor is setting one for a time that has been
    _go(clock, dt.datetime(2026, 5, 4, 11, 2))
    assert clock.missed is None


def test_a_snooze_the_pc_slept_through(clock):
    _go(clock, dt.datetime(2026, 5, 4, 7, 30))
    clock.snooze()
    _go(clock, dt.datetime(2026, 5, 4, 12, 0))
    assert not clock.player.playing and clock.again_at is None and clock.missed


@pytest.mark.parametrize("wakes, starts, now", [(5000, False, False), (1290, True, True)])
def test_the_countdown_never_starts_hours_late(wakes, starts, now):
    async def go():
        t, p = [1000.0], Player()
        p.said, plays = [], []
        p._broadcast = p.said.append
        p.connect("pc", "PC")
        play = p.play
        p.play = lambda *a, **k: (plays.append(k["at"]), play(*a, **k))

        async def sleep(s):
            t[0] = wakes if t[0] < 1100 else t[0] + s
            await asyncio.sleep(0)
        c = Countdown(p, clock=lambda: t[0], sleep=sleep)
        c.set(yt_track("a", "Drop"), 60, 1300)
        while c.on:
            await asyncio.sleep(0)
        assert bool(plays) == starts and (not plays or plays[0] == 50)
        last = [m for m in p.said if m["type"] == "countdown"]
        assert any(m.get("now") for m in last) == now and any(m.get("missed") for m in last) != now
    asyncio.run(go())


def test_sleep_is_not_focus_time(monkeypatch):
    now, steps = [0.0], []
    f = Focus(SimpleNamespace(_broadcast=lambda m: None), None, None, clock=lambda: now[0])
    f.on = {"part": "focus", "round": 1, "minutes": 25, "ends": 1500}
    f._tell = lambda: None

    async def sleep(_):
        now[0] += 7200 if not steps else 1
    monkeypatch.setattr(asyncio, "sleep", sleep)
    f.step = lambda: (steps.append(f.on["ends"]), setattr(f, "on", None))
    asyncio.run(f._run())
    assert steps == [8700]


def test_a_workout_waits_for_a_phone_that_slept():
    got = node("""
let t=0, tick; performance.now=()=>t; globalThis.setInterval=(f)=>{tick=f;return 1}; globalThis.clearInterval=()=>{};
const node=()=>({connect(x){return x},start(){},stop(){},frequency:{},gain:{setValueAtTime(){},linearRampToValueAtTime(){}}});
globalThis.AudioContext=class{constructor(){this.currentTime=0}createOscillator(){return node()}createGain(){return node()}close(){return Promise.resolve()}};
globalThis.fetch=async()=>({ok:true,status:200,headers:{get:()=>'application/json'},json:async()=>({})});
const parts={}; const at=(q)=>parts[q]??={style:{setProperty(){}},dataset:{},textContent:'',remove(){},append(){},hidden:true,querySelector:at};
document.querySelector=at; document.hasFocus=()=>true;
const main={querySelector:at,set innerHTML(x){}};
const m=await import('%s/js/run.js'); m.init?.({loud(){}});
m.intervals(main,()=>true,()=>{});
const press=(k)=>main.onclick({target:{closest:()=>({dataset:{[k]:''},set textContent(x){at('[data-hold]').textContent=x}})}});
await press('go');
t=5000; tick(); const before=at('b').textContent;
t=5000+3600e3; tick(); const held=at('[data-hold]').textContent;
await press('hold'); t+=100; tick();
console.log(JSON.stringify({before,held,after:at('b').textContent,part:at('strong').textContent}));
""" % WEB.as_uri())
    assert got == {"before": 5, "held": "Go on", "after": 5, "part": "Get ready"}
