"""Whisper-made lyrics, for songs no lyrics site has.

Runs faster-whisper on your own computer: on the GPU if CUDA is available,
otherwise on the CPU (int8). The model downloads once (the "small" model is
about 480 MB) into Pulsar's data folder. One song is transcribed at a time.

Singing over music is harder than speech, so Whisper lyrics can have mistakes.
The UI says where lyrics came from.
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
import threading
from pathlib import Path

from .db import Database
from .lyrics import to_lrc
from .models import Track

log = logging.getLogger("pulsar.whisper")

MODELS = ("off", "base", "small", "medium")
MAX_WORDS = 9          # start a new lyric line after this many words
GAP = 0.9              # ...or after a pause this long (seconds)
# Things Whisper "hears" in instrumentals that aren't lyrics.
JUNK = re.compile(r"^(thank you\.?|thanks for watching!?|\W*|music|♪+)$", re.I)


def installed() -> bool:
    import importlib.util

    return importlib.util.find_spec("faster_whisper") is not None


class WhisperMaker:
    def __init__(self, db: Database, downloads, settings):
        self.db = db
        self.downloads = downloads
        self.settings = settings
        self.jobs: dict[str, dict] = {}
        self._model = None
        self._model_name = None
        self._load_lock = threading.Lock()
        self._one_at_a_time = asyncio.Semaphore(1)
        self._installed = installed()

    def available(self) -> bool:
        return self._installed and self.settings.whisper_model in MODELS[1:]

    def job(self, track_id: str) -> dict | None:
        return self.jobs.get(track_id)

    def start(self, track: Track) -> dict:
        if not self.available():
            raise RuntimeError("Whisper lyrics are turned off in Settings.")
        job = self.jobs.get(track.id)
        if job and job["status"] in ("queued", "running"):
            return job
        job = {"status": "queued", "progress": 0.0, "message": "Waiting for the song before it", "error": None}
        self.jobs[track.id] = job
        asyncio.get_running_loop().create_task(self._run(track, job))
        return job

    async def _run(self, track: Track, job: dict) -> None:
        async with self._one_at_a_time:
            try:
                job.update(status="running", message="Getting the audio")
                path = self.db.local_path(track.id) if track.source == "local" else None
                if not path:
                    path = await self.downloads.ensure(track)
                lines = await asyncio.to_thread(self._transcribe, path, job)
                if not lines:
                    raise RuntimeError("Whisper didn't hear any singing in this song.")
                self.db.save_lyrics(track.id, source="whisper", synced=to_lrc(lines),
                                    plain="\n".join(line["text"] for line in lines))
                job.update(status="done", progress=1.0, message="Done")
            except Exception as e:
                log.warning("Whisper failed for %s: %s", track.id, e)
                job.update(status="failed", error=str(e) or type(e).__name__)

    # ---- the actual listening ------------------------------------------------------
    def _load(self, job: dict):
        name = self.settings.whisper_model
        with self._load_lock:
            if self._model is not None and self._model_name == name:
                return self._model
            from faster_whisper import WhisperModel

            root = Path(self.settings.data_dir) / "models"
            root.mkdir(parents=True, exist_ok=True)
            job["message"] = "Loading Whisper (the first time downloads it, a few minutes)"
            model = None
            if _has_cuda():
                try:
                    model = WhisperModel(name, device="cuda", compute_type="float16", download_root=str(root))
                except Exception as e:  # CUDA libraries missing or out of GPU memory
                    log.info("Whisper on GPU unavailable (%s); using the CPU.", e)
            if model is None:
                model = WhisperModel(name, device="cpu", compute_type="int8", download_root=str(root),
                                     cpu_threads=max(2, (os.cpu_count() or 4) - 2))
            self._model, self._model_name = model, name
            return model

    def _transcribe(self, path: str, job: dict) -> list[dict]:
        model = self._load(job)
        job["message"] = "Listening to the song"
        segments, info = model.transcribe(
            path, vad_filter=True, word_timestamps=True, beam_size=5,
            condition_on_previous_text=False,
        )
        duration = info.duration or 1
        words = []
        for seg in segments:
            job["progress"] = round(min(0.99, seg.end / duration), 3)
            for w in seg.words or []:
                if w.word.strip():
                    words.append((w.start, w.end, w.word.strip()))
        return group_words(words)


def group_words(words: list[tuple[float, float, str]]) -> list[dict]:
    """Turn timed words into lyric lines: break on pauses, punctuation and length."""
    lines, current, start, last_end = [], [], None, None
    sung: list = []  # when each word starts, for karaoke

    def done():
        lines.append({"t": round(start, 2), "text": " ".join(current), **({"words": [[round(t, 2), f"{w} "] for t, w in sung]} if len(sung) > 1 else {})})
        current.clear()
        sung.clear()

    for w_start, w_end, word in words:
        if current and (w_start - last_end > GAP or len(current) >= MAX_WORDS):
            done()
        if not current:
            start = w_start
        current.append(word)
        sung.append((w_start, word))
        last_end = w_end
        if re.search(r"[.!?]$", word) and len(current) >= 3:
            done()
    if current:
        done()
    return [line for line in lines if not JUNK.match(line["text"].strip())]


def _has_cuda() -> bool:
    try:
        import ctranslate2

        return ctranslate2.get_cuda_device_count() > 0
    except Exception:
        return False
