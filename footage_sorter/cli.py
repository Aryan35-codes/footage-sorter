"""Command line: useful for testing and power users. The team normally uses the app window."""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from . import __version__
from .config import SPEED_PRESETS, Settings


def _print(msg, frac=None):
    print(("  " if frac is None else f"  [{frac * 100:5.1f}%] ") + msg, flush=True)


def cmd_gui(_args):
    from .gui import main
    main()


def cmd_setup_models(args):
    from . import vision
    s = Settings.load()
    name = args.model or s.face_model
    p = vision.download_face_model(name, _print)
    print(f"Face model ready: {p}")


def cmd_info(_args):
    from .tools import detect_hardware, tool_status
    from . import vision
    s = Settings.load()
    hw = detect_hardware()
    print(f"Footage Sorter {__version__}")
    print(f"Hardware : {hw.label}  | video decode: {hw.ffmpeg_hwaccel or 'CPU'}  | face model on: {hw.ort_providers[0]}")
    for k, v in tool_status().items():
        print(f"{k:9}: {v or 'NOT FOUND'}")
    print(f"Face model ({s.face_model}): {'ready' if vision.have_face_model(s.face_model) else 'not downloaded yet'}")


def cmd_selftest(args):
    """Check that the (packaged) app can really run its pipeline: used by the installer builds."""
    import json
    import tempfile
    import traceback
    from . import frames, metadata, vision
    from .config import APP_DIR, FROZEN
    from .tools import detect_hardware, exiftool_cmd, find_tool, run, tool_status
    report = {"ok": False, "frozen": FROZEN, "app_dir": str(APP_DIR), "steps": {}}
    try:
        hw = detect_hardware()
        report["hardware"] = hw.label
        report["tools"] = tool_status()
        with tempfile.TemporaryDirectory() as tmp:
            clip = str(Path(tmp) / "selftest.mp4")
            res = run([find_tool("ffmpeg"), "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=25",
                       "-t", "2", "-c:v", "mpeg4", "-metadata", "creation_time=2026-01-02T03:04:05Z", clip], timeout=120)
            report["steps"]["ffmpeg_encode"] = res.returncode == 0
            it = metadata.MediaItem(path=clip, kind="video", size=Path(clip).stat().st_size,
                                    mtime=Path(clip).stat().st_mtime, source_root=tmp)
            metadata.read_metadata([it])
            report["steps"]["exiftool"] = bool(exiftool_cmd()) and bool(it.meta.get("CreateDate"))
            imgs = frames.video_frames(clip, it.duration or 2, 2, 640, hw)
            report["steps"]["frames"] = len(imgs) >= 1
            name = Settings.load().face_model
            fa = vision.FaceAnalyzer(name, hw.ort_providers)
            emb = fa.embed([imgs[0][:112, :112]])
            report["steps"]["face_models"] = emb.shape[0] == 1
            report["face_backend"] = fa.providers[0]
        report["ok"] = all(report["steps"].values())
    except Exception:
        report["error"] = traceback.format_exc()
    text = json.dumps(report, indent=2)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
    print(text)
    return 0 if report["ok"] else 1


def cmd_sort(args):
    from .engine import Engine, default_event_name
    from .events import Event, list_events
    s = Settings.load()
    s.output_root = str(Path(args.output).resolve())
    if args.speed:
        s.speed = args.speed
    eng = Engine(s, progress=_print)
    t0 = time.time()
    res = eng.scan([str(Path(p).resolve()) for p in args.source])
    print(f"\nFound {len(res.items)} new files, {len(res.duplicates)} already sorted, {len(res.unsupported)} unsupported.")
    for key, info in res.cameras.items():
        sug = res.suggestions.get(key)
        print(f"  camera {info.get('make')} {info.get('model')} [{info.get('serial') or '-'}]: {info['files']} files, "
              f"offset {res.offsets.get(key, 0):+d}s" + (f"  (suggested from {sug[1]} matching clip starts/ends)" if sug else ""))
    for spec in args.offset or []:
        model, sec = spec.rsplit("=", 1)
        for key in res.cameras:
            if model.lower() in key.lower():
                res.offsets[key] = int(sec)
    days = eng.plan_days(res)
    events = {e.title: e for e in list_events(s.output_root)}
    assignments = []
    print()
    for i, d in enumerate(days, 1):
        if args.existing:
            target = events[args.existing]
        elif args.event:
            target = args.event
        elif d.review and assignments:
            target = assignments[0][1]  # undated files follow the main event
        else:
            target = d.suggested or default_event_name(d)
        print(f"Day group {i}: {d.label}\n   -> {('existing ' + target.title) if isinstance(target, Event) else ('new event ' + repr(target))}")
        assignments.append((d, target))
    if args.dry_run:
        print("\nDry run: nothing copied.")
        return
    results = eng.commit(res, assignments)
    for r in results:
        print(f"\n{r.event.folder}\n  copied {r.copied} files ({r.review} need review), errors {len(r.errors)}")
        for e in r.errors:
            print("   ERROR", e)
        if r.unsupported:
            print(f"  ⚠ {len(r.unsupported)} files could not be analysed - please convert them to MP4/MOV and run again:")
            for u in r.unsupported:
                print("     ", u)
    if eng.face_error:
        print("Note:", eng.face_error)
    print(f"\nDone in {time.time() - t0:.1f} s ({eng.hw.label}).")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="footage-sorter", description="Sort event footage by true shoot time, scene and people.")
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("gui", help="open the app window (default)").set_defaults(fn=cmd_gui)
    sub.add_parser("info", help="show tools and hardware").set_defaults(fn=cmd_info)
    m = sub.add_parser("setup-models", help="download the face recognition model (one time)")
    m.add_argument("--model", choices=["sface", "auraface"])
    m.set_defaults(fn=cmd_setup_models)
    st = sub.add_parser("selftest", help="check that tools and models work (used by installer builds)")
    st.add_argument("--out", help="also write the report to this file")
    st.set_defaults(fn=cmd_selftest)
    so = sub.add_parser("sort", help="sort folders from the command line")
    so.add_argument("--source", action="append", required=True, help="footage folder (repeat for several)")
    so.add_argument("--output", required=True, help="main output folder")
    g = so.add_mutually_exclusive_group()
    g.add_argument("--event", help="new event name for all footage")
    g.add_argument("--existing", help="existing event folder name to add to")
    so.add_argument("--speed", choices=list(SPEED_PRESETS))
    so.add_argument("--offset", action="append", help="camera clock fix, e.g. --offset 'EOS R6=192' (seconds)")
    so.add_argument("--dry-run", action="store_true")
    so.set_defaults(fn=cmd_sort)
    args = ap.parse_args(argv)
    if not getattr(args, "fn", None):
        return cmd_gui(args)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
