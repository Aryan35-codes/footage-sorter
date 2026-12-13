#!/bin/bash
# Footage Sorter installer for macOS (Apple Silicon and Intel)
cd "$(dirname "$0")" || exit 1
echo
echo "  ===  Footage Sorter installer (Mac)  ==="
echo

for b in /opt/homebrew/bin/brew /usr/local/bin/brew; do
  [ -x "$b" ] && eval "$("$b" shellenv)"
done
if ! command -v brew >/dev/null 2>&1; then
  echo "  Homebrew is needed (the free, standard installer for Mac tools)."
  echo "  Install it by pasting this line into Terminal, then run this installer again:"
  echo
  echo '  /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"'
  echo
  read -r -p "  Press Enter to close…" _
  exit 1
fi

echo "  [1/4] Python 3.13, FFmpeg and ExifTool …"
brew install python@3.13 python-tk@3.13 ffmpeg exiftool || { read -r -p "  Install failed. Press Enter…" _; exit 1; }
PY="$(brew --prefix python@3.13)/bin/python3.13"

echo "  [2/4] App libraries …"
[ -x .venv/bin/python ] || "$PY" -m venv .venv
.venv/bin/python -m pip install --upgrade pip --quiet
.venv/bin/python -m pip install -r requirements.txt --quiet || { read -r -p "  Library install failed. Press Enter…" _; exit 1; }

echo "  [3/4] Face recognition model (one time download) …"
.venv/bin/python -m footage_sorter setup-models || echo "        Could not download now - it will be downloaded on the first sort."

echo "  [4/4] Launcher …"
chmod +x "Start Footage Sorter.command"

echo
.venv/bin/python -m footage_sorter info
echo
echo "  Done. Double-click \"Start Footage Sorter.command\" to open the app."
echo "  The first time you sort footage from an external drive, macOS asks to allow access - click Allow."
read -r -p "  Press Enter to close…" _
