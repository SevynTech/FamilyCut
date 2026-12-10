"""familycut_home - FamilyCut's start screen: your Plex movies and TV shows, what has been done to each, and a queue
that scans and makes family copies one after another (overnight, if you like).

    uv run pythonw familycut_home.py

A movie goes: not scanned -> scanned (flags to review) -> reviewed (a choice for every flag) -> family copy made.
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

DARK = gui.DARK
VIDEO = (".mkv", ".mp4", ".m4v", ".avi", ".mov", ".wmv", ".ts", ".m2ts", ".webm")
SHOW_ALL = "All movies"
SHOW_ONLY = {                   # the "Show" box: which movies the list shows, by their status words
    SHOW_ALL: None,
    "Not scanned": lambda s: s.startswith("Not scanned"),
    "To review": lambda s: "to review" in s,
    "Ready to make": lambda s: s.startswith(("Reviewed", "Nothing flagged")),
    "Family copy made": lambda s: s.startswith("Family copy made"),
}
MAKE_NOW = 3                   # the review screen's exit code for "make the family copy now"
PY = Path(sys.executable)
CONSOLE_PY = PY.with_name("python.exe") if PY.name.lower() == "pythonw.exe" else PY
GUI_PY = PY.with_name("pythonw.exe") if PY.with_name("pythonw.exe").exists() else PY


def video_in(folder):
    """The movie file in a movie's folder: the biggest video that is not a FamilyCut/ProfMute copy, a sample or a
    trailer. -> Path or None."""
    best = None
    try:
        for p in Path(folder).iterdir():
            name = p.name.lower()
            if p.suffix.lower() not in VIDEO or "{edition-" in name or re.search(r"\b(sample|trailer)\b", name):
                continue
            size = p.stat().st_size
            if best is None or size > best[0]:
                best = (size, p)
    except OSError:
        return None
    return best[1] if best else None


def episode_name(p, show):
    """A short name for an episode row: "1883 S01E02 Behind Us, a Cliff Bluray-1080p.mkv" in the show "1883" ->
    "S01E02 Behind Us, a Cliff"."""
    name = p.stem
    if name.lower().startswith(show.lower() + " "):
        name = name[len(show) + 1:]
    name = re.sub(r"\s+\S*-(480|576|720|1080|2160)p\b.*$", "", name, flags=re.I)
    return name.strip(" -") or p.stem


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
    """-> (status words, flags, choices made, family copy) for a results file."""
    try:
        data = fc.load(results)
    except (OSError, json.JSONDecodeError):
        return "Results unreadable", "", "", ""
    flags = data.get("flags") or []
    chosen = sum(1 for f in flags if (data["decisions"].get(str(f["id"])) or {}).get("action"))
    made = data.get("made") or []
    copy = made[-1]["when"] if made and not made[-1].get("part") else ""
    if copy:
        words = "Family copy made"
    elif not flags:
        words = "Nothing flagged"
    elif chosen < len(flags):
        words = f"{len(flags) - chosen} to review"
    else:
        words = "Reviewed"
    if data.get("language"):
        words += ", language checked"
    return words, str(len(flags)), f"{chosen} of {len(flags)}" if flags else "", copy


class Home(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("FamilyCut")
        self.geometry("1280x800")
        self.minsize(1000, 600)
        self.configure(bg=DARK["bg"])
        for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont"):
            tkfont.nametofont(name).configure(family="Segoe UI", size=10)
        gui.dark_style(self)
        self.index = {}                     # normcase(movie) -> results path
        self.rows = {}                      # tree item -> {"path", "kind": movie|show|season|episode|file}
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
        ttk.Label(top, text="FamilyCut", style="Head.TLabel").pack(side="left")
        self.library = tk.StringVar(value="Movies")
        for name in ("Movies", "TV shows"):
            ttk.Radiobutton(top, text=name, value=name, variable=self.library,
                            command=self.load_library).pack(side="left", padx=(18 if name == "Movies" else 6, 0))
        ttk.Label(top, text="Find").pack(side="left", padx=(24, 4))
        self.find = tk.StringVar()
        self.find.trace_add("write", lambda *_: self.fill())
        ttk.Entry(top, textvariable=self.find, width=28).pack(side="left")
        ttk.Label(top, text="Show").pack(side="left", padx=(18, 4))
        self.only = tk.StringVar(value=SHOW_ALL)
        self.only_box = ttk.Combobox(top, textvariable=self.only, values=list(SHOW_ONLY), state="readonly", width=20)
        self.only_box.pack(side="left")
        self.only_box.bind("<<ComboboxSelected>>", lambda e: self.fill())
        ttk.Button(top, text="Settings...", command=lambda: gui.edit_settings(self, self.load_library)).pack(side="right")
        ttk.Button(top, text="Open a movie file...", command=self.open_file).pack(side="right", padx=6)

        panes = ttk.Frame(self, padding=(12, 4, 12, 12))
        panes.pack(fill="both", expand=True)
        right = ttk.Frame(panes, padding=(14, 0, 0, 0), width=440)
        right.pack(side="right", fill="y")
        right.pack_propagate(False)
        left = ttk.Frame(panes)
        left.pack(side="left", fill="both", expand=True)
        cols = (("status", "Status", 240), ("flags", "Flags", 50), ("chosen", "Choices", 70), ("copy", "Family copy", 125))
        self.tree = ttk.Treeview(left, columns=[c[0] for c in cols], selectmode="extended")
        self.tree.heading("#0", text="Movie")
        self.tree.column("#0", width=320, stretch=True)
        for key, text, w in cols:
            self.tree.heading(key, text=text)
            self.tree.column(key, width=w, anchor="w", stretch=False)
        bar = ttk.Scrollbar(left, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<<TreeviewOpen>>", self.opened)
        self.tree.bind("<Double-1>", lambda e: self.review())
        self.tree.bind("<<TreeviewSelect>>", lambda e: self.selection_changed())
        self.tree.bind("<Control-a>", self.pick_all)
        self.tree.bind("<Control-A>", self.pick_all)

        self.picked = ttk.Label(right, style="Muted.TLabel", wraplength=400, justify="left",
                                text="Pick a movie (Ctrl or Shift for several, Ctrl+A for all).")
        self.picked.pack(anchor="w")
        acts = ttk.Frame(right)
        acts.pack(anchor="w", fill="x", pady=(8, 0))
        self.scan_btn = ttk.Button(acts, text="Scan", style="Big.TButton", command=self.queue_scans)
        self.review_btn = ttk.Button(acts, text="Review...", command=self.review)
        self.make_btn = ttk.Button(acts, text="Make the family copy", command=self.queue_makes)
        for b in (self.scan_btn, self.review_btn, self.make_btn):
            b.pack(side="left", padx=(0, 6))
        ttk.Label(right, style="Muted.TLabel", wraplength=400, justify="left", text=(
            "Scan: the AI looks at the movie and reads its subtitles (30-60 minutes for a two-hour movie, on "
            "the graphics card). Review: decide what happens to each flagged scene, and clean the language with "
            "ProfMute. Make: the family copy, with your cuts.")).pack(anchor="w", pady=(8, 0))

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

    # ------------------------------------------------------------------ the library
    def load_library(self):
        libs = fc.load_libraries()
        key = "movies" if self.library.get() == "Movies" else "tv"
        root = libs.get(key)
        self.index = results_index()
        self.entries = []
        if not root:
            self.job_note.configure(text=f"Set your Plex {'movie' if key == 'movies' else 'TV'} library in Settings "
                                         "to see it here, or open a movie file.")
            self.fill()
            return
        self.job_note.configure(text="Reading the library...")

        def read():
            try:
                names = sorted((p for p in Path(root).iterdir() if p.is_dir()), key=lambda p: p.name.lower())
            except OSError as e:
                names = []
                self.lines.put(("note", f"The library {root} could not be read: {e}"))
            self.lines.put(("library", key, names))
        threading.Thread(target=read, daemon=True).start()

    def fill(self):
        self.tree.delete(*self.tree.get_children())
        self.rows = {}
        words = self.find.get().strip().lower()
        kind = "movie" if self.library.get() == "Movies" else "show"
        self.tree.heading("#0", text="Movie" if kind == "movie" else "Show / episode")
        self.only_box.state(["!disabled", "readonly"] if kind == "movie" else ["disabled"])
        only = SHOW_ONLY.get(self.only.get()) if kind == "movie" else None
        for p in self.entries:
            if words and words not in p.name.lower():
                continue
            values = self.folder_status(p) if kind == "movie" else ()
            if only and not only(values[0]):
                continue
            item = self.tree.insert("", "end", text=p.name, values=values)
            self.rows[item] = {"path": p, "kind": kind}
            if kind == "show":
                self.tree.insert(item, "end", text="...")          # filled in when opened
        for p in (self.extra_files() if kind == "movie" else []):
            values = self.file_status(p)
            if (words and words not in p.name.lower()) or (only and not only(values[0])):
                continue
            item = self.tree.insert("", 0, text=f"{p.name}   ({p.parent})", values=values)
            self.rows[item] = {"path": p, "kind": "file"}

    def pick_all(self, _event=None):
        """Ctrl+A: pick every row in the list (with Show set to "Not scanned", that is a whole night's queue)."""
        self.tree.selection_set(self.tree.get_children())
        return "break"

    def extra_files(self):
        """Movies opened from a file (not in the library), kept in the settings."""
        return [Path(p) for p in fc.load_settings().get("extra_files", []) if Path(p).exists()]

    def folder_status(self, folder):
        f = os.path.normcase(str(folder))
        for movie, results in self.index.items():
            if os.path.dirname(movie) == f:
                return status_of(results)
        return ("Not scanned", "", "", "")

    def file_status(self, movie):
        results = self.index.get(os.path.normcase(str(movie)))
        if not results and fc.results_path(movie).exists():       # an older results file next to the movie
            results = fc.results_path(movie)
        return status_of(results) if results else ("Not scanned", "", "", "")

    def opened(self, _event):
        item = self.tree.focus()
        row = self.rows.get(item)
        if not row or row["kind"] not in ("show", "season"):
            return
        kids = self.tree.get_children(item)
        if len(kids) != 1 or self.tree.item(kids[0], "text") != "...":
            return
        self.tree.delete(kids[0])
        try:
            entries = sorted(Path(row["path"]).iterdir(), key=lambda p: p.name.lower())
        except OSError:
            return
        for p in entries:
            if p.is_dir() and row["kind"] == "show":
                sub = self.tree.insert(item, "end", text=p.name)
                self.rows[sub] = {"path": p, "kind": "season"}
                self.tree.insert(sub, "end", text="...")
            elif p.suffix.lower() in VIDEO and "{edition-" not in p.name.lower():
                show = Path(row["path"]).name if row["kind"] == "show" else Path(row["path"]).parent.name
                ep = self.tree.insert(item, "end", text=episode_name(p, show), values=self.file_status(p))
                self.rows[ep] = {"path": p, "kind": "episode"}

    def movie_of(self, item):
        """The movie file of a row (a movie's folder is looked into). -> Path or None."""
        row = self.rows.get(item)
        if not row:
            return None
        if row["kind"] == "movie":
            return video_in(row["path"])
        if row["kind"] in ("episode", "file"):
            return row["path"]
        return None

    def selected_movies(self):
        """The picked movies and episodes (a picked show or season counts as all its episodes that are listed)."""
        out = []
        for item in self.tree.selection():
            row = self.rows.get(item)
            if row and row["kind"] in ("show", "season"):
                self.tree.item(item, open=True)
                self.tree.focus(item)
                self.opened(None)
                for kid in self.tree.get_children(item):
                    k = self.rows.get(kid)
                    if k and k["kind"] == "season":
                        self.tree.focus(kid)
                        self.opened(None)
                        out += [(g, self.movie_of(g)) for g in self.tree.get_children(kid)]
                    else:
                        out.append((kid, self.movie_of(kid)))
            else:
                out.append((item, self.movie_of(item)))
        return [(i, m) for i, m in out if m]

    def selection_changed(self):
        items = self.tree.selection()
        if not items:
            self.picked.configure(text="Pick a movie (Ctrl or Shift for several, Ctrl+A for all).")
        elif len(items) == 1:
            self.picked.configure(text=self.tree.item(items[0], "text"))
        else:
            self.picked.configure(text=f"{len(items)} picked")
        one = len(items) == 1 and self.rows.get(items[0], {}).get("kind") in ("movie", "episode", "file")
        self.review_btn.state(["!disabled"] if one else ["disabled"])
        for b in (self.scan_btn, self.make_btn):
            b.state(["!disabled"] if items else ["disabled"])

    def refresh(self, movie):
        """Show a movie's new status after a job or a review."""
        self.index = results_index()
        for item, row in self.rows.items():
            if row["kind"] == "movie" and os.path.normcase(str(row["path"])) == os.path.normcase(str(Path(movie).parent)):
                self.tree.item(item, values=self.folder_status(row["path"]))
            elif row["kind"] in ("episode", "file") and os.path.normcase(str(row["path"])) == os.path.normcase(str(movie)):
                self.tree.item(item, values=self.file_status(row["path"]))

    def open_file(self):
        p = filedialog.askopenfilename(parent=self, title="Open a movie file",
                                       filetypes=[("Movies", " ".join(f"*{e}" for e in VIDEO)), ("All files", "*.*")])
        if not p:
            return
        extra = [x for x in fc.load_settings().get("extra_files", []) if os.path.normcase(x) != os.path.normcase(p)]
        fc.save_settings(extra_files=[str(Path(p))] + extra[:19])
        self.fill()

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
            warn = []
            if open_flags:
                warn.append(f"{open_flags} flag(s) have no choice yet and stay in")
            if not data.get("language"):
                warn.append("the language has not been cleaned (Review > Clean the language)")
            ok.append((m, warn, bool(data.get("made"))))
        if notes:
            messagebox.showinfo("FamilyCut", "Not added:\n" + "\n".join(notes), parent=self)
        warned = [f"{m.stem}: " + "; ".join(w) for m, w, _ in ok if w]
        if warned and not messagebox.askyesno("FamilyCut", "\n".join(warned) + "\n\nMake the family cop"
                                              + ("y" if len(ok) == 1 else "ies") + " anyway?", parent=self):
            return
        remade = [m for m, _, made in ok if made]
        force = True
        if remade and not messagebox.askyesno("FamilyCut", (f"{remade[0].stem} already has" if len(remade) == 1 else
                                              f"{len(remade)} of these already have") + " a family copy.\n\nMake it "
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
        self.refresh(job["movie"])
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
                elif msg[0] == "library":
                    want = "movies" if self.library.get() == "Movies" else "tv"
                    if msg[1] == want:
                        self.entries = msg[2]
                        self.job_note.configure(text="" if not self.job else self.job_note.cget("text"))
                        self.fill()
                elif msg[0] == "note":
                    self.job_note.configure(text=msg[1])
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
