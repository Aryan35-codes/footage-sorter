"""Work out the TRUE shoot time of each file, and spot copy dates.

Trust ladder (best first):
  1. Dates that carry a timezone (Sony XML, iPhone/Keys CreationDate, EXIF OffsetTime)
  2. Photo EXIF DateTimeOriginal (camera local time)
  3. Video QuickTime CreateDate (UTC or local depending on camera - decided per camera)
  4. Date written in the filename (DJI_20261210_143205.MP4, VID_20261210_...)
  5. File-system modified date (weak - often the copy date) -> flagged for review
"""
from __future__ import annotations

import re
import statistics
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from .metadata import MediaItem, camera_identity

MIN_VALID = datetime(2005, 1, 1)

_DT = re.compile(
    r"(\d{4})[:\-.](\d{2})[:\-.](\d{2})[ T](\d{2}):(\d{2}):(\d{2})(\.\d+)?\s*(Z|[+-]\d{2}:?\d{2})?"
)
_FILENAME_DT = re.compile(r"(20\d{2})[-_]?(\d{2})[-_]?(\d{2})[-_ T]?(\d{2})[-_.:]?(\d{2})[-_.:]?(\d{2})")

# When we cannot tell from evidence, what do QuickTime dates from this maker usually mean?
MAKER_QT_IS_UTC = {
    "sony": True, "apple": True, "dji": True, "google": True, "samsung": True,
    "canon": False, "gopro": False, "nikon": False, "fujifilm": False,
    "panasonic": False, "olympus": False, "om digital solutions": False,
}


def parse_dt(value) -> tuple[datetime | None, bool]:
    """Parse an ExifTool date string. Returns (datetime, has_timezone)."""
    if not value or not isinstance(value, str):
        return None, False
    m = _DT.search(value)
    if not m:
        return None, False
    y, mo, d, h, mi, s, frac, tz = m.groups()
    try:
        dt = datetime(int(y), int(mo), int(d), int(h), int(mi), int(s))
    except ValueError:
        return None, False
    if frac:
        dt += timedelta(seconds=float(frac))
    if dt < MIN_VALID or dt.year > datetime.now().year + 1:
        return None, False  # camera clock never set (e.g. 0000:00:00 or 2000:01:01)
    if tz:
        if tz == "Z":
            tzinfo = timezone.utc
        else:
            sign = 1 if tz[0] == "+" else -1
            digits = tz[1:].replace(":", "")
            tzinfo = timezone(sign * timedelta(hours=int(digits[:2]), minutes=int(digits[2:4] or 0)))
        return dt.replace(tzinfo=tzinfo), True
    return dt, False


def to_local_naive(dt: datetime) -> datetime:
    """Aware datetime -> computer's local time, without tz info."""
    return dt.astimezone().replace(tzinfo=None)


def utc_naive_to_local(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc).astimezone().replace(tzinfo=None)


def _local_utc_offset_hours(at: datetime) -> float:
    off = at.replace(tzinfo=timezone.utc).astimezone().utcoffset() or timedelta(0)
    return off.total_seconds() / 3600


def assign_cameras(items: list[MediaItem]) -> dict:
    """Set camera_key on each item; return {key: {make, model, serial}}."""
    cams = {}
    ids = {}
    for it in items:
        ids[it.path] = camera_identity(it)
    # Photos and videos of one camera sometimes differ: one has the serial number, one not.
    with_serial = defaultdict(set)
    for key, make, model, serial in ids.values():
        if serial:
            with_serial[(make.lower(), model.lower())].add(key)
    for it in items:
        key, make, model, serial = ids[it.path]
        if not serial and len(with_serial.get((make.lower(), model.lower()), ())) == 1:
            key = next(iter(with_serial[(make.lower(), model.lower())]))
            serial = key.rsplit("|", 1)[-1]
        it.camera_key = key
        cams.setdefault(key, {"make": make, "model": model, "serial": serial})
    return cams


