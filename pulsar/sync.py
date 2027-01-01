"""Keep two Pulsars in sync: your main PC and another PC (a desktop, a laptop).

The other PC pairs once with the main PC's link (Settings > Your phone and other
devices), the same way a phone does. Then every few minutes, and whenever you ask:

  1. it fetches the main PC's library (a "snapshot"),
  2. merges it into its own,
  3. sends its own back so the main PC merges it too.

Only the other PC ever starts a connection, so the main PC never needs to reach it.

What syncs: liked songs, playlists (with their songs), folders and your saved themes.
Deleting something deletes it on the other PC too: each Pulsar remembers what was
deleted and when (the sync_gone table, themes-gone.json), and which likes came back after that
(sync_back), so an undo or a restored backup isn't deleted again. When both sides changed
the same playlist, the newer change wins. Downloads, history and settings stay per PC.
"""
from __future__ import annotations

import asyncio
import json
import logging
import math
import re
import secrets
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import httpx

from . import keep
from .db import Database, _fold
from .models import Track
from .themes import ThemeStore

log = logging.getLogger("pulsar.sync")

VERSION = 1
EVERY = 5 * 60          # seconds between automatic syncs
FORGET_GONE = 180 * 86400  # deletions older than this are forgotten
BIGGEST = 300_000_000   # bytes: many times the biggest library anyone has

ID = re.compile(r"[A-Za-z0-9_-]{1,64}")  # playlists, folders and themes
SONG_ID = re.compile(r"(?:yt|sc|local|pod|plug):[\w:.=%~-]{1,300}", re.ASCII)


class SyncError(Exception):
    pass


def instance_id(data_dir: Path) -> str:
    """A random id for this Pulsar, so it never pairs with itself."""
    p = Path(data_dir) / "instance-id"
    try:
        return p.read_text(encoding="utf-8").strip()
    except OSError:
        iid = secrets.token_hex(8)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(iid, encoding="utf-8")
        return iid


# ---- snapshot ---------------------------------------------------------------------------
def snapshot(db: Database, data_dir: Path) -> dict:
    """Everything that syncs, as plain JSON."""
    with db.conn() as c:
        likes = [{"id": r["id"], "track": json.loads(r["track"]), "liked_at": r["liked_at"]}
                 for r in c.execute("SELECT id, track, liked_at FROM likes")]
        items: dict[str, list] = {}
        for r in c.execute("SELECT playlist_id, track, added_at, added_by FROM playlist_items ORDER BY playlist_id, pos"):
            items.setdefault(r["playlist_id"], []).append(
                {"track": json.loads(r["track"]), "added_at": r["added_at"], "added_by": r["added_by"]})
        playlists = []
        for r in c.execute("SELECT id, name, description, origin, origin_url, created_at, updated_at, image, owner,"
                           " folder_id, collaborative FROM playlists"):
            playlists.append({**dict(r), "items": items.get(r["id"], [])})
        folders = [dict(r) for r in c.execute("SELECT id, name, parent_id, origin, created_at, updated_at FROM folders")]
        gone = [{**dict(r), "sealed": bool(r["sealed"])} for r in c.execute("SELECT kind, id, at, sealed FROM sync_gone")]
        back = [dict(r) for r in c.execute("SELECT kind, id, at FROM sync_back")]
    store = ThemeStore(data_dir)
    gone += [{"kind": "theme", "id": k, "at": v} for k, v in store.gone().items()]
    return {"version": VERSION, "instance": instance_id(data_dir), "likes": likes, "playlists": playlists,
            "folders": folders, "themes": store.all(), "gone": gone, "back": back}


# ---- what the other PC sends, looked through before any of it is used ---------------------
def _text(v, most: int = 1000) -> str | None:
    return v[:most] if isinstance(v, str) and v else None


def _time(v) -> float:
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else 0


def _web(v) -> str | None:
    """A picture or a page: on the web, or a cover of Pulsar's own."""
    return v if isinstance(v, str) and len(v) <= 4000 and v.startswith(("https://", "http://", "/api/")) else None


def _song(t) -> dict | None:
    if not isinstance(t, dict) or not isinstance(t.get("id"), str) or not SONG_ID.fullmatch(t["id"]):
        return None
    t = {**t, **{k: _web(t[k]) for k in ("cover", "url") if k in t}}
    try:
        Track.model_validate(t)
    except ValueError:
        return None
    return t


def _rows(snap: dict, key: str, ids: re.Pattern = ID) -> list[dict]:
    found = snap.get(key)
    return [r for r in found if isinstance(r, dict) and isinstance(r.get("id"), str) and ids.fullmatch(r["id"])] if isinstance(found, list) else []


