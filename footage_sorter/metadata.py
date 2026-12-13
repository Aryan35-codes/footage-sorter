"""Read-only metadata extraction (ExifTool first, FFprobe / Pillow as fallback)."""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from . import mediatypes
from .tools import exiftool_cmd, find_tool, run

EXIF_TAGS = [
    "SubSecDateTimeOriginal", "DateTimeOriginal", "SubSecTimeOriginal", "OffsetTimeOriginal",
    "OffsetTime", "CreateDate", "MediaCreateDate", "TrackCreateDate", "CreationDate",
    "DateTimeCreated", "GPSDateTime",
    "Make", "Model", "SerialNumber", "InternalSerialNumber", "BodySerialNumber",
    "CameraSerialNumber", "DeviceSerialNo",
    "Duration#", "ImageWidth#", "ImageHeight#", "VideoFrameRate#", "Rotation#",
    "GPSLatitude#", "GPSLongitude#", "TimeCode", "StartTimecode", "MIMEType",
]

HEAD_TAIL = 256 * 1024  # bytes read from start + end of a file for its fingerprint


@dataclass
class MediaItem:
    path: str
    kind: str                       # video | photo | raw | audio | unsupported
    size: int = 0
    mtime: float = 0.0              # file-system modified time (epoch)
    source_root: str = ""
    fingerprint: str = ""
    meta: dict = field(default_factory=dict)
    # filled later
    camera_key: str = ""
    camera_label: str = ""
    raw_time: datetime | None = None    # camera clock time (local, naive), before offsets
    time_source: str = ""
    confidence: str = "low"            # high | medium | low
    flags: list = field(default_factory=list)
    shoot_time: datetime | None = None  # after camera offset
    duration: float = 0.0
    already_in: str = ""               # event folder name if already sorted earlier
    readable: bool = True

    @property
    def name(self) -> str:
        return Path(self.path).name

    @property
    def end_time(self) -> datetime | None:
        if self.shoot_time is None:
            return None
        from datetime import timedelta
        return self.shoot_time + timedelta(seconds=self.duration or 0)


# ---------------------------------------------------------------- scanning

def scan_folder(root: Path, progress=None, cancel=None) -> tuple[list[MediaItem], list[str]]:
    """Walk a source folder (read-only). Returns (media items, unsupported file paths)."""
    items: list[MediaItem] = []
    unsupported: list[str] = []
    count = 0
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if not d.startswith(".") and d not in ("$RECYCLE.BIN", "System Volume Information")]
        for fn in filenames:
            if cancel and cancel.is_set():
                return items, unsupported
            p = Path(dirpath) / fn
            kind = mediatypes.classify(p)
            if kind == "ignore":
                continue
            if kind == "unsupported":
                unsupported.append(str(p))
                continue
            try:
                st = p.stat()
            except OSError:
                continue
            if st.st_size == 0:
                continue
            items.append(MediaItem(path=str(p), kind=kind, size=st.st_size, mtime=st.st_mtime, source_root=str(root)))
            count += 1
            if progress and count % 200 == 0:
                progress(f"Found {count} media files…")
    return items, unsupported


def fingerprint(path: str, size: int) -> str:
    """Fast identity of a file: size + hash of first and last 256 KB (reads only)."""
    h = hashlib.blake2b(digest_size=16)
    h.update(str(size).encode())
    with open(path, "rb") as f:
        h.update(f.read(HEAD_TAIL))
        if size > 2 * HEAD_TAIL:
            f.seek(size - HEAD_TAIL)
            h.update(f.read(HEAD_TAIL))
    return h.hexdigest()


# ---------------------------------------------------------------- exiftool

def read_metadata(items: list[MediaItem], progress=None, cancel=None, chunk: int = 300) -> None:
    exiftool = exiftool_cmd()
    if exiftool:
        _read_with_exiftool(exiftool, items, progress, cancel, chunk)
    else:
        _read_fallback(items, progress, cancel)
    for it in items:
        if it.kind == "video":
            xml = mediatypes.find_sony_xml(Path(it.path))
            if xml:
                it.meta.update(parse_sony_xml(xml))
        it.duration = _num(it.meta.get("Duration")) or 0.0


def _read_with_exiftool(exiftool, items, progress, cancel, chunk):
    args = ["-json", "-charset", "filename=utf8", "-api", "LargeFileSupport=1", "-q", "-q"]
    args += [f"-{t}" for t in EXIF_TAGS]
    for start in range(0, len(items), chunk):
        if cancel and cancel.is_set():
            return
        batch = items[start:start + chunk]
        fd, argfile = tempfile.mkstemp(suffix=".args", text=True)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write("\n".join(args + [it.path for it in batch]) + "\n")
            res = run([*exiftool, "-@", argfile], timeout=600)
            out = res.stdout.decode("utf-8", "replace").strip()
            data = json.loads(out) if out.startswith("[") else []
        except (OSError, ValueError) as exc:
            data = []
            if progress:
                progress(f"ExifTool problem: {exc}")
        finally:
            try:
                os.unlink(argfile)
            except OSError:
                pass
        by_path = {os.path.normcase(os.path.normpath(d.get("SourceFile", ""))): d for d in data}
        for it in batch:
            d = by_path.get(os.path.normcase(os.path.normpath(it.path)), {})
            d.pop("SourceFile", None)
            it.meta.update(d)
        if progress:
            progress(f"Read metadata {min(start + chunk, len(items))}/{len(items)}")