def _qt_utc_votes(items: list[MediaItem]) -> dict:
    """Per camera, decide whether naive QuickTime dates are UTC, using file modified times.

    A clip's file modified time on the card ~= when recording stopped (local time).
    If QuickTime date + duration is ~(local UTC offset) behind it, the camera writes UTC.
    """
    votes = defaultdict(lambda: [0, 0])  # key -> [utc, local]
    for it in items:
        if it.kind != "video":
            continue
        qt, has_tz = parse_dt(it.meta.get("CreateDate") or it.meta.get("MediaCreateDate"))
        if not qt or has_tz:
            continue
        end_local = datetime.fromtimestamp(it.mtime)
        diff_h = (end_local - (qt + timedelta(seconds=it.duration or 0))).total_seconds() / 3600
        off = _local_utc_offset_hours(qt)
        if abs(off) < 0.5:
            continue  # computer is on UTC: cannot tell
        if abs(diff_h - off) < 0.25:
            votes[it.camera_key][0] += 1
        elif abs(diff_h) < 0.25:
            votes[it.camera_key][1] += 1
    decision = {}
    for key, (utc, local) in votes.items():
        if utc + local >= 1 and utc != local:
            decision[key] = utc > local
    return decision


def resolve_times(items: list[MediaItem]) -> None:
    """Fill raw_time / time_source / confidence / flags for every item."""
    utc_decision = _qt_utc_votes(items)
    for it in items:
        m = it.meta
        it.flags = []
        chosen = None

        # 1. timezone-aware sources
        for tag, label in (
            ("XmlCreationDate", "camera XML (with timezone)"),
            ("SubSecDateTimeOriginal", "photo EXIF (with timezone)"),
            ("CreationDate", "QuickTime CreationDate (with timezone)"),
        ):
            dt, has_tz = parse_dt(m.get(tag))
            if dt and has_tz:
                chosen = (to_local_naive(dt), label, "high")
                break
        if not chosen:
            dto, _ = parse_dt(m.get("DateTimeOriginal"))
            if dto:
                off = m.get("OffsetTimeOriginal") or m.get("OffsetTime")
                if off and isinstance(off, str) and re.match(r"^[+-]\d{2}:\d{2}$", off):
                    aware, _ = parse_dt(dto.strftime("%Y:%m:%d %H:%M:%S") + off)
                    if aware:
                        dto = to_local_naive(aware)
                sub = m.get("SubSecTimeOriginal")
                if sub not in (None, "") and dto.microsecond == 0:
                    try:
                        dto += timedelta(seconds=float("0." + str(sub).strip()))
                    except ValueError:
                        pass
                chosen = (dto, "photo EXIF DateTimeOriginal", "high")
        if not chosen and it.kind in ("video", "audio"):
            for tag in ("CreateDate", "MediaCreateDate", "TrackCreateDate", "CreationDate"):
                dt, has_tz = parse_dt(m.get(tag))
                if not dt:
                    continue
                if has_tz:
                    chosen = (to_local_naive(dt), f"video {tag}", "high")
                    break
                is_utc = utc_decision.get(it.camera_key)
                if is_utc is None:
                    maker = str(m.get("Make") or "").strip().lower()
                    is_utc = MAKER_QT_IS_UTC.get(maker.split()[0] if maker else "", True)
                    conf = "medium"
                    note = "UTC (assumed)" if is_utc else "local (assumed)"
                else:
                    conf = "high"
                    note = "UTC (verified)" if is_utc else "local (verified)"
                chosen = (utc_naive_to_local(dt) if is_utc else dt, f"video {tag} [{note}]", conf)
                break
        if not chosen and it.kind in ("photo", "raw"):
            dt, has_tz = parse_dt(m.get("CreateDate") or m.get("DateTimeCreated"))
            if dt:
                chosen = (to_local_naive(dt) if has_tz else dt, "photo CreateDate", "high")
        if not chosen:
            fm = _FILENAME_DT.search(it.name)
            if fm:
                try:
                    dt = datetime(*map(int, fm.groups()))
                    if dt >= MIN_VALID:
                        chosen = (dt, "date in filename", "medium")
                except ValueError:
                    pass
        if not chosen:
            dt = datetime.fromtimestamp(it.mtime)
            if it.kind in ("video", "audio") and it.duration:
                dt -= timedelta(seconds=it.duration)  # modified time = end of recording
            chosen = (dt, "file modified date (no shoot date inside the file)", "low")
            it.flags.append("No shoot date inside the file - only the file date was available")

        it.raw_time, it.time_source, it.confidence = chosen

        # Copy-date check: is the file date far from the real shoot date?
        if it.confidence != "low":
            fs = datetime.fromtimestamp(it.mtime)
            if abs((fs - it.raw_time).total_seconds()) > 36 * 3600:
                it.meta["_fs_date_is_copy_date"] = True
    _flag_copy_dates(items)


