"""Screenshot tests: Pulsar's main pages in a real (hidden) Chromium, compared with saved pictures.

The app runs on this PC with the same fake YouTube and SoundCloud the other tests use, two made-up
songs and a temp data folder, so nothing touches the internet or your real library.

    python -m pytest tests/test_visual.py              compare with the saved pictures
    set PULSAR_UPDATE_SNAPSHOTS=1 (PowerShell: $env:PULSAR_UPDATE_SNAPSHOTS=1), then run it again
                                                       save new pictures after a look change you meant

Pictures live in tests/visual_baselines/<page>-<system>.png. A missing picture is saved and that
test fails once, so a new PC (Windows makes its own -win32 pictures) needs one extra run. When a
test fails, the new picture and a diff (changed pixels in red) are in tests/.tmp/visual/.

Needs `pip install -r requirements-test.txt` and `python -m playwright install chromium`;
without them these tests are skipped.
"""
from __future__ import annotations

import os
import socket
import sys
import threading
import time
from pathlib import Path

import pytest

sync_api = pytest.importorskip("playwright.sync_api", reason="pip install -r requirements-test.txt")
Image = pytest.importorskip("PIL.Image", reason="pip install -r requirements-test.txt")
ImageChops = pytest.importorskip("PIL.ImageChops")

import shutil  # noqa: E402

import uvicorn  # noqa: E402

from pulsar.app import create_app  # noqa: E402
from pulsar.config import Settings  # noqa: E402
from tests.conftest import FakeSoundCloud, FakeYouTube, make_tone  # noqa: E402

HERE = Path(__file__).resolve().parent
BASELINES = HERE / "visual_baselines"
OUT = HERE / ".tmp" / "visual"
SYSTEM = {"win32": "win32", "darwin": "darwin"}.get(sys.platform, "linux")
MAX_DIFF_RATIO = 0.02   # up to 2% of pixels may differ (font smoothing, antialiasing)
CHANNEL_TOLERANCE = 24  # a pixel counts as changed when a color channel moves more than this
VIEWPORT = {"width": 1280, "height": 800}

# Freezes animations and transitions and hides the text cursor, so two runs give the same picture.
STEADY_CSS = """
*, *::before, *::after { animation: none !important; transition: none !important; caret-color: transparent !important; }
"""


def launch_browser(playwright):
    """Starts headless Chromium. A separate function so a different browser can be swapped in."""
    return playwright.chromium.launch(headless=True)


# ---------- the app, on this PC only ----------

def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg needed to generate test audio")
    root = tmp_path_factory.mktemp("visual")
    music = root / "music"
    make_tone(music / "Artist A" / "one.mp3", "First Light", "Artist A", "Dawn")
    make_tone(music / "Artist B" / "two.flac", "Second Wind", "Artist B", "Gust")
    settings = Settings(music_dirs=[music], data_dir=root / "data", path=root / "pulsar.toml")
    app = create_app(settings, youtube=FakeYouTube(), soundcloud=FakeSoundCloud(), scan_on_start=False)
    port = _free_port()
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=srv.run, daemon=True)
    thread.start()
    deadline = time.time() + 20
    while not srv.started:
        if time.time() > deadline or not thread.is_alive():
            pytest.fail("Pulsar didn't start for the screenshot tests")
        time.sleep(0.05)
    base = f"http://127.0.0.1:{port}"
    import httpx
    httpx.post(f"{base}/api/library/rescan", timeout=30).raise_for_status()
    yield base
    srv.should_exit = True
    thread.join(timeout=10)


@pytest.fixture(scope="module")
def browser():
    try:
        with sync_api.sync_playwright() as p:
            try:
                b = launch_browser(p)
            except Exception as e:  # noqa: BLE001
                pytest.skip(f"Chromium isn't installed (python -m playwright install chromium): {str(e).splitlines()[0]}")
            yield b
            b.close()
    except RuntimeError as e:   # pytest-asyncio or another loop already running in this thread
        pytest.skip(f"Playwright can't start here: {e}")