def _read_fallback(items, progress, cancel):
    """Without ExifTool: ffprobe for video, Pillow EXIF for photos (less complete)."""
    ffprobe = find_tool("ffprobe")
    for i, it in enumerate(items):
        if cancel and cancel.is_set():
            return
        if it.kind in ("video", "audio") and ffprobe:
            try:
                res = run([ffprobe, "-v", "quiet", "-print_format", "json", "-show_format", "-show_streams", it.path], timeout=60)
                d = json.loads(res.stdout or b"{}")
                tags = {k.lower(): v for k, v in (d.get("format", {}).get("tags") or {}).items()}
                if "com.apple.quicktime.creationdate" in tags:
                    it.meta["CreationDate"] = tags["com.apple.quicktime.creationdate"]
                if "creation_time" in tags:
                    # ffprobe reports QuickTime dates as UTC ISO strings
                    it.meta["CreateDate"] = tags["creation_time"].replace("-", ":", 2).replace("T", " ").rstrip("Z").split(".")[0]
                if "com.apple.quicktime.make" in tags:
                    it.meta["Make"] = tags["com.apple.quicktime.make"]
                if "com.apple.quicktime.model" in tags:
                    it.meta["Model"] = tags["com.apple.quicktime.model"]
                if "timecode" in tags:
                    it.meta["TimeCode"] = tags["timecode"]
                it.meta["Duration"] = float(d.get("format", {}).get("duration") or 0)
            except (OSError, ValueError):
                pass
        elif it.kind == "photo":
            try:
                from PIL import Image
                with Image.open(it.path) as im:
                    ex = im.getexif()
                    sub = ex.get_ifd(0x8769)
                    if sub.get(36867):
                        it.meta["DateTimeOriginal"] = sub.get(36867)
                    if sub.get(36881):
                        it.meta["OffsetTimeOriginal"] = sub.get(36881)
                    if ex.get(271):
                        it.meta["Make"] = ex.get(271)
                    if ex.get(272):
                        it.meta["Model"] = ex.get(272)
                    if sub.get(42033):
                        it.meta["SerialNumber"] = sub.get(42033)
                    it.meta["ImageWidth"], it.meta["ImageHeight"] = im.size
            except Exception:
                pass
        if progress and i % 100 == 0:
            progress(f"Read metadata {i}/{len(items)}")


_XML_ATTR = re.compile(r'<(\w+)\s+([^>]*?)/?>')
_KV = re.compile(r'(\w+)="([^"]*)"')


def parse_sony_xml(path: Path) -> dict:
    """Pull CreationDate (with timezone), camera model & serial from a Sony clip XML."""
    out: dict = {}
    try:
        text = path.read_text(encoding="utf-8", errors="replace")[:20000]
    except OSError:
        return out
    for tag, attrs in _XML_ATTR.findall(text):
        kv = dict(_KV.findall(attrs))
        if tag == "CreationDate" and "value" in kv:
            out["XmlCreationDate"] = kv["value"]
        elif tag == "Device":
            if kv.get("manufacturer"):
                out.setdefault("Make", kv["manufacturer"])
            if kv.get("modelName"):
                out.setdefault("Model", kv["modelName"])
            if kv.get("serialNo"):
                out["SerialNumber"] = kv["serialNo"]
        elif tag == "LtcChange" and kv.get("frameCount") == "0" and "value" in kv:
            out.setdefault("XmlStartTimecode", kv["value"])
    return out


def _num(v) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def camera_identity(it: MediaItem) -> tuple[str, str, str, str]:
    """(key, make, model, serial). Same make+model+serial = same physical camera."""
    m = it.meta
    make = str(m.get("Make") or "").strip()
    model = str(m.get("Model") or "").strip()
    serial = ""
    for k in ("SerialNumber", "BodySerialNumber", "CameraSerialNumber", "InternalSerialNumber", "DeviceSerialNo"):
        if m.get(k):
            serial = str(m[k]).strip()
            break
    if make and model and model.lower().startswith(make.lower()):
        model = model[len(make):].strip() or model
    if not make and not model:
        # Unknown camera: use the top folder inside the source as identity (e.g. "CamB")
        rel = Path(it.path).relative_to(it.source_root) if it.source_root else Path(it.path)
        top = rel.parts[0] if len(rel.parts) > 1 else Path(it.source_root).name
        return f"folder:{top}", "", f"Unknown ({top})", ""
    return f"{make}|{model}|{serial}", make, model, serial


def mtime_local(it: MediaItem) -> datetime:
    return datetime.fromtimestamp(it.mtime)
