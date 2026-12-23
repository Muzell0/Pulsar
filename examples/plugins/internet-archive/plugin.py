"""Live concerts and old recordings from archive.org, as a new tab in Search."""
from urllib.parse import quote

SITE = "https://archive.org"


def setup(pulsar):
    async def find(words):
        r = await pulsar.http.get(f"{SITE}/advancedsearch.php", params={
            "q": f"({words}) AND mediatype:(audio OR etree)", "fl[]": ["identifier", "title", "creator"], "rows": 8, "output": "json"})
        r.raise_for_status()
        songs = []
        for item in r.json()["response"]["docs"]:
            songs += await files(item["identifier"])
        return songs[:60]

    async def files(item):
        r = await pulsar.http.get(f"{SITE}/metadata/{quote(item)}")
        d = r.json() if r.status_code == 200 else {}
        about = d.get("metadata") or {}
        who = about.get("creator") or "Internet Archive"
        return [{
            "id": f"{item}/{f['name']}", "title": f.get("title") or f["name"], "artists": who,
            "album": about.get("title") if isinstance(about.get("title"), str) else None, "duration": seconds(f.get("length")),
            "cover": f"{SITE}/services/img/{quote(item)}", "url": f"{SITE}/details/{quote(item)}",
        } for f in d.get("files") or [] if f["name"].lower().endswith(".mp3")][:15]

    pulsar.search("Internet Archive", find)
    pulsar.audio(lambda song: f"{SITE}/download/{quote(song)}")


def seconds(text):
    """"3:25" or "205.1" as seconds."""
    try:
        total = 0.0
        for part in str(text).split(":"):
            total = total * 60 + float(part)
        return total
    except ValueError:
        return None
