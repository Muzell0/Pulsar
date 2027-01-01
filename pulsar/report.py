"""The debug report: everything worth knowing as text, ready to paste to whoever's fixing it (Claude, usually).

What matters most comes first. It stays small enough to paste: what's least useful is cut first, and it says so.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field

from . import trace as tr
from .plain import explain

ROOM = 60_000  # characters


@dataclass
class Part:
    title: str
    lines: list[str]
    cut: int = 0          # the highest number is shortened first; 0 never is
    fenced: bool = False
    newest_last: bool = False
    gone: int = field(default=0)

    def text(self) -> str:
        if not self.lines and not self.gone:
            return ""
        note = [f"({self.gone} more left out to keep this short enough to paste. Save it with the log to get everything.)"] if self.gone else []
        body = ["```", *self.lines, "```"] if self.fenced else self.lines
        return "\n".join(["", f"## {self.title}", *(note + body if self.newest_last else body + note)])

    def shorten(self) -> None:
        keep = len(self.lines) // 2 if len(self.lines) > 3 else 0
        self.gone += len(self.lines) - keep
        self.lines = (self.lines[len(self.lines) - keep:] if self.newest_last else self.lines[:keep])


def _when(at: float) -> str:
    return time.strftime("%m-%d %H:%M:%S", time.localtime(at))


def _line(e: dict) -> str:
    more = {k: v for k, v in (e.get("data") or {}).items() if k not in ("stack", "steps", "system")}
    return f"{_when(e['at'])} {e['level'][:5]:5} {e['kind']:8} {e['what']}" + (f"  {json.dumps(more, ensure_ascii=False)}"[:400] if more else "")


def _checks(c: dict) -> list[str]:
    return [f"- {r['state']}: {r['name']}" + (f" ({r['detail']})" if r.get("detail") else "") for r in c["results"]]


def _short(t: tr.Trace, extra: dict, who: str, problems: list[dict], pulse: str) -> list[str]:
    y = t.system()
    out = [f"- Pulsar {y['pulsar']} ({y['app']}) on {y['system']}, running for {y['up_minutes']} min"]
    if who:
        out.append(f"- This report was made on: {who}")
    if u := t.since_update():
        out.append(f"- Updated from {u['from']} to {u['to']} on {_when(u['at'])}. " + (f"First new error after it, {_when(u['new'][0]['at'])}: {u['new'][0]['what'][:200]}" if u["new"] else "No new kind of error since."))
    if problems:
        g = max(problems, key=lambda g: (g["level"] == "error", g["count"]))
        out.append(f"- Went wrong most: {g['count']}x {g['what'][:300]}" + (f" ({x['plain']})" if (x := explain(g["kind"], g["what"], g.get("data"))) else ""))
    else:
        out.append("- Nothing went wrong that Pulsar noticed.")
    if crash := next((g for g in problems if g["kind"] == "crash"), None):
        out.append(f"- Last crash, {_when(crash['last'])}: {crash['what'][:200]}")
    if speed := t.speed()[:1]:
        out.append(f"- Slowest: {speed[0]['route']}, slow is {speed[0]['slow']} ms, worst {speed[0]['worst']} ms")
    for g in problems:
        if g["kind"] in ("stall", "freeze"):
            out.append(f"- {g['count']}x like: {g['what'][:150]}, last {_when(g['last'])}")
            break
    out.append(f"- Music comes out of: {extra.get('speaker') or 'nothing right now'}")
    if c := t.checks.get("Pulsar on your PC"):
        wrong = [f"{r['name']}: {r['detail']}" for r in c["results"] if r["state"] in ("bad", "warn")]
        out.append("- The PC's check-up: " + ("; ".join(wrong)[:600] if wrong else "everything works"))
    if pulse:
        out.append(f"- Speed {pulse}")
    return out


def make(t: tr.Trace, extra: dict | None = None, settings: dict | None = None, who: str = "", pulse: str = "", room: int = ROOM) -> str:
    extra, rows, problems = extra or {}, t.rows(), t.problems()
    parts = [Part("In short", _short(t, extra, who, problems, pulse))]
    marks = [e for e in rows if e["kind"] == "mark"][-5:]
    for i, m in enumerate(reversed(marks)):
        near = [_line(e) for e in rows if m["at"] - tr.BEFORE <= e["at"] <= m["at"] + 20]
        parts.append(Part(f"Marked: {m['what']} ({_when(m['at'])})", near[-120:], 2 + i, True, True))
    told = []
    for i, g in enumerate(problems[:40]):
        x = explain(g["kind"], g["what"], g.get("data"))
        lines = [f"- {g['count']}x {g['what']}  (first {_when(g['first'])}, last {_when(g['last'])}" + (f", {g['data']['device']})" if (g.get("data") or {}).get("device") else ")")]
        if x:
            lines.append(f"  Likely: {x['plain']}. {x['fix']}")
        if i < 20 and (stack := (g.get("data") or {}).get("stack")):
            lines += ["```", stack.strip()[-1800:], "```"]
        told.append("\n".join(lines))
    parts.append(Part("Problems, newest first", told, 1))
    last = next((e for e in reversed(rows) if e["level"] == "error"), None)
    if last and last["kind"] != "mark":
        before = [_line(e) for e in rows if last["at"] - tr.BEFORE <= e["at"] <= last["at"]]
        parts.append(Part("The steps before the last error", before[-60:], 3, True, True))
    parts.append(Part("Settings that matter", [f"- {k}: {v}" for k, v in (settings or {}).items()]))
    parts.append(Part("This PC", [f"- {k}: {v}" for k, v in {**t.system(), **extra}.items()]))
    for c in sorted(t.checks.values(), key=lambda c: -c["at"])[:6]:
        parts.append(Part(f"Check-up of {c['name']}, {_when(c['at'])}", _checks(c), 4))
    parts.append(Part("Devices", [f"- {d['name']}, seen {_when(d['seen'])}: {json.dumps(d.get('about'), ensure_ascii=False)}" + (f", songs start in {d['starts']['usual']} ms (worst {d['starts']['worst']})" if d["starts"] else "") for d in t.device_list()[:12]], 5))
    parts.append(Part("Starting", [f"- {k}: {v} ms" for k, v in t.steps], 7))
    parts.append(Part("Slowest answers", [f"- {r['route']}: usually {r['usual']} ms, slow {r['slow']} ms, worst {r['worst']} ms, {r['count']} times" for r in t.speed()[:12]], 6))
    parts.append(Part("Last events", [_line(e) for e in rows[-250:]], 8, True, True))
    top = f"# Pulsar debug report\n{time.strftime('%Y-%m-%d %H:%M %z')}"
    while True:
        text = top + "\n" + "\n".join(s for p in parts if (s := p.text())) + "\n"
        left = [p for p in parts if p.cut and p.lines]
        if len(text) <= room or not left:
            break
        max(left, key=lambda p: p.cut if len(p.lines) > 15 else p.cut / 10).shorten()
    return "\n".join(tr.hide(line) for line in text[:room].split("\n"))  # once more: a friend's name may be in lines from before you were friends
