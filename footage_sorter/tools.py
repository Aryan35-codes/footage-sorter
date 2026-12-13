"""Locate external tools (ExifTool, FFmpeg) and detect GPU acceleration."""
from __future__ import annotations

import functools
import os
import platform
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

from .config import APP_DIR

# Hide console windows for child processes on Windows.
CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


def run(cmd, **kw) -> subprocess.CompletedProcess:
    kw.setdefault("capture_output", True)
    if sys.platform == "win32":
        kw.setdefault("creationflags", CREATE_NO_WINDOW)
    return subprocess.run(cmd, **kw)


def _candidates(name: str) -> list[Path]:
    exe = name + (".exe" if sys.platform == "win32" else "")
    c = [APP_DIR / "tools" / exe, APP_DIR / "tools" / name / exe]
    if sys.platform == "win32":
        local = Path(os.environ.get("LOCALAPPDATA", ""))
        pf = Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
        c += [
            local / "Microsoft" / "WinGet" / "Links" / exe,
            pf / "ExifTool" / exe,
            pf / "ffmpeg" / "bin" / exe,
        ]
        pkgs = local / "Microsoft" / "WinGet" / "Packages"
        if pkgs.is_dir():
            c += list(pkgs.glob(f"*/**/bin/{exe}"))[:3]
            c += list(pkgs.glob(f"*/{exe}"))[:3]
    elif sys.platform == "darwin":
        c += [Path("/opt/homebrew/bin") / name, Path("/usr/local/bin") / name]
    return c


@functools.lru_cache(maxsize=None)
def find_tool(name: str) -> str | None:
    # 1. tools bundled with the one-click app (known-good versions)
    for p in _candidates(name)[:2]:
        if p.is_file():
            return str(p)
    # 2. installed on the computer
    found = shutil.which(name)
    if found:
        return found
    for p in _candidates(name)[2:]:
        try:
            if p.is_file():
                return str(p)
        except OSError:
            continue
    return None


@dataclass
class Hardware:
    mode: str = "CPU"                 # shown to the user
    detail: str = ""
    ffmpeg_hwaccel: str | None = None  # "cuda" | "videotoolbox" | None
    ort_providers: list = field(default_factory=lambda: ["CPUExecutionProvider"])

    @property
    def label(self) -> str:
        return f"{self.mode} mode" + (f" ({self.detail})" if self.detail else "")


@functools.lru_cache(maxsize=1)
def detect_hardware() -> Hardware:
    hw = Hardware()
    ffmpeg = find_tool("ffmpeg")
    hwaccels = ""
    if ffmpeg:
        try:
            hwaccels = run([ffmpeg, "-hide_banner", "-hwaccels"], text=True, timeout=15).stdout
        except (OSError, subprocess.SubprocessError):
            hwaccels = ""
    try:
        import onnxruntime as ort  # noqa: WPS433
        available = ort.get_available_providers()
    except Exception:  # onnxruntime missing or broken
        available = []

    # NVIDIA
    smi = shutil.which("nvidia-smi")
    if smi or sys.platform == "win32":
        try:
            out = run([smi or "nvidia-smi", "-L"], text=True, timeout=10)
            if out.returncode == 0 and "GPU" in out.stdout:
                hw.mode = "GPU"
                hw.detail = out.stdout.strip().splitlines()[0].split("(UUID")[0].replace("GPU 0:", "").strip()
                if "cuda" in hwaccels:
                    hw.ffmpeg_hwaccel = "cuda"
                if "CUDAExecutionProvider" in available:
                    hw.ort_providers = ["CUDAExecutionProvider", "CPUExecutionProvider"]
                elif "DmlExecutionProvider" in available:  # one-click Windows app
                    hw.ort_providers = ["DmlExecutionProvider", "CPUExecutionProvider"]
                return hw
        except (OSError, subprocess.SubprocessError):
            pass

    # Apple Silicon
    if sys.platform == "darwin" and platform.machine() == "arm64":
        hw.mode = "Apple chip"
        hw.detail = "hardware video decoding"
        if "videotoolbox" in hwaccels:
            hw.ffmpeg_hwaccel = "videotoolbox"
        if "CoreMLExecutionProvider" in available:
            hw.ort_providers = ["CoreMLExecutionProvider", "CPUExecutionProvider"]
        return hw

    hw.detail = f"{os.cpu_count() or 1} cores"
    return hw


def exiftool_cmd() -> list | None:
    """Command to start ExifTool. On Mac the bundled ExifTool is a Perl script run by the system Perl."""
    path = find_tool("exiftool")
    if not path:
        return None
    if sys.platform != "win32":
        try:
            with open(path, "rb") as f:
                if f.read(2) == b"#!":
                    perl = "/usr/bin/perl" if os.path.exists("/usr/bin/perl") else (shutil.which("perl") or "perl")
                    return [perl, path]
        except OSError:
            pass
    return [path]


def tool_status() -> dict:
    return {"exiftool": find_tool("exiftool"), "ffmpeg": find_tool("ffmpeg"), "ffprobe": find_tool("ffprobe")}
