"""Pull a few small frames per clip (never the whole video). Read-only."""
from __future__ import annotations

import os
import subprocess
import tempfile
from pathlib import Path

import cv2
import numpy as np

from . import mediatypes
from .metadata import MediaItem
from .tools import Hardware, exiftool_cmd, find_tool, run


def sample_points(duration: float, n: int) -> list[float]:
    if duration <= 0:
        return [0.0]
    if duration < 2:
        return [min(0.5, duration / 2)]
    if n == 1:
        return [duration * 0.5]
    if n == 2:
        return [duration * 0.15, duration * 0.7]
    if n == 3:
        return [duration * 0.1, duration * 0.5, duration * 0.9]
    return [duration * (i + 0.5) / n for i in range(n)]


def _decode_bmp(data: bytes):
    if not data:
        return None
    arr = np.frombuffer(data, dtype=np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    return img


def video_frames(path: str, duration: float, n: int, width: int, hw: Hardware) -> list:
    ffmpeg = find_tool("ffmpeg")
    if not ffmpeg:
        return []
    src = mediatypes.find_proxy(Path(path))
    src = str(src) if src else path
    frames = []
    accel_ok = hw.ffmpeg_hwaccel is not None
    for t in sample_points(duration, n):
        img = None
        attempts = []
        if accel_ok:
            attempts.append(("hw", True))
        attempts += [("key", False), ("exact", False)]
        for mode, use_hw in attempts:
            cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin"]
            if use_hw:
                cmd += ["-hwaccel", hw.ffmpeg_hwaccel]
            if mode in ("hw", "key"):
                cmd += ["-skip_frame", "nokey"]  # only decode keyframes: much faster
            cmd += ["-ss", f"{t:.3f}", "-i", src, "-map", "0:v:0", "-frames:v", "1",
                    "-vf", f"scale={width}:-2", "-f", "image2pipe", "-c:v", "bmp", "-"]
            try:
                res = run(cmd, timeout=120)
                img = _decode_bmp(res.stdout)
            except (OSError, subprocess.SubprocessError):
                img = None
            if img is not None:
                break
            if use_hw:
                accel_ok = False  # this file does not decode on the GPU; stay on CPU
        if img is not None:
            frames.append(img)
    return frames


def _read_bytes(path: str) -> bytes:
    with open(path, "rb") as f:  # read-only
        return f.read()


def _downscale(img, width: int):
    if img is None:
        return None
    h, w = img.shape[:2]
    if w > width:
        img = cv2.resize(img, (width, max(1, int(h * width / w))), interpolation=cv2.INTER_AREA)
    return img


def photo_frame(it: MediaItem, width: int):
    ext = Path(it.path).suffix.lower()
    if ext in (".heic", ".heif"):
        try:
            import pillow_heif
            from PIL import Image
            pillow_heif.register_heif_opener()
            with Image.open(it.path) as im:
                im.draft("RGB", (width, width))
                im = im.convert("RGB")
                im.thumbnail((width, width * 2))
                return cv2.cvtColor(np.asarray(im), cv2.COLOR_RGB2BGR)
        except Exception:
            return None
    try:
        data = _read_bytes(it.path)
    except OSError:
        return None
    arr = np.frombuffer(data, dtype=np.uint8)
    w0 = int(it.meta.get("ImageWidth") or 0)
    flag = cv2.IMREAD_COLOR
    if w0 >= width * 8:
        flag = cv2.IMREAD_REDUCED_COLOR_8
    elif w0 >= width * 4:
        flag = cv2.IMREAD_REDUCED_COLOR_4
    elif w0 >= width * 2:
        flag = cv2.IMREAD_REDUCED_COLOR_2
    img = cv2.imdecode(arr, flag)
    if img is None:
        img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    return _downscale(img, width)


def raw_previews(items: list[MediaItem], width: int) -> dict:
    """Extract the JPEG preview embedded in RAW files with ExifTool (no RAW decoding)."""
    exiftool = exiftool_cmd()
    out = {}
    if not exiftool or not items:
        return out
    for tag in ("JpgFromRaw", "PreviewImage", "ThumbnailImage"):
        todo = [it for it in items if it.path not in out]
        # batches with unique file names, so each preview maps back to exactly one file
        batches: list[list[MediaItem]] = []
        for it in todo:
            stem = Path(it.path).stem.lower()
            for b in batches:
                if stem not in {Path(x.path).stem.lower() for x in b}:
                    b.append(it)
                    break
            else:
                batches.append([it])
        for batch in batches:
            with tempfile.TemporaryDirectory(prefix="fs_prev_") as tmp:
                fd, argfile = tempfile.mkstemp(suffix=".args", text=True, dir=tmp)
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    lines = ["-charset", "filename=utf8", "-b", f"-{tag}", "-q", "-q",
                             "-W", os.path.join(tmp, "%f.jpg")]
                    f.write("\n".join(lines + [it.path for it in batch]) + "\n")
                try:
                    run([*exiftool, "-@", argfile], timeout=900)
                except (OSError, subprocess.SubprocessError):
                    continue
                for it in batch:
                    p = Path(tmp) / (Path(it.path).stem + ".jpg")
                    if p.is_file() and p.stat().st_size > 1000:
                        img = cv2.imdecode(np.frombuffer(p.read_bytes(), np.uint8), cv2.IMREAD_REDUCED_COLOR_2)
                        if img is not None:
                            out[it.path] = _downscale(img, width)
    return out


def extract(it: MediaItem, n: int, width: int, hw: Hardware, raw_cache: dict | None = None) -> list:
    if it.kind == "video":
        return video_frames(it.path, it.duration, n, width, hw)
    if it.kind == "photo":
        img = photo_frame(it, width)
        return [img] if img is not None else []
    if it.kind == "raw":
        img = (raw_cache or {}).get(it.path)
        return [img] if img is not None else []
    return []
