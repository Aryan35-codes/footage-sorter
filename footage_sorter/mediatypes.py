"""File classification: what is a video, a photo, a sidecar, a proxy, or unsupported."""
from __future__ import annotations

import re
from pathlib import Path

VIDEO_EXT = {
    ".mp4", ".mov", ".m4v", ".mts", ".m2ts", ".mxf", ".avi", ".mkv", ".3gp",
    ".mpg", ".mpeg", ".wmv", ".insv", ".360",
}
PHOTO_EXT = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".heic", ".heif", ".webp", ".bmp"}
RAW_PHOTO_EXT = {
    ".arw", ".srf", ".sr2", ".cr2", ".cr3", ".crw", ".nef", ".nrw", ".dng", ".raf",
    ".orf", ".rw2", ".pef", ".srw", ".3fr", ".iiq", ".x3f", ".erf", ".kdc", ".mrw",
}
# Media formats we know about but cannot analyse -> user gets a "please convert" notice.
UNSUPPORTED_MEDIA_EXT = {
    ".braw", ".r3d", ".ari", ".arx", ".crm", ".cine", ".dpx", ".exr", ".rmf", ".vrw",
    ".prores_raw",
}
# Files that travel with footage. Never treated as media, never reported.
SIDECAR_EXT = {
    ".xml", ".thm", ".xmp", ".lrv", ".lrf", ".bim", ".cpi", ".mpl", ".bdm", ".ind",
    ".bin", ".dat", ".cif", ".smi", ".ppn", ".wav_meta", ".srt", ".txt", ".log",
    ".ds_store", ".ini", ".db", ".json", ".csv", ".html", ".url", ".lnk",
}
AUDIO_EXT = {".wav", ".mp3", ".m4a", ".aac", ".flac", ".aif", ".aiff"}

_SONY_PROXY = re.compile(r"^C\d{4}S\d{2}\.MP4$", re.IGNORECASE)


def classify(path: Path) -> str:
    """Return one of: video, photo, raw, unsupported, audio, ignore."""
    name = path.name
    if name.startswith("._") or name.startswith("."):
        return "ignore"  # macOS resource forks / hidden files
    ext = path.suffix.lower()
    if ext in VIDEO_EXT:
        if is_proxy_file(path):
            return "ignore"
        return "video"
    if ext in PHOTO_EXT:
        return "photo"
    if ext in RAW_PHOTO_EXT:
        return "raw"
    if ext in UNSUPPORTED_MEDIA_EXT:
        return "unsupported"
    if ext in AUDIO_EXT:
        return "audio"
    return "ignore"


def is_proxy_file(path: Path) -> bool:
    """Sony records low-res proxies as PRIVATE/M4ROOT/SUB/C0001S03.MP4."""
    parent = path.parent.name.upper()
    return parent == "SUB" and bool(_SONY_PROXY.match(path.name))


def find_proxy(path: Path) -> Path | None:
    """Find a camera-made low-res proxy for a clip (faster to read frames from)."""
    try:
        # GoPro .LRV / DJI .LRF next to the clip
        for ext in (".LRV", ".lrv", ".LRF", ".lrf"):
            cand = path.with_suffix(ext)
            if cand.exists():
                return cand
        # GoPro names proxies GL010123.LRV for GX010123.MP4
        if len(path.stem) >= 2 and path.stem[:2].upper() in ("GX", "GH"):
            cand = path.with_name("GL" + path.stem[2:] + ".LRV")
            if cand.exists():
                return cand
        # Sony: CLIP/C0001.MP4 -> SUB/C0001S03.MP4
        if path.parent.name.upper() == "CLIP":
            sub = path.parent.parent / "SUB"
            if sub.is_dir():
                for cand in sub.glob(path.stem + "S*.MP4"):
                    return cand
    except OSError:
        return None
    return None


def find_sony_xml(path: Path) -> Path | None:
    """Sony writes CLIP/C0001M01.XML next to CLIP/C0001.MP4 with exact creation date + timezone."""
    try:
        for cand in path.parent.glob(path.stem + "M0*.XML"):
            return cand
        for cand in path.parent.glob(path.stem + "M0*.xml"):
            return cand
    except OSError:
        return None
    return None
