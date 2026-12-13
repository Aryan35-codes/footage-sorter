"""Desktop app window (Tkinter - built into Python on Windows and macOS)."""
from __future__ import annotations

import json
import os
import queue
import re
import sys
import threading
import traceback
from datetime import timedelta
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from . import APP_NAME, __version__, copier, mediatypes, vision
from .config import Settings, user_data_dir
from .engine import Engine, refresh_outputs
from .events import Event, list_events
from .exports import open_path, visible_people

PAD = 8
SPEEDS = {
    "fast": "Fast – time & location only (no people)",
    "standard": "Standard – time, location & people (recommended)",
    "thorough": "Thorough – more frames per clip, finds smaller faces",
}
NEW_EVENT = "➕ New event…"
SAME_ABOVE = "↑ Same as the row above"


def fmt_offset(sec: int) -> str:
    sign = "-" if sec < 0 else "+"
    sec = abs(int(sec))
    d, rem = divmod(sec, 86400)
    h, rem = divmod(rem, 3600)
    m, s = divmod(rem, 60)
    return f"{sign}{d}d {h:02d}:{m:02d}:{s:02d}" if d else f"{sign}{h:02d}:{m:02d}:{s:02d}"


def parse_offset(text: str) -> int:
    """'+00:03:12', '-1d 02:00:00', '192' -> seconds."""
    t = text.strip().replace(" ", "")
    if not t:
        return 0
    sign = -1 if t.startswith("-") else 1
    t = t.lstrip("+-")
    days = 0
    m = re.match(r"^(\d+)d(.*)$", t)
    if m:
        days, t = int(m.group(1)), m.group(2)
    if re.fullmatch(r"\d+", t or "0"):
        return sign * (days * 86400 + int(t or 0))
    parts = [int(p) for p in t.split(":")]
    while len(parts) < 3:
        parts.insert(0, 0)
    h, mi, s = parts[-3:]
    return sign * (days * 86400 + h * 3600 + mi * 60 + s)