def checked(snap: dict) -> dict:
    """The snapshot with only what really is a song, playlist, folder or theme. Anything else in it is left out."""
    folders = [{"id": f["id"], "name": _text(f.get("name")), "parent_id": f.get("parent_id") if isinstance(f.get("parent_id"), str) else None, "origin": _text(f.get("origin"), 40),
                "created_at": _time(f.get("created_at")), "updated_at": _time(f.get("updated_at")) or None} for f in _rows(snap, "folders")]
    playlists = []
    for p in _rows(snap, "playlists"):
        items = [{"track": t, "added_at": _time(i.get("added_at")), "added_by": _text(i.get("added_by"), 200)}
                 for i in (p.get("items") if isinstance(p.get("items"), list) else []) if isinstance(i, dict) and (t := _song(i.get("track")))]
        playlists.append({"id": p["id"], "name": _text(p.get("name")), "description": _text(p.get("description"), 20_000), "origin": _text(p.get("origin"), 40),
                          "origin_url": _web(p.get("origin_url")), "image": _web(p.get("image")), "owner": _text(p.get("owner")), "folder_id": _text(p.get("folder_id")),
                          "collaborative": bool(p.get("collaborative")), "created_at": _time(p.get("created_at")), "updated_at": _time(p.get("updated_at")), "items": items})
    gone = []
    for g in _rows(snap, "gone", re.compile(f"{ID.pattern}|{SONG_ID.pattern}", re.ASCII)):
        if g.get("kind") in ("like", "playlist", "folder", "theme") and (ID, SONG_ID)[g["kind"] == "like"].fullmatch(g["id"]) and _time(g.get("at")):
            gone.append({"kind": g["kind"], "id": g["id"], "at": float(g["at"]), "sealed": g["kind"] == "playlist" and g.get("sealed") is True})
    back = [{"id": b["id"], "at": float(b["at"])} for b in _rows(snap, "back", SONG_ID) if b.get("kind") == "like" and _time(b.get("at"))]
    return {"likes": [{"id": t["id"], "track": t, "liked_at": _time(k.get("liked_at"))} for k in _rows(snap, "likes", SONG_ID) if (t := _song(k.get("track")))],
            "playlists": playlists, "folders": folders, "themes": [{**t, "updated": _time(t.get("updated"))} for t in _rows(snap, "themes")], "gone": gone, "back": back}


# ---- merge ------------------------------------------------------------------------------
@dataclass
class Changes:
    likes: int = 0
    unlikes: int = 0
    playlists: int = 0
    playlists_removed: int = 0
    folders: int = 0
    themes: int = 0

    def any(self) -> bool:
        return any(asdict(self).values())


def _folder_time(f: dict) -> float:
    return f.get("updated_at") or f.get("created_at") or 0


