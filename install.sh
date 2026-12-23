#!/bin/sh
# Puts Pulsar on a Mac or Linux computer, as an app of its own that updates itself:
#   curl -fsSL https://raw.githubusercontent.com/Muzell0/Pulsar/main/install.sh | sh
# Run it again any time: it keeps your library and settings, and gets the newest version.
set -eu
REPO="${PULSAR_REPO:-https://github.com/Muzell0/Pulsar.git}"
OS="$(uname -s)"
case "$OS" in
  Darwin) HOME_DIR="$HOME/Library/Application Support/Pulsar" ;;
  Linux) HOME_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/pulsar" ;;
  *) echo "This is for Mac and Linux. On Windows, use Pulsar-Setup.exe."; exit 1 ;;
esac
APP="$HOME_DIR/app"
say() { printf '  %s\n' "$1"; }

# --- git and Python 3.11 to 3.14 (a brand-new Python is skipped: some packages need a few months) ---
if ! command -v git >/dev/null 2>&1 || ! git --version >/dev/null 2>&1; then
  if [ "$OS" = Darwin ]; then say "Pulsar needs Apple's command line tools. Run this, then start again:  xcode-select --install"
  else say "Pulsar needs git. Install it with your package manager, then start again."; fi
  exit 1
fi
PY=""
# On Linux the system's own Python comes first: it's the one that can open a window.
for p in /usr/bin/python3 python3.13 python3.12 python3.14 python3.11 python3 /opt/homebrew/bin/python3 /usr/local/bin/python3; do
  command -v "$p" >/dev/null 2>&1 || continue
  "$p" -c "import sys, venv, ensurepip; assert (3, 11) <= sys.version_info[:2] <= (3, 14)" >/dev/null 2>&1 && PY="$p" && break
done
if [ -z "$PY" ]; then
  if [ "$OS" = Darwin ]; then say "Pulsar needs Python 3.13. Get it from https://www.python.org/downloads/macos/, then start again."
  else say "Pulsar needs Python 3.11 to 3.14 with venv (on Ubuntu and Debian: sudo apt install python3-venv), then start again."; fi
  exit 1
fi

# --- the code ---
mkdir -p "$HOME_DIR"
if [ -d "$APP/.git" ]; then
  say "Pulsar is already here, getting the newest version..."
  git -C "$APP" pull --ff-only --quiet
else
  say "Downloading Pulsar..."
  git clone --quiet "$REPO" "$APP"
fi
cd "$APP"

# --- its own Python environment ---
if [ -x .venv/bin/python ] && ! .venv/bin/python -c "" >/dev/null 2>&1; then rm -rf .venv; fi  # the Python it was made with is gone
if [ ! -x .venv/bin/python ]; then
  say "Setting up Pulsar's Python environment..."
  if [ "$OS" = Linux ]; then "$PY" -m venv --system-site-packages .venv; else "$PY" -m venv .venv; fi
fi
say "Installing what Pulsar needs (a few minutes the first time)..."
.venv/bin/python -m pip install --quiet --disable-pip-version-check --upgrade pip
.venv/bin/python -m pip install --quiet --disable-pip-version-check -r requirements-desktop.txt
.venv/bin/python -m pip install --quiet --disable-pip-version-check -r requirements-whisper.txt >/dev/null 2>&1 || say "Whisper lyrics couldn't install here, so that one feature is off."

# --- the app you click ---
VERSION="$(.venv/bin/python -c 'import pulsar; print(pulsar.__version__)')"
if [ "$OS" = Darwin ]; then
  BUNDLE="$HOME/Applications/Pulsar.app"
  mkdir -p "$BUNDLE/Contents/MacOS" "$BUNDLE/Contents/Resources"
  cat > "$BUNDLE/Contents/Info.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>Pulsar</string>
  <key>CFBundleDisplayName</key><string>Pulsar</string>
  <key>CFBundleIdentifier</key><string>io.github.muzell0.pulsar</string>
  <key>CFBundleVersion</key><string>$VERSION</string>
  <key>CFBundleShortVersionString</key><string>$VERSION</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleExecutable</key><string>Pulsar</string>
  <key>CFBundleIconFile</key><string>Pulsar</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSMicrophoneUsageDescription</key><string>For What song is this?</string>
</dict></plist>
EOF
  cat > "$BUNDLE/Contents/MacOS/Pulsar" <<EOF
#!/bin/sh
cd "$APP" && exec .venv/bin/python -m pulsar.desktop "\$@"
EOF
  chmod +x "$BUNDLE/Contents/MacOS/Pulsar"
  SET="$(mktemp -d)/Pulsar.iconset"; mkdir -p "$SET"
  for s in 16 32 128 256 512; do sips -z $s $s pulsar/web/icons/icon-512.png --out "$SET/icon_${s}x${s}.png" >/dev/null; done
  iconutil -c icns "$SET" -o "$BUNDLE/Contents/Resources/Pulsar.icns" || true
  rm -rf "$(dirname "$SET")"
  touch "$BUNDLE"
  say "Done! Pulsar is in the Applications folder inside your home folder, and Spotlight finds it."
else
  SHARE="${XDG_DATA_HOME:-$HOME/.local/share}"
  mkdir -p "$SHARE/applications" "$HOME/.local/bin"
  printf '#!/bin/sh\ncd "%s" && exec .venv/bin/python -m pulsar.desktop "$@"\n' "$APP" > "$HOME/.local/bin/pulsar"
  chmod +x "$HOME/.local/bin/pulsar"
  cat > "$SHARE/applications/pulsar.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Pulsar
Comment=Music player
Exec="$HOME/.local/bin/pulsar"
Icon=$APP/pulsar/web/icons/icon-512.png
Categories=AudioVideo;Audio;Player;
StartupWMClass=Pulsar
Actions=quit;

[Desktop Action quit]
Name=Quit Pulsar
Exec="$HOME/.local/bin/pulsar" --quit
EOF
  say "Done! Pulsar is in your apps menu."
  if ! .venv/bin/python -c "from pulsar.desktop import own_window; raise SystemExit(not own_window())"; then
    say "It opens in your browser for now. For a window of its own, install these and start Pulsar again:"
    if command -v apt >/dev/null 2>&1; then say "  sudo apt install python3-gi gir1.2-webkit2-4.1 gstreamer1.0-plugins-good gstreamer1.0-plugins-bad gstreamer1.0-libav"
    elif command -v dnf >/dev/null 2>&1; then say "  sudo dnf install python3-gobject webkit2gtk4.1 gstreamer1-plugins-good gstreamer1-plugins-bad-free gstreamer1-plugin-libav"
    elif command -v pacman >/dev/null 2>&1; then say "  sudo pacman -S python-gobject webkit2gtk-4.1 gst-plugins-good gst-plugins-bad gst-libav"
    else say "  PyGObject, WebKitGTK 4.1 and the GStreamer plugins"; fi
  fi
fi
say "Updates: Settings > Updates inside Pulsar, the same as on Windows."
