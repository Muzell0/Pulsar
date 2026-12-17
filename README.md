# Pulsar

One music app instead of five. Pulsar plays YouTube Music, YouTube videos (the Musi way) and
SoundCloud, imports your Spotify library, plays your own music files, and saves anything for offline.
It runs as a Windows app, as an app on your phone's home screen, and Stella can control it by voice.
All of them share one queue, and you can move the music between devices mid-song.

## Install on Windows

1. Download **`install.bat`** from this repo (or use the copy in any Pulsar zip) and double-click it.
   It installs Git and Python if you don't have them, downloads Pulsar from GitHub into
   `%LOCALAPPDATA%\Pulsar\app`, sets everything up, and puts **Pulsar** on your Start menu and desktop.
   The first time, a GitHub sign-in window may pop up because the repo is private. Sign in once.
2. Open Pulsar. In **Settings**, add your music folders.

**Updates:** Pulsar checks GitHub on its own every few hours. When there's an update, Settings shows
what's new and an **Update and restart** button (Updates is the first thing in Settings). The round arrow at the top right does the same in two clicks: it lights up when an update is waiting, and clicking it any other time checks for one. **Settings > Version history** lists what every update changed. It pulls the new code with git, installs any new
packages, and restarts itself. Or switch on **Install updates automatically when I quit Pulsar**.
No downloading files by hand.

Everything Pulsar needs is installed with it, including Deno (unlocks YouTube streams), ffmpeg
(converts SoundCloud streams) and Whisper (writes lyrics). Your settings (`pulsar.toml`) and your
library, downloads and Spotify login (`data\`) sit in the app folder, `%LOCALAPPDATA%\Pulsar\app`.
Git is told to ignore them, so updates never touch them. Settings shows the exact paths at the bottom.

Other ways to run it:
- `run-app.bat` runs the desktop app from a folder you're editing (handy for trying changes).
- `run.bat` runs Pulsar in your browser instead of its own window.
- `build.bat` makes a standalone `Pulsar.exe` with no Python needed. That copy can't update itself,
  so install.bat is the better choice for your own PCs.
- macOS/Linux: `./run.sh`, or `pip install -r requirements-desktop.txt` then `python -m pulsar.desktop`.

## Put it on your phone

1. In Pulsar's **Settings**, turn on **Use Pulsar on other devices**, then restart Pulsar.
2. Scan the QR code with your phone's camera. It works over home Wi-Fi, or anywhere with Tailscale
   on both devices.
3. On iPhone: **Share**, then **Add to Home Screen**. Pulsar now opens full-screen with its own icon.
   If any device asks for a code, type the 6-digit code shown under the QR code in Settings (it works
   once and lasts 10 minutes).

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
| Lyrics | Synced lyrics that follow the song (tap a line to jump there). When no lyrics exist, Whisper listens on your PC and writes them. |

**Connect Spotify (keeps your library in sync).** With Spotify Premium, make your own free app at
developer.spotify.com/dashboard (Redirect URI `http://127.0.0.1:8765/api/spotify/callback`, tick Web
API), paste its Client ID into Settings, and click Connect Spotify. Pulsar copies your Liked Songs and
every playlist, then checks every 30 minutes: new likes, added or removed songs, renamed, new or
removed playlists all carry over. Synced playlists say "From Spotify" and change only in Spotify; make
a copy to edit one in Pulsar. Likes you add in Pulsar are never touched. Covers, descriptions, date
added and (on collaborative playlists) who added each song come over too. Playlists you saved from
other people wait in one **Saved playlists** group and load their songs the first time you open one.
Spotify's Web API has no folders, so if the Spotify desktop app is installed on the same PC, Pulsar
reads your folder tree from its cache (read only) and mirrors it. Disconnecting keeps everything as
normal playlists.

