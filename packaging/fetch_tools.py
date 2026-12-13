"""Download the tools bundled inside the one-click app (run by the GitHub build, per platform).

Creates packaging/build_resources/
  tools/    Windows: ffmpeg.exe, ffprobe.exe, exiftool.exe + exiftool_files/
            macOS:   ffmpeg, ffprobe, exiftool/ (Perl script + lib, runs on the system Perl)
  models/   face_recognition_sface_2021dec.onnx (checksum verified)
"""
from __future__ import annotations

import hashlib
import io
import os
import platform
import shutil
import stat
import subprocess
import sys
import tarfile
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "build_resources"
TOOLS = OUT / "tools"
MODELS = OUT / "models"

SFACE_URL = "https://github.com/opencv/opencv_zoo/raw/main/models/face_recognition_sface/face_recognition_sface_2021dec.onnx"
SFACE_SHA = "0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79"


def curl(url: str) -> bytes:
    exe = shutil.which("curl") or shutil.which("curl.exe")
    if not exe:
        raise IOError("curl not available")
    r = subprocess.run([exe, "-fsSL", "--retry", "3", "--max-time", "600", url], capture_output=True)
    if r.returncode != 0:
        raise IOError(f"curl exit {r.returncode}: {r.stderr.decode(errors='replace').strip()[:200]}")
    return r.stdout


def get(urls, what: str, min_size: int = 1000) -> bytes:
    if isinstance(urls, str):
        urls = [urls]
    last = None
    for url in urls:
        try:
            print(f"  downloading {what}: {url}", flush=True)
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (FootageSorter build)"})
                with urllib.request.urlopen(req, timeout=300) as r:
                    data = r.read()
            except urllib.error.HTTPError as exc:
                # some hosts refuse Python's client; retry with curl (present on all CI runners)
                print(f"    {exc}; retrying with curl", flush=True)
                data = curl(url)
            if len(data) < min_size:
                raise IOError(f"too small ({len(data)} bytes)")
            return data
        except Exception as exc:  # try the next mirror
            print(f"    failed: {exc}", flush=True)
            last = exc
    raise SystemExit(f"Could not download {what}: {last}")


