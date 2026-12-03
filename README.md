# Pulsar

Your own music player. It streams from YouTube Music, plays your local files, and runs as a small
server on your PC, so a browser tab, your phone, and Stella can all control the same queue.

Phase 1: the core. Search, local library, a server-side queue, live sync between devices,
switching which device plays, likes, history, and a voice-assistant API.

## Start it (Windows)

1. Install Python 3.11+ if you don't have it, and Deno for YouTube playback:
   ```
   winget install Python.Python.3.11
   winget install DenoLand.Deno
   ```
2. Double-click `run.bat`. The first run sets up a `.venv`, installs everything, copies
   `pulsar.example.toml` to `pulsar.toml`, and opens the player in your browser.
3. Point `music_dirs` in `pulsar.toml` at your music folders, then hit **Rescan folders** in Library.

macOS/Linux: `./run.sh`. Manual: `pip install -r requirements.txt` then `python -m pulsar --open`.

Keys: <kbd>/</kbd> search, <kbd>Space</kbd> play/pause, <kbd>N</kbd> next, <kbd>P</kbd> previous, <kbd>L</kbd> like.
Media keys and the Windows/phone lock-screen controls work too.

## Use it from your phone

1. In `pulsar.toml` set `host = "0.0.0.0"` and a long random `token`.
2. With Tailscale on both devices, open `http://<pc-tailscale-name>:8765/?token=<token>` on the phone
   once. The token is remembered and removed from the address bar.
3. The phone is now a remote. Tap the speaker button and pick **iPhone (this one)** to move the
   music to the phone mid-song, or pick the PC to send it back.

## Hook up Stella

`examples/stella_music.py` is ready to copy into StellaAI. It has `play`, `play_next`, `queue`,
`pause`, `resume`, `skip`, `previous`, `set_volume` and `now_playing`, plus `TOOLS` (function
schemas for Qwen through Ollama) and `FUNCTIONS` (name to function). Every call returns a sentence
Stella can say out loud, like "Playing Gravity Well by Ashfall."

If Stella asks for music and no Pulsar tab is open, the song is queued and she says so.

## How it works

```
 browser tab ─┐                         ┌─ YouTube Music (ytmusicapi search, yt-dlp streams)
 phone ───────┼── HTTP + live events ── Pulsar server ─┼─ your music folders (mutagen tags)
 Stella ──────┘                         └─ SQLite: library index, likes, history
```

- The **queue lives on the server** (`pulsar/player.py`), not in a tab. Every device gets live
  updates over Server-Sent Events, so they all show the same thing.
- Exactly **one device is the speaker**. The rest are remotes. Switching hands the song over at the
  same second.
- **YouTube audio is proxied** through Pulsar in 4 MB range slices. Stream links are cached until just
  before YouTube expires them, re-resolved automatically on a 403, and the next song in the queue is
  resolved ahead of time so skips start fast.
- **No outside servers** besides YouTube itself. Fonts are bundled, nothing phones home.

### Layout

| Path | What's in it |
| --- | --- |
| `pulsar/player.py` | Queue, transport, speaker selection, event broadcasting |
| `pulsar/sources/youtube.py` | Search, radio, stream resolving and caching |
| `pulsar/sources/local.py` | Folder scanning, tags, cover art |
| `pulsar/routes/api.py` | JSON API and the live event stream |
| `pulsar/routes/stream.py` | Audio delivery (files and the YouTube proxy) |
| `pulsar/db.py` | SQLite storage |
| `pulsar/web/` | The player UI (plain HTML/CSS/JS modules, no build step) |
| `examples/stella_music.py` | Voice assistant tools |
| `tests/` | `python -m pytest` (no internet needed) |

## API cheat sheet

All under `/api`. Send `X-Pulsar-Token` if you set a token, and `X-Pulsar-Client` to say which device is asking.

| Call | Does |
| --- | --- |
| `GET /search?q=&kind=songs\|videos` | Search YouTube Music |
| `GET /radio/{id}` | Songs similar to a YouTube track |
| `GET /library?q=` · `POST /library/rescan` | Local files |
| `GET /likes` · `PUT /likes` (track) · `DELETE /likes/{id}` | Liked songs |
| `GET /recent` | Play history |
| `GET /player` | Full player state |
| `POST /player/play` `{tracks, start}` | Replace the queue and play |
| `POST /player/next-up` · `/player/add` `{tracks}` | Play next / add to the end |
| `POST /player/toggle\|pause\|resume\|next\|previous` | Transport |
| `POST /player/seek\|volume` `{value}` · `/player/repeat` `{mode}` | Position, volume (0 to 1), repeat off/all/one |
| `POST /player/jump\|remove` `{index}` · `/player/move` `{src,dst}` · `/player/shuffle\|clear` | Queue editing |
| `POST /player/output` `{client}` | Choose the speaker device |
| `POST /play-query` `{query, mode, radio}` | "Play X" in one call (for assistants) |
| `GET /now-playing` | What's on, as a sentence |
| `GET /events?client=&name=` | Live updates (Server-Sent Events) |

## When YouTube breaks something

YouTube changes things every few weeks. Almost every fix is:

```
.venv\Scripts\python -m pip install -U "yt-dlp[default]" ytmusicapi
```

If songs fail with a warning about a JavaScript runtime, install Deno (`winget install DenoLand.Deno`)
and restart Pulsar. Node 22+ works as a backup.

## Roadmap

- **Phase 2:** download liked songs to disk (plays even when YouTube is down), playlists, synced
  lyrics from LRCLIB with a local Whisper fallback when no lyrics exist, EQ and effects with Web Audio,
  drag to reorder the queue.
- **Phase 3:** desktop app wrapper (Tauri), Discord status, Last.fm scrobbling, playlist import.
- **Phase 4:** Stella as DJ (vibe playlists from a sentence using the local LLM), library on the NAS.

## Notes

Streaming from YouTube without ads goes against YouTube's terms of service. Pulsar is a personal
tool; keep it that way.

Fonts: Unbounded and Instrument Sans, both under the SIL Open Font License (`pulsar/web/fonts`).
