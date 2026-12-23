"""Quiet for calls: turns the music down (or pauses it) while a call app on this PC uses the microphone.

Windows writes down which programs use the microphone, for its own Privacy page. While one is using it, the
time it stopped is 0. That's all this reads: never the microphone itself, and never what's said.
"""
from __future__ import annotations

import asyncio
import logging
import os

log = logging.getLogger("pulsar.calls")

APPS = {"discord": "Discord", "discordcanary": "Discord", "discordptb": "Discord", "zoom": "Zoom", "ms-teams": "Teams", "msteams": "Teams", "teams": "Teams",
        "skype": "Skype", "whatsapp": "WhatsApp", "slack": "Slack", "telegram": "Telegram", "signal": "Signal", "facetime": "FaceTime", "webex": "Webex",
        "ciscocollabhost": "Webex", "messenger": "Messenger", "phoneexperiencehost": "Phone Link", "guilded": "Guilded", "teamspeak": "TeamSpeak", "ts3client_win64": "TeamSpeak",
        "chrome": "a browser call", "msedge": "a browser call", "firefox": "a browser call", "brave": "a browser call", "opera": "a browser call"}
WHERE = r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone"
TICK = 2.0


def app_of(key: str) -> str | None:
    """"C:#Users#ada#Discord#app-1#Discord.exe" or "Microsoft.SkypeApp_kzf8q" -> the call app it is."""
    name = key.split("#")[-1].lower()
    if name.endswith(".exe"):
        return APPS.get(name[:-4])
    name = name.split("_")[0]
    return next((v for k, v in APPS.items() if len(k) > 4 and k in name), None)


def using(rows) -> str | None:
    """rows: (key, when it stopped). The first call app that hasn't stopped."""
    return next((app for key, stopped in rows if stopped == 0 and (app := app_of(key))), None)


def _rows():
    import winreg as w
    for path in (WHERE, WHERE + r"\NonPackaged"):
        try:
            with w.OpenKey(w.HKEY_CURRENT_USER, path) as k:
                for i in range(w.QueryInfoKey(k)[0]):
                    name = w.EnumKey(k, i)
                    try:
                        with w.OpenKey(k, name) as x:
                            yield name, w.QueryValueEx(x, "LastUsedTimeStop")[0]
                    except OSError:
                        continue
        except OSError:
            continue


def clean(raw) -> dict:
    raw = raw if isinstance(raw, dict) else {}
    return {"on": bool(raw.get("on")), "how": raw.get("how") if raw.get("how") in ("lower", "pause") else "lower"}


class Calls:
    def __init__(self, tell, rows=_rows):
        self.tell, self.rows = tell, rows
        self.settings = clean(None)
        self.app: str | None = None
        self._seen = 0

    def set(self, settings: dict) -> None:
        self.settings = clean(settings)
        if not self.settings["on"] and self.app:
            self.app = None
            self.tell(self.status())

    def status(self) -> dict:
        return {"type": "call", "app": self.app, "how": self.settings["how"]}

    def look(self) -> None:
        """A call counts after two looks in a row, so a program that only checks the microphone doesn't."""
        now = using(self.rows())
        self._seen = self._seen + 1 if bool(now) != bool(self.app) else 0
        if self._seen >= 2:
            self._seen, self.app = 0, now
            self.tell(self.status())

    async def background(self) -> None:
        if os.name != "nt":
            return
        while True:
            await asyncio.sleep(TICK)
            if self.settings["on"]:
                try:
                    self.look()  # a few registry reads
                except Exception as e:
                    log.debug("Looking for a call: %r", e)
