"""shoot_log.csv, editor import files and the unsupported-files notice."""
from __future__ import annotations

import csv
import os
import sys
from pathlib import Path
from urllib.parse import quote
from xml.sax.saxutils import escape

from .events import Event


def person_name(ev: Event, pid: str) -> str:
    p = ev.data["persons"].get(pid, {})
    return p.get("name") or pid


def scene_name(ev: Event, sid: str) -> str:
    s = ev.data["scenes"].get(sid, {})
    return s.get("name") or ""


def visible_people(ev: Event) -> list[str]:
    """People worth listing: named, or seen in 2+ files."""
    counts = {}
    for it in ev.items.values():
        for pid in it.get("people", []):
            counts[pid] = counts.get(pid, 0) + 1
    out = [pid for pid, c in counts.items() if c >= 2 or ev.data["persons"].get(pid, {}).get("name")]
    return sorted(out, key=lambda p: (-counts[p], p))


def sorted_items(ev: Event):
    return sorted(ev.items.items(), key=lambda kv: (kv[1]["shoot_time"], kv[1]["file"]))


def write_all(ev: Event) -> None:
    write_log(ev)
    write_resolve_csv(ev)
    write_premiere_xml(ev)
    write_unsupported(ev)


def write_log(ev: Event) -> None:
    p = ev.folder / "shoot_log.csv"
    vis = set(visible_people(ev))
    with open(p, "w", newline="", encoding="utf-8-sig") as f:  # utf-8-sig opens cleanly in Excel
        w = csv.writer(f)
        w.writerow(["New file", "Folder", "Shoot date", "Shoot time", "Camera", "Camera model", "Scene",
                    "Scene name", "People", "Type", "Duration (s)", "Time taken from", "Confidence",
                    "Review reason", "Original file", "Size (bytes)", "Checksum"])
        for fid, it in sorted_items(ev):
            folder, name = it["file"].split("/", 1)
            dt = it["shoot_time"]
            people = ", ".join(person_name(ev, p) for p in it.get("people", []) if p in vis)
            w.writerow([name, folder, dt[:10], dt[11:19], it["camera"], it.get("camera_model", ""), it["scene"],
                        scene_name(ev, it["scene"]), people, it["kind"], it.get("duration", ""),
                        it.get("time_source", ""), it.get("confidence", ""), it.get("review_reason", ""),
                        it["original_path"], it["size"], it.get("checksum", "")])