**Play through Spotify.** Settings > Spotify has a switch that plays songs from your Spotify library
in the Spotify app itself (real Spotify audio) with Pulsar as the remote: Pulsar's queue, controls and
phone remote all still work, and songs from elsewhere still play in Pulsar. The Spotify app has to be
open; if it isn't, the song plays in Pulsar as before. Turning it on the first time asks you to
reconnect Spotify once so Pulsar may control playback.

**Music videos.** If a song has a music video on YouTube, it plays muted over the cover in Now playing
and follows the song. The Video button on the cover switches back to the cover.

**Gapless and crossfade.** While a song plays, the next one loads quietly, so it starts the moment
the first one ends, with no gap. **Settings > Playback > Crossfade songs** fades each song into the
next instead (1 to 12 seconds). It's one setting for every device and works on whichever one is
playing, except iPhones and iPads (Safari can't change volume) and songs playing in the Spotify app.

**Even out volume.** YouTube, SoundCloud and your own files are all mixed at different volumes.
Pulsar measures each song once (ffmpeg's loudness meter, a second or two in the background for the
song playing and the next ones) and turns it up or down so they all land on the same level, like
Spotify's Normalize volume. **Settings > Playback > Even out volume** picks Quiet, Normal (the
default) or Loud, or Off. Songs are only turned up as far as they can go without crackling. It's one
setting for every device and works on whichever one plays, except iPhones and iPads (Safari can't
change the volume of music in a web app).

**Equalizer.** **Settings > Equalizer** has 10 bands from 31 Hz to 16 kHz and presets (Bass boost,
Less bass, Treble boost, Vocals, Pop, Rock, Hip-hop, Electronic, Acoustic, Late night, Small
speakers), or drag the sliders for your own. Each device keeps its own, like the theme, so the PC
speakers and your earbuds can sound different. It changes the music while that device is the
speaker (not on iPhones and iPads). Boosting a band turns everything down a little first, so it
never crackles.

