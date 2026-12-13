# Footage Sorter

A desktop app for Windows and macOS. It sorts multi-camera event footage (main camera + B-roll + photos) into **one timeline per event**, ordered by the **true shoot time**, and groups it by **scene** and **people**.

Original files are only ever **read**. Every file is copied **once** into a separate output folder, and each copy is **verified by checksum**.

**Team guide:** see [HOW_TO_USE.md](HOW_TO_USE.md).

## ⬇ Download

[![Download for Windows](https://img.shields.io/badge/Download-Windows%2010%2F11-0078D6?style=for-the-badge&logo=windows&logoColor=white)](https://github.com/Aryan35-codes/footage-sorter/releases/latest/download/FootageSorter-Windows-Setup.exe)
[![Download for Mac (Apple Silicon)](https://img.shields.io/badge/Download-Mac%20Apple%20Silicon%20(M1%E2%80%93M4)-111111?style=for-the-badge&logo=apple&logoColor=white)](https://github.com/Aryan35-codes/footage-sorter/releases/latest/download/FootageSorter-Mac-AppleSilicon.dmg)
[![Download for Mac (Intel)](https://img.shields.io/badge/Download-Mac%20Intel-555555?style=for-the-badge&logo=apple&logoColor=white)](https://github.com/Aryan35-codes/footage-sorter/releases/latest/download/FootageSorter-Mac-Intel.dmg)

- **Which Mac do I have?** Apple menu → **About This Mac**. "Chip: Apple M…" = Apple Silicon; "Processor: Intel…" = Intel.
- **Windows:** double-click the downloaded file → Next → Install. If you see *"Windows protected your PC"*: **More info → Run anyway** (first time only).
- **Mac:** open the `.dmg` and drag **Footage Sorter** onto **Applications**. First launch: right-click the app → **Open** → **Open** (or System Settings → Privacy & Security → **Open Anyway**).
- Everything is included (FFmpeg, ExifTool, face models). Nothing else to install. All versions: [Releases](https://github.com/Aryan35-codes/footage-sorter/releases).

**Backup: run from source.** [![Download source ZIP](https://img.shields.io/badge/Download-Source%20ZIP-6e7781?style=flat-square&logo=github)](https://github.com/Aryan35-codes/footage-sorter/archive/refs/heads/main.zip)
Unzip it, then double-click `Install (Windows).bat` or `Install (Mac).command` (it installs Python, FFmpeg and ExifTool for you).

## Features
- **True shoot time** from inside the file, never the "date created" that copying resets. Trust ladder:
  camera XML with timezone (Sony) → EXIF DateTimeOriginal (+OffsetTime) → QuickTime CreateDate (decided per camera whether the camera wrote UTC or local time) → date in the filename → file date (flagged, goes to `_Needs_Review`).
- **Copy-date detection:** a batch of files whose only date is the copy time is flagged.
- **Camera clock correction:** cameras are identified by make + model + serial number. The app suggests an offset by lining up clip starts and stops against the main camera. Offsets are remembered for Day 2.
- **Scenes:** time window + a light "look" fingerprint (colour palette + layout) + shared people. Scene IDs stay stable when footage is added later.
- **People:** YuNet face detection + SFace face recognition (ONNX). Incremental clustering, with naming and merging in the app.
- **Low compute:** 2–6 keyframes per clip (only keyframes are decoded), camera proxies (Sony SUB, GoPro LRV, DJI LRF) and RAW embedded previews when available, multi-threaded, cached per file.
- **Hardware:** NVIDIA via FFmpeg CUDA decode + ONNX Runtime CUDA. Apple silicon via VideoToolbox + CoreML. Otherwise CPU.
- **Events:** one folder per event, multi-day events in one folder (a shoot day runs 5 am → 5 am), add-to-existing suggestions, duplicate skipping.
- **Outputs:** `Timeline/`, `_Needs_Review/`, `Catalogue.html` (filters + multicam lanes), `shoot_log.csv`, Premiere FCP7-XML bins, Resolve metadata CSV, and an unsupported-format notice.
- **Watch folders:** new footage triggers a prompt to sort it.

## Install
Use the **Download** buttons at the top. The installers are built by GitHub Actions with FFmpeg, ExifTool and the face models bundled.

**From source (backup):**
- **Windows:** `Install (Windows).bat` installs Python 3.13, FFmpeg and ExifTool via winget, the libraries, GPU support if an NVIDIA card is found, the face model, and a desktop shortcut.
- **macOS:** `Install (Mac).command` uses Homebrew to install python@3.13, python-tk, ffmpeg and exiftool, then the libraries and the face model.

**Making a new release (maintainers):** bump `__version__` in `footage_sorter/__init__.py` and commit. Then on GitHub go to **Releases → Draft a new release**, type a new tag (e.g. `v1.1.1`), and click **Publish release**.
The workflow `.github/workflows/build-installers.yml` builds all three installers, self-tests each built app, and attaches them to the Release. The Download buttons always point to the newest release.

## Command line (optional)
```bash
python -m footage_sorter info
python -m footage_sorter sort --source /Volumes/CARD1 --output /Volumes/Drive/Sorted --event "Sharma Wedding" --dry-run
python -m footage_sorter          # opens the app window
```

## Project layout
```
footage_sorter/
  metadata.py     scan (read-only), ExifTool batch read, Sony XML, camera identity, fingerprints
  timeresolve.py  true shoot time, UTC/local per camera, copy-date flags, offset suggestion, shoot days
  frames.py       keyframe sampling (GPU→CPU fallback), photo/RAW previews
  vision.py       scene fingerprint, face detection + embeddings, model download
  grouping.py     incremental scene + people clustering (stable IDs)
  events.py       event folders + database (Catalogue_files/event.json)
  copier.py       verified copy, safety guards (never writes inside a source)
  engine.py       pipeline: scan → plan → analyse → commit
  catalogue.py    Catalogue.html
  exports.py      shoot_log.csv, Premiere XML, Resolve CSV, unsupported notice
  gui.py          Tkinter app
  cli.py          command line (+ selftest)
packaging/        one-click app build: PyInstaller spec, tool downloader, Inno Setup script, DMG script, icons
.github/workflows/build-installers.yml   builds Windows .exe + Mac .dmg on GitHub
models/face_detection_yunet.onnx   (bundled, BSD-3)
tests/            synthetic multi-camera footage generator + end-to-end tests
```

## Tests
```bash
pip install -r requirements.txt pytest
TZ=Asia/Kolkata python -m pytest tests -q
# with people recognition (needs 3 face photos: person A twice, person B once):
FACE_IMAGES=a1.jpg,a2.jpg,b.jpg TZ=Asia/Kolkata python -m pytest tests -q
```
The end-to-end test hashes the whole source folder before and after sorting and fails if a single byte or modified time changed.

## Data & privacy
Everything runs locally. Face data stays in each event's `Catalogue_files/` folder. Delete that folder to remove it.
