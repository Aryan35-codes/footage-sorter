"""Verified copying. Sources are opened read-only; nothing is ever written next to them."""
from __future__ import annotations

import hashlib
import os
import shutil
from datetime import datetime
from pathlib import Path

CHUNK = 8 * 1024 * 1024

try:
    import xxhash

    def _hasher():
        return xxhash.xxh3_128()
    HASH_NAME = "xxh3-128"
except ImportError:  # pragma: no cover
    def _hasher():
        return hashlib.blake2b(digest_size=16)
    HASH_NAME = "blake2b-128"


class SafetyError(RuntimeError):
    pass


def is_inside(child: Path, parent: Path) -> bool:
    try:
        child = Path(os.path.realpath(child))
        parent = Path(os.path.realpath(parent))
        return child == parent or parent in child.parents
    except OSError:
        return False


def check_output_location(output_root: Path, sources: list[Path]) -> None:
    for s in sources:
        if is_inside(output_root, s):
            raise SafetyError(f"The output folder is inside a source folder ({s}). Choose a folder outside your footage folders.")
        if is_inside(s, output_root):
            raise SafetyError(f"The source folder {s} is inside the output folder. Keep footage and sorted output separate.")


def hash_file(path: Path) -> str:
    h = _hasher()
    with open(path, "rb") as f:
        while True:
            b = f.read(CHUNK)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def copy_verified(src: Path, dst: Path, shoot_time: datetime | None, sources: list[Path], cancel=None) -> str:
    """Copy src -> dst, verify by re-reading dst. Returns checksum. Raises on mismatch."""
    for s in sources:
        if is_inside(dst, s):
            raise SafetyError(f"Refusing to write inside a source folder: {dst}")
    dst.parent.mkdir(parents=True, exist_ok=True)
    part = dst.with_name(dst.name + ".part")
    for attempt in (1, 2):
        h = _hasher()
        with open(src, "rb") as fi, open(part, "wb") as fo:  # source: read-only
            while True:
                if cancel and cancel.is_set():
                    fo.close()
                    part.unlink(missing_ok=True)
                    raise InterruptedError("Cancelled")
                b = fi.read(CHUNK)
                if not b:
                    break
                h.update(b)
                fo.write(b)
            fo.flush()
            os.fsync(fo.fileno())
        src_hash = h.hexdigest()
        if hash_file(part) == src_hash:
            os.replace(part, dst)
            if shoot_time:
                ts = shoot_time.timestamp()
                os.utime(dst, (ts, ts))  # the COPY's modified date = true shoot time
            return src_hash
        part.unlink(missing_ok=True)
    raise IOError(f"Copy verification failed twice for {src}")


def unique_path(path: Path, taken: set) -> Path:
    cand = path
    n = 2
    while cand.exists() or str(cand).lower() in taken:
        cand = path.with_name(f"{path.stem}_{n}{path.suffix}")
        n += 1
    taken.add(str(cand).lower())
    return cand


def free_space(path: Path) -> int:
    p = Path(path)
    while not p.exists() and p != p.parent:
        p = p.parent
    return shutil.disk_usage(p).free
