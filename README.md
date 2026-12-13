# Footage Sorter

A desktop app for Windows and macOS. It sorts multi-camera event footage (main camera + B-roll + photos) into **one timeline per event**, ordered by the **true shoot time**, and groups it by **scene** and **people**.

Original files are only ever **read**. Every file is copied **once** into a separate output folder, and each copy is **verified by checksum**.

**Team guide:** see [HOW_TO_USE.md](HOW_TO_USE.md).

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
**One-click installers (recommended):** download from **Releases**. A Windows setup `.exe` and Mac `.dmg` files (Apple Silicon / Intel) are built automatically by GitHub Actions, with FFmpeg, ExifTool and the face models bundled.

**Making a new release:** bump `__version__` in `footage_sorter/__init__.py` and commit. Then on GitHub go to **Releases → Draft a new release**, type a new tag (e.g. `v1.1.1`), and click **Publish release**.
The workflow `.github/workflows/build-installers.yml` builds all three files on Windows and macOS runners, self-tests each built app (`selftest`: FFmpeg, ExifTool, frame sampling, face models), and attaches them to the Release. You can also run it by hand from the Actions tab.

**From source (backup):**
- **Windows:** `Install (Windows).bat` installs Python 3.13, FFmpeg and ExifTool via winget, the libraries, GPU support if an NVIDIA card is found, the face model, and a desktop shortcut.
- **macOS:** `Install (Mac).command` uses Homebrew to install python@3.13, python-tk, ffmpeg and exiftool, then the libraries and the face model.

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
