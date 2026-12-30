"""familycut_home - FamilyCut's start screen: your Plex movies and TV shows, what has been done to each, and a queue
that scans and makes FamilyCut Editions one after another (overnight, if you like).

    uv run pythonw familycut_home.py

A movie goes: not scanned -> scanned (flags to review) -> reviewed (a choice for every flag) -> FamilyCut Edition made.
Scanning and making run as separate processes, one at a time, so the window stays free; the review screen opens in
its own window (familycut_gui.py).
"""
import json
import os
from collections import Counter
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk
from tkinter import font as tkfont

import familycut as fc
import familycut_gui as gui
import fitscreen as fs  # windows that fit the screen at any Windows scaling (shared with ProfMute and SubSync)
import familycut_language as fl
import libraryview as lv
import notify  # notifications on your phone through ntfy (shared with ProfMute)

DARK = gui.DARK
SHOW_ALL = "All movies"
STOPPED = "Scan stopped"        # a scan stopped partway: its work is kept and the next scan goes on from there
PLANNED = "Planned"             # a movie not scanned yet that you mark as one you mean to scan (Mark as planned)
SHOW_ONLY = {                   # the "Show" box: which movies the list shows, by a row's values
    SHOW_ALL: None,
    "Not scanned": lambda v: v.get("status", "").startswith("Not scanned") or v.get("status") in (PLANNED, STOPPED),
    "Planned": lambda v: v.get("status") == PLANNED,
    "To review": lambda v: "to review" in v.get("status", ""),
    "Ready to make": lambda v: v.get("status", "").startswith(("Reviewed", "Nothing flagged")),
    "Has a FamilyCut Edition": lambda v: bool(v.get("ed_own")) and v.get("ed_own") != "...",
    "Has a ProfMute Edition": lambda v: bool(v.get("ed_other")) and v.get("ed_other") != "...",
}
LOG_LINES = 5000               # the messages pane keeps this many lines
MAKE_NOW = 3                   # the review screen's exit code for "make the FamilyCut Edition now"
COPY_TIP = ("On: a movie or episode with nothing to change (nothing cut, and no language to clean) still gets a "
            "FamilyCut Edition when you make it, a copy of it with nothing changed (minutes: nothing is encoded "
            "again), so the clean library has every episode of a show and none go missing when you watch from "
            "there.\nOff: Make leaves it out and says why.")
SHUTDOWN_TIP = ("Ticked, FamilyCut shuts the PC down when the last job in the queue is done (a job you stop yourself "
                "does not count). Windows gives two minutes' notice first (type shutdown -a in the Start menu's Run "
                "box, or a command prompt, to stop it). You can tick or untick this while the queue runs.\n\n"
                "While ProfMute is open with Clean the language, the queue waits for it (both use the graphics card). "
                "Tick \"Shut down the PC\" in ProfMute's window as well: once ProfMute has done everything it can "
                "without you (every movie listened to, and each one's analysis saved), it closes, this queue runs, and "
                "then the PC shuts down.\n\n"
                "The next time you start FamilyCut, it reminds you of the movies whose language is not checked yet. "
                "Carry on now opens ProfMute with them: they are not listened to again, only the questions not "
                "answered yet are asked, then the transcripts. Remind me next time asks again at the next start. "
                "Don't remind me drops only the reminder: nothing heard or answered is lost, and picking the movies "
                "and pressing Clean the language carries on just the same.")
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
        words = f"{made['edition']} Edition made" + ("" if made.get("cuts") else " (nothing cut)")
    elif not flags:
        words = "Nothing flagged"
    elif chosen < len(flags):
        words = f"{len(flags) - chosen} to review"
    else:
        words = "Reviewed"
    if data.get("language") and not made:
        words += ", language checked"
    if data.get("dialogue_only"):               # (at the end: the Show box goes by how the status starts)
        words += " (dialogue only)"
    return {"status": words, "flags": str(len(flags)), "chosen": f"{chosen} of {len(flags)}" if flags else ""}


def shortened(lines, most=12):
    """Lines for a message box, at most `most` of them (a whole show would not fit on the screen)."""
    if len(lines) <= most:
        return "\n".join(lines)
    return "\n".join(lines[:most - 2] + [f"... and {len(lines) - most + 2} more"])