@pytest.fixture
def page(browser, server):
    context = browser.new_context(viewport=VIEWPORT, device_scale_factor=1, color_scheme="dark",
                                  locale="en-US", timezone_id="UTC", service_workers="block")
    pg = context.new_page()
    errors: list[str] = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    pg.errors = errors  # type: ignore[attr-defined]
    pg.goto(f"{server}/#/home")
    pg.add_style_tag(content=STEADY_CSS)
    pg.locator("#main").wait_for()
    yield pg
    context.close()


# ---------- comparing pictures ----------

def check_screenshot(pg, name: str, mask: list[str] | None = None) -> None:
    pg.wait_for_load_state("networkidle")
    pg.evaluate("document.fonts.ready")
    pg.wait_for_timeout(300)
    shot = pg.screenshot(mask=[pg.locator(m) for m in (mask or [])], mask_color="#FF00FF", animations="disabled")
    baseline = BASELINES / f"{name}-{SYSTEM}.png"
    OUT.mkdir(parents=True, exist_ok=True)
    actual_path = OUT / f"{name}-actual.png"
    actual_path.write_bytes(shot)
    if os.environ.get("PULSAR_UPDATE_SNAPSHOTS") == "1" or not baseline.exists():
        missing = not baseline.exists()
        BASELINES.mkdir(parents=True, exist_ok=True)
        baseline.write_bytes(shot)
        if missing and os.environ.get("PULSAR_UPDATE_SNAPSHOTS") != "1":
            pytest.fail(f"No saved picture for {name} on {SYSTEM} yet. Saved one at {baseline}; run the tests again.")
        return
    want = Image.open(baseline).convert("RGB")
    got = Image.open(actual_path).convert("RGB")
    if want.size != got.size:
        pytest.fail(f"{name}: picture size changed from {want.size} to {got.size}. New picture: {actual_path}")
    diff = ImageChops.difference(want, got)
    changed = diff.convert("L").point(lambda v: 255 if v > CHANNEL_TOLERANCE else 0)
    count = changed.histogram()[255]
    ratio = count / (want.size[0] * want.size[1])
    if ratio > MAX_DIFF_RATIO:
        marked = got.copy()
        marked.paste((255, 0, 0), mask=changed)
        marked.save(OUT / f"{name}-diff.png")
        pytest.fail(f"{name}: {ratio:.1%} of the picture changed (allowed {MAX_DIFF_RATIO:.0%}). "
                    f"See {OUT / (name + '-diff.png')} and {actual_path}. If the change is right, "
                    "run again with PULSAR_UPDATE_SNAPSHOTS=1 and commit the new picture.")


# ---------- the pages ----------

def test_home(page):
    page.locator("#main").get_by_text("Quick picks").wait_for()
    # "Good morning/evening" follows the clock, so it's masked
    check_screenshot(page, "home", mask=["#main .greeting"])
    assert page.errors == []


def test_local_files_from_the_library(page):
    page.goto(page.url.split("#")[0] + "#/library")
    page.locator("#main").get_by_text("Local files").first.click()
    page.locator("#main").get_by_text("First Light").first.wait_for()
    page.locator("#main").get_by_text("Second Wind").first.wait_for()
    check_screenshot(page, "local-files")
    assert page.errors == []


def test_search_results(page):
    page.locator("#search-input").fill("lofi")
    page.locator("#main").get_by_text("lofi 0").first.wait_for()
    check_screenshot(page, "search")
    assert page.errors == []


def test_settings(page):
    page.goto(page.url.split("#")[0] + "#/settings")
    page.locator("#main").get_by_role("heading", name="Settings").first.wait_for()
    # the version and update state follow your git copy, and the folder paths and QR code change
    # every run, so they're masked
    check_screenshot(page, "settings", mask=["#update-body", "#main code", "#main img[src*='qr']", "#main canvas"])
    assert page.errors == []
