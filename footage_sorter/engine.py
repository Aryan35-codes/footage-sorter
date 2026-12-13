"""The sorting pipeline: scan -> plan -> analyse -> commit.

Nothing in here ever opens a source file for writing.
"""
from __future__ import annotations

import os
import threading
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

import cv2
import numpy as np

from . import catalogue, copier, exports, frames, grouping, metadata, timeresolve, vision
from .config import Settings, cache_dir
from .events import REVIEW, TIMELINE, Event, fingerprint_index, list_events, suggest_event
from .metadata import MediaItem
from .tools import detect_hardware, find_tool


def _noop(*_a, **_k):
    pass


@dataclass
class ScanResult:
    sources: list
    items: list = field(default_factory=list)        # new files to sort
    duplicates: list = field(default_factory=list)   # already sorted earlier
    unsupported: list = field(default_factory=list)  # paths with formats we cannot analyse
    cameras: dict = field(default_factory=dict)      # key -> info
    reference_key: str = ""
    suggestions: dict = field(default_factory=dict)  # key -> (offset_s, matches)
    offsets: dict = field(default_factory=dict)      # key -> offset_s (prefilled)

    @property
    def total_bytes(self) -> int:
        return sum(it.size for it in self.items)


@dataclass
class DayGroup:
    items: list
    start: datetime
    end: datetime
    suggested: Event | None = None
    review: bool = False   # files without a reliable shoot date (go to _Needs_Review)

    @property
    def label(self) -> str:
        if self.review:
            return f"No reliable shoot date  ·  {len(self.items)} files (they go to _Needs_Review for checking)"
        if self.start.date() == self.end.date():
            span = f"{self.start:%a %d %b %Y}, {self.start:%H:%M}–{self.end:%H:%M}"
        else:
            span = f"{self.start:%a %d %b %H:%M} – {self.end:%a %d %b %Y %H:%M}"
        v = sum(1 for i in self.items if i.kind == "video")
        p = sum(1 for i in self.items if i.kind in ("photo", "raw"))
        a = sum(1 for i in self.items if i.kind == "audio")
        parts = [f"{v} videos", f"{p} photos"] + ([f"{a} audio"] if a else [])
        return f"{span}  ·  " + ", ".join(parts)


@dataclass
class Analysis:
    scene: np.ndarray | None
    embs: np.ndarray
    scores: np.ndarray
    sizes: np.ndarray
    crops: list          # jpg bytes per face
    thumb: bytes | None  # jpg bytes
    readable: bool


@dataclass
class CommitResult:
    event: Event
    copied: int = 0
    review: int = 0
    errors: list = field(default_factory=list)
    unsupported: list = field(default_factory=list)
    seconds: float = 0.0


