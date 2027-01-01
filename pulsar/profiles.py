"""Profiles: several people sharing one Pulsar, each with their own likes, playlists, Recents, stats,
friends and Spotify sign-in.

One profile is on at a time, for every device: there's one player, so there's one person listening.
The first profile ("me") is the library Pulsar always had, in the same place. The others live in
data/profiles/<id>/. Songs on this PC, downloads, lyrics and loudness belong to the PC and are shared.

A kid profile needs the parent PIN to leave, and can't change settings, profiles or limits.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import shutil
import time
from pathlib import Path

from . import limits

OWNER = "me"
MAX_PROFILES = 12
COLORS = ("#1ed760", "#4f8cff", "#ff5d8f", "#ffb02e", "#a66bff", "#22c3c3", "#ff7043", "#8d99ae")
PIN = re.compile(r"^\d{4,8}$")
TRIES = 5            # wrong PINs in a row before it makes you wait
WAIT = 60.0          # seconds


class ProfileError(Exception):
    pass


class WrongPin(ProfileError):
    pass


def _hash(pin: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", pin.encode(), bytes.fromhex(salt), 200_000).hex()


class Profiles:
    def __init__(self, data_dir: Path):
        self.data_dir = Path(data_dir)
        self.path = self.data_dir / "profiles.json"
        self._wrong, self._wait_until = 0, 0.0
        self._load()

    def _load(self) -> None:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raw = {}
        raw = raw if isinstance(raw, dict) else {}
        self.all: list[dict] = []
        for p in raw.get("profiles") or []:
            if isinstance(p, dict) and re.fullmatch(r"me|[0-9a-f]{12}", str(p.get("id"))):
                self.all.append(self._clean(p))
        if not any(p["id"] == OWNER for p in self.all):
            self.all.insert(0, self._clean({"id": OWNER}))
        pin = raw.get("pin")
        self._pin = pin if isinstance(pin, dict) and pin.get("salt") and pin.get("hash") else None
        active = raw.get("active")
        self.active_id = active if any(p["id"] == active for p in self.all) else OWNER

    @staticmethod
    def _clean(p: dict) -> dict:
        kid = p.get("kid") is True and p["id"] != OWNER
        return {"id": p["id"], "name": str(p.get("name") or "").strip()[:40], "kid": kid,
                "color": p.get("color") if p.get("color") in COLORS else COLORS[0],
                "limits": limits.clean(p.get("limits"), limits.KID if kid else None)}

    def saved(self) -> dict:
        return {"active": self.active_id, "pin": self._pin, "profiles": self.all}

    def _save(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.saved(), indent=1), encoding="utf-8")
        tmp.replace(self.path)

    # ---- looking ----
    def get(self, pid: str) -> dict:
        p = next((p for p in self.all if p["id"] == pid), None)
        if p is None:
            raise ProfileError("That profile doesn't exist anymore")
        return p

    @property
    def active(self) -> dict:
        return self.get(self.active_id)

    @property
    def has_pin(self) -> bool:
        return self._pin is not None

    def folder(self, pid: str) -> Path:
        return self.data_dir if pid == OWNER else self.data_dir / "profiles" / pid

    def public(self) -> dict:
        return {"active": self.active_id, "has_pin": self.has_pin, "profiles": self.all, "colors": COLORS}

    # ---- the PIN ----
    def check_pin(self, pin: str | None) -> None:
        if not self._pin:
            return
        left = self._wait_until - time.monotonic()
        if left > 0:
            raise WrongPin(f"Too many wrong tries. Try again in {int(left) + 1} seconds.")
        if not pin:
            raise WrongPin("This needs the parent PIN")
        if hmac.compare_digest(_hash(str(pin), self._pin["salt"]), self._pin["hash"]):
            self._wrong = 0
            return
        self._wrong += 1
        if self._wrong >= TRIES:
            self._wrong, self._wait_until = 0, time.monotonic() + WAIT
        raise WrongPin("Wrong PIN")

    def set_pin(self, new: str | None, old: str | None) -> None:
        self.check_pin(old)
        if not new:
            if any(p["kid"] for p in self.all):
                raise ProfileError("A kid profile needs the PIN. Delete it or make it a normal profile first.")
            self._pin = None
        else:
            if not PIN.fullmatch(new):
                raise ProfileError("Pick a PIN of 4 to 8 numbers")
            salt = secrets.token_hex(16)
            self._pin = {"salt": salt, "hash": _hash(new, salt)}
        self._save()

    # ---- changing ----
    def switch(self, pid: str, pin: str | None = None) -> dict:
        p = self.get(pid)
        if self.active["kid"] and pid != self.active_id:
            self.check_pin(pin)
        self.active_id = pid
        self._save()
        return p

    def create(self, name: str, color: str | None = None, kid: bool = False) -> dict:
        if len(self.all) >= MAX_PROFILES:
            raise ProfileError(f"{MAX_PROFILES} profiles is the most Pulsar can have")
        if not name.strip():
            raise ProfileError("Give the profile a name")
        if kid and not self.has_pin:
            raise ProfileError("Pick a parent PIN first")
        used = {p["color"] for p in self.all}
        color = color or next((c for c in COLORS if c not in used), COLORS[0])
        p = self._clean({"id": secrets.token_hex(6), "name": name, "color": color, "kid": kid})
        self.all.append(p)
        self._save()
        return p

    def adopt(self, saved: dict, ids: list[str]) -> list[dict]:
        """Profiles from a backup that aren't here. The ones that are here stay as they are, and so does your PIN."""
        known = {p["id"]: p for p in saved.get("profiles") or [] if isinstance(p, dict) and p.get("id") in ids}
        mine = self.get(OWNER)
        if not mine["name"] and OWNER in known:
            self.all[self.all.index(mine)] = self._clean({**known[OWNER], "limits": mine["limits"]})
        new = [self._clean(known.get(i) or {"id": i, "name": "From your backup"}) for i in ids if not any(p["id"] == i for p in self.all)]
        pin = saved.get("pin")
        if not self._pin and any(p["kid"] for p in new) and isinstance(pin, dict) and pin.get("salt") and pin.get("hash"):
            self._pin = pin  # a kid profile without one could just leave
        for p in new:
            p["kid"] = p["kid"] and self.has_pin
        self.all += new
        self._save()
        return new

    def change(self, pid: str, changes: dict) -> dict:
        old = self.get(pid)
        if changes.get("name") is not None and not changes["name"].strip():
            raise ProfileError("Give the profile a name")
        if changes.get("kid") and pid == OWNER:
            raise ProfileError("The first profile runs this Pulsar, so it can't be a kid profile")
        if changes.get("kid") and not self.has_pin:
            raise ProfileError("Pick a parent PIN first")
        new = {**old, **{k: v for k, v in changes.items() if v is not None and k != "limits"}}
        if new["kid"] and not old["kid"]:
            new["limits"] = limits.KID
        if changes.get("limits"):
            new["limits"] = {**new["limits"], **changes["limits"]}
        self.all[self.all.index(old)] = new = self._clean(new)
        self._save()
        return new

    def delete(self, pid: str) -> None:
        p = self.get(pid)
        if pid == OWNER:
            raise ProfileError("The first profile can't be deleted")
        if pid == self.active_id:
            raise ProfileError("Switch to another profile first")
        self.all.remove(p)
        self._save()
        shutil.rmtree(self.folder(pid), ignore_errors=True)