class Home(tk.Tk):
    def __init__(self):
        super().__init__()
        self.synced = lv.SubSyncRecords()        # the SubSync column: what SubSync last did to each movie's subtitles
        self.planned = {os.path.normcase(p) for p in fc.load_settings().get("planned") or [] if isinstance(p, str)}
        self.title(f"FamilyCut {fc.__version__}")
        fs.fit(self, 1360, 800, 900, 520)
        fc.restore_window(self, "home_window")       # where it was and how big, last time
        self.configure(bg=DARK["bg"])
        gui.dark_style(self)
        # ProfMute's look: Windows' own text size, and rows as tall as ProfMute's (for the screen's scaling)
        s = ttk.Style(self)
        for cls in ("TCheckbutton", "TRadiobutton"):
            s.configure(cls, font="TkDefaultFont")
        size = round(13 * self.winfo_fpixels("1i") / 96)
        s.configure("Treeview", rowheight=max(size + 8, tkfont.nametofont("TkDefaultFont").metrics("linespace") + 6))
        self.index = {}                     # normcase(movie) -> results path
        self.reviews = {}                   # results path -> review window process
        self.jobs = []                      # the queue: {"id", "kind": scan|make, "movie", "results", "force", "state"}
        self.job = None                     # the running job and its process
        self.proc = None
        self.lines = queue.Queue()          # lines from the running job's process
        self.next_id = 1
        self.batch = Counter()              # what the queue has done since it was last empty: (kind, state) -> count
        self.log_progress = False           # the last line of the messages is a progress line (replaced by the next)
        self.language = None                # ProfMute open with picked movies: {"proc", "movies": {results: movie}}
        self.build()
        self.load_library()
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.after(600, self.remind_language)
        self.after(200, self.poll)
        self.after(150, self.restore_divider)

    # ------------------------------------------------------------------ the window
    def build(self):
        top = ttk.Frame(self, padding=(12, 10, 12, 4))
        top.pack(fill="x")
        self.split = ttk.PanedWindow(self, orient="vertical")
        self.split.pack(fill="both", expand=True, padx=12, pady=(4, 12))
        panes = ttk.Frame(self.split)
        wide = int(440 * fs.scale(self))                 # (as wide as at 100 %, for the bigger text)
        side = fs.ScrollArea(panes, width=wide + 18)     # scrolled when the window is too short for all of it
        side.pack(side="right", fill="y")
        side.pack_propagate(False)
        side.grid_propagate(False)
        right = ttk.Frame(side.inner, padding=(14, 0, 0, 0))
        right.pack(fill="both", expand=True)
        left = ttk.Frame(panes)
        left.pack(side="left", fill="both", expand=True)
        self.view = lv.LibraryView(
            top, left, app="FamilyCut", libraries=fc.load_libraries, settings=(fc.load_settings, fc.save_settings),
            columns=[("status", "Status", 175), ("flags", "Flags", 45), ("chosen", "Choices", 65),
                     ("synced", "SubSync", 75)],
            status=self.status, filters=SHOW_ONLY, on_select=self.selection_changed, on_open=self.review,
            on_change=self.view_note)
        self.tree = self.view.tree
        ttk.Button(self.view.buttons, text="Settings...",
                   command=lambda: gui.edit_settings(self, self.load_library)).pack(side="right")

        self.picked = ttk.Label(right, style="Muted.TLabel", wraplength=wide - 40, justify="left",
                                text="Pick a movie (Ctrl or Shift for several, Ctrl+A for all). A show or a season counts as "
                                     "all its episodes.")
        self.picked.pack(anchor="w")
        acts = fs.Flow(right, row_gap=6)                  # (rows that wrap when the panel is narrower than they are)
        acts.pack(anchor="w", fill="x", pady=(8, 0))
        self.scan_btn = acts.add(ttk.Button(acts, text="Scan", style="Big.TButton", command=self.queue_scans), 0)
        self.talk_btn = acts.add(ttk.Button(acts, text="Scan the dialogue only",
                                            command=lambda: self.queue_scans(dialogue=True)))
        self.review_btn = acts.add(ttk.Button(acts, text="Review...", command=self.review))
        self.lang_btn = acts.add(ttk.Button(acts, text="Clean the language...", command=self.clean_language))
        row2 = fs.Flow(right, row_gap=6)
        row2.pack(anchor="w", fill="x", pady=(6, 0))
        self.make_btn = row2.add(ttk.Button(row2, text="Make the FamilyCut Edition", command=self.queue_makes), 0)
        self.forget_btn = row2.add(ttk.Button(row2, text="Forget the scan...", command=self.forget_scans))
        self.plan_btn = row2.add(ttk.Button(row2, text="Mark as planned", command=self.toggle_planned))
        self.copy_unchanged = tk.BooleanVar(value=fc.copy_unchanged())
        box = ttk.Checkbutton(right, text=fc.COPY_NAME, variable=self.copy_unchanged,
                              command=lambda: fc.save_settings(copy_unchanged=self.copy_unchanged.get()))
        box.pack(anchor="w", pady=(6, 0))
        lv.Tooltip(box, COPY_TIP)
        self.guide(right).pack(anchor="w", fill="x", pady=(8, 0))

        self.bar = ttk.Progressbar(right, mode="determinate", maximum=1.0)
        self.bar.pack(fill="x", pady=(14, 4))
        self.job_note = ttk.Label(right, style="Muted.TLabel", wraplength=wide - 40, justify="left")
        self.job_note.pack(anchor="w")

        ttk.Label(right, text="Queue", style="Head.TLabel").pack(anchor="w", pady=(12, 4))
        self.shutdown = tk.BooleanVar(value=False)
        box = ttk.Checkbutton(right, text="Shut down the PC when the queue is done", variable=self.shutdown)
        box.pack(side="bottom", anchor="w", pady=(8, 0))
        lv.Tooltip(box, SHUTDOWN_TIP)
        qb = ttk.Frame(right)
        qb.pack(side="bottom", anchor="w", pady=(6, 0))
        ttk.Button(qb, text="Remove", command=self.remove_jobs).pack(side="left")
        self.stop_btn = ttk.Button(qb, text="Stop the running job", command=self.stop_job)
        self.stop_btn.pack(side="left", padx=6)
        qframe = ttk.Frame(right)
        qframe.pack(fill="both", expand=True)
        self.qtree = ttk.Treeview(qframe, columns=("what", "state"), show="headings", height=2,   # (it fills the
                                  selectmode="extended")                                       #  room there is)
        for key, text, w in (("what", "Job", int(250 * fs.scale(self))), ("state", "State", int(100 * fs.scale(self)))):
            self.qtree.heading(key, text=text)
            self.qtree.column(key, width=w, anchor="w")
        qscroll = ttk.Scrollbar(qframe, command=self.qtree.yview)
        self.qtree.configure(yscrollcommand=qscroll.set)
        qscroll.pack(side="right", fill="y")
        self.qtree.pack(side="left", fill="both", expand=True)
        lv.Tooltip(self.qtree, "Double-click a job to see its own messages and, if it failed, why.")
        self.qtree.bind("<Double-1>", self.open_job)

        pane = ttk.Frame(self.split, padding=(0, 8, 0, 0))       # the messages of every job, as ProfMute has them
        self.text = tk.Text(pane, height=6, wrap="word", state="disabled", font=("Consolas", 10),
                            background=DARK["field"], foreground=DARK["fg"], insertbackground=DARK["fg"],
                            selectbackground=DARK["accent"], selectforeground="white", relief="flat",
                            highlightthickness=1, highlightbackground=DARK["border"], highlightcolor=DARK["border"])
        scroll = ttk.Scrollbar(pane, command=self.text.yview)
        scroll.pack(side="right", fill="y")
        self.text.pack(side="left", fill="both", expand=True)
        self.text.configure(yscrollcommand=scroll.set)
        self.job_win = lv.JobWindow(self, "FamilyCut", (fc.load_settings, fc.save_settings), self.text)
        self.split.add(panes, weight=3)
        self.split.add(pane, weight=1)
        self.selection_changed()

    def restore_divider(self, tries=20):
        """The divider where it was last time, once the window has its size."""
        at = fc.load_settings().get("home_divider")
        if not isinstance(at, int):
            return
        height = self.split.winfo_height()
        if height < 300 and tries:
            return self.after(100, lambda: self.restore_divider(tries - 1))
        self.split.sashpos(0, max(200, min(at, height - 80)))

    def log(self, line, progress=False, job=None):
        """A line in the messages pane. progress: it replaces the progress line before it, if that was one. job: it is
        about this job, so in its own messages too (see open_job)."""
        if job:
            job["log"].add(line, progress)
        t, end = self.text, lv.follow(self.text)
        t.configure(state="normal")
        if progress and self.log_progress:
            t.delete("progress", "end-1c")
        if progress:
            t.mark_set("progress", "end-1c")
            t.mark_gravity("progress", "left")
        t.insert("end", line + "\n")
        self.log_progress = progress
        extra = int(t.index("end-1c").split(".")[0]) - LOG_LINES
        if extra > 0:
            t.delete("1.0", f"{extra + 1}.0")
        if end:                     # (scrolled up to read something: left there)
            t.see("end")
        t.configure(state="disabled")

    def tell(self, event, title, message, priority=notify.NORMAL, tags=()):
        """A notification on your phone, if you set that up (Settings > Notifications)."""
        notify.send(fc.load_ntfy(), event, title, message, priority, tags, "FamilyCut",
                    said=lambda text: self.lines.put(("note", text)))

    # ------------------------------------------------------------------ the library (libraryview.LibraryView)
    def load_library(self):
        self.reindex()
        for results in self.index.values():       # ProfMute's answers that came while FamilyCut was closed
            if not self.in_language(results) and str(results) not in self.reviews:
                fl.take_pending(results)
            try:                                  # scans from before FamilyCut kept its own copy of the subtitles
                fc.keep_scanned_subtitles(fc.load(results))
            except (OSError, ValueError):
                pass
        self.view.load()

    GUIDE = (("Scan", "The AI looks at the movie and reads its subtitles: 30-60 minutes for a two-hour movie, on "
                      "the graphics card."),
             ("Scan the dialogue only", "For a movie you know has no scenes to cut: the AI only reads the subtitles, "
                                        "in a few minutes. The pictures are not checked."),
             ("Review", "Decide what happens to each flagged scene, pick any words to say instead, and add cuts or "
                        "word changes of your own."),
             ("Clean the language", "ProfMute takes one movie or many: pick several (Ctrl+A picks every movie "
                                    "showing) and they go to it as one batch. It listens to each, asks its questions "
                                    "together and shows each transcript."),
             ("Make", "The FamilyCut Edition, with your cuts and the clean language."),
             ("Forget the scan", "For a movie you do not want a FamilyCut Edition of: back to Not scanned."),
             ("Mark as planned", "A note for yourself on movies you mean to scan (Show: Planned)."))

    def guide(self, parent):
        """What each button does, one to a line with its name in bold: a read-only Text (a label cannot mix bold and
        plain), as tall as its lines, in the label's own font and colours."""
        style = ttk.Style(self)
        plain = tkfont.Font(font=style.lookup("TLabel", "font") or "TkDefaultFont")
        bold = plain.copy()
        bold.configure(weight="bold")
        self.guide_fonts = (plain, bold)            # kept: Tk forgets a font nobody holds
        t = tk.Text(parent, wrap="word", relief="flat", borderwidth=0, highlightthickness=0, padx=0, pady=0,
                    background=DARK["bg"], foreground=DARK["muted"], font=plain, spacing3=4, cursor="arrow",
                    takefocus=0, width=1, height=len(self.GUIDE))
        t.tag_configure("name", foreground=DARK["fg"], font=bold)
        for n, (name, text) in enumerate(self.GUIDE):
            t.insert("end", name, "name")
            t.insert("end", "   " + text + ("\n" if n < len(self.GUIDE) - 1 else ""))
        t.configure(state="disabled")

        def fit(_event=None):
            lines = t.count("1.0", "end-1c", "displaylines")
            lines = lines[0] if isinstance(lines, tuple) else lines
            if lines and int(t.cget("height")) != lines:
                t.configure(height=lines)
        t.bind("<Configure>", fit)
        return t

    def view_note(self, kind, text):
        if kind == "note" and not self.job:
            self.job_note.configure(text=text)

    def status(self, kind, path):
        """The Status, Flags, Choices and SubSync of a row (kind: movie = a movie's folder, episode or file = the
        file)."""
        return dict(self.scan_status(kind, path), synced=self.synced.words(kind, path))

    def scan_status(self, kind, path):
        if kind == "movie":
            f = os.path.normcase(str(path))
            results = next((r for m, r in self.index.items() if os.path.dirname(m) == f), None)
        else:
            results = self.index.get(os.path.normcase(str(path)))
        if results:
            return status_of(results)
        if self.scan_stopped(kind, path):
            return {"status": STOPPED}
        key = os.path.normcase(str(path))
        if key in self.planned or (kind == "movie" and any(os.path.dirname(p) == key for p in self.planned)):
            return {"status": PLANNED}
        return {"status": "Not scanned"}

    def reindex(self):
        """Which movies have results, and which have a scan stopped partway, read again from the work folder."""
        self.index = results_index()
        self.stopped_movies, self.stopped_names = fc.stopped_scans()

    def scan_stopped(self, kind, path):
        """A scan of this movie (kind movie: of the movie in this folder) was stopped partway."""
        if kind != "movie":
            return (os.path.normcase(str(path)) in self.stopped_movies
                    or fc.movie_dir(path).name in self.stopped_names)
        f = os.path.normcase(str(path))
        if any(os.path.dirname(m) == f for m in self.stopped_movies):
            return True
        for name in self.stopped_names:             # older ones: the folder name says the movie's name, cut to 40
            stem = name[:-9]
            for ext in lv.VIDEO:
                if fc.movie_dir(Path(path) / (stem + ext)).name == name:
                    return True
        return False

    # ------------------------------------------------------------------ planned (a note for the user, nothing more)
    def all_planned(self):
        """Every picked movie not scanned yet is planned already (the button then unmarks them). A picked show or
        season: no (its episodes are not looked at until the button is pressed)."""
        items = self.tree.selection()
        if any(self.view.rows.get(i, {}).get("kind") not in ("movie", "episode", "file") for i in items):
            return False
        rows = [self.movie_of(i) for i in items]
        rows = [m for m in rows if m and self.scan_status("file", m)["status"] in ("Not scanned", PLANNED)]
        return bool(rows) and all(os.path.normcase(str(m)) in self.planned for m in rows)

    def toggle_planned(self):
        """Mark the picked movies that are not scanned as planned, or, when every one already is (the button says Not
        planned), unmark them. A show or season counts as all its episodes."""
        picked = [m for _, m in self.selected_movies() if m]
        todo = [m for m in picked if self.scan_status("file", m)["status"] in ("Not scanned", PLANNED)]
        if not todo:
            self.job_note.configure(text="Only a movie that is not scanned yet can be marked as planned.")
            return
        keys = {os.path.normcase(str(m)) for m in todo}
        if self.all_planned():
            self.planned -= keys
            note = f"{len(keys)} movie(s) no longer planned."
        else:
            self.planned |= keys
            note = f"{len(keys)} movie(s) marked as planned."
        self.save_planned()
        for m in todo:
            self.view.refresh(m, editions_too=False)
        self.job_note.configure(text=note)
        self.selection_changed()

    def unplan(self, movie):
        """A movie scanned (or its scan forgotten) is no longer just planned."""
        key = os.path.normcase(str(movie))
        if key in self.planned:
            self.planned.discard(key)
            self.save_planned()

    def save_planned(self):
        fc.save_settings(planned=sorted(self.planned))

    def movie_of(self, item):
        return self.view.movie_of(item)

    def selected_movies(self):
        return self.view.selected()

    def selection_changed(self):
        items = self.tree.selection()
        if not items:
            self.picked.configure(text="Pick a movie (Ctrl or Shift for several, Ctrl+A for all). A show or a season counts as "
                                     "all its episodes.")
        elif len(items) == 1:
            self.picked.configure(text=self.tree.item(items[0], "text"))
        else:
            self.picked.configure(text=f"{len(items)} picked")
        one = len(items) == 1 and self.view.rows.get(items[0], {}).get("kind") in ("movie", "episode", "file")
        self.review_btn.state(["!disabled"] if one else ["disabled"])
        for b in (self.scan_btn, self.talk_btn, self.make_btn, self.forget_btn, self.plan_btn):
            b.state(["!disabled"] if items else ["disabled"])
        self.plan_btn.configure(text="Not planned" if items and self.all_planned() else "Mark as planned")
        self.lang_btn.state(["!disabled"] if items and not self.language else ["disabled"])

    def refresh(self, movie, made=False):
        """Show a movie's new status after a job or a review (made: a FamilyCut Edition was just written)."""
        self.reindex()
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
        if self.in_language(results):
            return messagebox.showinfo("FamilyCut", "ProfMute is cleaning this movie's language right now; review it "
                                       "when ProfMute is closed.", parent=self)
        if str(results) in self.reviews and self.reviews[str(results)].poll() is None:
            return
        self.reviews[str(results)] = subprocess.Popen([str(GUI_PY), str(fc.HERE / "familycut_gui.py"), str(results),
                                                       "--from-home"],
                                                      cwd=str(fc.HERE))

    def busy_with(self, results):
        return any(j["state"] in ("waiting", "running") and str(fc.results_path(j["movie"])) == str(results)
                   for j in self.jobs)

    def in_language(self, results):
        """ProfMute is open with this movie (Clean the language)."""
        return bool(self.language) and str(results) in self.language["movies"]

    # ------------------------------------------------------------------ the language: ProfMute, for several movies
    def clean_language(self, picked=None):
        """ProfMute's window for the picked movies (or picked: [(row, movie)], from the reminder): it listens to each,
        asks its questions together and shows each transcript; each movie's answer comes back when its transcript is
        checked (familycut_language)."""
        if self.language:
            return
        picked = picked or self.selected_movies()
        notes, ok, open_flags, again = [], [], [], []
        for _, m in picked:
            results = fc.results_path(m)
            if not results.exists():
                notes.append(f"{m.stem}: not scanned yet")
            elif str(results) in self.reviews and self.reviews[str(results)].poll() is None:
                notes.append(f"{m.stem}: close its review window first")
            elif self.busy_with(results):
                notes.append(f"{m.stem}: it is in the queue (scan or make)")
            else:
                fl.take_pending(results)
                data = fc.load(results)
                if not data.get("movie") or not Path(data["movie"]).is_file():
                    notes.append(f"{m.stem}: the movie file is missing")
                    continue
                ok.append((results, data))
                if any(not (data["decisions"].get(str(f["id"])) or {}).get("action") for f in data["flags"]):
                    open_flags.append(m.stem)
                if data.get("language"):
                    again.append(m.stem)
        if notes:
            messagebox.showinfo("FamilyCut", "Left out:\n" + "\n".join(notes), parent=self)
        if not ok:
            return
        if self.job:
            return messagebox.showinfo("FamilyCut", "A scan or a make is running, and ProfMute uses the graphics card "
                                       "too. Clean the language when the queue is done.", parent=self)
        if open_flags and not messagebox.askyesno("FamilyCut", (
                f"{open_flags[0]} is" if len(open_flags) == 1 else f"{len(open_flags)} of these are")
                + " not fully reviewed yet. A word you choose to say instead after this is not in ProfMute's check "
                "(clean that movie's language again then).\n\nClean the language now anyway?", parent=self):
            return
        if again and not messagebox.askyesno("FamilyCut", (
                f"{again[0]}'s language has" if len(again) == 1 else f"{len(again)} of these have their language")
                + " been cleaned already. ProfMute uses what it heard before (unless its settings changed), and your "
                "answers there are kept.\n\nClean it again?", parent=self):
            ok = [(r, d) for r, d in ok if not d.get("language")]
            if not ok:
                return
        try:
            proc = fl.open_profmute_batch([d for _, d in ok])
        except RuntimeError as e:
            return messagebox.showerror("FamilyCut", str(e), parent=self)
        self.language = {"proc": proc, "movies": {str(r): d["movie"] for r, d in ok}, "done": []}
        fl.forget_waiting(d["movie"] for _, d in ok)          # back to them: no reminder (a new one if shut down)
        self.selection_changed()
        if self.text.index("end-1c") != "1.0":
            self.log("")
        self.log(f"===== Language: ProfMute is open with {len(ok)} movie(s) =====")
        self.log("Press Start there. ProfMute listens to each movie, asks its questions together and shows each "
                 "transcript; each movie is done here when its transcript is checked.")
        if any(j["state"] == "waiting" for j in self.jobs):
            self.language["told"] = True
            self.log("The queue waits until ProfMute is closed (both use the graphics card).")
        self.job_note.configure(text=f"ProfMute is open with {len(ok)} movie(s).")

    def language_answers(self):
        """The movies whose transcript was checked in ProfMute since the last look: their answer taken, their row
        updated."""
        lang = self.language
        for results, movie in lang["movies"].items():
            if results in lang["done"] or not fl.result_file(movie).exists():
                continue
            got = fl.take_pending(results)
            if got:
                lang["done"].append(results)
                self.refresh(movie)
                said = f", {got['said']} said in the actor's voice" if got.get("said") else ""
                self.log(f"Language checked: {Path(movie).stem} ({got['spots']} spot(s) to clean{said}).")

    def language_closed(self):
        """ProfMute closed: the last answers, and which movies are still to do. Closed for "Shut down the PC..."
        (ticked in ProfMute): the PC shuts down once the queue is done, and the movies not done are reminded of at
        the next start."""
        self.language_answers()
        lang, self.language = self.language, None
        done = len(lang["done"])
        left = [m for r, m in lang["movies"].items() if r not in lang["done"]]
        self.log(f"ProfMute closed: the language of {done} movie(s) checked"
                 + (f"; not done: {', '.join(Path(m).stem for m in left)}" if left else "") + ".")
        self.job_note.configure(text=f"Language checked for {done} movie(s)." + (
            f" Not done: {len(left)} (pick them and press Clean the language again)." if left else ""))
        self.selection_changed()
        if lang["proc"].poll() == fl.PROFMUTE_SHUTS_DOWN:
            if left:
                fl.remember_waiting(left)
            self.shutdown.set(True)
            if any(j["state"] == "waiting" for j in self.jobs):
                self.log("ProfMute stopped for \"Shut down the PC\": the PC shuts down when the queue is done.")
            else:
                self.shut_down()

    def remind_language(self):
        """At the start: the movies whose language was not checked yet when the PC was shut down (Shut down the
        PC... ticked in ProfMute)."""
        data = fl.read_waiting()
        movies = []
        for m in (data or {}).get("movies", []):
            results = fc.results_path(Path(m))
            if not results.exists() or not Path(m).is_file():
                continue
            fl.take_pending(results)                        # (finished in ProfMute after all)
            lang = fc.load(results).get("language")
            if not (lang and lang.get("when", "") >= data.get("when", "")):
                movies.append(Path(m))
        if not movies:
            return fl.forget_waiting()
        names = "\n".join(f"    {m.stem}" for m in movies[:12]) + ("\n    ..." if len(movies) > 12 else "")
        answer = lv.ask_reminder(self, "FamilyCut", (
            f"When the PC was shut down ({data.get('when', 'last time')}), the language of "
            + ("this movie was" if len(movies) == 1 else f"these {len(movies)} movies was")
            + f" not checked yet:\n\n{names}\n\n"
            + ("Carry on now opens ProfMute with it; press Start there. It is not listened to again: "
               if len(movies) == 1 else
               "Carry on now opens ProfMute with them; press Start there. They are not listened to again: ")
            + "only the questions not answered yet are asked, then the transcripts.\n\n"
            "Don't remind me only drops this reminder: nothing heard or answered is lost, and picking "
            + ("the movie" if len(movies) == 1 else "the movies")
            + " and pressing Clean the language carries on just the same."))
        if answer == "forget":
            fl.forget_waiting()
        elif answer == "now":
            self.clean_language([(None, m) for m in movies])

    # ------------------------------------------------------------------ the queue
    def add_job(self, kind, movie, force=False, dialogue=False):
        """dialogue: a scan of the dialogue only. (A whole scan reads the dialogue too, so it takes the place of one
        still waiting, and none is added beside it.)"""
        for j in self.jobs:
            if j["movie"] == movie and j["kind"] == kind and j["state"] in ("waiting", "running"):
                if not j["dialogue"] or dialogue:
                    return
                if j["state"] == "waiting":
                    j["dialogue"] = False
                    self.qtree.set(j["id"], "what", self.job_name(j))
                    return
        job = {"id": str(self.next_id), "kind": kind, "movie": Path(movie), "force": force, "state": "waiting",
               "dialogue": dialogue, "log": lv.JobLog(), "error": ""}
        self.next_id += 1
        self.jobs.append(job)
        what = self.job_name(job)
        self.qtree.insert("", "end", iid=job["id"], values=(what, "Waiting"))
        if self.language and not self.language.get("told"):
            self.language["told"] = True
            self.log("The queue waits until ProfMute is closed (both use the graphics card).")

    @staticmethod
    def job_name(job):
        return ("Dialogue  " if job["dialogue"] else "Scan  " if job["kind"] == "scan" else "Make  ") + job["movie"].stem

    def queue_scans(self, dialogue=False):
        picked = self.selected_movies()
        if not picked:
            return messagebox.showinfo("FamilyCut", "No movie file was found in what you picked.", parent=self)
        again = [m for _, m in picked if fc.results_path(m).exists()]
        if again and not messagebox.askyesno("FamilyCut", (f"{again[0].name} has" if len(again) == 1 else
                                             f"{len(again)} of these have") + " been scanned already.\n\n" + (
                                             "Read the dialogue again? The scenes found before and your choices are kept."
                                             if dialogue else
                                             "Scan again? Your choices for scenes that are still flagged are kept; the "
                                             "answers the AI already gave are reused, so it is quicker."), parent=self):
            picked = [(i, m) for i, m in picked if m not in again]
        for _, m in picked:
            self.add_job("scan", m, dialogue=dialogue)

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
            if self.in_language(results) and str(results) not in self.language["done"]:
                notes.append(f"{m.stem}: ProfMute is still cleaning its language")
                continue
            fl.take_pending(results)
            data = fc.load(results)
            open_flags =sum(1 for f in data["flags"] if not (data["decisions"].get(str(f["id"])) or {}).get("action"))
            why = fc.nothing_to_make(data)
            if why:
                notes.append(f"{m.stem}: {why}")
                continue
            warn = []
            if open_flags:
                warn.append(f"{open_flags} flag(s) have no choice yet and stay in")
            if not data.get("language"):
                warn.append("the language has not been cleaned (Clean the language)")
            if fc.nothing_to_change(data):
                warn.append("nothing needs changing, so it is copied as it is (minutes: nothing is encoded again)")
            elif not fc.cuts_chosen(data):
                warn.append("nothing is cut, only the language is cleaned (that takes minutes: the picture is "
                            "copied as it is)")
            ok.append((m, warn, bool(fc.edition_made(data))))
        if notes:
            messagebox.showinfo("FamilyCut", "Not added:\n" + shortened(notes), parent=self)
        warned = [f"{m.stem}: " + "; ".join(w) for m, w, _ in ok if w]
        if warned and not messagebox.askyesno("FamilyCut", shortened(warned) + "\n\nMake the FamilyCut Edition"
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

    def forget_scans(self):
        """The picked movies' scans deleted (their work folders: flags, choices, the language check), so they show as
        Not scanned again. The movies and their editions are not touched."""
        notes, ok = [], []
        for _, m in self.selected_movies():
            found = {fc.results_path(m), self.index.get(os.path.normcase(str(m)))} - {None}
            found = [r for r in found if Path(r).exists()]
            if not found and not self.scan_stopped("file", m):
                continue
            if any(str(r) in self.reviews and self.reviews[str(r)].poll() is None for r in found):
                notes.append(f"{m.stem}: close its review window first")
            elif any(self.busy_with(r) for r in found):
                notes.append(f"{m.stem}: it is in the queue (scan or make)")
            elif any(self.in_language(r) for r in found):
                notes.append(f"{m.stem}: ProfMute is cleaning its language")
            else:
                ok.append((m, found))
        if notes:
            messagebox.showinfo("FamilyCut", "Left out:\n" + "\n".join(notes), parent=self)
        if not ok:
            if not notes:
                messagebox.showinfo("FamilyCut", "None of the picked movies has been scanned.", parent=self)
            return
        names = "\n".join(f"   {m.stem}" + ("" if found else "  (stopped partway)") for m, found in ok[:12]) + \
            (f"\n   and {len(ok) - 12} more" if len(ok) > 12 else "")
        one = len(ok) == 1
        if not messagebox.askyesno("FamilyCut", f"Forget the scan of {'this movie' if one else f'these {len(ok)} movies'}?"
                                   f"\n\n{names}\n\n" + ("Its" if one else "Their") + " flags, your choices and the "
                                   "language check are deleted, and " + ("it shows" if one else "they show") + " as Not "
                                   "scanned. " + ("What a stopped scan has done so far is deleted too, so a new "
                                   "scan starts from the beginning. " if any(not f for _, f in ok) else "") +
                                   "The movies themselves and any edition already made are not touched.",
                                   icon="warning", default="no", parent=self):
            return
        work = os.path.normcase(str(fc.WORK.resolve()))
        forgot, failed = [], []
        for m, found in ok:
            try:
                for r in found:
                    if os.path.normcase(str(Path(r).parent.parent.resolve())) == work:
                        shutil.rmtree(Path(r).parent)      # its own folder in FamilyCut's work folder
                if not found:                              # a scan stopped partway: its work folder
                    shutil.rmtree(fc.movie_dir(m))
                forgot.append(m)
                self.unplan(m)
            except OSError as e:
                failed.append(f"{m.stem}: {e}")
        self.reindex()
        for m in forgot:
            self.view.refresh(m, editions_too=False)
            self.log(f"Scan forgotten: {m.stem}")
        if failed:
            messagebox.showerror("FamilyCut", "Not all of it could be deleted (is a file open somewhere?):\n"
                                 + "\n".join(failed), parent=self)
        self.job_note.configure(text=f"Forgot the scan of {len(forgot)} movie(s).")

    def open_job(self, event):
        """A job double-clicked in the queue: its own messages, and why it failed."""
        job = next((j for j in self.jobs if j["id"] == self.qtree.identify_row(event.y)), None)
        if job:
            self.job_win.show(lambda: dict(title=self.job_name(job), state=job["state"].capitalize(), error=job["error"],
                                           log=job["log"]))

    def remove_jobs(self):
        for iid in self.qtree.selection():
            job = next((j for j in self.jobs if j["id"] == iid), None)
            if job and job["state"] != "running":
                self.jobs.remove(job)
                self.qtree.delete(iid)

    def stop_job(self):
        """Stop the running job: only it (the queue goes on with the next) or the whole queue (lv.ask_stop, the same
        in ProfMute and SubSync)."""
        if not (self.proc and self.proc.poll() is None):
            return
        waiting = [j for j in self.jobs if j["state"] == "waiting"]
        job = self.job
        what = lv.ask_stop(self, "FamilyCut", f"Stop the {job['kind']} of {job['movie'].stem}? " + (
            "A scan keeps what it has done and goes on from there next time." if job["kind"] == "scan" else
            "Making it starts over next time."), len(waiting))
        if not what or job is not self.job or not (self.proc and self.proc.poll() is None):
            return
        if what == "all":
            for j in waiting:
                j["state"] = "not run"
                self.qtree.set(j["id"], "state", "Not run")
        job["stopping"] = True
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
        self.qtree.set(job["id"], "state", "Running")
        if job["kind"] == "scan":
            cmd = [str(CONSOLE_PY), "-u", str(fc.HERE / "familycut_scan.py"), "--gui"] + (
                ["--dialogue-only"] if job["dialogue"] else []) + [str(job["movie"])]
        else:
            cmd = [str(CONSOLE_PY), "-u", str(fc.HERE / "familycut_cut.py"), str(results)] + (["--force"] if job["force"] else [])
        env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONFAULTHANDLER="1")   # (a crash then says where)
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
        self.job_note.configure(text=("Scanning the dialogue of " if job["dialogue"] else "Scanning "
                                       if job["kind"] == "scan" else "Making ") + job["movie"].stem + "...")
        if self.text.index("end-1c") != "1.0":
            self.log("")
        self.log(f"===== {'Scan the dialogue' if job['dialogue'] else job['kind'].capitalize()}: {job['movie'].stem} =====")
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
            self.log(line.rstrip(), bool(m or m2), self.job)

    def job_done(self, code):
        job, self.job, self.proc = self.job, None, None
        if job.get("stopping"):
            state = "stopped"
        elif code == 0:
            state = "done"
        else:
            state = "failed"
        job["state"] = state
        if state == "failed":
            job["error"] = self.why_failed(job, code)
        if job["kind"] == "make" and state != "done":     # the half-made edition ("<edition>.part"; see familycut_cut)
            try:
                Path(str(fc.family_copy_path(job["movie"], fc.load_libraries())) + ".part").unlink(missing_ok=True)
            except OSError:
                pass
        self.qtree.set(job["id"], "state", state.capitalize())
        self.bar.configure(value=1.0 if state == "done" else 0)
        if state == "failed":
            self.job_note.configure(text=f"{job['movie'].stem}: failed.\n{job['error']}")
        self.log({"done": "Done.", "stopped": "Stopped.", "failed": f"FAILED: {job['error']}"}[state], job=job)
        if job["kind"] == "scan" and state == "done":
            self.unplan(job["movie"])
        self.refresh(job["movie"], made=job["kind"] == "make" and state == "done")
        self.batch[(job["kind"], state)] += 1
        self.tell_job(job, state)
        if any(j["state"] == "waiting" for j in self.jobs):
            return
        shutting = self.shutdown.get() and state != "stopped"
        if state != "stopped":
            self.tell_queue(shutting)
        self.batch.clear()
        if shutting:
            self.shut_down()

    @staticmethod
    def why_failed(job, code):
        """Why a job failed: a crash by its exit code, else what the job (or ProfMute, working for it) said."""
        if code & 0xFFFFFFFF >= 0xC0000000:
            return "FamilyCut's worker stopped: " + job["log"].why_ended(code)
        said = [x.strip() for x in job["log"].text().splitlines() if x.strip()]
        told = next((x[len("FAILED: "):] for x in reversed(said) if x.startswith("FAILED: ")), None)
        return told or next((x for x in reversed(said) if x.startswith("ProfMute crashed")), None) or \
            (said[-1] if said else f"it stopped with error code {code} and wrote nothing.")

    def shut_down(self):
        """Shut the PC down in two minutes (ProfMute's and SubSync's queues do it the same way)."""
        lv.shut_down("FamilyCut")
        self.log("The PC shuts down in 2 minutes (shutdown -a stops that).")
        self.job_note.configure(text="The queue is done. The PC shuts down in 2 minutes (run \"shutdown -a\" "
                                     "to stop that).")

    def tell_job(self, job, state):
        name = job["movie"].stem
        if state == "failed":
            return self.tell("each", f"Failed: {name}", job["error"], notify.HIGH, ("x",))
        if state != "done":
            return
        try:
            data = fc.load(fc.results_path(job["movie"]))
        except Exception:
            data = {}
        if job["kind"] == "scan":
            n = len(data.get("flags", []))
            self.tell("each", f"Scanned: {name}", f"{n} flag(s), ready for you to review." if n else
                      "Nothing flagged.", tags=("mag",))
        else:
            made = fc.edition_made(data) if data else None
            edition = (made or {}).get("edition", "FamilyCut")
            self.tell("each", f"Made: {name}", f"Its {edition} Edition is ready.", tags=("white_check_mark",))

    def tell_queue(self, shutting):
        b = self.batch
        parts = [f"{b[('scan', 'done')]} scanned" if b[("scan", "done")] else "",
                 f"{b[('make', 'done')]} edition(s) made" if b[("make", "done")] else "",
                 f"{b[('scan', 'failed')] + b[('make', 'failed')]} failed" if b[("scan", "failed")] + b[("make", "failed")]
                 else ""]
        text = ", ".join(p for p in parts if p) or "Nothing was done"
        if b[("scan", "done")]:
            text += ". The scanned movies are ready for you to review"
        if shutting:
            text += ". The PC shuts down in 2 minutes"
        failed = b[("scan", "failed")] + b[("make", "failed")]
        self.tell("done", "FamilyCut's queue is done", text + ".", notify.HIGH if failed else notify.NORMAL, ("tada",))

    def poll(self):
        if self.job:
            self.job["log"].watch_memory()
        try:
            while True:
                msg = self.lines.get_nowait()
                if msg[0] == "line" and self.job:
                    self.job_line(msg[1])
                elif msg[0] == "done" and self.job:
                    self.job_done(msg[1])
                elif msg[0] == "note":
                    self.log(msg[1])
        except queue.Empty:
            pass
        for results, proc in list(self.reviews.items()):    # a review window closed: its new status, and maybe Make
            code = proc.poll()
            if code is not None:
                del self.reviews[results]
                movie = fc.load(results).get("movie")
                self.refresh(movie)
                if self.state() != "iconic":
                    self.lift()                             # back to the list, for the next one
                if code == MAKE_NOW:
                    self.add_job("make", Path(movie), force=True)
        if self.language:                                   # ProfMute open with picked movies (Clean the language)
            self.language_answers()
            if self.language["proc"].poll() is not None:
                self.language_closed()
        if self.job is None and not self.language:          # (ProfMute uses the graphics card too)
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
        try:
            fc.save_settings(home_divider=self.split.sashpos(0))
        except (OSError, tk.TclError):
            pass
        self.destroy()


def main():
    fc.mark_running()
    try:  # crisp text on high-DPI screens, as ProfMute has it
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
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
