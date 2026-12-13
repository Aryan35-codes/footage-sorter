"""App settings stored per user (not inside footage folders)."""
from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

FROZEN = bool(getattr(sys, "frozen", False))  # True inside the one-click Windows/Mac app
# Where bundled read-only resources live (models/, tools/)
APP_DIR = Path(getattr(sys, "_MEIPASS", "")) if FROZEN else Path(__file__).resolve().parent.parent


def user_data_dir() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
        d = base / "FootageSorter"
    elif sys.platform == "darwin":
        d = Path.home() / "Library" / "Application Support" / "FootageSorter"
    else:
        d = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "footage-sorter"
    override = os.environ.get("FOOTAGE_SORTER_HOME")
    if override:
        d = Path(override)
    d.mkdir(parents=True, exist_ok=True)
    return d


def models_dir() -> Path:
    """Writable folder for downloaded models (the installed app folder may be read-only)."""
    d = user_data_dir() / "models" if FROZEN else APP_DIR / "models"
    d.mkdir(parents=True, exist_ok=True)
    return d


def find_model(filename: str) -> Path:
    """A model file bundled with the app, or downloaded earlier."""
    for d in (APP_DIR / "models", user_data_dir() / "models"):
        if (d / filename).is_file():
            return d / filename
    return models_dir() / filename


def cache_dir() -> Path:
    d = user_data_dir() / "cache"
    d.mkdir(parents=True, exist_ok=True)
    return d


SPEED_PRESETS = {
    # frames sampled per clip, frame width used for face finding (px), faces on/off
    "fast": {"frames": 2, "width": 640, "faces": False},
    "standard": {"frames": 3, "width": 1280, "faces": True},
    "thorough": {"frames": 6, "width": 1920, "faces": True},
}


@dataclass
class Settings:
    sources: list = field(default_factory=list)  # [{"path": str, "watch": bool}]
    output_root: str = ""
    speed: str = "standard"
    day_start_hour: float = 5.0        # a shoot day runs 5 am -> 5 am (late parties stay on their day)
    scene_gap_minutes: float = 20.0    # clips further apart than this never share a scene
    scene_similarity: float = 0.80     # how alike two clips must look to share a scene
    face_model: str = "sface"          # sface (default, light) | auraface (heavier, more accurate)
    copy_workers: int = 1              # parallel copies (1 is safest for single hard drives)
    camera_offsets: dict = field(default_factory=dict)  # remembered clock offsets per camera

    @classmethod
    def path(cls) -> Path:
        return user_data_dir() / "settings.json"

    @classmethod
    def load(cls) -> "Settings":
        p = cls.path()
        if p.exists():
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                known = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
                return cls(**known)
            except (OSError, ValueError, TypeError):
                pass
        return cls()

    def save(self) -> None:
        p = self.path()
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")
        os.replace(tmp, p)

    def preset(self) -> dict:
        return SPEED_PRESETS.get(self.speed, SPEED_PRESETS["standard"])
