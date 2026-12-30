# PyInstaller recipe for Pulsar.exe. Run build.bat instead of calling this directly.
import os
import sys

import deno
import imageio_ffmpeg
from PyInstaller.utils.hooks import collect_all

datas, binaries, hiddenimports = [("pulsar/web", "pulsar/web")], [], ["pulsar.desktop", "pulsar.taskbar", "pulsar.titlebar", "pulsar.jumplist", "pulsar.hotkeys"]
if os.path.exists("pulsar/history.json"):  # Settings > Version history (installer/make_history.py)
    datas.append(("pulsar/history.json", "pulsar"))
if os.path.exists("pulsar/build.json"):  # which build this is (pulsar/updater.py)
    datas.append(("pulsar/build.json", "pulsar"))
for pkg in ("yt_dlp", "yt_dlp_ejs", "ytmusicapi", "webview", "pystray", "uvicorn", "qrcode", "mutagen", "cryptography", "sudachipy", "anthropic", *(["tzdata"] if sys.platform == "win32" else [])):
    d, b, h = collect_all(pkg)
    datas += d
    binaries += b
    hiddenimports += h
# Whisper lyrics, when it installed (requirements-whisper.txt is optional).
import importlib.util
for pkg in ("faster_whisper", "ctranslate2", "onnxruntime", "tokenizers", "av"):
    if importlib.util.find_spec(pkg):
        d, b, h = collect_all(pkg)
        datas += d
        binaries += b
        hiddenimports += h

# The two helper programs, copied into Pulsar's own bin folder (see pulsar/sources/tools.py).
exe = ".exe" if os.name == "nt" else ""
import shutil
import tempfile

_helpers = tempfile.mkdtemp(prefix="pulsar-helpers-")
_ffmpeg = os.path.join(_helpers, "ffmpeg" + exe)
shutil.copy2(imageio_ffmpeg.get_ffmpeg_exe(), _ffmpeg)  # imageio names it ffmpeg-win-x86_64-vX.exe
binaries += [
    (deno.find_deno_bin(), "bin"),
    (_ffmpeg, "bin"),
]

a = Analysis(
    ["pulsar_app.py"],
    pathex=["."],
    datas=datas,
    binaries=binaries,
    hiddenimports=hiddenimports,
    excludes=["tkinter", "matplotlib", "pytest"],  # numpy stays: Whisper needs it
    noarchive=False,
)
pyz = PYZ(a.pure)
app = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Pulsar",
    icon="pulsar/web/icons/pulsar.ico",
    console=False,
    upx=False,
)
coll = COLLECT(app, a.binaries, a.datas, name="Pulsar", upx=False)
