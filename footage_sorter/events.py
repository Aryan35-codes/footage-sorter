"""Event folders inside the output root, and their small database."""
from __future__ import annotations

import json
import os
import re
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np

DB_DIR = "Catalogue_files"
DB_FILE = "event.json"
FEAT_FILE = "features.npz"
TIMELINE = "Timeline"
REVIEW = "_Needs_Review"

_BAD = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def safe_name(name: str) -> str:
    name = _BAD.sub("", name).strip().strip(".")
    name = re.sub(r"\s+", "_", name)
    return name[:60] or "Event"


def event_folder_name(start: date, name: str) -> str:
    return f"{start:%Y-%m-%d}_{safe_name(name)}"


class Event:
    def __init__(self, folder: Path, data: dict):
        self.folder = Path(folder)
        self.data = data
        self._features = None

    # ---- loading / saving
    @classmethod
    def load(cls, folder: Path) -> "Event":
        p = Path(folder) / DB_DIR / DB_FILE
        data = json.loads(p.read_text(encoding="utf-8"))
        return cls(folder, data)

    @classmethod
    def create(cls, output_root: Path, name: str, start: date) -> "Event":
        folder = Path(output_root) / event_folder_name(start, name)
        n = 2
        while folder.exists():
            folder = Path(output_root) / (event_folder_name(start, name) + f"_{n}")
            n += 1
        data = {
            "version": 1, "name": name, "created": datetime.now().isoformat(timespec="seconds"),
            "start": None, "end": None, "cameras": {}, "items": {}, "scenes": {}, "persons": {},
        }
        ev = cls(folder, data)
        return ev

    def save(self) -> None:
        d = self.folder / DB_DIR
        d.mkdir(parents=True, exist_ok=True)
        tmp = d / (DB_FILE + ".tmp")
        tmp.write_text(json.dumps(self.data, indent=1, default=str), encoding="utf-8")
        os.replace(tmp, d / DB_FILE)
        if self._features is not None:
            np.savez_compressed(d / "features_tmp.npz", **self._features)
            os.replace(d / "features_tmp.npz", d / FEAT_FILE)

    # ---- properties
    @property
    def name(self) -> str:
        return self.data.get("name") or self.folder.name

    @property
    def title(self) -> str:
        return self.folder.name

    @property
    def items(self) -> dict:
        return self.data["items"]

    @property
    def date_range(self) -> tuple[datetime | None, datetime | None]:
        s, e = self.data.get("start"), self.data.get("end")
        return (datetime.fromisoformat(s) if s else None, datetime.fromisoformat(e) if e else None)

    def features(self) -> dict:
        if self._features is None:
            p = self.folder / DB_DIR / FEAT_FILE
            self._features = dict(np.load(p)) if p.exists() else {}
        return self._features

    def thumbs_dir(self) -> Path:
        d = self.folder / DB_DIR / "thumbs"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def faces_dir(self) -> Path:
        d = self.folder / DB_DIR / "faces"
        d.mkdir(parents=True, exist_ok=True)
        return d

    # ---- cameras
    def camera_label(self, key: str, info: dict) -> str:
        cams = self.data["cameras"]
        if key not in cams:
            used = {c["label"] for c in cams.values()}
            i = 0
            while True:
                label = "Cam" + _letters(i)
                if label not in used:
                    break
                i += 1
            cams[key] = {"label": label, "offset_s": 0, **info}
        return cams[key]["label"]

    def update_range(self) -> None:
        """Event date range from reliably dated files only."""
        good = [v for v in self.items.values() if v.get("shoot_time") and v.get("confidence") != "low"]
        if good:
            self.data["start"] = min(v["shoot_time"] for v in good)
            self.data["end"] = max(v.get("end_time") or v["shoot_time"] for v in good)


def _letters(i: int) -> str:
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def list_events(output_root: str | Path) -> list[Event]:
    root = Path(output_root) if output_root else None
    if not root or not root.is_dir():
        return []
    events = []
    for d in sorted(root.iterdir()):
        if (d / DB_DIR / DB_FILE).is_file():
            try:
                events.append(Event.load(d))
            except (OSError, ValueError):
                continue
    return events


def fingerprint_index(events: list[Event]) -> dict:
    idx = {}
    for ev in events:
        for fid in ev.items:
            idx[fid] = ev.title
        for fid in ev.data.get("unreadable", {}):
            idx[fid] = ev.title + " (unsupported - listed in Unsupported_files.txt)"
    return idx


def suggest_event(events: list[Event], day_start: datetime, day_end: datetime) -> Event | None:
    """An existing event that this shoot day continues (same day or within 1 day)."""
    best, best_gap = None, None
    for ev in events:
        s, e = ev.date_range
        if not s or not e:
            continue
        if day_start.date() > e.date() + timedelta(days=1) or day_end.date() < s.date() - timedelta(days=1):
            continue
        gap = max(0.0, (day_start - e).total_seconds(), (s - day_end).total_seconds())
        if best_gap is None or gap < best_gap:
            best, best_gap = ev, gap
    return best
