# Pulsar

One music app instead of five. Pulsar plays YouTube Music, YouTube videos (the Musi way) and
SoundCloud, imports your Spotify library, plays your own music files, and saves anything for offline.
It runs as a Windows app, as an app on your phone's home screen, and Stella can control it by voice.
All of them share one queue, and you can move the music between devices mid-song.

## Install on Windows

1. Install Python 3.11 or newer once: `winget install Python.Python.3.11`
2. Double-click **`build.bat`**. It takes a few minutes the first time, then puts **Pulsar** on your
   Start menu and desktop.
3. Open Pulsar. In **Settings**, add your music folders.

Everything Pulsar needs comes inside the app, including Deno (unlocks YouTube streams) and ffmpeg
(turns SoundCloud streams into playable files), so there's nothing else to install. The app is
about 250 MB because of those two helpers.

Your settings, library and downloads live in `%APPDATA%\Pulsar`, so rebuilding or updating never
touches them.

Other ways to run it:
- `run-app.bat` runs the desktop app straight from the source code (handy while changing things).
- `run.bat` runs Pulsar in your browser instead of its own window.
- macOS/Linux: `./run.sh`, or `pip install -r requirements-desktop.txt` then `python -m pulsar.desktop`.

## Put it on your phone

1. In Pulsar's **Settings**, turn on **Use Pulsar on other devices**, then restart Pulsar.
2. Scan the QR code with your phone's camera. It works over home Wi-Fi, or anywhere with Tailscale
   on both devices.
3. On iPhone: **Share**, then **Add to Home Screen**. Pulsar now opens full-screen with its own icon.

The phone can be a remote (music plays on the PC) or the speaker: tap the speaker button in the
player bar and pick a device. **Sign out other devices** in Settings makes a new code if a phone gets
lost. Settings can only be changed on the PC itself.

## What it does

| Instead of | In Pulsar |
| --- | --- |
| Spotify | Spotify-style Home, Your Library, playlists, Liked Songs, artist and album pages. Import public Spotify playlists by link, or your whole library (every liked song and private playlist) from Spotify's data download. |
| YouTube Music | Search songs, Home recommendations, artist/album pages, song radio |
| Musi / YouTube | Search all of YouTube, paste any video or playlist link, save YouTube playlists to your library |
| SoundCloud | Search SoundCloud, paste track or set links |
| A local player | Plays your MP3, FLAC, M4A, OGG, Opus and WAV files with their cover art |
| Offline mode | Download any song, album or playlist. Downloads play with no internet. |

**Importing your whole Spotify library.** Spotify's API now needs a Premium developer account and
only allows five users per app, so Pulsar doesn't log in to Spotify. Instead: request **Account data**
at spotify.com/account/privacy, wait for the email (usually a few days), and drop the zip on the
**Import** page. Pulsar matches each song to YouTube Music in the background and shows anything it
couldn't find. CSV exports from Exportify or TuneMyMusic work too.

Keys: <kbd>/</kbd> search, <kbd>Space</kbd> play/pause, <kbd>N</kbd> next, <kbd>P</kbd> previous,
<kbd>L</kbd> like. Right-click any song for its menu. Drag songs to reorder playlists and the queue.
Media keys and the Windows and lock-screen controls work. Closing the window keeps the music playing
in the tray.

## Hook up Stella

`examples/stella_music.py` is ready to copy into StellaAI. It has `play`, `play_next`, `queue`,
`pause`, `resume`, `skip`, `previous`, `set_volume` and `now_playing`, plus `TOOLS` (function schemas
for Qwen through Ollama). Every call returns a sentence Stella can say out loud.

## How it works

```
 desktop window ─┐                          ┌─ YouTube Music / YouTube (ytmusicapi, yt-dlp + Deno)
 phone app ──────┼── HTTP + live events ── Pulsar ─┼─ SoundCloud (yt-dlp + ffmpeg, cached to disk)
 Stella ─────────┘                          ├─ your music folders
                                            └─ SQLite: library, playlists, likes, downloads, history
```

- **The queue lives in Pulsar, not in a window.** Every device gets live updates and shows the same
  thing. One device is the speaker; the rest are remotes.
- **YouTube audio is proxied** in 4 MB slices. Stream links are cached until just before they expire,
  refreshed automatically when YouTube rejects one, and the next song is resolved ahead of time.
- **SoundCloud** only serves HLS streams now, so songs are fetched whole (a second or two) and
  cached. Up to 1 GB of that cache is kept; your Downloads are never removed.
- **Nothing phones home.** Fonts and icons are bundled. The only outside servers are the music
  services themselves.

| Path | What's in it |
| --- | --- |
| `pulsar/player.py` | Queue, transport, speaker selection, live events |
| `pulsar/sources/` | YouTube, SoundCloud, local files, and the bundled helper lookup |
| `pulsar/cache.py` | Downloads and the SoundCloud cache |
| `pulsar/importers.py` | Spotify links, Spotify data export, CSV, and song matching |
| `pulsar/routes/` | The API (player, library, settings, streaming) |
| `pulsar/web/` | The app UI (plain HTML/CSS/JS modules, no build step) |
| `pulsar/desktop.py` | The desktop window and tray icon |
| `pulsar.spec`, `build.bat` | Packaging into Pulsar.exe |
| `tests/` | `python -m pytest` (no internet needed) |

## When YouTube breaks something

YouTube changes things every few weeks. Almost every fix is updating yt-dlp and rebuilding:

```
.build-venv\Scripts\python -m pip install -U "yt-dlp[default]" ytmusicapi
build.bat
```

## Notes

Streaming from YouTube and SoundCloud without ads goes against their terms of service. Pulsar is a
personal tool; keep it that way.

Fonts: Unbounded and Instrument Sans, both under the SIL Open Font License (`pulsar/web/fonts`).
