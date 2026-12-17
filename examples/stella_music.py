"""Drop-in music control for Stella (or any assistant).

Copy this file into StellaAI and register these functions as tools her LLM can
call. Each one returns a short sentence ("say") that Stella can speak as-is.

    from stella_music import play, pause, resume, skip, previous, now_playing

    play("something chill for studying", radio=True)
    # -> "Playing Lofi Study by ... ."
"""
from __future__ import annotations

import httpx

PULSAR = "http://127.0.0.1:8765"
TOKEN = ""  # same as `token` in pulsar.toml, if you set one

_client = httpx.Client(base_url=PULSAR, timeout=20, headers={"X-Pulsar-Token": TOKEN} if TOKEN else {})


def _post(path: str, body: dict | None = None) -> dict:
    try:
        r = _client.post(path, json=body)
    except httpx.ConnectError:
        return {"say": "Pulsar isn't running."}
    data = r.json()
    if r.status_code >= 400:
        return {"say": data.get("detail", "Pulsar couldn't do that.")}
    return data


def play(query: str, radio: bool = False) -> str:
    """Play a song right now. radio=True keeps similar songs coming after it."""
    return _post("/api/play-query", {"query": query, "mode": "now", "radio": radio})["say"]


def play_next(query: str) -> str:
    """Put a song right after the current one."""
    return _post("/api/play-query", {"query": query, "mode": "next"})["say"]


def queue(query: str) -> str:
    """Add a song to the end of the queue."""
    return _post("/api/play-query", {"query": query, "mode": "queue"})["say"]


def pause() -> str:
    _post("/api/player/pause")
    return "Paused."


def resume() -> str:
    _post("/api/player/resume")
    return "Back on."


def skip() -> str:
    _post("/api/player/next")
    return now_playing()


def previous() -> str:
    _post("/api/player/previous")
    return now_playing()


def set_volume(percent: int) -> str:
    _post("/api/player/volume", {"value": max(0, min(100, percent)) / 100})
    return f"Volume at {percent}."


def shuffle(on: bool) -> str:
    """Turn shuffle on or off."""
    r = _post("/api/player/shuffle", {"on": bool(on)})
    return r.get("say") or ("Shuffle is on." if on else "Shuffle is off.")


def sleep_timer(minutes: float = 0, end_of_song: bool = False) -> str:
    """Stop the music after some minutes, or when this song ends. minutes=0 turns it off."""
    body = {"end_of_song": True} if end_of_song else ({"minutes": minutes} if minutes else {})
    r = _post("/api/player/sleep", body)
    if r.get("say"):
        return r["say"]
    if end_of_song:
        return "I'll stop the music when this song ends."
    return f"I'll stop the music in {minutes:g} minutes." if minutes else "Sleep timer off."


def new_releases() -> str:
    """What's new from the artists you follow in Pulsar."""
    try:
        data = _client.get("/api/releases").json()
    except httpx.ConnectError:
        return "Pulsar isn't running."
    fresh = [r for r in data.get("releases", []) if r.get("new")][:3]
    if not data.get("artists"):
        return "You're not following any artists yet. Open an artist in Pulsar and press Follow."
    if not fresh:
        return "Nothing new from the artists you follow."
    parts = [f"{r['title']}, a {(r.get('kind') or 'release').lower()} from {r['artist']}" for r in fresh]
    return "New: " + "; ".join(parts) + "."


def set_alarm(time: str = "", on: bool = True) -> str:
    """Wake up to music. time like "07:30" (24-hour). on=False turns the alarm off."""
    body = {"on": bool(on)}
    if time:
        body["time"] = time
    try:
        r = _client.put("/api/alarm", json=body)
    except httpx.ConnectError:
        return "Pulsar isn't running."
    if r.status_code >= 400:
        return "I couldn't set that alarm. Give me a time like 07:30."
    a = r.json()
    if not a.get("on"):
        return "Alarm off."
    return f"Alarm set for {a['time']}." if a.get("next") else f"Alarm set for {a['time']}, but no days are picked in Pulsar's Settings."


def now_playing() -> str:
    try:
        return _client.get("/api/now-playing").json()["say"]
    except httpx.ConnectError:
        return "Pulsar isn't running."


# Tool schemas in the OpenAI/Ollama function-calling format, ready to hand to Qwen.
TOOLS = [
    {"type": "function", "function": {
        "name": "play", "description": "Play music now. Use for requests like 'play X' or 'put on something chill'.",
        "parameters": {"type": "object", "properties": {
            "query": {"type": "string", "description": "Song, artist, or a vibe to search for"},
            "radio": {"type": "boolean", "description": "Keep playing similar songs afterwards"}},
            "required": ["query"]}}},
    {"type": "function", "function": {
        "name": "play_next", "description": "Queue a song to play right after the current one.",
        "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}}},
    {"type": "function", "function": {
        "name": "queue", "description": "Add a song to the end of the queue.",
        "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}}},
    {"type": "function", "function": {"name": "pause", "description": "Pause the music.", "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "resume", "description": "Resume the music.", "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "skip", "description": "Skip to the next song.", "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "previous", "description": "Go back a song.", "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "set_volume", "description": "Set the volume from 0 to 100.",
        "parameters": {"type": "object", "properties": {"percent": {"type": "integer"}}, "required": ["percent"]}}},
    {"type": "function", "function": {
        "name": "shuffle", "description": "Turn shuffle on or off.",
        "parameters": {"type": "object", "properties": {"on": {"type": "boolean"}}, "required": ["on"]}}},
    {"type": "function", "function": {
        "name": "sleep_timer", "description": "Stop the music later: after some minutes, or when the current song ends. 0 minutes turns the timer off.",
        "parameters": {"type": "object", "properties": {
            "minutes": {"type": "number", "description": "Minutes until the music stops"},
            "end_of_song": {"type": "boolean", "description": "Stop when the current song ends instead"}}}}},
    {"type": "function", "function": {"name": "now_playing", "description": "Say what's playing.", "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "new_releases", "description": "Say what's new from the artists the user follows.", "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "set_alarm", "description": "Set or turn off the music alarm clock.",
        "parameters": {"type": "object", "properties": {
            "time": {"type": "string", "description": "24-hour time like 07:30"},
            "on": {"type": "boolean", "description": "false turns the alarm off"}}}}},
]

FUNCTIONS = {f.__name__: f for f in (play, play_next, queue, pause, resume, skip, previous, set_volume, shuffle, sleep_timer,
                                     now_playing, new_releases, set_alarm)}
