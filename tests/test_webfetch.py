"""Addresses other people write (webfetch.py): the one that was checked is the one that's called."""
import asyncio
import contextlib
import http.server
import socket
import threading

import httpcore
import httpx
import pytest

from pulsar import webfetch


@contextlib.contextmanager
def server(answer=lambda h: (200, {}, b"inside")):
    """A little web server on this PC. .asked: the Host of every visit."""
    asked = []

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            asked.append(self.headers["Host"])
            status, heads, body = answer(self)
            self.send_response(status)
            for k, v in {**heads, "Content-Length": str(len(body))}.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    s.asked = asked
    try:
        yield s
    finally:
        s.shutdown()
        s.server_close()


def names(monkeypatch, answers):
    """What a made-up name answers, one list after the other."""
    real = socket.getaddrinfo

    def look(host, port, *a, **k):
        if host not in answers:
            return real(host, port, *a, **k)
        here = answers[host].pop(0) if len(answers[host]) > 1 else answers[host][0]
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port)) for ip in here]
    monkeypatch.setattr(socket, "getaddrinfo", look)


async def fetch(url, **more):
    async with webfetch.careful(httpx.AsyncClient(trust_env=False, timeout=3)) as http:
        r = await webfetch.get(http, url, **more)
        body = await r.aread()
        await r.aclose()
        return r.status_code, body


def test_a_name_that_changes_its_mind_gets_nothing(monkeypatch):
    with server() as s:
        names(monkeypatch, {"twice.test": [["1.1.1.1"], ["127.0.0.1"]], "both.test": [["1.1.1.1", "127.0.0.1"]]})
        with pytest.raises(httpx.ConnectError):
            asyncio.run(fetch(f"http://twice.test:{s.server_port}/"))
        with pytest.raises(webfetch.NotPublic):
            asyncio.run(fetch(f"http://both.test:{s.server_port}/"))
        assert s.asked == []


def test_it_calls_the_address_and_says_the_name(monkeypatch):
    monkeypatch.setattr(webfetch, "addresses", lambda host, port: ["127.0.0.1"])
    with server() as s:
        assert asyncio.run(fetch(f"http://show.test:{s.server_port}/a")) == (200, b"inside")
        assert s.asked == [f"show.test:{s.server_port}"]


def test_every_hop_is_checked(monkeypatch):
    monkeypatch.setattr(webfetch, "addresses", lambda host, port: ["127.0.0.1"] if host == "show.test" else [])
    with server() as s, server(lambda h: (302, {"Location": f"http://127.0.0.1:{s.server_port}/"}, b"")) as first:
        with pytest.raises(webfetch.NotPublic):
            asyncio.run(fetch(f"http://show.test:{first.server_port}/"))
        assert len(first.asked) == 1 and s.asked == []


def test_the_certificate_is_still_asked_for_by_name(monkeypatch):
    called = []

    class Stream(httpcore.AsyncMockStream):
        async def start_tls(self, ssl_context, server_hostname=None, timeout=None):
            called.append(server_hostname)
            return self

    class Net(httpcore.AsyncNetworkBackend):
        async def connect_tcp(self, host, port, **k):
            called.append((host, port))
            if host == "1.1.1.1":
                raise httpcore.ConnectTimeout("no answer")
            return Stream([b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok"])
    monkeypatch.setattr(webfetch, "addresses", lambda host, port: ["1.1.1.1", "8.8.8.8"])

    async def go():
        http = httpx.AsyncClient(trust_env=False)
        http._transport._pool._network_backend = Net()
        r = await webfetch.get(webfetch.careful(http), "https://show.test/a")
        assert await r.aread() == b"ok"
        called.append("plain")
        assert (await http.get("https://192.168.1.9/light")).text == "ok"  # your own lamps and speakers: not what get() is for
    asyncio.run(go())
    assert called == [("1.1.1.1", 443), ("8.8.8.8", 443), "show.test", "plain", ("192.168.1.9", 443), "192.168.1.9"]


def test_the_apps_own_client_is_careful(client):
    assert isinstance(client.app.state.http._transport._pool._network_backend, webfetch.Careful)
