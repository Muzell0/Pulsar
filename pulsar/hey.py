"""\"Hey Pulsar\": the page listens for a voice and hands over a few seconds of sound; Whisper writes down what was
said, on this PC. If it starts with "Hey Pulsar", the rest is a command (say.py). Anything else is forgotten on the
spot: no sound and no words are ever stored or sent anywhere."""
from __future__ import annotations

import asyncio
import io
import re
import threading
import time
import wave
from pathlib import Path

from .whisper import installed

MODEL = "base.en"
PATIENT = 8.0  # seconds after "Hey Pulsar" on its own in which the next thing you say counts
WAKE = re.compile(r"^\W*(?:(?:hey|hay|hi|hello|okay|ok|a|eh|yo)\W+)?(?:pulsar|pulsars|pulser|pulsor|paul ?sar|pulse are|pulse our|pull ?sar|bulsar|pulsa)\b\W*", re.I)
GREETS = re.compile(r"^\W*(?:hey|hay|hi|hello|okay|ok|a|eh|yo)\b", re.I)


def after_wake(text: str) -> str | None:
    """What was asked after "Hey Pulsar", "" when that was all, None when it wasn't said."""
    m = WAKE.match(text or "")
    if not m or not GREETS.match(text):  # "pulsar" alone could be anyone talking about it
        return None
    return text[m.end():].strip(" ,.!?")


class Hey:
    def __init__(self, app_state, listen=None, clock=time.time):
        self.app, self.clock = app_state, clock
        self._listen = listen or self._whisper
        self._model = None
        self._lock = threading.Lock()
        self._until = 0.0  # "Hey Pulsar" was said alone: the next words count until then
        self.loading = False

    def status(self) -> dict:
        return {"installed": installed(), "ready": self._model is not None, "loading": self.loading,
                "here": (Path(self.app.settings.data_dir) / "models" / f"models--Systran--faster-whisper-{MODEL}").exists()}

    def get_ready(self) -> None:
        with self._lock:
            if self._model is None:
                from faster_whisper import WhisperModel
                self.loading = True
                try:
                    root = Path(self.app.settings.data_dir) / "models"
                    root.mkdir(parents=True, exist_ok=True)
                    self._model = WhisperModel(MODEL, device="cpu", compute_type="int8", download_root=str(root), cpu_threads=2)
                finally:
                    self.loading = False

    def _whisper(self, wav: bytes) -> str:
        self.get_ready()
        parts, _ = self._model.transcribe(io.BytesIO(wav), beam_size=1, language="en", condition_on_previous_text=False, without_timestamps=True,
                                          initial_prompt="Hey Pulsar, play my gym playlist. Hey Pulsar, skip this song.")
        return " ".join(p.text.strip() for p in parts if p.no_speech_prob < 0.7).strip()

    async def heard(self, wav: bytes, requester: str | None) -> dict:
        """{"heard": False}, or what was said and what Pulsar did about it."""
        from . import say
        from .sources.youtube import SourceError
        try:
            with wave.open(io.BytesIO(wav)) as w:
                if w.getnchannels() != 1 or w.getframerate() != 16000 or w.getsampwidth() != 2 or not 0.2 < w.getnframes() / 16000 <= 12:
                    raise ValueError("That isn't a few seconds of speech")
        except (wave.Error, EOFError):
            raise ValueError("That isn't a recording")
        text = await asyncio.to_thread(self._listen, wav)
        ask = after_wake(text)
        if ask is None:
            if not text or self.clock() > self._until:
                return {"heard": False}
            ask = text.strip(" ,.!?")
        if not ask:
            self._until = self.clock() + PATIENT
            return {"heard": True, "waiting": True, "text": "I'm listening"}
        self._until = 0.0
        try:
            return {"heard": True, "ok": True, "asked": ask[:200], "text": await say.do(self.app, ask[:300], requester)}
        except (say.Unclear, ValueError, SourceError) as e:
            return {"heard": True, "ok": False, "asked": ask[:200], "text": str(e)}
