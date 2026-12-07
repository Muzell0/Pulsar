import httpx


def test_youtube_check_reports_each_step(client, fake_downloader):
    client.app.state.http = httpx.AsyncClient(transport=httpx.MockTransport(lambda req: httpx.Response(403)))
    r = client.post("/api/diagnostics/youtube").json()
    names = [s["name"] for s in r["steps"]]
    assert names == ["Helpers", "Search YouTube Music", "Unlock the audio stream (yt-dlp + Deno)",
                     "Stream audio directly", "Download with yt-dlp instead (Pulsar's fallback)"]
    assert r["steps"][3]["ok"] is False and "403" in r["steps"][3]["detail"]
    assert r["ok"] is True and client.app.state.youtube.download_mode is True
    assert "yt-dlp" in r["versions"]


def test_youtube_check_all_good(client):
    client.app.state.http = httpx.AsyncClient(transport=httpx.MockTransport(
        lambda req: httpx.Response(206, content=b"x" * 70000)))
    r = client.post("/api/diagnostics/youtube").json()
    assert r["ok"] and len(r["steps"]) == 4