def _flag_copy_dates(items: list[MediaItem]) -> None:
    """Items that rely on file dates: if a whole batch has near-identical dates
    although each clip is minutes long, those dates are the COPY time -> review."""
    low = [it for it in items if it.confidence == "low"]
    by_cam = defaultdict(list)
    for it in low:
        by_cam[it.camera_key].append(it)
    for group in by_cam.values():
        if len(group) < 3:
            continue
        group.sort(key=lambda x: x.mtime)
        span = group[-1].mtime - group[0].mtime
        total_dur = sum(x.duration for x in group)
        if span < max(120, 0.2 * total_dur):
            for it in group:
                it.flags.append("File dates look like the copy date (all files written within minutes)")


def apply_offsets(items: list[MediaItem], offsets: dict) -> None:
    """offsets: {camera_key: seconds to ADD to that camera's clock}."""
    for it in items:
        it.shoot_time = it.raw_time + timedelta(seconds=offsets.get(it.camera_key, 0)) if it.raw_time else None


def needs_review(it: MediaItem) -> bool:
    return it.confidence == "low"


# ---------------------------------------------------------------- camera clock offsets

def suggest_offsets(items: list[MediaItem], reference_key: str) -> dict:
    """Suggest a clock correction per camera vs the reference (main) camera.

    Operators usually start/stop both cameras around the same moments (speech starts,
    entries). We look for the time shift that makes most clip starts/ends line up.
    Returns {camera_key: (offset_seconds, matched_events)} only for confident matches.
    """
    def events(key):
        ev = []
        for it in items:
            if it.camera_key == key and it.kind == "video" and it.raw_time and it.confidence != "low":
                t = it.raw_time.timestamp()
                ev.append(t)
                if it.duration:
                    ev.append(t + it.duration)
        return ev

    ref = events(reference_key)
    if len(ref) < 4:
        return {}
    out = {}
    keys = {it.camera_key for it in items if it.kind == "video"} - {reference_key}
    for key in keys:
        ev = events(key)
        if len(ev) < 4:
            continue
        hist = defaultdict(int)
        for b in ev:
            for a in ref:
                d = a - b
                if abs(d) <= 1800:
                    hist[round(d / 2)] += 1
        if not hist:
            continue
        # score each 2-second bin together with its neighbours (start and end times differ slightly)
        score = {b: hist.get(b - 1, 0) + hist.get(b, 0) + hist.get(b + 1, 0) for b in hist}
        best_bin = max(score, key=lambda b: (score[b], -abs(b)))
        best = score[best_bin]
        second = max([c for b, c in score.items() if abs(b - best_bin) > 3] or [0])
        near = [(b, c) for b, c in hist.items() if abs(b - best_bin) <= 1]
        total = sum(c for _, c in near)
        offset = sum(b * 2 * c for b, c in near) / total
        if best >= 3 and best >= 2 * max(second, 1) and abs(offset) >= 2:
            out[key] = (round(offset), best)
    return out


# ---------------------------------------------------------------- day grouping

def shoot_day(t: datetime, day_start_hour: float = 5.0):
    """The shoot day a moment belongs to. A day runs from 5 am to 5 am, so a sangeet
    or after-party that goes past midnight stays on the day it started."""
    return (t - timedelta(hours=day_start_hour)).date()


def split_days(items: list[MediaItem], day_start_hour: float = 5.0) -> list[list[MediaItem]]:
    timed = sorted([it for it in items if it.shoot_time], key=lambda x: x.shoot_time)
    days: dict = {}
    for it in timed:
        days.setdefault(shoot_day(it.shoot_time, day_start_hour), []).append(it)
    return [days[k] for k in sorted(days)]


def median_time(items):
    ts = sorted(it.shoot_time.timestamp() for it in items if it.shoot_time)
    return datetime.fromtimestamp(statistics.median(ts)) if ts else None