def write_resolve_csv(ev: Event) -> None:
    """DaVinci Resolve: Media Pool > right-click > Import Metadata (match by File Name).
    Then make Smart Bins on Scene / Keywords (people) / Camera #."""
    d = ev.folder / "Edit_Import"
    d.mkdir(exist_ok=True)
    vis = set(visible_people(ev))
    with open(d / "Resolve_Metadata.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["File Name", "Clip Directory", "Scene", "Camera #", "Keywords", "Comments", "Description"])
        for fid, it in sorted_items(ev):
            folder, name = it["file"].split("/", 1)
            people = ", ".join(person_name(ev, p) for p in it.get("people", []) if p in vis)
            sname = scene_name(ev, it["scene"])
            w.writerow([name, str(ev.folder / folder), it["scene"] + (f" {sname}" if sname else ""), it["camera"],
                        people, it.get("review_reason", ""), f"Shot {it['shoot_time'][:19].replace('T', ' ')}"])


def _pathurl(p: Path) -> str:
    s = str(p)
    if sys.platform == "win32" or (len(s) > 1 and s[1] == ":"):
        s = s.replace("\\", "/")
        drive, rest = s[0], s[2:]
        return "file://localhost/" + drive + "%3a" + quote(rest)
    return "file://localhost" + quote(s)


def _rate(fps) -> tuple[int, str]:
    try:
        f = float(fps)
    except (TypeError, ValueError):
        return 25, "FALSE"
    if f <= 0:
        return 25, "FALSE"
    for nominal in (24, 30, 60, 120):
        if abs(f - nominal * 1000 / 1001) < 0.02:
            return nominal, "TRUE"
    return int(round(f)), "FALSE"


def write_premiere_xml(ev: Event) -> None:
    """Final Cut Pro 7 XML (Premiere Pro: File > Import). Bins By Scene / By Person / By Camera.
    The bins only point at files in Timeline/ - no extra disk space."""
    d = ev.folder / "Edit_Import"
    d.mkdir(exist_ok=True)
    vis = visible_people(ev)
    items = sorted_items(ev)
    file_ids = {}
    clip_n = [0]

    def clip_xml(fid, it) -> str:
        clip_n[0] += 1
        timebase, ntsc = _rate(it.get("fps"))
        dur = int(round(float(it.get("duration") or 5) * timebase)) or timebase * 5
        rate = f"<rate><timebase>{timebase}</timebase><ntsc>{ntsc}</ntsc></rate>"
        name = escape(it["file"].split("/", 1)[1])
        path = ev.folder / it["file"]
        if fid in file_ids:
            file_xml = f'<file id="{file_ids[fid]}"/>'
        else:
            file_ids[fid] = f"file-{len(file_ids) + 1}"
            w, h = it.get("width") or "", it.get("height") or ""
            sc = f"<samplecharacteristics><width>{w}</width><height>{h}</height></samplecharacteristics>" if w and h else ""
            audio = "<audio><channelcount>2</channelcount></audio>" if it["kind"] == "video" else ""
            file_xml = (f'<file id="{file_ids[fid]}"><name>{name}</name><pathurl>{escape(_pathurl(path))}</pathurl>'
                        f"{rate}<duration>{dur}</duration><media><video>{sc}</video>{audio}</media></file>")
        return (f'<clip id="clip-{clip_n[0]}"><name>{name}</name><duration>{dur}</duration>{rate}'
                f'<media><video><track><clipitem id="clipitem-{clip_n[0]}"><name>{name}</name>'
                f"<duration>{dur}</duration>{rate}<in>0</in><out>{dur}</out><start>0</start><end>{dur}</end>"
                f"{file_xml}</clipitem></track></video></media></clip>")

    def bin_xml(name, members) -> str:
        return f"<bin><name>{escape(name)}</name><children>{''.join(clip_xml(f, i) for f, i in members)}</children></bin>"

    timeline_bin = bin_xml("All (shoot order)", items)
    scene_bins = []
    for sid in sorted(ev.data["scenes"]):
        mem = [(f, i) for f, i in items if i["scene"] == sid]
        if mem:
            label = sid + (f" {scene_name(ev, sid)}" if scene_name(ev, sid) else "")
            scene_bins.append(bin_xml(label, mem))
    person_bins = []
    for pid in vis:
        mem = [(f, i) for f, i in items if pid in i.get("people", [])]
        if mem:
            person_bins.append(bin_xml(person_name(ev, pid), mem))
    cam_bins = []
    for cam in sorted({i["camera"] for _, i in items}):
        cam_bins.append(bin_xml(cam, [(f, i) for f, i in items if i["camera"] == cam]))

    xml = ('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE xmeml>\n<xmeml version="4"><project>'
           f"<name>{escape(ev.title)}</name><children>{timeline_bin}"
           f"<bin><name>By Scene</name><children>{''.join(scene_bins)}</children></bin>"
           f"<bin><name>By Person</name><children>{''.join(person_bins)}</children></bin>"
           f"<bin><name>By Camera</name><children>{''.join(cam_bins)}</children></bin>"
           "</children></project></xmeml>\n")
    (d / "Premiere_Bins.xml").write_text(xml, encoding="utf-8")


def write_unsupported(ev: Event) -> None:
    p = ev.folder / "Unsupported_files.txt"
    files = ev.data.get("unsupported", [])
    if not files:
        if p.exists():
            p.unlink()
        return
    lines = [
        "These files could not be analysed because their format is not supported.",
        "Please convert them to MP4 or MOV (H.264 / H.265) and run the sort again.",
        "The original files have NOT been changed.",
        "",
    ] + files
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")


def open_path(path: Path) -> None:
    """Open a file/folder with the system's default app."""
    import subprocess
    if sys.platform == "win32":
        os.startfile(str(path))  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path)])
