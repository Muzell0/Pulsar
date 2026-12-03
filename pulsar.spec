# PyInstaller recipe for Pulsar.exe. Run build.bat instead of calling this directly.
import os
import sys

import deno
import imageio_ffmpeg
from PyInstaller.utils.hooks import collect_all

datas, binaries, hiddenimports = [("pulsar/web", "pulsar/web")], [], ["pulsar.desktop"]
for pkg in ("yt_dlp", "yt_dlp_ejs", "ytmusicapi", "webview", "pystray", "uvicorn", "qrcode", "mutagen"):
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
    excludes=["tkinter", "matplotlib", "numpy", "pytest"],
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