def merge(db: Database, data_dir: Path, snap: dict) -> Changes:
    """Bring another Pulsar's snapshot into this one. Safe to run again and again."""
    if not isinstance(snap, dict) or snap.get("version") != VERSION:
        raise SyncError("The other Pulsar is a different version. Update both PCs, then sync again.")
    if snap.get("instance") == instance_id(data_dir):
        raise SyncError("That link is this PC's own Pulsar. Use the link from your main PC.")
    snap = checked(snap)
    ch = Changes()
    now = time.time()
    gone_remote: dict[tuple[str, str], float] = {(g["kind"], g["id"]): g["at"] for g in snap["gone"]}
    sealed = {g["id"] for g in snap["gone"] if g["sealed"]}  # in a time capsule there: not in the trash here, that would be a way to peek

    with db.conn() as c:
        gone_here = {(r["kind"], r["id"]): r["at"] for r in c.execute("SELECT kind, id, at FROM sync_gone")}

        def mark_gone(kind: str, iid: str, at: float) -> None:
            if gone_here.get((kind, iid), 0) < at:
                c.execute("INSERT OR REPLACE INTO sync_gone (kind, id, at, sealed) VALUES (?, ?, ?, ?)", (kind, iid, at, int(kind == "playlist" and iid in sealed)))
                gone_here[(kind, iid)] = at

        # likes that came back after they were deleted, here or there: the older deletion is forgotten on both
        back = {r["id"]: r["at"] for r in c.execute("SELECT id, at FROM sync_back WHERE kind = 'like'")}
        for b in snap["back"]:
            if back.get(b["id"], 0) < b["at"]:
                back[b["id"]] = b["at"]
                c.execute("INSERT OR REPLACE INTO sync_back (kind, id, at) VALUES ('like', ?, ?)", (b["id"], b["at"]))
        for tid, at in back.items():
            if gone_here.get(("like", tid), at + 1) <= at:
                c.execute("DELETE FROM sync_gone WHERE kind = 'like' AND id = ?", (tid,))
                del gone_here[("like", tid)]
            if gone_remote.get(("like", tid), at + 1) <= at:
                del gone_remote[("like", tid)]

        # folders first, so playlists can go in them
        local_folders = {r["id"]: dict(r) for r in c.execute("SELECT * FROM folders")}
        for f in snap["folders"]:
            fid = f["id"]
            if gone_here.get(("folder", fid), 0) >= _folder_time(f):
                continue
            mine = local_folders.get(fid)
            if mine is None:
                c.execute("INSERT INTO folders (id, name, parent_id, origin, created_at, updated_at) VALUES (?, ?, NULL, ?, ?, ?)",
                          (fid, f.get("name") or "Folder", f.get("origin") or "pulsar", f.get("created_at") or now, f.get("updated_at")))
                local_folders[fid] = {**f, "parent_id": None}
                ch.folders += 1
            elif _folder_time(f) > _folder_time(mine) and (f.get("name") != mine["name"] or f.get("parent_id") != mine["parent_id"]):
                c.execute("UPDATE folders SET name = ?, updated_at = ? WHERE id = ?", (f.get("name") or mine["name"], f.get("updated_at"), fid))
                ch.folders += 1
        for f in snap["folders"]:  # parents, once every folder exists
            fid, parent = f.get("id"), f.get("parent_id")
            mine = local_folders.get(fid)
            if mine and _folder_time(f) >= _folder_time(mine) and parent != mine.get("parent_id"):
                if parent is None or (parent in local_folders and not _loops(local_folders, fid, parent)):
                    c.execute("UPDATE folders SET parent_id = ? WHERE id = ?", (parent, fid))
                    mine["parent_id"] = parent

        # liked songs
        liked_here = {r["id"]: r["liked_at"] for r in c.execute("SELECT id, liked_at FROM likes")}
        # A file you moved there has another id there now (relink.py). Here it's still where it was: keep this one.
        files = {r[0] for r in c.execute("SELECT id FROM local_tracks")}
        named = lambda t: (_fold(t.get("title") or ""), _fold((t.get("artists") or [""])[0]))  # noqa: E731
        moved = {named(lk["track"]) for lk in snap["likes"] if lk["id"].startswith("local:") and lk["id"] not in files}
        stays = {r["id"]: named(json.loads(r["track"])) for r in c.execute("SELECT id, track FROM likes WHERE id LIKE 'local:%'") if r["id"] in files}
        stays = {i: n for i, n in stays.items() if ("like", i) in gone_remote and n in moved}
        for lk in snap["likes"]:
            tid = lk["id"]
            if tid.startswith("local:") and tid not in files and named(lk["track"]) in stays.values():
                continue
            if tid in liked_here or gone_here.get(("like", tid), 0) >= lk["liked_at"]:
                continue
            c.execute("INSERT INTO likes (id, track, liked_at) VALUES (?, ?, ?)",
                      (tid, json.dumps(lk["track"]), lk.get("liked_at") or now))
            liked_here[tid] = lk.get("liked_at") or now
            ch.likes += 1

        # playlists
        local_pl = {r["id"]: dict(r) for r in c.execute("SELECT id, updated_at, origin_url FROM playlists")}
        by_url = {p["origin_url"]: pid for pid, p in local_pl.items() if p["origin_url"]}
        for p in snap["playlists"]:
            pid = p["id"]
            if gone_here.get(("playlist", pid), 0) >= p["updated_at"]:
                continue
            # The same import or Spotify mirror made separately on each PC: keep this PC's.
            if p.get("origin_url") and by_url.get(p["origin_url"], pid) != pid:
                continue
            mine = local_pl.get(pid)
            if mine and mine["updated_at"] >= p["updated_at"]:
                continue
            folder = p.get("folder_id") if p.get("folder_id") in local_folders else None
            if mine:
                keep.remember(c, pid)
            fields = (p.get("name") or "Playlist", p.get("description") or "", p.get("origin") or "pulsar", p.get("origin_url"),
                      p.get("image"), p.get("owner"), folder, int(bool(p.get("collaborative"))), p.get("updated_at") or now)
            if mine:
                c.execute("UPDATE playlists SET name = ?, description = ?, origin = ?, origin_url = ?, image = ?, owner = ?,"
                          " folder_id = ?, collaborative = ?, updated_at = ? WHERE id = ?", (*fields, pid))
            else:
                c.execute("INSERT INTO playlists (name, description, origin, origin_url, image, owner, folder_id, collaborative,"
                          " updated_at, id, created_at, songs_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                          (*fields, pid, p.get("created_at") or now, p.get("updated_at") or now))
            c.execute("DELETE FROM playlist_items WHERE playlist_id = ?", (pid,))
            c.executemany(
                "INSERT INTO playlist_items (playlist_id, pos, track_id, track, added_at, added_by) VALUES (?, ?, ?, ?, ?, ?)",
                [(pid, i, it["track"]["id"], json.dumps(it["track"]), it["added_at"] or now, it["added_by"]) for i, it in enumerate(p["items"])])
            ch.playlists += 1

        # what the other Pulsar deleted
        for (kind, iid), at in gone_remote.items():
            if kind == "like" and iid in stays:
                continue
            if kind == "like" and iid in liked_here and liked_here[iid] <= at:
                c.execute("DELETE FROM likes WHERE id = ?", (iid,))
                ch.unlikes += 1
            elif kind == "playlist":
                r = c.execute("SELECT updated_at FROM playlists WHERE id = ?", (iid,)).fetchone()
                if r and r["updated_at"] <= at:
                    if iid not in sealed:
                        keep.bin_playlist(c, iid)
                    c.execute("DELETE FROM library_meta WHERE item = ?", (f"playlist:{iid}",))
                    c.execute("DELETE FROM playlists WHERE id = ?", (iid,))
                    ch.playlists_removed += 1
            elif kind == "folder" and iid in local_folders and _folder_time(local_folders[iid]) <= at:
                parent = local_folders[iid].get("parent_id")
                c.execute("UPDATE playlists SET folder_id = ? WHERE folder_id = ?", (parent, iid))
                c.execute("UPDATE folders SET parent_id = ? WHERE parent_id = ?", (parent, iid))
                c.execute("DELETE FROM library_meta WHERE item = ?", (f"folder:{iid}",))
                c.execute("DELETE FROM folders WHERE id = ?", (iid,))
                local_folders.pop(iid)
                ch.folders += 1
            if kind != "theme":
                mark_gone(kind, iid, at)
        for table in ("sync_gone", "sync_back"):
            c.execute(f"DELETE FROM {table} WHERE at < ?", (now - FORGET_GONE,))
    db._liked_cache = None

    ch.themes = ThemeStore(data_dir).merge(snap["themes"],
                                           {iid: at for (kind, iid), at in gone_remote.items() if kind == "theme"})
    return ch


def _loops(folders: dict, fid: str, parent: str) -> bool:
    """Would putting folder fid inside parent make a loop?"""
    seen = set()
    while parent and parent not in seen:
        if parent == fid:
            return True
        seen.add(parent)
        parent = (folders.get(parent) or {}).get("parent_id")
    return False


# ---- the main PC this one syncs with ------------------------------------------------------
def parse_link(text: str) -> tuple[str, str | None]:
    """The main PC's link ('http://192.168.1.5:8765/?token=...#/home') or just its address
    ('192.168.1.5' or '192.168.1.5:8765') -> (base url, token or None)."""
    text = (text or "").strip()
    if not text:
        raise SyncError("Paste the main PC's link first.")
    if not re.match(r"https?://", text, re.I):
        text = "http://" + text
    u = urlparse(text)
    if not u.hostname or u.scheme not in ("http", "https"):
        raise SyncError("That doesn't look like a Pulsar link.")
    port = u.port or (8765 if u.scheme == "http" else 443)
    host = f"[{u.hostname}]" if ":" in u.hostname else u.hostname
    token = (parse_qs(u.query).get("token") or [None])[0]
    return f"{u.scheme}://{host}:{port}", token


@dataclass
class Peer:
    url: str = ""
    token: str = ""
    remote: bool = False          # the desktop app opens the main PC's Pulsar instead of its own
    last_sync: float | None = None
    last_error: str | None = None
    last_changes: dict = field(default_factory=dict)

    @property
    def paired(self) -> bool:
        return bool(self.url and self.token)

    def open_url(self, back: str | None = None) -> str:
        """The main PC's Pulsar, signed in. back: this PC's own Pulsar, for the way back."""
        extra = f"&back={back}" if back else ""
        return f"{self.url}/?token={self.token}&device=Desktop{extra}#/home"


class PeerStore:
    def __init__(self, data_dir: Path):
        self.path = Path(data_dir) / "sync.json"

    def load(self) -> Peer:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return Peer(**{k: v for k, v in data.items() if k in Peer.__dataclass_fields__})
        except (OSError, ValueError, TypeError):
            return Peer()

    def save(self, peer: Peer) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(peer), indent=1), encoding="utf-8")
        tmp.replace(self.path)

    def forget(self) -> None:
        try:
            self.path.unlink()
        except FileNotFoundError:
            pass


