"""familycut_home - FamilyCut's start screen: your Plex movies and TV shows, what has been done to each, and a queue
that scans and makes FamilyCut Editions one after another (overnight, if you like).

    uv run pythonw familycut_home.py

A movie goes: not scanned -> scanned (flags to review) -> reviewed (a choice for every flag) -> FamilyCut Edition made.
Scanning and making run as separate processes, one at a time, so the window stays free; the review screen opens in
its own window (familycut_gui.py).
"""
import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from tkinter import font as tkfont

import familycut as fc
import familycut_gui as gui
import familycut_language as fl
import libraryview as lv

DARK = gui.DARK
SHOW_ALL = "All movies"
SHOW_ONLY = {                   # the "Show" box: which movies the list shows, by a row's values
    SHOW_ALL: None,
    "Not scanned": lambda v: v.get("status", "").startswith("Not scanned"),
    "To review": lambda v: "to review" in v.get("status", ""),
    "Ready to make": lambda v: v.get("status", "").startswith(("Reviewed", "Nothing flagged")),
    "Has a FamilyCut Edition": lambda v: bool(v.get("ed_own")) and v.get("ed_own") != "...",
    "Has a ProfMute Edition": lambda v: bool(v.get("ed_other")) and v.get("ed_other") != "...",
}
MAKE_NOW = 3                   # the review screen's exit code for "make the FamilyCut Edition now"
PY = Path(sys.executable)
CONSOLE_PY = PY.with_name("python.exe") if PY.name.lower() == "pythonw.exe" else PY
GUI_PY = PY.with_name("pythonw.exe") if PY.with_name("pythonw.exe").exists() else PY
video_in = lv.video_in


_ALIASES = {}               # normcase(\\server\share\...) -> normcase(Z:\...) for the Plex library folders


def library_aliases():
    """A library on a mapped drive (M:\\Media\\Movies) as Windows also writes it (\\\\server\\share\\...), so a movie
    saved under either name is found."""
    for root in fc.load_libraries().values():
        if root and root not in _ALIASES.values():
            try:
                real = os.path.normcase(os.path.realpath(root))
            except OSError:
                continue
            if real != os.path.normcase(root):
                _ALIASES[real] = os.path.normcase(root)
    return _ALIASES


def results_index():
    """Every scanned movie: {normcase(movie path): results path}, from FamilyCut's work folder."""
    aliases = library_aliases()
    out = {}
    for p in list(fc.WORK.glob("*/*.familycut.json")):
        try:
            movie = json.loads(p.read_text(encoding="utf-8")).get("movie")
        except (OSError, json.JSONDecodeError):
            continue
        if movie:
            key = os.path.normcase(movie)
            for real, root in aliases.items():
                if key == real or key.startswith(real + os.sep):
                    key = root + key[len(real):]
                    break
            out[key] = p
    return out


def status_of(results):
    """-> {"status": words, "flags": count, "chosen": "n of m"} for a results file."""
    try:
        data = fc.load(results)
    except (OSError, json.JSONDecodeError):
        return {"status": "Results unreadable"}
    flags = data.get("flags") or []
    chosen = sum(1 for f in flags if (data["decisions"].get(str(f["id"])) or {}).get("action"))
    made = fc.edition_made(data)
    if made:
        words = f"{made['edition']} Edition made" + (" (nothing cut)" if made["edition"] != fc.EDITION else "")
    elif not flags:
        words = "Nothing flagged"
    elif chosen < len(flags):
        words = f"{len(flags) - chosen} to review"
    else:
        words = "Reviewed"
    if data.get("language") and not made:
        words += ", language checked"
    return {"status": words, "flags": str(len(flags)), "chosen": f"{chosen} of {len(flags)}" if flags else ""}


