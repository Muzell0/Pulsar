"""The smallest plugin with a page: it counts, saves the number in its own folder, and page.js shows it."""
import json


def setup(pulsar):
    saved = pulsar.folder / "count.json"
    count = json.loads(saved.read_text()) if saved.exists() else {"songs": 0, "last": ""}

    def started(song):
        count.update(songs=count["songs"] + 1, last=song["title"])
        saved.write_text(json.dumps(count))

    pulsar.on_song(started)
    pulsar.answer("count", lambda body: count)