class Engine:
    def __init__(self, settings: Settings, progress=None, cancel: threading.Event | None = None):
        self.s = settings
        self.progress = progress or _noop
        self.cancel = cancel or threading.Event()
        self.hw = detect_hardware()
        self._face = None
        self.face_error = ""

    # ------------------------------------------------------------------ 1. scan
    def scan(self, sources: list[str], only_paths: set | None = None) -> ScanResult:
        res = ScanResult(sources=[Path(s) for s in sources])
        all_items = []
        for src in res.sources:
            self.progress(f"Scanning {src}…")
            items, unsupported = metadata.scan_folder(src, self.progress, self.cancel)
            if only_paths is not None:
                items = [i for i in items if i.path in only_paths]
                unsupported = [u for u in unsupported if u in only_paths]
            all_items += items
            res.unsupported += unsupported
        self.progress(f"Checking {len(all_items)} files…")
        known = fingerprint_index(list_events(self.s.output_root))
        for i, it in enumerate(all_items):
            if self.cancel.is_set():
                return res
            try:
                it.fingerprint = metadata.fingerprint(it.path, it.size)
            except OSError:
                continue
            if it.fingerprint in known:
                it.already_in = known[it.fingerprint]
                res.duplicates.append(it)
            else:
                res.items.append(it)
            if i % 100 == 0:
                self.progress(f"Checking files {i}/{len(all_items)}")
        # same file present twice in the sources (e.g. card copied to two folders)
        seen, unique = set(), []
        for it in res.items:
            if it.fingerprint in seen:
                it.already_in = "(same file found twice in source)"
                res.duplicates.append(it)
            else:
                seen.add(it.fingerprint)
                unique.append(it)
        res.items = unique
        self.progress("Reading shoot dates from inside the files…")
        metadata.read_metadata(res.items, self.progress, self.cancel)
        cams = timeresolve.assign_cameras(res.items)
        cams = self._match_known_cameras(res.items, cams)
        timeresolve.resolve_times(res.items)
        for key, info in cams.items():
            mine = [i for i in res.items if i.camera_key == key]
            info["files"] = len(mine)
            info["videos"] = sum(1 for i in mine if i.kind == "video")
            info["duration"] = sum(i.duration for i in mine)
        res.cameras = dict(sorted(cams.items(), key=lambda kv: (-kv[1]["duration"], -kv[1]["files"])))
        res.reference_key = next(iter(res.cameras), "")
        if len(res.cameras) > 1:
            res.suggestions = timeresolve.suggest_offsets(res.items, res.reference_key)
        # prefill offsets: remembered (last 7 days) > suggestion > 0
        now = time.time()
        for key in res.cameras:
            mem = self.s.camera_offsets.get(key)
            if mem and now - mem.get("updated", 0) < 7 * 86400 and key != res.reference_key:
                res.offsets[key] = mem["offset_s"]
            elif key in res.suggestions:
                res.offsets[key] = res.suggestions[key][0]
            else:
                res.offsets[key] = 0
        return res

    def _match_known_cameras(self, items, cams: dict) -> dict:
        """A camera seen before (in an event or remembered offset) keeps the same identity,
        even when this card's files lack the serial number (e.g. videos only)."""
        known = set(self.s.camera_offsets)
        for ev in list_events(self.s.output_root):
            known |= set(ev.data.get("cameras", {}))
        remap = {}
        for key in cams:
            if key.startswith("folder:") or key in known:
                continue
            make, model, serial = (key.split("|") + ["", "", ""])[:3]
            if serial:
                continue
            same = [k for k in known if k.lower().startswith(f"{make}|{model}|".lower()) and not k.endswith("|")]
            if len(same) == 1:
                remap[key] = same[0]
        if not remap:
            return cams
        for it in items:
            it.camera_key = remap.get(it.camera_key, it.camera_key)
        out = {}
        for key, info in cams.items():
            k = remap.get(key, key)
            if k in out:
                continue
            if k != key:
                info = dict(info, serial=k.rsplit("|", 1)[-1])
            out[k] = info
        return out

    # ------------------------------------------------------------------ 2. plan
    def plan_days(self, res: ScanResult, offsets: dict | None = None) -> list[DayGroup]:
        if offsets is not None:
            res.offsets = dict(offsets)
        timeresolve.apply_offsets(res.items, res.offsets)
        good = [i for i in res.items if not timeresolve.needs_review(i)]
        doubtful = [i for i in res.items if timeresolve.needs_review(i)]
        days = timeresolve.split_days(good, self.s.day_start_hour)
        events = list_events(self.s.output_root)
        groups = []
        for d in days:
            start = d[0].shoot_time
            end = max(i.end_time or i.shoot_time for i in d)
            groups.append(DayGroup(items=d, start=start, end=end, suggested=suggest_event(events, start, end)))
        if doubtful:
            doubtful.sort(key=lambda x: x.shoot_time)
            groups.append(DayGroup(items=doubtful, start=doubtful[0].shoot_time, end=doubtful[-1].shoot_time,
                                   suggested=groups[0].suggested if groups else None, review=True))
        return groups

    # ------------------------------------------------------------------ 3. analyse
    def _face_analyzer(self):
        preset = self.s.preset()
        if not preset["faces"]:
            return None
        if self._face is None and not self.face_error:
            try:
                if not vision.have_face_model(self.s.face_model):
                    vision.download_face_model(self.s.face_model, self.progress)
                self._face = vision.FaceAnalyzer(self.s.face_model, self.hw.ort_providers, min_face=32)
            except Exception as exc:  # no internet, etc. -> continue without people grouping
                self.face_error = f"People grouping is off: {exc}"
                self.progress(self.face_error)
        return self._face

    def _cache_file(self, fid: str) -> Path:
        tag = f"{self.s.speed}_{self.s.face_model}"
        d = cache_dir() / "analysis" / tag / fid[:2]
        d.mkdir(parents=True, exist_ok=True)
        return d / f"{fid}.npz"

    @staticmethod
    def _pack(a: Analysis) -> dict:
        crops = a.crops or []
        return {
            "scene": a.scene if a.scene is not None else np.zeros(0, np.float32),
            "embs": a.embs, "scores": a.scores, "sizes": a.sizes,
            "crop_bytes": np.frombuffer(b"".join(crops), np.uint8) if crops else np.zeros(0, np.uint8),
            "crop_lens": np.array([len(c) for c in crops], np.int64),
            "thumb": np.frombuffer(a.thumb, np.uint8) if a.thumb else np.zeros(0, np.uint8),
            "readable": np.array([a.readable]),
        }

    @staticmethod
    def _unpack(d) -> Analysis:
        lens = d["crop_lens"].tolist()
        raw = d["crop_bytes"].tobytes()
        crops, pos = [], 0
        for n in lens:
            crops.append(raw[pos:pos + n])
            pos += n
        scene = d["scene"]
        return Analysis(scene=scene if scene.size else None, embs=d["embs"], scores=d["scores"], sizes=d["sizes"],
                        crops=crops, thumb=d["thumb"].tobytes() or None, readable=bool(d["readable"][0]))

    def analyse(self, items: list[MediaItem]) -> dict:
        preset = self.s.preset()
        face = self._face_analyzer()
        out: dict[str, Analysis] = {}
        todo = []
        for it in items:
            cf = self._cache_file(it.fingerprint)
            if cf.exists():
                try:
                    with np.load(cf) as d:
                        out[it.fingerprint] = self._unpack(d)
                    continue
                except Exception:
                    pass
            todo.append(it)
        if not todo:
            return out
        raws = [it for it in todo if it.kind == "raw"]
        raw_cache = {}
        if raws:
            self.progress(f"Reading previews of {len(raws)} RAW photos…")
            raw_cache = frames.raw_previews(raws, preset["width"])

        done = [0]
        lock = threading.Lock()
        t0 = time.time()

        def work(it: MediaItem):
            if self.cancel.is_set():
                return
            imgs = [] if it.kind == "audio" else frames.extract(it, preset["frames"], preset["width"], self.hw, raw_cache)
            readable = bool(imgs) or it.kind != "video" or not find_tool("ffmpeg")
            scene = None
            if imgs:
                scene = vision.scene_vector(imgs[0]) if len(imgs) == 1 else \
                    grouping._unit(np.mean([vision.scene_vector(i) for i in imgs], axis=0))
            embs, scores, sizes, crops = [], [], [], []
            if face is not None:
                for img in imgs:
                    for f in face.faces(img):
                        embs.append(f.embedding)
                        scores.append(f.score)
                        sizes.append(f.size)
                        ok, buf = cv2.imencode(".jpg", f.crop, [cv2.IMWRITE_JPEG_QUALITY, 85])
                        crops.append(buf.tobytes() if ok else b"")
                if len(embs) > 12:  # keep the clearest faces
                    keep = sorted(range(len(embs)), key=lambda k: -(sizes[k] * scores[k]))[:12]
                    embs, scores, sizes, crops = ([x[k] for k in keep] for x in (embs, scores, sizes, crops))
            thumb = None
            if imgs:
                mid = imgs[len(imgs) // 2]
                h, w = mid.shape[:2]
                small = cv2.resize(mid, (320, max(1, int(h * 320 / w))), interpolation=cv2.INTER_AREA)
                ok, buf = cv2.imencode(".jpg", small, [cv2.IMWRITE_JPEG_QUALITY, 80])
                thumb = buf.tobytes() if ok else None
            dim = len(embs[0]) if embs else 0
            a = Analysis(scene=scene, embs=np.array(embs, np.float32).reshape(len(embs), dim),
                         scores=np.array(scores, np.float32), sizes=np.array(sizes, np.int32),
                         crops=crops, thumb=thumb, readable=readable)
            try:
                np.savez(self._cache_file(it.fingerprint), **self._pack(a))
            except OSError:
                pass
            with lock:
                out[it.fingerprint] = a
                done[0] += 1
                n = done[0]
            if n % 5 == 0 or n == len(todo):
                el = time.time() - t0
                eta = el / n * (len(todo) - n)
                self.progress(f"Analysing footage {n}/{len(todo)} · about {int(eta // 60)} min {int(eta % 60)} s left",
                              frac=n / len(todo))

        workers = max(2, min(8, (os.cpu_count() or 4)))
        with ThreadPoolExecutor(max_workers=workers) as ex:
            list(ex.map(work, todo))
        return out

    # ------------------------------------------------------------------ 4. commit
    def commit(self, res: ScanResult, assignments: list[tuple[DayGroup, object]]) -> list[CommitResult]:
        """assignments: [(day, Event | str new-name)]. Days given the same new name share one event."""
        t0 = time.time()
        if not self.s.output_root:
            raise copier.SafetyError("Choose an output folder first.")
        out_root = Path(self.s.output_root)
        copier.check_output_location(out_root, res.sources)

        # group days by target event
        targets: dict[str, dict] = {}
        for day, target in assignments:
            if isinstance(target, Event):
                key = "existing:" + str(target.folder)
            else:
                key = "new:" + str(target).strip().lower()
            targets.setdefault(key, {"target": target, "days": []})["days"].append(day)

        all_items = [it for t in targets.values() for d in t["days"] for it in d.items]
        need = sum(it.size for it in all_items)
        free = copier.free_space(out_root)
        if need + 512 * 1024 * 1024 > free:
            raise copier.SafetyError(
                f"Not enough free space in the output folder: need {need / 1e9:.1f} GB, only {free / 1e9:.1f} GB free.")

        self.progress("Analysing scenes and people (small frames only)…", frac=0)
        analysis = self.analyse(all_items)
        if self.cancel.is_set():
            raise InterruptedError("Cancelled")

        results = []
        copied_bytes = [0]
        for t in targets.values():
            target = t["target"]
            items = sorted([it for d in t["days"] for it in d.items], key=lambda x: x.shoot_time)
            if isinstance(target, Event):
                ev = Event.load(target.folder)
            else:
                reliable = [i for i in items if not timeresolve.needs_review(i)] or items
                ev = Event.create(out_root, str(target), timeresolve.shoot_day(reliable[0].shoot_time, self.s.day_start_hour))
            r = self._commit_event(ev, items, analysis, res, need, copied_bytes)
            results.append(r)
            if self.cancel.is_set():
                break
        # remember camera offsets for next time (e.g. Day 2 of the same wedding)
        for key, off in res.offsets.items():
            self.s.camera_offsets[key] = {"offset_s": off, "updated": time.time()}
        self.s.save()
        for r in results:
            r.seconds = time.time() - t0
        return results

    def _commit_event(self, ev: Event, items, analysis, res: ScanResult, need, copied_bytes) -> CommitResult:
        r = CommitResult(event=ev)
        # unreadable videos -> unsupported notice, not copied
        bad = [it for it in items if not analysis.get(it.fingerprint, Analysis(None, np.zeros((0, 0)), np.zeros(0),
                                                                                  np.zeros(0), [], None, True)).readable]
        items = [it for it in items if it not in bad]
        r.unsupported = res.unsupported + [it.path for it in bad]

        # cameras: new cameras labelled in order of recorded duration (main camera = CamA)
        for key in res.cameras:
            if any(it.camera_key == key for it in items):
                info = {k: res.cameras[key].get(k, "") for k in ("make", "model", "serial")}
                ev.camera_label(key, info)
                ev.data["cameras"][key]["offset_s"] = res.offsets.get(key, 0)

        # people
        faces, face_src = [], []
        for it in items:
            a = analysis.get(it.fingerprint)
            if a is None or len(a.embs) == 0:
                continue
            for k in range(len(a.embs)):
                faces.append((it.fingerprint, a.embs[k], float(a.scores[k]) * float(a.sizes[k])))
                face_src.append((a, k))
        thr = vision.FACE_MODELS[self.s.face_model]["threshold"]
        people, per_face = grouping.cluster_people(faces, ev.data["persons"], thr) if faces else ({}, [])
        # best face picture per person (for naming in the app + catalogue)
        best = {}
        for (a, k), pid in zip(face_src, per_face):
            q = float(a.sizes[k]) * float(a.scores[k])
            if pid and (pid not in best or q > best[pid][0]) and k < len(a.crops) and a.crops[k]:
                best[pid] = (q, a.crops[k])
        fdir = ev.faces_dir()
        for pid, (q, jpg) in best.items():
            rec = ev.data["persons"][pid]
            if q > rec.get("best_q", 0):
                (fdir / f"{pid}.jpg").write_bytes(jpg)
                rec["best_q"] = q

        # scenes
        feats = {it.fingerprint: (analysis[it.fingerprint].scene if it.fingerprint in analysis else None) for it in items}
        # files without a reliable date are not placed in scenes (their time is a guess): scene "S00"
        scenes = grouping.assign_scenes([i for i in items if not timeresolve.needs_review(i)], feats, people, ev.data["scenes"],
                                        self.s.scene_gap_minutes, self.s.scene_similarity)

        # copy
        taken: set = set()
        tdir = ev.thumbs_dir()
        for it in items:
            if self.cancel.is_set():
                break
            cam = ev.data["cameras"][it.camera_key]["label"]
            sid = scenes.get(it.fingerprint, "S00")
            review = timeresolve.needs_review(it)
            stem = Path(it.path).stem[:60]
            fname = f"{it.shoot_time:%Y-%m-%d_%H-%M-%S}_{cam}_{sid}_{stem}{Path(it.path).suffix}"
            dst = copier.unique_path(ev.folder / (REVIEW if review else TIMELINE) / fname, taken)
            self.progress(f"Copying {it.name} → {ev.title}/{dst.parent.name}/", frac=copied_bytes[0] / max(need, 1))
            try:
                checksum = copier.copy_verified(Path(it.path), dst, it.shoot_time, res.sources, self.cancel)
            except InterruptedError:
                break
            except (OSError, copier.SafetyError) as exc:
                r.errors.append(f"{it.path}: {exc}")
                continue
            copied_bytes[0] += it.size
            a = analysis.get(it.fingerprint)
            if a is not None and a.thumb:
                (tdir / f"{it.fingerprint}.jpg").write_bytes(a.thumb)
            ev.items[it.fingerprint] = {
                "file": f"{dst.parent.name}/{dst.name}",
                "original_path": it.path,
                "original_name": it.name,
                "kind": it.kind,
                "size": it.size,
                "checksum": checksum,
                "shoot_time": it.shoot_time.isoformat(timespec="milliseconds"),
                "end_time": (it.end_time or it.shoot_time).isoformat(timespec="milliseconds"),
                "duration": round(it.duration, 3),
                "camera_key": it.camera_key,
                "camera": cam,
                "camera_model": " ".join(x for x in (it.meta.get("Make"), it.meta.get("Model")) if x),
                "scene": sid,
                "people": sorted(people.get(it.fingerprint, [])),
                "time_source": it.time_source,
                "confidence": it.confidence,
                "review_reason": "; ".join(it.flags) if review else "",
                "fps": it.meta.get("VideoFrameRate"),
                "width": it.meta.get("ImageWidth"),
                "height": it.meta.get("ImageHeight"),
                "has_thumb": bool(a is not None and a.thumb),
            }
            if review:
                r.review += 1
            r.copied += 1
            if r.copied % 25 == 0:
                ev.update_range()
                ev.save()  # progress is never lost if the laptop sleeps mid-way
        unread = ev.data.setdefault("unreadable", {})
        for it in bad:
            unread[it.fingerprint] = it.path
        prev = set(ev.data.get("unsupported", []))
        ev.data["unsupported"] = sorted(prev | set(r.unsupported))
        ev.update_range()
        ev.save()
        refresh_outputs(ev)
        return r


def refresh_outputs(ev: Event) -> None:
    """(Re)write catalogue + CSV + editor imports from the event database. Never renames media."""
    exports.write_all(ev)
    catalogue.write(ev)


def default_event_name(day: DayGroup) -> str:
    return f"Shoot {day.start:%d %b}"
