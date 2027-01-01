# Pulsar

**Download:** [Pulsar-Setup.exe](https://github.com/Muzell0/Pulsar/releases/download/latest/Pulsar-Setup.exe) (installer) · **What's new:** Settings > Version history

**Mac and Linux:** paste this in a terminal. It makes a Pulsar app you can click, and it updates itself.
`curl -fsSL https://raw.githubusercontent.com/Muzell0/Pulsar/main/install.sh | sh`

One music app instead of five: YouTube Music, YouTube videos, SoundCloud, your Spotify library and
your own music files, with offline downloads. It runs as a Windows app, as an app on your phone's home
screen, and Stella can control it by voice. Every device shares one queue, and you can move the music
between them mid-song.

![icon](pulsar/web/icons/icon-192.png)

## What it does
The app is laid out like Spotify: Your Library on the left, the page in the middle, Now playing on
the right, the player bar at the bottom. On a phone it's tabs with a mini player. The **paint button**
at the top right (on Home on a phone) makes it look like another music app instead.

- **Home:** your pins, Recently played, YouTube Music's shelves, **New from artists** (and labels) **you follow**, what you played on this day in earlier years, and
  your listening stats. Shelves have arrows that scroll a screenful at a time.
- **Player page** (the ••• menu, or `#/player`; F fills the screen): 31 player looks, from a dark star and a
  fish tank to a boombox, and 15 lyric styles that fill in word by word. V goes to the next one.
- **Nebula** (Settings > Customize): the whole app takes on the colors of the cover that's playing, with the
  song big on Home inside a ring that moves with the sound. Both parts have their own switch too.
- **Listening stats** (songs you skip don't count): each week's minutes, top song, top artist and songs that were new to you, next to
  the weeks before it, plus 4 weeks, 6 months and all time. Share a week as text.
- **Recents:** what you played, by day and by the playlist or album you played it from.
- **Private session** (Settings > Playback): what you play isn't added to Recents or your stats.
- **Playing on another device:** open Pulsar anywhere while music plays on your PC or phone and it says
  where. The strip under the player (or the speaker button) opens the song, that device's volume, what's
  next, and "This device" to bring the music over.
- **Profiles** (your picture > Switch): everyone gets their own likes, playlists, Recents, stats, friends
  and Spotify. All devices control one player, so switching changes it everywhere. Downloads, local
  files and PC-to-PC sync stay shared or with the first profile.
- **Parental controls** (Settings > Profiles, friends and concerts): kid profiles need your PIN to leave
  and can't change settings. Turn off explicit songs, videos and SoundCloud, or friends, and block
  artists. It stops kids in the app, not someone who edits files on the PC. Forgot the PIN? Quit Pulsar
  and delete the `"pin"` entry in `profiles.json` in the data folder.
- **Friends and messages:** swap friend codes with someone who has Pulsar to see what they're playing and
  their week in music, and to send messages and songs. It's off until you turn it on. See
  [Friends and privacy](#friends-and-privacy).
- **Concerts:** shows near you by artists you follow or play most, checked daily, with ticket links.
  Needs your own free Ticketmaster key; the Concerts page walks you through it. Add a show to your calendar,
  and keep the concerts you've been to with photos and notes (they're on your timeline too).
- **Taskbar buttons** (Windows): point at Pulsar in the taskbar for previous, play/pause, next and repeat.
- **One top bar** (Windows): Pulsar's own bar is the window's title bar, with full-size minimize,
  maximize and close buttons. Drag it to move the window, double-click it to maximize.
- **On a phone,** your picture on Home opens your stats, Recents, new releases, downloads, settings and
  your devices (tap one to move the music there), and Settings opens one part at a time.
- **Look back** (`#/look`, from your stats): what you played on this day in earlier years, a
  calendar of every day, streaks, milestones, when you first and last heard your favorites, and a
  time machine for any month. Any month or week can be saved as a picture or a playlist.
  - **Wrapped** (`#/wrapped`): any year as a full-screen story, any day you like. Tap to go on, hold to
    stop, and make a picture of any page.
  - **When you play what** (`#/when`): your week hour by hour. Tap an hour to hear it.
  - **Your eras** (`#/eras`): the stretches when you kept coming back to the same artists.
- **Your old listening history** (Import page): Spotify's extended streaming history, Google
  Takeout and Last.fm, counted once even when two apps saw the same play. **Your apps** then shows
  which one you'd miss least for what it costs, and the songs that are only in one of them.
- **Surprise me** (on Home) plays something you have and haven't heard in a year. **Finish the
  album** lists albums you have three songs from and never heard all of. **Why this song?** (song
  menu > About this song) says which of your songs or artists it came from.
- **Record labels:** press Record label on an album to follow the label's new releases (from
  [MusicBrainz](https://musicbrainz.org)).
- **Made for you** (on Home): up to four **Daily mixes** around your top artists, **On repeat**,
  **Throwbacks**, a mix for this time of day, and **Weekly discovery** (30 songs by artists you've
  never played, new every Monday, and the older weeks stay). They come from what you play in Pulsar, so they show up after some listening.
- **Search:** songs you already have (liked, downloaded, your files, your playlists) come first and
  work offline, then YouTube Music, all of YouTube and SoundCloud. Paste any YouTube or SoundCloud link.
  Before you type, it shows your recent searches and YouTube Music's moods and genres.
- **Your Library**
  - **Playlists and folders:** pins you can drag into order, folders inside folders, Move to folder,
    filters like Spotify mobile (Playlists, Folders, Downloaded, Artists), five sorts, and list,
    compact or grid views.
  - **Keep a playlist downloaded:** press its download button (Liked Songs too). New songs download by
    themselves, songs you take out are deleted, and a song in several playlists is saved once. Set how
    much space to use, or smaller files, in Settings > Downloads. The files are on the PC running Pulsar.
  - **Liked Songs, Downloads, Local files:** each with **Find in this list** and a **Sort** button.
    Play and Shuffle follow what you see.
  - **Recommended:** under each of your playlists, songs that would fit, with an **Add** button.
  - **Several songs at once:** <kbd>Ctrl</kbd> or <kbd>Shift</kbd> + click (or **Select songs** in a song's
    menu on a phone), then play, queue, like, download, or add or remove them together.
  - Adding a song a playlist already has asks first, and playlists can have a description.
  - **Tags, stars and notes:** in a song's ••• menu. Half stars, your own tags, and a note that shows on
    your timeline. **Tags and stars** in Your Library has them all.
  - **Covers:** upload a picture, use a song's cover, or colors with the playlist's name on them.
  - **How it changed over time:** every day a playlist changed, what changed, and a button to bring that
    day back or save it as a new playlist.
  - **Smart playlists** (**Create**, then **Smart playlist**): set rules, like liked in 2019, played over
    10 times or not played this month, and it fills itself.
  - **Tidy up** (`#/tidy`): merge songs you have twice, find a stand-in for songs YouTube took down, and
    compare two playlists. **Find a better copy** is in a song's menu under About this song.
  - **When a song won't start,** Pulsar plays the same song from your files, another upload or
    SoundCloud. The switch is in Tidy up, under Songs that went away.
  - **Drop songs or folders** from your computer on the window to play them, queue them or add them to
    the playlist that's open.
  - **Family tree** (on an artist's page): a map of similar artists to wander, with yours lit up.
  - **Trash:** deleted playlists wait 30 days (**Create**, then **Trash**).
  - **Clean song names:** YouTube's "(Official Video) [4K]" is left out. The full name is still there
    under **Dates**, and Settings turns this off.
  - **Artists you follow:** press **Follow** on an artist page. Pulsar checks every few hours for new
    albums and singles and lights up the bell at the top (**What's new**).
- **Playing**
  - **Gapless and crossfade:** the next song loads early so there's no gap, or fades in over 1 to 12
    seconds.
  - **Even out volume:** every song is measured once and turned up or down to the same level (Quiet,
    Normal or Loud), like Spotify's Normalize volume. Never turned up so far it crackles.
  - **Equalizer:** 10 bands and 12 presets (Bass boost, Vocals, Late night and more). Each device keeps
    its own.
  - **Speed and looping:** the sliders button in the player has 0.5x to 2x (the pitch stays, and long
    mixes and podcasts remember theirs), **Loop a section**, and **Stop after this song**.
  - **Where a song starts and ends:** cut a long intro once and it's gone everywhere you play it.
  - **Skip silence** (the gaps between songs, and the pauses in podcasts on a PC or Android), **night listening** (loud parts down, quiet parts up), **mono** and **balance**,
    and a playlist can have its own equalizer.
  - **Curve and headphones:** drag points on a curve in place of the sliders, or type your headphones and get
    the settings that even them out (from the [AutoEq](https://github.com/jaakkopasanen/AutoEq) project).
  - **Rooms and crossfeed:** living room, concert hall, cathedral, a party next door, underwater, and 8D that
    circles your head. Crossfeed lets each ear hear a little of the other side, like speakers do.
  - **Slowed, sped up, pitch:** speed and pitch on their own or together like a record, while the song plays.
    Save the result as a new song.
  - **Smart crossfade:** listens to how one song ends and the next starts, and picks the length itself.
    "Mix it like a DJ" on a playlist also lines the beats up when two tempos are close.
  - **Lyrics:** karaoke that lights up each word (and turns the singing down), a translation under each line,
    and your own timing: move them earlier or later, tap along to the song, or type the words in yourself.
  - **Two queues:** put a queue aside, start another one, and swap between them. Each keeps its spot, and both are
    still there after a restart or an update.
  - **Knows how songs sound:** Pulsar works out the tempo, key, energy and mood of your songs on your PC. Sort a
    list from calm to loud, by tempo or by key, point at a mood to play your songs that fit, and tune the
    radio (familiar or new, hits or deep cuts, calm or loud).
  - **What am I hearing?** says the format and bitrate of the song that's playing.
  - **Autoplay:** when the queue runs out, similar songs keep it going. Turn it off in Settings.
  - **Smart shuffle:** press shuffle a second time to mix similar songs in with yours (marked ✦).
  - **Full screen:** <kbd>F</kbd>, or the button at the end of the player bar. The button in its corner (or <kbd>V</kbd>)
    changes the picture: a star field, a tunnel made of the sound, liquid or a pulsar, all moving with the music, or an old
    player you can really use: a record player, a cassette, an iPod with a wheel, Winamp, a car stereo or a Zune.
  - **Record shelf:** your albums on wooden shelves (Library, then Record shelf). Pull one out and it goes on the player.
  - **Lyrics that float:** in the ••• menu on the lyrics, over your desktop, over the taskbar, or as a see-through box
    for OBS in your design's colors.
  - **Moving covers:** Customize has a switch that makes the big cover drift slowly.
  - **On a phone:** swipe the cover sideways to change songs, or double-tap a side to jump 10 seconds.
    Swipe a song to queue or like it, or hold it (or an album or playlist) to hear a bit. You pick what each one does.
  - **What played before:** at the top of the queue, to jump back to it.
  - **Queue:** shuffle that's a real switch, **Save** the queue as a playlist, and **Undo** after
    removing songs, unliking, clearing the queue, or playing something new over a queue you built.
  - **Song menu:** play next, add to queue or a playlist, start radio, download, or **Keep out of
    radio** (one song or a whole artist).
  - **Sleep timer:** 5 minutes to an hour and a half, or the end of the song. The last 10 seconds fade.
  - **Picks up where you left off:** mixes, podcasts and DJ sets over 20 minutes resume.
  - **Music videos:** if a song has one, it plays muted over the cover in Now playing.
- **Lyrics:** synced lyrics from [LRCLIB](https://lrclib.net) (tap a line to jump there), with
  a card in Now playing that follows along. When there
  are none, **Make lyrics with Whisper** listens on your PC and writes timed lines in about a minute.
  - **Search by lyrics:** type three or more words you remember. The songs you have come up with the line.
  - **Sing-along spelling:** Japanese and Korean lyrics in letters you can read, under each line. Japanese
    asks before it gets a free dictionary (about 40 MB).
  - **Lyrics card:** pick up to six lines and get a picture to share.
  - **Fill a screen:** huge lyrics in their own window, on the second screen when you have one.
- **Credits:** who sang, wrote and produced a song, and what else they made, from
  [MusicBrainz](https://musicbrainz.org). Artist pages say where they're from and since when.
- **Spotify**
  - **Connect Spotify** keeps Liked Songs, playlists and folders in sync every 30 minutes (Premium
    needed; see [Spotify](#spotify) below).
  - **Import** without connecting: drop Spotify's account data zip, or an Exportify or TuneMyMusic CSV.
  - **Play through Spotify:** songs from your Spotify library play in the Spotify app, with Pulsar as
    the remote.
- **Every app you've used, in one library** (the Import page). Show every playlist or just one app's:
  "All apps" above Your Library, or the design menu.

  | App | Comes in | Dates it gives | Copy a playlist there |
  | --- | --- | --- | --- |
  | Spotify | by itself, once connected | when each song was added | yes |
  | YouTube Music | by itself, with your YouTube sign-in | none | yes |
  | SoundCloud | by itself, from a public profile | none | file |
  | Deezer | by itself, from a public profile | playlist made, song added | file |
  | Apple Music | Library.xml (File > Library > Export Library) | when each song was added | file |
  | Amazon Music, TIDAL, Pandora | a CSV from a transfer site | if the file has them | file |

  Coming in by itself only adds songs, and copies going out are private playlists Pulsar only adds to.
  Copying to Spotify needs Connect Spotify clicked once more, for the extra permission.
- **Dates and your timeline:** when each playlist was made and each song added, liked and first played
  ("Dates" in a song's menu), and a page that goes through your music year by year.
- **YouTube Music and SoundCloud imports** (the Import page)
  - **Your YouTube Music library:** liked songs and every playlist, using the YouTube sign-in from
    Settings. Run it again to bring the playlists up to date (no copies).
  - **A SoundCloud profile:** paste a profile link and Pulsar copies its public liked songs and sets.
- **More than one PC:** Settings > Your other PCs. Paste your main PC's link (from Your phone and
  other devices) and this PC gets your liked songs, playlists, folders and themes, then keeps them
  in sync both ways every 5 minutes while both are on. Deleting something deletes it on both. Or
  open the main PC's Pulsar right in this window (one queue, like your phone), from Settings or the
  tray icon, and go back any time. Downloads, history and settings stay on each PC.
- **Alarm:** wakes you to Liked Songs or a playlist on the days you pick, starting quiet and getting
  louder. Needs the PC on with Pulsar open (the tray counts). It can't wake a sleeping PC, but tells you it missed one.
  Each day can have its own music, and every device shows Snooze and I'm up while it's going off.
- **Focus timer** (the moon button): music without words for 25 minutes, one song you love as a break, then again.
- **Last.fm and ListenBrainz:** Settings > Apps and devices saves what you play to your profile there, after half
  a song or 4 minutes. Plays wait while you're offline, and private sessions are never sent.
- **Samples and covers** (a song's menu > About this song): what it samples, who sampled it, the original and other
  versions, each with a play button. From [MusicBrainz](https://musicbrainz.org).
- **Setlists** (an artist's page, or a concert you've been to): what they really played that night, as a playlist.
  Needs your own free setlist.fm key.
- **Guess the song** (`#/guess`): five seconds of your own music, four answers, up to eight players.
- **Where you were** (`#/places`, off until you turn it on): the songs of each place. It stays on your PC.
- **Ask for more:** in the command box, Siri or Stella say "play what I had on last Friday", "add this to gym",
  "who sings this?", "what album is this?" or "when did I last play this?".
- **Tablets:** tap the song for its cover with the whole lyrics beside the queue, upright or sideways.
- **Your own layout** (Settings > Customize > Layout > Move things around): drag Your Library, Now playing and the
  player to another side, stack or hide them, and save layouts by name. For Spotify's design and Pulsar's own ones.
- **Pick the speaker** (the device button): Pulsar in your headphones while a game stays on the speakers.
- **Quiet for calls** (Settings > Playback, Windows): turns the music down or pauses it while Discord, Zoom, Teams or a
  browser call uses the microphone. Pulsar only sees that it's in use and never listens.
- **Screen readers and the keyboard:** pages, songs and sliders are read out, menus work with the arrow keys, and
  Customize has a **Stronger contrast** switch that follows your device until you choose.
- **Party** (Friends > People over?): guests on your Wi-Fi scan a code, add songs and vote on what's next from their
  own phone, with no app. You can say yes to each song first, take songs or people out, and end it. The link opens
  nothing else in Pulsar.
- **Blend** (a friend's ••• menu): one mix of your taste and theirs, new every day, with a match score.
- **Shared playlists** (a playlist's ••• > Share with friends): everyone adds and takes out songs, and you see who
  added what, flags in long mixes included. Up to 300 songs and 12 people. Changes arrive while each other's PCs are on.
- **Podcasts**: search for a show or paste its RSS link, and follow it. No account needed. New episodes come in by themselves, and each one remembers where you stopped. Show notes with times you can tap, chapters, bookmarks, their own speed, downloads, and 15 seconds back or 30 forward where the skip buttons are. Coming from another app? Bring your shows in with its OPML export
- **Audiobooks** from your own files: every .m4b, and everything in a folder called Audiobooks. Chapters, bookmarks, and Keep listening on any device. The sleep timer goes back 30 seconds when it stops, and can wait for the end of the chapter
- **TIDAL.** Connect it with a free app of your own from developer.tidal.com: liked tracks and playlists come in with their dates and stay in sync, and playlists can be copied out to it.
- **Bandcamp and other stores.** Turn on "Add new music from my Downloads folder" (Import music) and albums you buy and download land in your library in full quality. A .zip dropped on Pulsar works too.
- **Apps without an export.** Apple Music, Amazon Music and Pandora: copy the instructions on Import music into Claude in Chrome, and paste its answer back.
- **TVs and speakers.** The device button finds Chromecasts, Google speakers, Sonos and other UPnP speakers and TVs on your network. They fetch each song from your PC at a one-time address and never get your access token. (No crossfade or equalizer there.)
- **On your TV.** Open `<your PC's address>:8765/tv` in the TV's browser: covers and lyrics across the screen, all with the remote's arrows and OK, and the TV can play the sound.
- **Lights that follow the music.** Philips Hue and WLED strips take the colors of the cover, slowly or with the beat (Settings).
- **Secure link** for your phone, through your own Tailscale (Settings > Apps and devices). Phones only allow the next three things on a secure link. Nothing is opened to the internet.
- **Songs saved on your phone**: a playlist's menu has Save on this phone. When your PC is off or out of reach, Pulsar opens on those songs. What you play there still counts in your stats later.
- **Notifications on your phone** for messages, new music, concerts and podcast episodes, each with its own switch. The note is encrypted for your phone; Apple or Google only carry it.
- **What song is this?** On the Search page: hold the phone near the music. The phone sends a fingerprint of the sound, never the sound. It uses Shazam's service, which has no official way in, so it can stop working.
- **DJ** on Home: a few songs at a time from your own history (on repeat, a season you left behind, forgotten likes, this time of day, new songs near your favorites), and a voice that says why. It's worked out on your PC, and the voice is the device's own.
- **Let Claude control it** (Settings > Apps and devices > Claude): any Claude chat can search, play, make playlists and read your stats. Off until you turn it on. Claude Code on the same PC works right away; Claude on the web or phone needs one secret address opened through Tailscale Funnel, and only that address. It can't delete anything.
- **A panel for other apps**: `panel.html` shows what's playing with the buttons, at any size, for Mission Control, a dashboard or OBS. On the same PC: `http://127.0.0.1:8765/panel.html?bg=101018&accent=8fd3ff`.
- **Plugins** (Settings > Apps and devices > Plugins): small add-ons for a new place to find songs or a new page.
  The **Plugin shop** there adds one with a click. Off until you turn one on, on the PC.
  [examples/plugins](examples/plugins) shows how to write your own and get it in the shop.
- **More ways to play** (at the bottom of Home): swipe to discover new songs, year radio, music that fits your drive,
  scenes, a walk from one mood to another, a globe to spin, a festival planner, running mode and workouts.
- **Games with your own music:** a song tournament, higher or lower, blurry covers, finish the line, name the year,
  a daily song that's the same for all your friends, and music bingo at a party. Trophies and listening goals too.
- **More to look back on:** a weekly chart and a countdown show, a yearbook to print, two years side by side, a river of
  genres, the story of every song, and questions in your own words.
- **Sorting your library:** headings in playlists, playlists inside playlists, merge and split, genres, fix a song's
  details, rest a song, time capsules, a playlist from a pasted list or a picture, records you own by barcode, and
  copying CDs (Windows).
- **For friends:** mixtapes with notes, a weekly album swap, playlist battles, voice notes, clips for a story, and a
  link to a playlist that anyone can open (a web page once GitHub Pages is on for `/docs`).
- **Reading about music:** liner notes for every album, a band's family line, coming albums and artists on a map.
- **Your ears:** an equalizer tuned to your hearing, a blind test between sizes, how loud your week was, and a limit.
  It isn't a medical test.
- **Night and morning:** background sounds, breathing, a nightstand clock, a wake-up light, a midnight countdown, a
  morning show with your alarm, and **Your day**, music that follows your calendar (its private .ics address).
- **Around the PC:** keyboard lights (needs the free OpenRGB with its SDK server on), music per game, "Hey Pulsar" (about
  145 MB the first time, and it listens only on your PC), controllers, a browser button, Stream Deck, and Safe for streaming.
- **Around the house:** printed cards you scan to play, your phone as a trackpad for the TV, and a
  [Home Assistant](https://www.home-assistant.io) player (Settings has the steps).
- **Words:** learn a language from your lyrics with flash cards. **Ask Claude** says what a line means and names
  playlists. It needs your own Claude API key, which is paid per use and separate from a subscription.
- **More looks:** album worlds, Cover Flow, a design from a photo, a look gallery, a jukebox, a boombox, a Walkman and a
  reel-to-reel.
- **When something's wrong:** Settings > Debugging says what went wrong in plain words, with the minute and a half before
  it, a day of speed and memory, and a report you can paste with names, keys and addresses taken out. **What leaves this
  PC** lists every address Pulsar talks to and how much it sent. Nothing is sent anywhere by itself.
- **Safety net:** go back a version, backups to a cloud folder or a USB stick locked with your password, and one locked
  file to move to a new PC. Move your music folder and your likes, playlists and stars follow your files.
- **Command box** (Ctrl + K): type "shuffle gym", "sleep 30", "volume 40" or a page's name and press Enter. Siri
  understands the same words; Settings > Siri has the steps for Apple's Shortcuts app.
- **Mini player** (the button next to full screen): a small window on top of everything, with a line of the lyrics.
- **Car mode** (player options on your phone): giant buttons and nothing to read.
- **On your PC:** shortcuts that work in any game or app, your song on your Discord profile (needs a free
  Application ID, explained in Settings), and your pinned playlists when you right-click Pulsar in the taskbar.
- **Backups:** a copy of every profile's library each night, put back with one click (Settings > Backups). Locked copies
  somewhere else bring back every profile too.
- **The YouTube light:** a small amber dot shows up at the top before songs start failing, and says how to fix it.
  Pulsar gets new YouTube helpers on its own, checked against PyPI's fingerprint, and uses them from the next start.
- **Settings:** updates and version history, playback (crossfade, even out volume), equalizer, alarm,
  songs kept out of radio, Spotify, music folders, sound quality, YouTube sign-in, phone pairing,
  Whisper, keyboard shortcuts, and troubleshooting.
- **Customize** (Settings > Customize), per device:
  - **Finishes:** True to the app, Luxe, Crisp, Neon, Vinyl, Cozy and Quiet: a whole feel in one click,
    with Undo. **Surprise me** makes one up.
  - **Background and light:** plain, the album cover, or a drifting aurora behind see-through panels,
    with sliders for the glass and the glow.
  - **Motion:** full, calm or off, and its speed. Covers can move with the beat and tilt under the mouse.
  - **Everything else:** nine fonts, corners, covers, a spinning record, list and card sizes, a floating
    player, progress lines, lyrics style and size, and which columns and marks to show.
  - **See it first:** rest the mouse on a design (or tap Preview on a phone) to see your own Home in it.
  - **By itself:** a design for the morning and one for the night, or one for a playlist.
  - **Extras:** snow, fireworks, bats, hearts, petals or leaves by the date, soft clicks for buttons, and an
    app icon in your design's colors. All off until you pick them.
  - **Send a look:** copy it all as a code for your phone or a friend.
  - **Look like another app:** Spotify, YouTube Music, SoundCloud, Pandora, Apple Music, TIDAL, Amazon
    Music and Deezer. They change the layout, not just the colors: Apple Music puts the player along the
    top, YouTube Music puts the controls on the left, and it and Pandora have thumbs (thumbs down skips
    the song and keeps it out of radio). Pulsar isn't made by or connected to any of these companies; the
    designs only borrow the general look.
  - **Each one has its own layout** on a computer and on a phone. YouTube Music has Explore, moods and a
    full-page player with Up next, Lyrics and Related. SoundCloud has its menus along the top, a Feed, and
    waveforms you can click to jump around a song (read from its audio the first time it plays, so it's a
    flat line until then). Pandora and Amazon Music have their menus along the top and no sidebar, Apple
    Music has lyrics beside the page, TIDAL is black and square, and Deezer starts with **Flow**, one
    button that keeps playing your music.
  - **Color themes:** Pulsar and Midnight built in, plus your own. **Edit colors** to make one, with a
    live preview. Light themes work too.
  - **Get themes:** over 100 color schemes from the Spicetify community (spicetify-themes on GitHub).
    Click one to use it. Pulsar takes their colors, not their CSS.
  - **Import a theme:** paste a Spicetify `color.ini`, drop the file, paste a GitHub link to one, or
    paste a share code. **Share** gives you a code for your own theme.
  - Accent color (any color, or the color of the song's cover) and size of everything (80% to 130%, on a
    PC).
  - Themes you save show up on every device; which one each device uses stays its own.

Pages, players and lyrics take on the color of the cover. Keys: <kbd>Space</kbd> play/pause,
<kbd>N</kbd>/<kbd>P</kbd> or <kbd>Ctrl</kbd>+<kbd>→</kbd>/<kbd>←</kbd> next/previous,
<kbd>Shift</kbd>+<kbd>→</kbd>/<kbd>←</kbd> jump 5 seconds, <kbd>Ctrl</kbd>+<kbd>↑</kbd>/<kbd>↓</kbd>
volume, <kbd>L</kbd> like, <kbd>F</kbd> full screen, <kbd>/</kbd> or <kbd>Ctrl</kbd>+<kbd>K</kbd> search. Media keys and the
Windows lock-screen controls work, and closing the window keeps the music playing in the tray.

Nothing phones home: fonts and icons are bundled, and the outside servers are the music services, a few
free lists (lyrics, credits, looks and plugins) and what you turn on yourself. Settings > Debugging shows them all. Your Downloads are never cleaned up, and updates never touch your library or settings.

## Install
Download `Pulsar-Setup.exe` from the link at the top (the **Latest build** release) and run it. It's a
normal Windows setup:

- pick the folder (default `%LOCALAPPDATA%\Programs\Pulsar`, no admin needed),
- choose a desktop shortcut and whether to start Pulsar with Windows, quietly in the tray (off by
  default),
- it adds Pulsar to the Start menu and to Settings > Apps, and offers to open it at the end.

Everything Pulsar needs comes with it: no Python or Git. That includes Deno (unlocks YouTube streams),
ffmpeg (SoundCloud and loudness) and Whisper (lyrics). Then add your music folders in **Settings**.

- **Windows may say "Windows protected your PC"**, because Pulsar isn't signed by a big company.
  Click **More info**, then **Run anyway**.
- **Delete the setup file afterwards.** Pulsar updates itself. Running the setup again repairs or
  updates an install, and your library stays.
- **Uninstall** from Settings > Apps > Pulsar. It asks whether to also delete your saved data
  (library, playlists, downloads, sign-ins and settings in `%APPDATA%\Pulsar`). Say no if you might
  install it again. Your own music folders are never touched.
- **Had the old install.bat version?** Just run the setup. It replaces the old shortcuts, and the
  first time Pulsar opens it moves your library, downloads, sign-ins and settings over. You can delete
  `%LOCALAPPDATA%\Pulsar\app` afterwards.

## Updates
Pulsar checks GitHub every few hours. When there's an update, the round arrow at the top right lights
up and Settings shows what's new with **Update and restart**. Pulsar downloads the new setup, checks it
against the SHA-256 fingerprint in the release's `latest.json`, closes, installs it and opens again.
Or switch on **Install updates automatically when I quit Pulsar**. **Settings > Version history**
lists what every update changed.

**How builds work:** the Setup build workflow (`.github/workflows/setup.yml`) builds Pulsar-Setup.exe
on a Windows machine whenever the app or the installer changes on main, and replaces the **Latest
build** release (tag `latest`). Installed copies offer the update once `__version__` in
`pulsar/__init__.py` goes up. No secrets needed.

## Put it on your phone
1. In **Settings**, turn on **Use Pulsar on other devices** and restart Pulsar.
2. Scan the QR code with your phone. It works on home Wi-Fi, or anywhere with Tailscale on both.
3. On iPhone: **Share > Add to Home Screen**. If a device asks for a code, type the 6-digit one under
   the QR code (it works once, for 10 minutes).

A phone can be a remote (music plays on the PC) or the speaker: tap the speaker button in the player
bar. **Sign out other devices** makes a new code if a phone gets lost. Settings can only be changed on
the PC itself. Reaching Pulsar through your own domain? Add it to `allowed_hosts` in `pulsar.toml`. On iPhone and iPad, crossfade, even out volume and the equalizer don't work (Safari
can't change the volume of music in a web app).

## Spotify
- **Connect Spotify** (Premium): make a free app at developer.spotify.com/dashboard with Redirect URI
  `http://127.0.0.1:8765/api/spotify/callback` and Web API ticked, paste its Client ID into Settings,
  and click Connect. Likes and playlists sync every 30 minutes, including renames, removals, covers and
  who added what. Synced playlists change only in Spotify (make a copy to edit one in Pulsar), and likes
  you add in Pulsar are never touched. If the Spotify app is installed, your folders come over too.
- **Import without connecting:** request **Account data** at spotify.com/account/privacy, wait for
  the email (usually a few days), and drop the zip on the **Import** page. Pulsar matches every song
  on YouTube Music and lists anything it couldn't find.
- **Play through Spotify:** a switch in Settings > Spotify. Needs the Spotify app open; otherwise songs
  play in Pulsar as usual. Turning it on asks you to reconnect Spotify once.

## Friends and privacy
Spotify doesn't let other apps see friend activity or messages, so friends need Pulsar too.

- Notes go through [ntfy.sh](https://ntfy.sh), a free message service that keeps them about 12 hours. If
  someone's PC is off longer, Pulsar sends messages again for up to two weeks.
- Everything is locked on your PC first (X25519 and ChaCha20-Poly1305), so ntfy can't read it. It can
  see that something was sent, when, how big, and from which internet address.
- A friend code only lets someone ask. Make a new one any time and the old one stops working.
- A private session, or turning off sharing, sends nothing about what you play.
- **Group chats** go straight from each person to each other person, signed, so nobody in the group can
  write as someone else. Send a song from a moment in it, react with an emoji, share a song of the day,
  or compare taste (it only says which artists you both play).
- Messages show up while Pulsar is open. There are no phone notifications: iPhones only allow those for
  apps on a secure web address, which a home PC doesn't have.
- Want your own server? Run ntfy and set `friends_relay = "https://your.server"` in `pulsar.toml`.
  Friends have to use the same one.

## When a song won't play
- **Settings > Troubleshooting > Test YouTube** checks every step a song goes through and shows which
  one breaks. The log is `data\pulsar.log`.
- **"Sign in to confirm you're not a bot":** YouTube sometimes flags a home connection. Pulsar stops
  instead of skipping your whole queue. **Settings > YouTube sign-in** fixes it three ways:
  - **Sign in here** (the Pulsar app only) opens a small sign-in window that closes by itself once
    you're in.
  - **Use a cookies file** exported from youtube.com with an extension like "Get cookies.txt LOCALLY",
    for when Google won't allow the sign-in window.
  - **Borrow a browser's sign-in.** Firefox works best; Chrome, Edge and Brave lock their cookies on
    Windows.

  Each one warns first, with a 5-second timer: YouTube can flag an account used this way, so use a
  spare Google account. The sign-in stays on the PC running Pulsar and only goes to YouTube. Friends
  using your Pulsar from their phones never sign in.
- **YouTube changed something:** most fixes are a newer yt-dlp. Pulsar looks for one twice a day and uses it from
  the next start. To get it right now, click the amber dot, or **Settings > Troubleshooting > Update YouTube helpers**.

## Hook up Stella
`examples/stella_music.py` is ready to copy into StellaAI: `play`, `play_next`, `queue`, `pause`,
`resume`, `skip`, `previous`, `set_volume`, `shuffle`, `sleep_timer`, `now_playing`, `new_releases`
and `set_alarm`, plus `TOOLS` (function schemas for Qwen through Ollama). Every call returns a sentence
Stella can say out loud.

## Developing
- `run-app.bat` runs the desktop app from the folder you're editing; `run.bat` runs it in your browser.
  On macOS/Linux, `./run.sh`.
- **Mac and Linux:** `install.sh` is a git clone with its own Python environment, like `install.bat`. A Mac uses its
  own WebKit; Linux uses WebKitGTK, or a browser window without it. Shortcuts everywhere, quiet for calls, taskbar
  buttons and lyrics on the taskbar are Windows only. `desktop.yml` installs it on both and plays a song.
- **Build the setup:** `powershell -ExecutionPolicy Bypass -File installer\build.ps1` (needs
  [Inno Setup 6](https://jrsoftware.org/isinfo.php)). It makes its own Python environment
  (`.build-venv`), builds Pulsar.exe with PyInstaller, and puts `Pulsar-Setup.exe` in `dist\`.
  `build.bat` builds just `dist\Pulsar\Pulsar.exe`.
- **Signing the installer:** without a signature Windows shows "Windows protected your PC" the first time. The
  workflow signs `Pulsar.exe` and the setup once the repo has an
  [Azure Artifact Signing](https://azure.microsoft.com/en-us/products/artifact-signing) account (paid monthly, and
  Microsoft checks who you are): variables `SIGN_ENDPOINT`, `SIGN_ACCOUNT` and `SIGN_PROFILE`, and secrets
  `AZURE_TENANT_ID`, `AZURE_CLIENT_ID` and `AZURE_CLIENT_SECRET` of an app with the "Artifact Signing Certificate
  Profile Signer" role.
- `install.bat` is the old way in: a git clone that updates with `git pull`. It still works and is
  handy for testing a branch.
- Tests: `pip install -r requirements-test.txt`, then `python -m pytest` (no internet needed).
- **Every page in a browser:** `tests/test_walk.py` opens about 120 pages at PC and phone size, and the main ones in every
  design with a song playing. `python -m tests.demo` runs Pulsar with a made-up library, and `python -m tests.measure`
  reads what it costs in processor and memory. GitHub runs them on every branch (`browser.yml`).
- **A design from the gallery's issues:** `python tools/add_look.py issue.txt --name "Its name" --by someone` adds it.
- **Screenshot tests:** `tests/test_visual.py` compares Home, Local files, Search and Settings with the
  pictures in `tests/visual_baselines/` (needs `python -m playwright install chromium` once). The first
  run on a new PC saves that PC's pictures and fails once. After a look change you meant, run with
  `PULSAR_UPDATE_SNAPSHOTS=1` and commit the new pictures. Without Playwright they're skipped.
- **How it works:** the queue lives in the server, not a window, and every device gets live updates.
  One device is the speaker; the rest are remotes. YouTube audio is proxied in 4 MB slices, with stream
  links cached until they expire. SoundCloud songs are fetched whole and cached (up to 1 GB).

## Layout
- `pulsar/player.py` queue, transport, speaker selection, live events
- `pulsar/sources/` YouTube, SoundCloud, local files, and the bundled helpers (Deno, ffmpeg)
- `pulsar/cache.py` downloads and the SoundCloud cache
- `pulsar/importers.py` Spotify links, Spotify data export, CSV, song matching
- `pulsar/spotify.py`, `spotify_folders.py`, `spotify_playback.py` Connect Spotify, folders, Play through Spotify
- `pulsar/lyrics.py`, `whisper.py` LRCLIB lookups and Whisper-made lyrics
- `pulsar/loudness.py` measures songs for Even out volume (`web/js/loudness.js` and `eq.js` do the turning up and down)
- `pulsar/releases.py` followed artists and their new releases
- `pulsar/backup.py`, `helpers.py`, `health.py` nightly backups, newer yt-dlp without an update, the YouTube light
- `pulsar/say.py` plain words ("shuffle gym") for the command box and Siri; `focus.py` the focus timer
- `pulsar/hotkeys.py`, `discord.py`, `jumplist.py` this PC: shortcuts everywhere, Discord, the taskbar's playlists
- `pulsar/alarm.py` the alarm clock
- `pulsar/past.py` history from other apps and looking back; `pulsar/labels.py`, `musicbrainz.py` record labels
- `pulsar/people.py`, `profiles.py`, `limits.py` profiles and parental controls
- `pulsar/friends.py` friends and encrypted messages; `pulsar/concerts.py` concerts from Ticketmaster
- `pulsar/taskbar.py` the buttons in the Windows taskbar preview
- `pulsar/signin.py` Pulsar's own YouTube sign-in
- `pulsar/updater.py` one-click updates (GitHub releases, or git for an install.bat copy)
- `installer/`, `.github/workflows/setup.yml` Pulsar-Setup.exe and the Latest build release
- `pulsar/routes/` the API (player, library, settings, streaming)
- `pulsar/web/` the UI (plain HTML/CSS/JS modules, no build step)
- `pulsar/desktop.py` the desktop window and tray icon
- `pulsar.spec`, `build.bat` packaging into Pulsar.exe
- `examples/stella_music.py` Stella's tools
- `tests/` pytest, plus the screenshot tests

## Notes
Pulsar is a personal hobby project. It isn't made by, affiliated with or endorsed by YouTube, Google,
Spotify, SoundCloud or Apple, and their names are only used to say what Pulsar can open. It doesn't
host or share any music: it plays what those services send to you, the same way their own websites
do. Their terms of service may not allow apps like this, so use it for yourself, your friends and
family, and not to make money.

Fonts: Figtree, Unbounded, Instrument Sans, Manrope, Plus Jakarta Sans, Outfit, Space Grotesk, Fraunces
and JetBrains Mono, all under the SIL Open Font License (`pulsar/web/fonts`). The world map is drawn from
[Natural Earth](https://www.naturalearthdata.com) data (public domain), by way of world-atlas (ISC).