**Follow artists.** Press **Follow** on an artist's page. Pulsar notes what they've already put out,
then looks every few hours for new albums and singles. A new one shows up under the bell at the top
(**What's new**, on Home on a phone), on a **New from artists you follow** shelf on Home, and as a
message on every open device. Artists you follow are in Your Library too, with an **Artists**
filter; pin them, or unfollow from the right-click menu. YouTube Music only says the year a release
came out, so "new" means it showed up since you followed.

**Alarm.** **Settings > Alarm** wakes you up to Liked Songs or any playlist, shuffled, on the days you
pick. It starts quiet and gets louder over a few minutes, up to the volume you set. **Try it now**
plays it right away. Your PC has to be on with Pulsar open (closing the window keeps it in the tray).
Any device can set it, so you can set it from bed.

**Little things.** Playing something new over a queue you'd built up shows **Undo**, which brings
the old queue back at the same spot. Mixes, podcasts and DJ sets over 20 minutes pick up where you
left off. A song's menu has **Keep out of radio** for that song or everything by an artist; Settings
lists them so you can take them back.

**Colors and keys.** Playlist and album pages, the phone player, the mini player and lyrics take on
the color of the cover. Keyboard: Space plays or pauses, Ctrl+Right/Left skips, Shift+Right/Left jumps
5 seconds, Ctrl+Up/Down changes the volume, and / or Ctrl+K jumps to search (the full list is at the
bottom of Settings).

**Shuffle, sleep timer and Undo.** The shuffle button is a switch. On: the songs after the one
playing come in a random order. Off: the queue goes back to its original order and carries on from
the song that's playing. It stays on until you turn it off (even after a restart), and every device
shows the same. The moon button (next to Lyrics on a PC, in the full player on a phone) stops the
music after 5 minutes to an hour and a half, or when the song ends; the last 10 seconds fade out.
Taking a song out of the queue or a playlist, unliking a song, or clearing the queue shows an
**Undo** button for a few seconds. **Save** at the top of the queue turns the whole queue, in the order it plays, into a new
playlist in Your Library (a song that's in the queue twice is saved once).

**Find and sort inside a list.** Liked Songs, playlists, Downloads and Local files have a **Find in
this list** box (case and accents don't matter, every word has to match) and a **Sort** button: the
list's own order, Title, Artist, Album, Date added or Duration. Pick the same sort again to reverse
it. Each page remembers its sort, and Play and Shuffle follow what you see. While a playlist is
sorted or filtered, dragging to reorder is off.

**Your stats.** **Your stats** (next to Recently played on Home, and at the top of Your Library)
shows how much you listened in the last 4 weeks, 6 months or all time, with your top artists and top
songs. Play or shuffle your top songs from there. It counts every play on any device; minutes count
each play as the whole song.

**Search finds your songs first.** Songs you already have (liked, downloaded, your own files and
your playlists) show above the YouTube Music results, with a tag saying where each one lives. That
part works with no internet.

**Your Library.** Pin anything to the top and drag pins (or use Move pin up/down) to order them, make
folders (folders inside folders work, including your own subfolders inside folders that came from
Spotify; inside a folder its subfolders open and close in place, and Settings > Appearance picks whether
they start open, closed, or how you left them), drag playlists
onto a folder or use **Move to folder** from the right-click menu (press and hold on a phone), filter
like Spotify mobile (Playlists, with By you, Saved and Downloaded inside it; Folders; Downloaded; the X
clears it), sort by Recents, Recently added, Alphabetical, Creator or Spotify's custom order (each filter
remembers its own), and switch between list, compact and grid views.

**Importing without connecting.** Spotify's API now needs a Premium developer account and
only allows five users per app, so Pulsar doesn't log in to Spotify. Instead: request **Account data**
at spotify.com/account/privacy, wait for the email (usually a few days), and drop the zip on the
**Import** page. Pulsar matches each song to YouTube Music in the background and shows anything it
couldn't find. CSV exports from Exportify or TuneMyMusic work too.

**Looks.** The layout follows Spotify's: a top bar with back/forward, Home and the search box; Your
Library on the left with filter chips; the page in the middle; a Now playing view on the right you can
hide; and the player bar. Point at a shelf on Home or an artist page and arrows at its sides scroll it
a screenful at a time. On phones it's tabs with a floating mini player you tap to open the full
player. Drag the gaps between the three panels to resize them (drag Your Library all the way in for
icons only, double-click a gap to reset). **Settings > Appearance** switches themes per device (Spotify, Pulsar, Midnight) and the accent
color, so your phone and PC can look different.

Keys: <kbd>/</kbd> search, <kbd>Space</kbd> play/pause, <kbd>N</kbd> next, <kbd>P</kbd> previous,
<kbd>L</kbd> like. Right-click any song for its menu. Drag songs to reorder playlists and the queue.
On a phone, swipe a song right to add it to the queue, or left to play it next.
Media keys and the Windows and lock-screen controls work. Closing the window keeps the music playing
in the tray.

## Hook up Stella

`examples/stella_music.py` is ready to copy into StellaAI. It has `play`, `play_next`, `queue`,
`pause`, `resume`, `skip`, `previous`, `set_volume`, `shuffle`, `sleep_timer`, `now_playing`,
`new_releases` and `set_alarm`, plus `TOOLS` (function schemas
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
| `pulsar/spotify.py` | Connect Spotify: login, and the 30-minute sync of likes and playlists |
| `pulsar/spotify_folders.py` | Reads your playlist folders from the Spotify desktop app's cache |
| `pulsar/lyrics.py`, `pulsar/whisper.py` | LRCLIB lookups and Whisper-made lyrics |
| `pulsar/loudness.py` | Measures how loud each song is, for Even out volume (`web/js/loudness.js` and `eq.js` do the turning up and down) |
| `pulsar/releases.py` | Followed artists and the check for their new releases |
| `pulsar/alarm.py` | The alarm clock |
| `pulsar/signin.py` | Pulsar's own YouTube sign-in (the Sign in here window and cookies files) |
| `pulsar/updater.py`, `install.bat` | Install and one-click updates through git |
| `pulsar/routes/` | The API (player, library, settings, streaming) |
| `pulsar/web/` | The app UI (plain HTML/CSS/JS modules, no build step) |
| `pulsar/desktop.py` | The desktop window and tray icon |
| `pulsar.spec`, `build.bat` | Packaging into Pulsar.exe |
| `tests/` | `pip install -r requirements-test.txt`, then `python -m pytest` (no internet needed). Screenshot tests: see below |

## Screenshot tests

`tests/test_visual.py` opens Pulsar in a hidden Chromium (Playwright) with fake YouTube and SoundCloud
and two made-up songs, and compares Home, Local files, Search and Settings with saved pictures in
`tests/visual_baselines/`. A look change you didn't mean fails the test, with a diff picture in
`tests/.tmp/visual/`.

```powershell
pip install -r requirements-test.txt
python -m playwright install chromium     # once
python -m pytest tests/test_visual.py
```

The first run on a new PC saves that PC's pictures (`-win32` on Windows) and fails once; run it again.
After a look change you meant, save new pictures with `$env:PULSAR_UPDATE_SNAPSHOTS=1` and run again
(then `Remove-Item Env:PULSAR_UPDATE_SNAPSHOTS`), and commit them. Without Playwright or its Chromium
these tests are skipped, so `python -m pytest` still works as before.

## Lyrics

Lyrics come from [LRCLIB](https://lrclib.net), a free open lyrics database with timestamps. When it
has nothing for a song, the lyrics view offers **Make lyrics with Whisper**: Whisper listens to the
song on your PC (graphics card if possible, otherwise the processor) and writes timed lines in about a
minute. Pick Fast, Balanced or Most accurate in Settings; the model downloads once the first time.
Wrong lyrics? The lyrics menu can throw them away and have Whisper redo them.

## When YouTube breaks something

YouTube changes things every few weeks. Most fixes are a newer yt-dlp, which arrives as a normal
Pulsar update. If you need it before then, from the app folder:

```
.venv\Scripts\python -m pip install -U "yt-dlp[default]" ytmusicapi
```

**"Sign in to confirm you're not a bot".** YouTube sometimes flags a home connection and stops
giving out audio until you're signed in. Pulsar then stops instead of skipping through your whole
queue. Fix it in **Settings > YouTube sign-in**, which is optional and has three ways in:

- **Sign in here** (the Pulsar app only) opens a small window on YouTube's sign-in page. Sign in and
  it closes by itself. If Google says the browser "may not be secure", use one of the other two.
- **Use a cookies file**: export a cookies.txt while on youtube.com with a browser extension (like
  "Get cookies.txt LOCALLY") and pick it.
- **Borrow a browser's sign-in**: pick the browser you're signed in to YouTube with, and Pulsar reads
  it fresh each time, like Harvest does. Firefox works best: Chrome, Edge and Brave lock their
  cookies on Windows. If YouTube keeps asking, open youtube.com in that browser, play any video,
  fully close the browser, and try again.

Each one shows a warning first, with a 5-second timer: YouTube doesn't officially allow apps like
Pulsar (or yt-dlp) and can flag an account that uses one, so use a spare Google account. The sign-in
stays on the PC running Pulsar (`youtube-cookies.txt` in the data folder) and is only sent to
YouTube. Friends using your Pulsar from their phones never need to sign in. **Sign out** deletes it.

## Notes

Streaming from YouTube and SoundCloud without ads goes against their terms of service. Pulsar is a
personal tool; keep it that way.

Fonts: Figtree, Unbounded and Instrument Sans, all under the SIL Open Font License (`pulsar/web/fonts`).

**Something not playing?** Settings > Troubleshooting > Test YouTube checks every step a song goes
through and shows which one breaks. The log is at `data\pulsar.log`.