def make_exec(p: Path):
    p.chmod(p.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def exiftool_versions(kind: str) -> list:
    """Released versions to try, newest first.

    ver.txt can name a test build whose files are not published yet, so the
    versions linked on the ExifTool home page come first."""
    import re
    pattern = r"exiftool-(\d+\.\d+)_64\.zip" if kind == "win" else r"Image-ExifTool-(\d+\.\d+)\.tar\.gz"
    found = []
    try:
        page = get(["https://exiftool.org/"], "ExifTool home page").decode("utf-8", "replace")
        found += re.findall(pattern, page)
        print(f"    home page: {len(page)} chars, versions linked: {sorted(set(found))}", flush=True)
    except SystemExit as exc:
        print(f"    {exc}", flush=True)
    try:
        ver = get(["https://exiftool.org/ver.txt"], "ExifTool version", min_size=3).decode().strip()
        if re.fullmatch(r"\d+\.\d+", ver):
            found.append(ver)
    except SystemExit as exc:
        print(f"    {exc}", flush=True)
    # ver.txt can be ahead of the published files: also step back a few releases
    for v in list(found):
        major, minor = v.split(".")
        for back in range(1, 13):
            m = int(minor) - back
            if m >= 0:
                found.append(f"{major}.{m:0{len(minor)}d}")
    out = []
    for v in found:
        if v not in out:
            out.append(v)
    if not out:
        raise SystemExit("Could not find an ExifTool version to download")
    return out


def get_exiftool(kind: str) -> bytes:
    for v in exiftool_versions(kind):
        if kind == "win":
            urls = [f"https://exiftool.org/exiftool-{v}_64.zip",
                    f"https://sourceforge.net/projects/exiftool/files/exiftool-{v}_64.zip/download"]
        else:
            urls = [f"https://exiftool.org/Image-ExifTool-{v}.tar.gz",
                    f"https://github.com/exiftool/exiftool/archive/refs/tags/{v}.tar.gz",
                    f"https://sourceforge.net/projects/exiftool/files/Image-ExifTool-{v}.tar.gz/download"]
        try:
            return get(urls, f"ExifTool {v}")
        except SystemExit as exc:
            print(f"    {exc}", flush=True)
    raise SystemExit("Could not download ExifTool")


def windows():
    z = zipfile.ZipFile(io.BytesIO(get(
        "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-lgpl.zip", "FFmpeg")))
    for member in z.namelist():
        name = member.rsplit("/", 1)[-1]
        if name in ("ffmpeg.exe", "ffprobe.exe") and "/bin/" in member:
            (TOOLS / name).write_bytes(z.read(member))
        if name.upper() == "LICENSE.TXT" and member.count("/") == 1:
            (TOOLS / "FFMPEG_LICENSE.txt").write_bytes(z.read(member))
    z = zipfile.ZipFile(io.BytesIO(get_exiftool("win")))
    for member in z.namelist():
        if member.endswith("/"):
            continue
        parts = member.split("/")
        if parts[-1] == "exiftool(-k).exe":
            (TOOLS / "exiftool.exe").write_bytes(z.read(member))
        elif "exiftool_files" in parts:
            rel = Path(*parts[parts.index("exiftool_files"):])
            (TOOLS / rel).parent.mkdir(parents=True, exist_ok=True)
            (TOOLS / rel).write_bytes(z.read(member))
    assert (TOOLS / "exiftool.exe").is_file() and (TOOLS / "exiftool_files").is_dir(), "ExifTool layout changed"


def mac():
    arch = os.environ.get("ARCH") or ("arm64" if platform.machine() == "arm64" else "amd64")
    for tool in ("ffmpeg", "ffprobe"):
        urls = [f"https://ffmpeg.martin-riedl.de/redirect/latest/macos/{arch}/release/{tool}.zip"]
        if arch == "amd64":
            urls.append(f"https://evermeet.cx/ffmpeg/getrelease/{tool}/zip" if tool == "ffprobe"
                        else "https://evermeet.cx/ffmpeg/getrelease/zip")
        z = zipfile.ZipFile(io.BytesIO(get(urls, tool)))
        member = next(m for m in z.namelist() if m.rsplit("/", 1)[-1] == tool)
        (TOOLS / tool).write_bytes(z.read(member))
        make_exec(TOOLS / tool)
    data = get_exiftool("mac")
    dest = TOOLS / "exiftool"
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as t:
        for m in t.getmembers():
            parts = m.name.split("/")[1:]
            if not parts or not m.isfile():
                continue
            if parts[0] == "exiftool" and len(parts) == 1:
                (dest).mkdir(parents=True, exist_ok=True)
                (dest / "exiftool").write_bytes(t.extractfile(m).read())
                make_exec(dest / "exiftool")
            elif parts[0] == "lib":
                p = dest.joinpath(*parts)
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(t.extractfile(m).read())
    assert (dest / "exiftool").is_file() and (dest / "lib" / "Image" / "ExifTool.pm").is_file(), "ExifTool layout changed"


def models():
    data = get(SFACE_URL, "SFace face model")
    if hashlib.sha256(data).hexdigest() != SFACE_SHA:
        raise SystemExit("SFace checksum mismatch")
    (MODELS / "face_recognition_sface_2021dec.onnx").write_bytes(data)


def main():
    if OUT.exists():
        shutil.rmtree(OUT)
    TOOLS.mkdir(parents=True)
    MODELS.mkdir(parents=True)
    if sys.platform == "win32":
        windows()
    elif sys.platform == "darwin":
        mac()
    else:
        print("  Linux: using ffmpeg/exiftool installed on the system (not bundled)")
    models()
    (TOOLS / "README.txt").write_text(
        "Bundled third-party programs (run as separate programs):\n"
        "- FFmpeg (https://ffmpeg.org) - LGPL/GPL, see FFMPEG_LICENSE.txt where present. Source: https://ffmpeg.org/download.html\n"
        "- ExifTool by Phil Harvey (https://exiftool.org) - Perl Artistic License / GPL\n", encoding="utf-8")
    for p in sorted(OUT.rglob("*")):
        if p.is_file() and p.stat().st_size > 1_000_000:
            print(f"  {p.relative_to(OUT)}  {p.stat().st_size / 1e6:.1f} MB")
    print("Bundled tools ready.")


if __name__ == "__main__":
    main()