class Home(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("FamilyCut")
        self.geometry("1360x800")
        self.minsize(1100, 600)
        fc.restore_window(self, "home_window")       # where it was and how big, last time
        self.configure(bg=DARK["bg"])
        for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont"):
            tkfont.nametofont(name).configure(family="Segoe UI", size=10)
        gui.dark_style(self)
        self.index = {}                     # normcase(movie) -> results path
        self.reviews = {}                   # results path -> review window process
        self.jobs = []                      # the queue: {"id", "kind": scan|make, "movie", "results", "force", "state"}
        self.job = None                     # the running job and its process
        self.proc = None
        self.lines = queue.Queue()          # lines from the running job's process
        self.next_id = 1
        self.build()
        self.load_library()
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.after(200, self.poll)

    # ------------------------------------------------------------------ the window
    def build(self):
        top = ttk.Frame(self, padding=(12, 10, 12, 4))
        top.pack(fill="x")
        panes = ttk.Frame(self, padding=(12, 4, 12, 12))
        panes.pack(fill="both", expand=True)
        right = ttk.Frame(panes, padding=(14, 0, 0, 0), width=440)
        right.pack(side="right", fill="y")
        right.pack_propagate(False)
        left = ttk.Frame(panes)
        left.pack(side="left", fill="both", expand=True)
        self.view = lv.LibraryView(
            top, left, app="FamilyCut", libraries=fc.load_libraries, settings=(fc.load_settings, fc.save_settings),
            columns=[("status", "Status", 200), ("flags", "Flags", 45), ("chosen", "Choices", 65)],
            status=self.status, filters=SHOW_ONLY, on_select=self.selection_changed, on_open=self.review,
            on_change=self.view_note)
        self.tree = self.view.tree
        ttk.Button(self.view.buttons, text="Settings...",
                   command=lambda: gui.edit_settings(self, self.load_library)).pack(side="right")

        self.picked = ttk.Label(right, style="Muted.TLabel", wraplength=400, justify="left",
                                text="Pick a movie (Ctrl or Shift for several, Ctrl+A for all).")
        self.picked.pack(anchor="w")
        acts = ttk.Frame(right)
        acts.pack(anchor="w", fill="x", pady=(8, 0))
        self.scan_btn = ttk.Button(acts, text="Scan", style="Big.TButton", command=self.queue_scans)
        self.review_btn = ttk.Button(acts, text="Review...", command=self.review)
        self.make_btn = ttk.Button(acts, text="Make the FamilyCut Edition", command=self.queue_makes)
        for b in (self.scan_btn, self.review_btn, self.make_btn):
            b.pack(side="left", padx=(0, 6))
        ttk.Label(right, style="Muted.TLabel", wraplength=400, justify="left", text=(
            "Scan: the AI looks at the movie and reads its subtitles (30-60 minutes for a two-hour movie, on "
            "the graphics card). Review: decide what happens to each flagged scene, and clean the language with "
            "ProfMute. Make: the FamilyCut Edition, with your cuts.")).pack(anchor="w", pady=(8, 0))

        ttk.Label(right, text="Queue", style="Head.TLabel").pack(anchor="w", pady=(22, 4))
        self.qtree = ttk.Treeview(right, columns=("what", "state"), show="headings", height=10, selectmode="extended")
        for key, text, w in (("what", "Job", 290), ("state", "State", 110)):
            self.qtree.heading(key, text=text)
            self.qtree.column(key, width=w, anchor="w")
        self.qtree.pack(fill="x")
        qb = ttk.Frame(right)
        qb.pack(anchor="w", pady=(6, 0))
        ttk.Button(qb, text="Remove", command=self.remove_jobs).pack(side="left")
        self.stop_btn = ttk.Button(qb, text="Stop the running job", command=self.stop_job)
        self.stop_btn.pack(side="left", padx=6)
        self.shutdown = tk.BooleanVar(value=False)
        ttk.Checkbutton(right, text="Shut down the PC when the queue is done", variable=self.shutdown).pack(
            anchor="w", pady=(8, 0))
        self.bar = ttk.Progressbar(right, mode="determinate", maximum=1.0)
        self.bar.pack(fill="x", pady=(14, 4))
        self.job_note = ttk.Label(right, style="Muted.TLabel", wraplength=400, justify="left")
        self.job_note.pack(anchor="w")
        self.selection_changed()

    # ------------------------------------------------------------------ the library (libraryview.LibraryView)
    def load_library(self):
        self.index = results_index()
        self.view.load()

    def view_note(self, kind, text):
        if kind == "note" and not self.job:
            self.job_note.configure(text=text)

    def status(self, kind, path):
        """The Status, Flags and Choices of a row (kind: movie = a movie's folder, episode or file = the file)."""
        if kind == "movie":
            f = os.path.normcase(str(path))
            results = next((r for m, r in self.index.items() if os.path.dirname(m) == f), None)
        else:
            results = self.index.get(os.path.normcase(str(path)))
            if not results and fc.results_path(path).exists():      # an older results file next to the movie
                results = fc.results_path(path)
        return status_of(results) if results else {"status": "Not scanned"}

    def movie_of(self, item):
        return self.view.movie_of(item)

    def selected_movies(self):
        return self.view.selected()

    def selection_changed(self):
        items = self.tree.selection()
        if not items:
            self.picked.configure(text="Pick a movie (Ctrl or Shift for several, Ctrl+A for all).")
        elif len(items) == 1:
            self.picked.configure(text=self.tree.item(items[0], "text"))
        else:
            self.picked.configure(text=f"{len(items)} picked")
        one = len(items) == 1 and self.view.rows.get(items[0], {}).get("kind") in ("movie", "episode", "file")
        self.review_btn.state(["!disabled"] if one else ["disabled"])
        for b in (self.scan_btn, self.make_btn):
            b.state(["!disabled"] if items else ["disabled"])

    def refresh(self, movie, made=False):
        """Show a movie's new status after a job or a review (made: a FamilyCut Edition was just written)."""
        self.index = results_index()
        self.view.refresh(movie, editions_too=made)

    # ------------------------------------------------------------------ review
    def review(self):
        items = self.tree.selection()
        if len(items) != 1:
            return
        movie = self.movie_of(items[0])
        if not movie:
            return messagebox.showinfo("FamilyCut", "No movie file was found in that folder.", parent=self)
        results = fc.results_path(movie)
        if not results.exists():
            if messagebox.askyesno("FamilyCut", f"{movie.name} has not been scanned yet.\n\nScan it now?", parent=self):
                self.add_job("scan", movie)
            return
        if self.busy_with(results):
            return messagebox.showinfo("FamilyCut", "This movie is being scanned or made right now; review it when "
                                       "that is done.", parent=self)
        if str(results) in self.reviews and self.reviews[str(results)].poll() is None:
            return
        self.reviews[str(results)] = subprocess.Popen([str(GUI_PY), str(fc.HERE / "familycut_gui.py"), str(results),
                                                       "--from-home"],
                                                      cwd=str(fc.HERE))

    def busy_with(self, results):
        return any(j["state"] in ("waiting", "running") and str(fc.results_path(j["movie"])) == str(results)
                   for j in self.jobs)

    # ------------------------------------------------------------------ the queue
    def add_job(self, kind, movie, force=False):
        if any(j["movie"] == movie and j["kind"] == kind and j["state"] in ("waiting", "running") for j in self.jobs):
            return
        job = {"id": str(self.next_id), "kind": kind, "movie": Path(movie), "force": force, "state": "waiting"}
        self.next_id += 1
        self.jobs.append(job)
        what = ("Scan  " if kind == "scan" else "Make  ") + Path(movie).stem
        self.qtree.insert("", "end", iid=job["id"], values=(what, "waiting"))

    def queue_scans(self):
        picked = self.selected_movies()
        if not picked:
            return messagebox.showinfo("FamilyCut", "No movie file was found in what you picked.", parent=self)
        again = [m for _, m in picked if fc.results_path(m).exists()]
        if again and not messagebox.askyesno("FamilyCut", (f"{again[0].name} has" if len(again) == 1 else
                                             f"{len(again)} of these have") + " been scanned already.\n\nScan again? "
                                             "Your choices for scenes that are still flagged are kept; the answers the "
                                             "AI already gave are reused, so it is quicker.", parent=self):
            picked = [(i, m) for i, m in picked if m not in again]
        for _, m in picked:
            self.add_job("scan", m)

    def queue_makes(self):
        picked = self.selected_movies()
        notes, ok = [], []
        for _, m in picked:
            results = fc.results_path(m)
            if not results.exists():
                notes.append(f"{m.stem}: not scanned yet")
                continue
            if str(results) in self.reviews and self.reviews[str(results)].poll() is None:
                notes.append(f"{m.stem}: close its review window first")
                continue
            data = fc.load(results)
            open_flags = sum(1 for f in data["flags"] if not (data["decisions"].get(str(f["id"])) or {}).get("action"))
            if not fc.cuts_chosen(data) and not data.get("language"):
                notes.append(f"{m.stem}: nothing is cut and the language is not cleaned, so there is nothing to make")
                continue
            warn = []
            if open_flags:
                warn.append(f"{open_flags} flag(s) have no choice yet and stay in")
            if not data.get("language"):
                warn.append("the language has not been cleaned (Review > Clean the language)")
            if not fc.cuts_chosen(data):
                warn.append("nothing is cut, so a ProfMute Edition is made instead (only the language cleaned, "
                            "the picture copied as it is)")
            ok.append((m, warn, bool(fc.edition_made(data))))
        if notes:
            messagebox.showinfo("FamilyCut", "Not added:\n" + "\n".join(notes), parent=self)
        warned = [f"{m.stem}: " + "; ".join(w) for m, w, _ in ok if w]
        if warned and not messagebox.askyesno("FamilyCut", "\n".join(warned) + "\n\nMake the FamilyCut Edition"
                                              + ("" if len(ok) == 1 else "s") + " anyway?", parent=self):
            return
        remade = [m for m, _, made in ok if made]
        force = True
        if remade and not messagebox.askyesno("FamilyCut", (f"{remade[0].stem} already has" if len(remade) == 1 else
                                              f"{len(remade)} of these already have") + " an edition.\n\nMake it "
                                              "again and replace it?", parent=self):
            ok = [x for x in ok if x[0] not in remade]
        for m, _, _ in ok:
            self.add_job("make", m, force)

    def remove_jobs(self):
        for iid in self.qtree.selection():
            job = next((j for j in self.jobs if j["id"] == iid), None)
            if job and job["state"] != "running":
                self.jobs.remove(job)
                self.qtree.delete(iid)

    def stop_job(self):
        if self.proc and self.proc.poll() is None:
            if messagebox.askyesno("FamilyCut", "Stop the running job? A scan keeps what it has done and goes on "
                                   "from there next time.", parent=self):
                self.job["stopping"] = True
                subprocess.run(["taskkill", "/PID", str(self.proc.pid), "/T", "/F"], capture_output=True,
                               creationflags=fc.NO_WINDOW)

    def start_next(self):
        job = next((j for j in self.jobs if j["state"] == "waiting"), None)
        if not job:
            return False
        results = fc.results_path(job["movie"])
        if str(results) in self.reviews and self.reviews[str(results)].poll() is None:
            return False                       # its review window is open: wait until it closes
        job["state"] = "running"
        self.job = job
        self.qtree.set(job["id"], "state", "running")
        if job["kind"] == "scan":
            cmd = [str(CONSOLE_PY), "-u", str(fc.HERE / "familycut_scan.py"), "--gui", str(job["movie"])]
        else:
            cmd = [str(CONSOLE_PY), "-u", str(fc.HERE / "familycut_cut.py"), str(results)] + (["--force"] if job["force"] else [])
        env = dict(os.environ, PYTHONIOENCODING="utf-8")
        self.proc = subprocess.Popen(cmd, cwd=str(fc.HERE), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                     stdin=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace", env=env,
                                     creationflags=fc.NO_WINDOW)
        proc = self.proc
        log = fc.HERE / "log"
        log.mkdir(exist_ok=True)
        logfile = log / f"{job['kind']}-{time.strftime('%Y%m%d-%H%M%S')}.log"

        def read():
            with open(logfile, "w", encoding="utf-8") as f:
                for line in proc.stdout:
                    f.write(line)
                    f.flush()
                    self.lines.put(("line", line.rstrip()))
            self.lines.put(("done", proc.wait()))
        threading.Thread(target=read, daemon=True).start()
        self.bar.configure(value=0)
        self.job_note.configure(text=("Scanning " if job["kind"] == "scan" else "Making ") + job["movie"].stem + "...")
        return True

    def job_line(self, line):
        m = re.match(r"@(\d*\.?\d+)\|(.*)", line)              # the scan's progress: @0.42|what it is doing
        if m:
            self.bar.configure(value=float(m.group(1)))
            line = m.group(2)
        m2 = re.match(r"\s*(\d+\.\d)%\s+\(", line)              # the cutter's progress
        if m2:
            self.bar.configure(value=float(m2.group(1)) / 100)
        if line.strip():
            self.job_note.configure(text=f"{self.job['movie'].stem}\n{line.strip()}")
            self.job["last"] = line.strip()

    def job_done(self, code):
        job, self.job, self.proc = self.job, None, None
        if job.get("stopping"):
            state = "stopped"
        elif code == 0:
            state = "done"
        else:
            state = "failed"
        job["state"] = state
        self.qtree.set(job["id"], "state", state)
        self.bar.configure(value=1.0 if state == "done" else 0)
        if state == "failed":
            self.job_note.configure(text=f"{job['movie'].stem}: failed.\n{job.get('last', '')}\n(see the log folder)")
        self.refresh(job["movie"], made=job["kind"] == "make" and state == "done")
        if not any(j["state"] == "waiting" for j in self.jobs) and self.shutdown.get() and state != "stopped":
            subprocess.run(["shutdown", "-s", "-t", "120", "-c", "FamilyCut finished its queue."],
                           creationflags=fc.NO_WINDOW)
            self.job_note.configure(text="The queue is done. The PC shuts down in 2 minutes (run \"shutdown -a\" "
                                         "to stop that).")

    def poll(self):
        try:
            while True:
                msg = self.lines.get_nowait()
                if msg[0] == "line" and self.job:
                    self.job_line(msg[1])
                elif msg[0] == "done" and self.job:
                    self.job_done(msg[1])
        except queue.Empty:
            pass
        for results, proc in list(self.reviews.items()):    # a review window closed: its new status, and maybe Make
            code = proc.poll()
            if code is not None:
                del self.reviews[results]
                movie = fc.load(results).get("movie")
                self.refresh(movie)
                if code == MAKE_NOW:
                    self.add_job("make", Path(movie), force=True)
        if self.job is None:
            self.start_next()
        self.after(200, self.poll)

    def close(self):
        running = self.proc and self.proc.poll() is None
        if running and not messagebox.askyesno("FamilyCut", "A job is running. Stop it and close FamilyCut? (A scan "
                                               "goes on from where it stopped next time.)", parent=self):
            return
        if running:
            subprocess.run(["taskkill", "/PID", str(self.proc.pid), "/T", "/F"], capture_output=True,
                           creationflags=fc.NO_WINDOW)
        fc.remember_window(self, "home_window")
        self.destroy()


def main():
    fc.mark_running()
    try:
        fc.tool("ffmpeg")
        fc.tool("ffprobe")
    except FileNotFoundError:
        tk.Tk().withdraw()
        if messagebox.askyesno("FamilyCut", "FamilyCut needs ffmpeg, a free video tool, and it is not installed on "
                               "this PC.\n\nInstall it now with winget, the installer built into Windows?"):
            subprocess.run(["winget", "install", "--id", "Gyan.FFmpeg", "-e", "--accept-source-agreements",
                            "--accept-package-agreements"])
            messagebox.showinfo("FamilyCut", "Start FamilyCut again once ffmpeg is installed.")
        return
    Home().mainloop()


if __name__ == "__main__":
    main()