class ScrollFrame(ttk.Frame):
    def __init__(self, parent, height=220):
        super().__init__(parent)
        self.canvas = tk.Canvas(self, height=height, highlightthickness=0)
        sb = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.inner = ttk.Frame(self.canvas)
        self.inner.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self._win = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(self._win, width=e.width))
        self.canvas.configure(yscrollcommand=sb.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")


# =====================================================================================
class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f"{APP_NAME} {__version__}")
        self.geometry("980x760")
        self.minsize(860, 640)
        self.s = Settings.load()
        self.q: queue.Queue = queue.Queue()
        self.engine: Engine | None = None
        self.busy = False
        self.watch_seen = self._load_watch_seen()
        self.watch_sizes: dict = {}
        self._build()
        self.after(100, self._poll)
        self.after(1500, self._startup_checks)
        self.after(60_000, self._watch_tick)

    # ------------------------------------------------------------------ layout
    def _build(self):
        style = ttk.Style(self)
        style.configure("Title.TLabel", font=("TkDefaultFont", 15, "bold"))
        style.configure("Big.TButton", font=("TkDefaultFont", 12, "bold"), padding=8)
        style.configure("Warn.TLabel", foreground="#b4541a")

        top = ttk.Frame(self, padding=(PAD * 2, PAD * 2, PAD * 2, 0))
        top.pack(fill="x")
        ttk.Label(top, text=APP_NAME, style="Title.TLabel").pack(side="left")
        self.hw_label = ttk.Label(top, text="Checking hardware…")
        self.hw_label.pack(side="right")

        self.tool_label = ttk.Label(self, text="", style="Warn.TLabel", padding=(PAD * 2, 2))
        self.tool_label.pack(fill="x")

        # sources
        src = ttk.LabelFrame(self, text="1.  Footage folders (read-only – originals are never changed)", padding=PAD)
        src.pack(fill="both", expand=False, padx=PAD * 2, pady=(PAD, 0))
        self.tree = ttk.Treeview(src, columns=("use", "path", "watch"), show="headings", height=6, selectmode="browse")
        self.tree.heading("use", text="Sort")
        self.tree.heading("path", text="Folder")
        self.tree.heading("watch", text="Watch for new footage")
        self.tree.column("use", width=50, anchor="center", stretch=False)
        self.tree.column("watch", width=170, anchor="center", stretch=False)
        self.tree.column("path", width=600)
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<Button-1>", self._tree_click)
        b = ttk.Frame(src)
        b.pack(side="left", fill="y", padx=(PAD, 0))
        ttk.Button(b, text="Add folder…", command=self.add_source).pack(fill="x")
        ttk.Button(b, text="Remove", command=self.remove_source).pack(fill="x", pady=4)
        ttk.Button(b, text="Watch on / off", command=self.toggle_watch).pack(fill="x")
        ttk.Label(b, text="Tick the folders\nto sort now.", foreground="#666").pack(pady=(10, 0))
        self._ticked = set()
        self._refresh_sources()

        # output
        out = ttk.LabelFrame(self, text="2.  Main output folder (one folder per event is created inside)", padding=PAD)
        out.pack(fill="x", padx=PAD * 2, pady=(PAD, 0))
        self.out_var = tk.StringVar(value=self.s.output_root)
        ttk.Entry(out, textvariable=self.out_var, state="readonly").pack(side="left", fill="x", expand=True)
        ttk.Button(out, text="Choose…", command=self.choose_output).pack(side="left", padx=(PAD, 0))
        ttk.Button(out, text="Open", command=lambda: self.s.output_root and open_path(Path(self.s.output_root))).pack(side="left", padx=(4, 0))

        # options + actions
        act = ttk.Frame(self, padding=(PAD * 2, PAD))
        act.pack(fill="x")
        ttk.Label(act, text="Speed:").pack(side="left")
        self.speed_var = tk.StringVar(value=SPEEDS.get(self.s.speed, SPEEDS["standard"]))
        cb = ttk.Combobox(act, textvariable=self.speed_var, values=list(SPEEDS.values()), state="readonly", width=48)
        cb.pack(side="left", padx=(4, 0))
        cb.bind("<<ComboboxSelected>>", self._speed_changed)
        self.sort_btn = ttk.Button(act, text="Sort ticked folders  ▶", style="Big.TButton", command=self.start_sort)
        self.sort_btn.pack(side="right")
        ttk.Button(act, text="Name people & scenes…", command=self.open_names).pack(side="right", padx=PAD)

        # progress
        prog = ttk.LabelFrame(self, text="Progress", padding=PAD)
        prog.pack(fill="both", expand=True, padx=PAD * 2, pady=(0, PAD * 2))
        row = ttk.Frame(prog)
        row.pack(fill="x")
        self.pbar = ttk.Progressbar(row, mode="determinate", maximum=1000)
        self.pbar.pack(side="left", fill="x", expand=True)
        self.cancel_btn = ttk.Button(row, text="Cancel", command=self.cancel, state="disabled")
        self.cancel_btn.pack(side="left", padx=(PAD, 0))
        self.status = ttk.Label(prog, text="Ready.")
        self.status.pack(fill="x", pady=(4, 4))
        self.log = tk.Text(prog, height=10, wrap="word", state="disabled", relief="flat", background="#f7f7f5")
        self.log.pack(fill="both", expand=True)

    # ------------------------------------------------------------------ helpers
    def _log(self, msg: str):
        self.log.configure(state="normal")
        self.log.insert("end", msg + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def _set_busy(self, busy: bool):
        self.busy = busy
        self.sort_btn.configure(state="disabled" if busy else "normal")
        self.cancel_btn.configure(state="normal" if busy else "disabled")
        if not busy:
            self.pbar.configure(mode="determinate")
            self.pbar.stop()

    def _progress(self, msg, frac=None):
        self.q.put(("progress", (msg, frac)))

    def _poll(self):
        try:
            while True:
                kind, payload = self.q.get_nowait()
                if kind == "progress":
                    msg, frac = payload
                    self.status.configure(text=msg)
                    if frac is not None:
                        self.pbar.stop()
                        self.pbar.configure(mode="determinate", value=int(frac * 1000))
                    if not msg.startswith(("Read metadata", "Checking files", "Analysing footage", "Copying", "Found ")):
                        self._log(msg)
                elif kind == "call":
                    payload()
        except queue.Empty:
            pass
        self.after(100, self._poll)

    def _run_bg(self, fn, on_done, on_error=None):
        def target():
            try:
                result = fn()
                self.q.put(("call", lambda: on_done(result)))
            except InterruptedError:
                self.q.put(("call", lambda: self._finish("Cancelled. Nothing was changed in your footage folders.")))
            except copier.SafetyError as exc:
                self.q.put(("call", lambda: (self._finish(str(exc)), messagebox.showerror(APP_NAME, str(exc)))))
            except Exception as exc:  # show, never crash
                tb = traceback.format_exc()
                self.q.put(("call", lambda: (self._log(tb), self._finish(f"Problem: {exc}"),
                                             messagebox.showerror(APP_NAME, f"Something went wrong:\n{exc}"))))
        threading.Thread(target=target, daemon=True).start()

    def _finish(self, msg):
        self._set_busy(False)
        self.status.configure(text=msg)
        self._log(msg)

    def _startup_checks(self):
        def check():
            from .tools import detect_hardware, tool_status
            return detect_hardware(), tool_status(), vision.have_face_model(self.s.face_model)
        def done(r):
            hw, tools, face_ok = r
            self.hw_label.configure(text=f"⚙ {hw.label}")
            missing = [k for k in ("exiftool", "ffmpeg") if not tools.get(k)]
            msgs = []
            if missing:
                msgs.append(f"Missing tools: {', '.join(missing)} – please run the installer again.")
            if not face_ok:
                msgs.append("Face model will be downloaded on first sort (one time, needs internet).")
            self.tool_label.configure(text="  ".join(msgs))
        self._run_bg(check, done)

    # ------------------------------------------------------------------ sources
    def _refresh_sources(self):
        self.tree.delete(*self.tree.get_children())
        for i, src in enumerate(self.s.sources):
            use = "☑" if src["path"] in self._ticked else "☐"
            ok = Path(src["path"]).exists()
            path = src["path"] + ("" if ok else "   (not connected)")
            self.tree.insert("", "end", iid=str(i), values=(use, path, "👁 On" if src.get("watch") else "Off"))

    def _tree_click(self, e):
        iid = self.tree.identify_row(e.y)
        col = self.tree.identify_column(e.x)
        if not iid:
            return
        path = self.s.sources[int(iid)]["path"]
        if col == "#1":
            self._ticked.symmetric_difference_update({path})
            self._refresh_sources()
        elif col == "#3":
            self.tree.selection_set(iid)
            self.toggle_watch()

    def add_source(self):
        d = filedialog.askdirectory(title="Choose a footage folder (it will only be read)", mustexist=True)
        if not d:
            return
        d = str(Path(d))
        if self.s.output_root and (copier.is_inside(Path(d), Path(self.s.output_root)) or copier.is_inside(Path(self.s.output_root), Path(d))):
            messagebox.showwarning(APP_NAME, "This folder overlaps with the output folder. Keep footage and sorted output separate.")
            return
        if d not in [s["path"] for s in self.s.sources]:
            self.s.sources.append({"path": d, "watch": False})
            self._ticked.add(d)
            self.s.save()
        self._refresh_sources()

    def remove_source(self):
        sel = self.tree.selection()
        if not sel:
            return
        src = self.s.sources.pop(int(sel[0]))
        self._ticked.discard(src["path"])
        self.s.save()
        self._refresh_sources()

    def toggle_watch(self):
        sel = self.tree.selection()
        if not sel:
            messagebox.showinfo(APP_NAME, "Select a folder in the list first.")
            return
        src = self.s.sources[int(sel[0])]
        src["watch"] = not src.get("watch")
        if src["watch"]:
            # files already there are not "new"; only footage that arrives from now on triggers a prompt
            self.watch_seen.update(self._media_files(Path(src["path"])).keys())
            self._save_watch_seen()
            messagebox.showinfo(APP_NAME, "Watching this folder. Keep Footage Sorter open (it can be minimised).\n"
                                          "When new footage is copied in, you will be asked which event it belongs to.")
        self.s.save()
        self._refresh_sources()

    def choose_output(self):
        d = filedialog.askdirectory(title="Choose the main output folder")
        if not d:
            return
        try:
            copier.check_output_location(Path(d), [Path(s["path"]) for s in self.s.sources])
        except copier.SafetyError as exc:
            messagebox.showerror(APP_NAME, str(exc))
            return
        self.s.output_root = str(Path(d))
        self.out_var.set(self.s.output_root)
        self.s.save()

    def _speed_changed(self, _e=None):
        for k, v in SPEEDS.items():
            if v == self.speed_var.get():
                self.s.speed = k
        self.s.save()

    def cancel(self):
        if self.engine:
            self.engine.cancel.set()
            self.status.configure(text="Cancelling…")

    # ------------------------------------------------------------------ sorting flow
    def start_sort(self, sources=None, only_paths=None):
        if self.busy:
            return
        sources = sources or [s["path"] for s in self.s.sources if s["path"] in self._ticked]
        if not sources:
            messagebox.showinfo(APP_NAME, "Tick at least one footage folder (click the ☐ box).")
            return
        missing = [s for s in sources if not Path(s).exists()]
        if missing:
            messagebox.showwarning(APP_NAME, "This folder is not connected:\n" + "\n".join(missing))
            return
        if not self.s.output_root:
            self.choose_output()
            if not self.s.output_root:
                return
        try:
            copier.check_output_location(Path(self.s.output_root), [Path(s) for s in sources])
        except copier.SafetyError as exc:
            messagebox.showerror(APP_NAME, str(exc))
            return
        self.engine = Engine(self.s, progress=self._progress)
        self._set_busy(True)
        self.pbar.configure(mode="indeterminate")
        self.pbar.start(12)
        self._log(f"— Sorting {len(sources)} folder(s) —")
        eng = self.engine
        self._run_bg(lambda: eng.scan(sources, only_paths), self._scanned)

    def _scanned(self, res):
        self.pbar.stop()
        self.pbar.configure(mode="determinate", value=0)
        if self.engine.cancel.is_set():
            self._finish("Cancelled.")
            return
        if not res.items:
            msg = f"Nothing new to sort. {len(res.duplicates)} file(s) were already sorted earlier."
            self._finish(msg)
            if res.unsupported:
                UnsupportedNotice(self, res.unsupported)
            else:
                messagebox.showinfo(APP_NAME, msg)
            return
        dlg = PreviewDialog(self, self.engine, res)
        self.wait_window(dlg)
        if not dlg.result:
            self._finish("Cancelled before copying. Nothing was changed.")
            return
        assignments = dlg.result
        self._log(f"Analysing and copying {len(res.items)} files ({res.total_bytes / 1e9:.2f} GB)…")
        eng = self.engine
        self._run_bg(lambda: eng.commit(res, assignments), self._committed)

    def _committed(self, results):
        self._set_busy(False)
        self.pbar.configure(value=1000)
        self.status.configure(text="Done.")
        for r in results:
            self._log(f"✔ {r.event.title}: {r.copied} files copied ({r.review} need review) in {r.seconds:.0f} s")
            for e in r.errors:
                self._log("  ✖ " + e)
        if self.engine.face_error:
            self._log(self.engine.face_error)
        DoneDialog(self, results, self.engine.face_error)

    # ------------------------------------------------------------------ names
    def open_names(self):
        events = list_events(self.s.output_root)
        if not events:
            messagebox.showinfo(APP_NAME, "No events yet. Sort some footage first.")
            return
        NamesWindow(self, events)

    # ------------------------------------------------------------------ watch folders
    def _watch_file(self) -> Path:
        return user_data_dir() / "watch_seen.json"

    def _load_watch_seen(self) -> set:
        try:
            return set(json.loads(self._watch_file().read_text(encoding="utf-8")))
        except (OSError, ValueError):
            return set()

    def _save_watch_seen(self):
        try:
            self._watch_file().write_text(json.dumps(sorted(self.watch_seen)), encoding="utf-8")
        except OSError:
            pass

    @staticmethod
    def _media_files(root: Path) -> dict:
        out = {}
        for dp, dn, fn in os.walk(root):
            dn[:] = [d for d in dn if not d.startswith(".")]
            for f in fn:
                p = Path(dp) / f
                if mediatypes.classify(p) in ("video", "photo", "raw", "audio", "unsupported"):
                    try:
                        out[str(p)] = p.stat().st_size
                    except OSError:
                        pass
        return out

    def _watch_tick(self):
        watched = [s["path"] for s in self.s.sources if s.get("watch") and Path(s["path"]).exists()]
        if watched and not self.busy:
            def scan():
                found = {}
                for root in watched:
                    files = self._media_files(Path(root))
                    new = {p: sz for p, sz in files.items() if p not in self.watch_seen}
                    # only files whose size did not change since the last check (copy finished)
                    stable = [p for p, sz in new.items() if self.watch_sizes.get(p) == sz]
                    self.watch_sizes.update(new)
                    if stable and len(stable) == len(new):
                        found[root] = stable
                return found
            self._run_bg(scan, self._watch_found)
        self.after(60_000, self._watch_tick)

    def _watch_found(self, found: dict):
        for root, paths in found.items():
            if self.busy:
                return
            self.deiconify()
            self.lift()
            self.attributes("-topmost", True)
            self.after(500, lambda: self.attributes("-topmost", False))
            ok = messagebox.askyesno(APP_NAME, f"New footage found in\n{root}\n\n{len(paths)} new file(s).\n\n"
                                               "Sort them now? You will choose the event next.")
            self.watch_seen.update(paths)
            self._save_watch_seen()
            if ok:
                self.start_sort([root], set(paths))
                return


# =====================================================================================
class PreviewDialog(tk.Toplevel):
    """Check cameras/clock offsets and choose the event for each shoot day. Nothing is copied yet."""

    def __init__(self, app: App, engine: Engine, res):
        super().__init__(app)
        self.app, self.engine, self.res = app, engine, res
        self.result = None
        self.title("Check & choose event")
        self.geometry("960x640")
        self.transient(app)
        self.events = list_events(engine.s.output_root)
        self.ev_by_title = {e.title: e for e in self.events}
        self.offset_vars = {}
        self.day_rows = []

        body = ttk.Frame(self, padding=PAD * 2)
        body.pack(fill="both", expand=True)
        n_v = sum(1 for i in res.items if i.kind == "video")
        n_p = sum(1 for i in res.items if i.kind in ("photo", "raw"))
        n_a = sum(1 for i in res.items if i.kind == "audio")
        summary = f"Found {n_v} videos, {n_p} photos" + (f", {n_a} audio" if n_a else "") + \
                  f"  ·  {res.total_bytes / 1e9:.2f} GB"
        if res.duplicates:
            summary += f"  ·  {len(res.duplicates)} already sorted earlier (skipped)"
        if res.unsupported:
            summary += f"  ·  ⚠ {len(res.unsupported)} unsupported format(s)"
        ttk.Label(body, text=summary, font=("TkDefaultFont", 11, "bold")).pack(anchor="w")

        # cameras
        cf = ttk.LabelFrame(body, text="Cameras and clock correction", padding=PAD)
        cf.pack(fill="x", pady=(PAD, 0))
        ttk.Label(cf, text="If a camera's clock was wrong, enter how much to ADD to its times (e.g. +00:03:12 or -1d 00:00:00).",
                  foreground="#555").grid(row=0, column=0, columnspan=5, sticky="w")
        for r, (key, info) in enumerate(res.cameras.items(), start=1):
            name = f"{info.get('make', '')} {info.get('model', '')}".strip() or key
            if info.get("serial"):
                name += f"  (#{info['serial'][-4:]})"
            ttk.Label(cf, text=f"{r}.", width=3).grid(row=r, column=0, sticky="w")
            ttk.Label(cf, text=name, width=34).grid(row=r, column=1, sticky="w")
            ttk.Label(cf, text=f"{info['files']} files").grid(row=r, column=2, sticky="w", padx=PAD)
            v = tk.StringVar(value=fmt_offset(res.offsets.get(key, 0)))
            self.offset_vars[key] = v
            e = ttk.Entry(cf, textvariable=v, width=14)
            e.grid(row=r, column=3, padx=PAD)
            hint = ""
            if key == res.reference_key:
                hint = "main camera (reference)"
                e.configure(state="disabled")
            elif key in res.suggestions:
                off, n = res.suggestions[key]
                hint = f"suggested: {n} clip starts/stops match the main camera"
            elif res.offsets.get(key):
                hint = "remembered from the last shoot"
            ttk.Label(cf, text=hint, foreground="#2d5bd7").grid(row=r, column=4, sticky="w")
        ttk.Button(cf, text="Apply clock changes", command=self._rebuild_days).grid(
            row=len(res.cameras) + 1, column=3, columnspan=2, sticky="w", padx=PAD, pady=(4, 0))

        # days
        df = ttk.LabelFrame(body, text="Which event does each shoot day belong to?", padding=PAD)
        df.pack(fill="both", expand=True, pady=(PAD, 0))
        self.days_frame = ScrollFrame(df, height=200)
        self.days_frame.pack(fill="both", expand=True)

        bottom = ttk.Frame(body)
        bottom.pack(fill="x", pady=(PAD, 0))
        free = copier.free_space(Path(engine.s.output_root))
        self.space = ttk.Label(bottom, text=f"Needs {res.total_bytes / 1e9:.2f} GB  ·  {free / 1e9:.1f} GB free in the output folder",
                               foreground="#b4541a" if res.total_bytes > free else "#333")
        self.space.pack(side="left")
        ttk.Button(bottom, text="Start sorting  ▶", style="Big.TButton", command=self._ok).pack(side="right")
        ttk.Button(bottom, text="Cancel", command=self.destroy).pack(side="right", padx=PAD)
        self._rebuild_days()
        self.grab_set()

    def _offsets(self) -> dict:
        out = {}
        for key, v in self.offset_vars.items():
            try:
                out[key] = parse_offset(v.get())
            except ValueError:
                messagebox.showerror(APP_NAME, f"Could not read the clock correction '{v.get()}'. Use e.g. +00:03:12", parent=self)
                raise
        return out

    def _rebuild_days(self):
        try:
            offsets = self._offsets()
        except ValueError:
            return
        self.days = self.engine.plan_days(self.res, offsets)
        for w in self.days_frame.inner.winfo_children():
            w.destroy()
        self.day_rows = []
        choices_base = [NEW_EVENT] + [e.title for e in reversed(self.events)]
        prev_day = None
        for i, d in enumerate(self.days):
            row = ttk.Frame(self.days_frame.inner, padding=(0, 4))
            row.pack(fill="x")
            ttk.Label(row, text=d.label, width=46, wraplength=360, foreground="#b4541a" if d.review else "#111").pack(side="left")
            choices = ([SAME_ABOVE] if i > 0 else []) + choices_base
            var = tk.StringVar()
            name = tk.StringVar()
            cb = ttk.Combobox(row, textvariable=var, values=choices, state="readonly", width=26)
            cb.pack(side="left", padx=PAD)
            ent = ttk.Entry(row, textvariable=name, width=22)
            ent.pack(side="left")
            if d.suggested is not None and not d.review:
                var.set(d.suggested.title)
            elif i > 0 and (d.review or (prev_day and (d.start.date() - prev_day.end.date()) <= timedelta(days=1))):
                var.set(SAME_ABOVE)
            else:
                var.set(NEW_EVENT)
                name.set("")
            def sync(_e=None, var=var, ent=ent, name=name):
                if var.get() == NEW_EVENT:
                    ent.configure(state="normal")
                    if not name.get():
                        ent.focus_set()
                else:
                    ent.configure(state="disabled")
            cb.bind("<<ComboboxSelected>>", sync)
            sync()
            self.day_rows.append((d, var, name))
            if not d.review:
                prev_day = d
        ttk.Label(self.days_frame.inner, text="Type a name for a new event (e.g. Sharma Wedding, Brew Cafe Shoot). "
                                              "The date is added in front automatically.",
                  foreground="#555").pack(anchor="w", pady=(6, 0))

    def _ok(self):
        assignments = []
        last_target = None
        for d, var, name in self.day_rows:
            choice = var.get()
            if choice == SAME_ABOVE:
                target = last_target
            elif choice == NEW_EVENT:
                n = name.get().strip()
                if not n:
                    messagebox.showwarning(APP_NAME, "Please type a name for each new event.", parent=self)
                    return
                target = n
            else:
                target = self.ev_by_title[choice]
            if target is None:
                messagebox.showwarning(APP_NAME, "The first row cannot be 'same as above'.", parent=self)
                return
            assignments.append((d, target))
            last_target = target
        self.result = assignments
        self.destroy()


# =====================================================================================
class UnsupportedNotice(tk.Toplevel):
    def __init__(self, parent, files: list):
        super().__init__(parent)
        self.title("Some files could not be analysed")
        self.transient(parent)
        f = ttk.Frame(self, padding=PAD * 2)
        f.pack(fill="both", expand=True)
        _unsupported_block(f, files)
        ttk.Button(f, text="OK", command=self.destroy).pack(anchor="e", pady=(PAD, 0))


def _unsupported_block(parent, files):
    ttk.Label(parent, text=f"⚠️  {len(files)} file(s) could not be analysed", font=("TkDefaultFont", 12, "bold"),
              foreground="#b4541a").pack(anchor="w")
    ttk.Label(parent, text="These formats are not supported. Please convert them to MP4 or MOV and run the sort again.\n"
                           "(Original files have not been changed.)").pack(anchor="w", pady=(2, 4))
    t = tk.Text(parent, height=min(8, len(files) + 1), width=90, relief="flat", background="#fff7ed")
    t.insert("1.0", "\n".join(files))
    t.configure(state="disabled")
    t.pack(fill="x")


class DoneDialog(tk.Toplevel):
    def __init__(self, app: App, results, face_note: str = ""):
        super().__init__(app)
        self.title("Sorting finished")
        self.transient(app)
        f = ttk.Frame(self, padding=PAD * 2)
        f.pack(fill="both", expand=True)
        ttk.Label(f, text="✔ Sorting finished", font=("TkDefaultFont", 14, "bold")).pack(anchor="w")
        unsupported = []
        for r in results:
            line = f"{r.event.title}:  {r.copied} files copied to Timeline"
            if r.review:
                line += f", {r.review} need a check (_Needs_Review)"
            if r.errors:
                line += f", {len(r.errors)} could not be copied"
            ttk.Label(f, text=line).pack(anchor="w", pady=(4, 0))
            row = ttk.Frame(f)
            row.pack(anchor="w", pady=(2, 0))
            ttk.Button(row, text="Open catalogue", command=lambda e=r.event: open_path(e.folder / "Catalogue.html")).pack(side="left")
            ttk.Button(row, text="Open folder", command=lambda e=r.event: open_path(e.folder)).pack(side="left", padx=PAD)
            unsupported += [u for u in r.unsupported if u not in unsupported]
        ttk.Label(f, text="Each copy was checked to be identical to the original. Originals were not touched.",
                  foreground="#555").pack(anchor="w", pady=(PAD, 0))
        if face_note:
            ttk.Label(f, text=face_note, foreground="#b4541a").pack(anchor="w")
        if unsupported:
            ttk.Separator(f).pack(fill="x", pady=PAD)
            _unsupported_block(f, unsupported)
        ttk.Button(f, text="Close", command=self.destroy).pack(anchor="e", pady=(PAD, 0))


# =====================================================================================
class NamesWindow(tk.Toplevel):
    """Give people and scenes real names, merge duplicate people. Files are never renamed."""

    def __init__(self, app: App, events: list[Event]):
        super().__init__(app)
        self.title("Name people & scenes")
        self.geometry("820x640")
        self.transient(app)
        self.events = {e.title: e for e in events}
        self._imgs = []
        top = ttk.Frame(self, padding=PAD)
        top.pack(fill="x")
        ttk.Label(top, text="Event:").pack(side="left")
        self.ev_var = tk.StringVar(value=events[-1].title)
        cb = ttk.Combobox(top, textvariable=self.ev_var, values=list(self.events), state="readonly", width=50)
        cb.pack(side="left", padx=PAD)
        cb.bind("<<ComboboxSelected>>", lambda e: self._load())
        ttk.Button(top, text="Save names", style="Big.TButton", command=self._save).pack(side="right")
        self.nb = ttk.Notebook(self)
        self.nb.pack(fill="both", expand=True, padx=PAD, pady=PAD)
        self._load()

    def _thumb(self, path: Path, size=72):
        try:
            from PIL import Image, ImageTk
            im = Image.open(path)
            im.thumbnail((size, size))
            ph = ImageTk.PhotoImage(im)
            self._imgs.append(ph)
            return ph
        except Exception:
            return None

    def _load(self):
        for t in self.nb.tabs():
            self.nb.forget(t)
        self._imgs = []
        ev = Event.load(self.events[self.ev_var.get()].folder)
        self.ev = ev
        # people
        pf = ScrollFrame(self.nb, height=480)
        self.nb.add(pf, text="People")
        ttk.Label(pf.inner, text="Type a name for each person. Tick two or more boxes and press Merge if the same "
                                 "person was split.", foreground="#555").grid(row=0, column=0, columnspan=4, sticky="w", pady=4)
        counts = {}
        for it in ev.items.values():
            for p in it.get("people", []):
                counts[p] = counts.get(p, 0) + 1
        self.person_vars, self.merge_vars = {}, {}
        for r, pid in enumerate(visible_people(ev), start=1):
            img = self._thumb(ev.folder / "Catalogue_files" / "faces" / f"{pid}.jpg")
            ttk.Label(pf.inner, image=img).grid(row=r, column=0, padx=PAD, pady=3)
            ttk.Label(pf.inner, text=f"{pid}  ·  in {counts.get(pid, 0)} files", width=22).grid(row=r, column=1, sticky="w")
            v = tk.StringVar(value=ev.data["persons"].get(pid, {}).get("name", ""))
            ttk.Entry(pf.inner, textvariable=v, width=30).grid(row=r, column=2, padx=PAD)
            m = tk.BooleanVar()
            ttk.Checkbutton(pf.inner, text="merge", variable=m).grid(row=r, column=3)
            self.person_vars[pid], self.merge_vars[pid] = v, m
        ttk.Button(pf.inner, text="Merge ticked people", command=self._merge).grid(
            row=len(self.person_vars) + 2, column=2, sticky="w", padx=PAD, pady=PAD)
        # scenes
        sf = ScrollFrame(self.nb, height=480)
        self.nb.add(sf, text="Scenes")
        self.scene_vars = {}
        first_item = {}
        for fid, it in sorted(ev.items.items(), key=lambda kv: kv[1]["shoot_time"]):
            first_item.setdefault(it["scene"], fid)
        for r, (sid, sc) in enumerate(sorted(ev.data["scenes"].items())):
            fid = first_item.get(sid)
            img = self._thumb(ev.folder / "Catalogue_files" / "thumbs" / f"{fid}.jpg", 110) if fid else None
            ttk.Label(sf.inner, image=img).grid(row=r, column=0, padx=PAD, pady=3)
            span = f"{sc['start'][:16].replace('T', ' ')} – {sc['end'][11:16]}"
            ttk.Label(sf.inner, text=f"{sid}  ·  {span}", width=34).grid(row=r, column=1, sticky="w")
            v = tk.StringVar(value=sc.get("name", ""))
            ttk.Entry(sf.inner, textvariable=v, width=30).grid(row=r, column=2, padx=PAD)
            self.scene_vars[sid] = v

    def _merge(self):
        ticked = [p for p, v in self.merge_vars.items() if v.get()]
        if len(ticked) < 2:
            messagebox.showinfo(APP_NAME, "Tick at least two people to merge.", parent=self)
            return
        ev = self.ev
        keep = sorted(ticked, key=lambda p: int(p[1:]))[0]
        import numpy as np
        persons = ev.data["persons"]
        tot = sum(persons[p].get("n", 1) for p in ticked)
        cent = sum(np.array(persons[p]["centroid"]) * persons[p].get("n", 1) for p in ticked) / tot
        persons[keep]["centroid"] = (cent / (np.linalg.norm(cent) + 1e-6)).tolist()
        persons[keep]["n"] = tot
        if not persons[keep].get("name"):
            persons[keep]["name"] = next((persons[p].get("name") for p in ticked if persons[p].get("name")), "")
        for p in ticked:
            if p != keep:
                persons.pop(p, None)
        for it in ev.items.values():
            ppl = set(it.get("people", []))
            if ppl & set(ticked):
                it["people"] = sorted((ppl - set(ticked)) | {keep})
        ev.save()
        refresh_outputs(ev)
        self._load()

    def _save(self):
        ev = self.ev
        for pid, v in self.person_vars.items():
            if pid in ev.data["persons"]:
                ev.data["persons"][pid]["name"] = v.get().strip()
        for sid, v in self.scene_vars.items():
            ev.data["scenes"][sid]["name"] = v.get().strip()
        ev.save()
        refresh_outputs(ev)
        messagebox.showinfo(APP_NAME, "Saved. The catalogue, shoot log and editing imports are updated.\n"
                                      "(File names stay the same, so nothing breaks in your editing projects.)", parent=self)


def main():
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)  # crisp text on high-DPI screens
        except Exception:
            pass
    app = App()
    app.mainloop()


if __name__ == "__main__":
    main()
