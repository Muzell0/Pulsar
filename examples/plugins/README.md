# Write a Pulsar plugin

A plugin is a folder with a `plugin.json` and one or both of `plugin.py` and `page.js`. Put it in the folder
that Settings > Apps and devices > Plugins shows (or add it there as a zip), then turn it on.

```json
{"name": "My plugin", "about": "What it does, in a sentence.", "version": "1.0", "by": "You"}
```

**plugin.py** runs inside Pulsar. Functions can be `async` or plain.

```python
def setup(pulsar):
    pulsar.search("My site", find)      # a new tab in Search. find(words) -> [{"id", "title", "artists", "album", "duration", "cover", "url"}]
    pulsar.audio(where)                 # where(id) -> the song's web address, or a file's path
    pulsar.on_song(started)             # started(song), each time a song starts
    pulsar.answer("count", fn)          # what page.js gets from api.ask("count", {...})
    pulsar.http, pulsar.player, pulsar.db, pulsar.folder, pulsar.log
```

**page.js** draws a page inside Pulsar.

```js
export default async function (main, api) {   // api: ask(name, body), play(songs), toast(words), esc(text), alive()
  main.innerHTML = `<p>${api.esc(await api.ask("count"))}</p>`;
}
```

Pictures and other files for the page go in a `web` folder: `/plugin/my-plugin/web/picture.png`.

- `internet-archive` adds live concerts from archive.org to Search.
- `play-counter` is the smallest plugin with a page.
- `metronome` is only a page, with no Python at all.
- `song-journal` keeps what you write in its own folder.

## Get it in the plugin shop

The shop inside Pulsar lists what's in this folder. Fork Pulsar, put your plugin's folder here, run
`python -m pulsar.shop` (it writes down what every file should be, in `pulsar/web/shop.json`), and open a pull
request. Someone reads the whole plugin before it goes in. For a newer version, change `version` in its
`plugin.json` and do the same.
