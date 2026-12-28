"""A journal of songs: a line about what's playing, kept in this plugin's own folder."""
import json
import time


def setup(pulsar):
    book = pulsar.folder / "journal.json"
    pages = json.loads(book.read_text("utf-8")) if book.exists() else []

    def save():
        new = book.with_suffix(".new")
        new.write_text(json.dumps(pages), "utf-8")
        new.replace(book)

    def playing():
        song = pulsar.player.current
        return song.model_dump() if song else None

    def read(body):
        return {"pages": pages[::-1], "playing": playing()}

    def write(body):
        words, song = str(body.get("words") or "").strip()[:2000], playing()
        if words and song:
            pages.append({"at": time.time(), "words": words, "song": song})
            save()
        return read(body)

    def tear(body):
        pages[:] = [p for p in pages if p["at"] != body.get("at")]
        save()
        return read(body)

    pulsar.answer("read", read)
    pulsar.answer("write", write)
    pulsar.answer("tear", tear)