class Syncer:
    """Runs on the PC that paired (not on the main PC)."""

    def __init__(self, db: Database, data_dir: Path, client_factory=None, on_change=None):
        self.db = db
        self.data_dir = Path(data_dir)
        self.store = PeerStore(data_dir)
        self._client = client_factory or (lambda: httpx.AsyncClient(timeout=httpx.Timeout(15.0, read=120.0)))
        self._lock = asyncio.Lock()
        self.on_change = on_change
        self.running = False

    @property
    def peer(self) -> Peer:
        return self.store.load()

    async def pair(self, link: str, code: str | None = None) -> Peer:
        url, token = parse_link(link)
        async with self._client() as http:
            if not token:
                if not code:
                    raise SyncError("Paste the whole link from the main PC (it has ?token= in it), or type its 6-digit code too.")
                try:
                    r = await http.post(f"{url}/api/pair", json={"code": re.sub(r"\D", "", code)})
                except httpx.HTTPError as e:
                    raise SyncError(_unreachable(url)) from e
                if r.status_code != 200:
                    raise SyncError(_detail(r) or "The main PC didn't take that code.")
                token = r.json()["token"]
            info = await self._get(http, url, token, "/api/info")
            if info.get("name") != "Pulsar":
                raise SyncError("That address isn't a Pulsar.")
        peer = Peer(url=url, token=token)
        self.store.save(peer)
        return peer

    def unpair(self) -> None:
        self.store.forget()

    def set_remote(self, on: bool) -> Peer:
        peer = self.peer
        if not peer.paired:
            raise SyncError("Pair with your main PC first.")
        peer.remote = on
        self.store.save(peer)
        return peer

    async def _get(self, http, url: str, token: str, path: str) -> dict:
        try:
            r = await http.get(f"{url}{path}", headers={"x-pulsar-token": token})
        except httpx.HTTPError as e:
            raise SyncError(_unreachable(url)) from e
        if r.status_code == 401:
            raise SyncError("The main PC signed this PC out (new link). Pair again with its new link.")
        if r.status_code == 404 and path.startswith("/api/sync"):
            raise SyncError("Update Pulsar on the main PC first: its version can't sync yet.")
        if r.status_code != 200:
            raise SyncError(_detail(r) or f"The main PC answered {r.status_code}.")
        return r.json()

    async def sync_now(self) -> Peer:
        peer = self.peer
        if not peer.paired:
            raise SyncError("This PC isn't paired with a main PC.")
        async with self._lock:
            self.running = True
            try:
                async with self._client() as http:
                    theirs = await self._get(http, peer.url, peer.token, "/api/sync/snapshot")
                    got = await asyncio.to_thread(merge, self.db, self.data_dir, theirs)
                    mine = await asyncio.to_thread(snapshot, self.db, self.data_dir)
                    try:
                        r = await http.post(f"{peer.url}/api/sync/merge", json=mine, headers={"x-pulsar-token": peer.token})
                    except httpx.HTTPError as e:
                        raise SyncError(_unreachable(peer.url)) from e
                    if r.status_code != 200:
                        raise SyncError(_detail(r) or f"The main PC answered {r.status_code}.")
                peer = self.peer  # may have changed while syncing (remote switch)
                peer.last_sync, peer.last_error = time.time(), None
                peer.last_changes = {"here": asdict(got), "there": r.json().get("changes", {})}
                self.store.save(peer)
                if got.any() and self.on_change:
                    self.on_change()
                return peer
            except SyncError as e:
                peer = self.peer
                peer.last_error = str(e)
                if peer.paired:
                    self.store.save(peer)
                raise
            finally:
                self.running = False

    async def background(self) -> None:
        await asyncio.sleep(20)  # let Pulsar finish starting
        while True:
            if self.peer.paired:
                try:
                    await self.sync_now()
                except SyncError as e:
                    log.info("Sync skipped: %s", e)
                except Exception:
                    log.exception("Sync failed")
            await asyncio.sleep(EVERY)


def _unreachable(url: str) -> str:
    return (f"Couldn't reach the main PC at {url}. It has to be on, with Pulsar open and "
            "'Use Pulsar on other devices' turned on, on the same Wi-Fi or Tailscale.")


def _detail(r: httpx.Response) -> str | None:
    try:
        return r.json().get("detail")
    except ValueError:
        return None
