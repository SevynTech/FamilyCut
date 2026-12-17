"""familycut_gui - the review screen: every flagged scene of a movie, one at a time, and what to do with it.

Start it with a movie's results file (or the movie: its results are in FamilyCut's work folder):
    uv run python familycut_gui.py "C:\\path\\movie.familycut.json"
Nothing is cut here: your choices are saved in the results file as you make them, and the cutter (next step)
reads them. The player inside the window is mpv (see familycut_player.py); without it, scenes play in an ffplay
window.
"""
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from tkinter import font as tkfont

from PIL import Image, ImageEnhance, ImageTk

import familycut as fc
import familycut_language as fl
import fitscreen as fs  # windows that fit the screen at any Windows scaling (shared with ProfMute and SubSync)
import familycut_player as fp
import familycut_plex as plexscan
import jellyfin
import notify  # notifications on your phone through ntfy (shared with ProfMute)

DARK = dict(bg="#1e1e1e", panel="#252526", field="#2b2b2b", fg="#e6e6e6", muted="#9a9a9a", border="#3c3c3c",
            button="#333333", hover="#404040", accent="#3b82f6", flag="#f59e0b", pick="#a855f7", cut="#ef4444",
            other_cut="#7a2424", kept="#6b6b6b")   # other_cut: cut by another flag; kept: a scene left in
NOTIFY_EVENTS = [("each", "When each scan or FamilyCut Edition is done or fails", True),
                 ("done", "When the queue is done", True)]
ACTION_TEXT = {"cut": "Cut the scene", "replace": "Replace a word", "mute": "Mute a word", "leave": "Leave it in"}
ACTION_SHORT = {"cut": "cut", "replace": "replace", "mute": "mute", "leave": "leave in", None: "-"}
SCREEN_W, SCREEN_H = 880, 367      # the player at its biggest, at 100 % (2.4:1, most movies; others get black bars);
                                   # smaller when the screen has no room for it (Review.fit_layout)
THUMBS = 8                         # thumbnails, in two rows
AROUND = 3.0                       # seconds played before and after the cut
PREVIEW_SIDE = 5.0                 # seconds kept on each side of the cut in "Preview the cut"
NEW_CUT = 5.0                      # seconds a cut of your own starts with (Add a cut...)
NEAR_GAP = 5.0                     # two cuts closer than this leave too little movie between them (a warning)


def dark_title_bar(window):
    """Ask Windows for a dark title bar, as ProfMute does; harmless where that is not supported."""
    try:
        import ctypes
        hwnd = ctypes.windll.user32.GetParent(window.winfo_id())
        if not hwnd:
            return
        value = ctypes.c_int(1)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(value), ctypes.sizeof(value))
        ctypes.windll.user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, 0x0027)  # redraw the frame, nothing else
    except Exception:
        pass


def dark_style(root):
    """The dark look, shared by every FamilyCut window."""
    # a dark title bar on this window and on every window opened from it, as each one first shows
    root.bind("<Map>", lambda e: dark_title_bar(root) if e.widget is root else None, add="+")
    root.bind_class("Toplevel", "<Map>", lambda e: dark_title_bar(e.widget), add="+")
    icon = Path(__file__).with_name("familycut.ico")
    if icon.exists():
        try:
            root.iconbitmap(default=str(icon))
        except tk.TclError:
            pass
    s = ttk.Style(root)
    s.theme_use("clam")
    s.configure(".", background=DARK["bg"], foreground=DARK["fg"], fieldbackground=DARK["field"],
                bordercolor=DARK["border"], lightcolor=DARK["border"], darkcolor=DARK["border"])
    s.configure("Treeview", background=DARK["field"], fieldbackground=DARK["field"], foreground=DARK["fg"],
                rowheight=26, borderwidth=0)
    s.configure("Treeview.Heading", background=DARK["button"], foreground=DARK["fg"], relief="flat")
    s.map("Treeview", background=[("selected", DARK["accent"])], foreground=[("selected", "white")])
    s.configure("TButton", background=DARK["button"], foreground=DARK["fg"], padding=(10, 3))
    s.map("TButton", background=[("disabled", DARK["bg"]), ("pressed", DARK["border"]), ("active", DARK["hover"])],
          foreground=[("disabled", DARK["muted"])])
    s.configure("TScrollbar", background=DARK["button"], bordercolor=DARK["bg"], troughcolor=DARK["bg"],
                arrowcolor=DARK["fg"])
    s.map("TScrollbar", background=[("disabled", DARK["bg"]), ("active", DARK["hover"])])
    s.map("TEntry", bordercolor=[("focus", DARK["accent"])], lightcolor=[("focus", DARK["accent"])])
    s.map("Treeview.Heading", background=[("active", DARK["hover"])])
    s.configure("Big.TButton", font=("Segoe UI", 10, "bold"))
    for cls in ("TRadiobutton", "TCheckbutton"):
        s.configure(cls, background=DARK["bg"], foreground=DARK["fg"], font=("Segoe UI", 11),
                    indicatorbackground=DARK["field"], indicatorforeground="#ffffff")
        s.map(cls, foreground=[("disabled", DARK["muted"])], background=[("active", DARK["bg"])],
              indicatorbackground=[("selected", DARK["accent"]), ("disabled", DARK["bg"]), ("active", DARK["hover"])])
    s.configure("TEntry", fieldbackground=DARK["field"], foreground=DARK["fg"], insertcolor=DARK["fg"])
    s.configure("TCombobox", fieldbackground=DARK["field"], background=DARK["button"], foreground=DARK["fg"],
                arrowcolor=DARK["fg"])
    s.map("TCombobox", fieldbackground=[("readonly", DARK["field"])], foreground=[("readonly", DARK["fg"])],
          selectbackground=[("readonly", DARK["field"])], selectforeground=[("readonly", DARK["fg"])])
    root.option_add("*TCombobox*Listbox.background", DARK["field"])
    root.option_add("*TCombobox*Listbox.foreground", DARK["fg"])
    root.option_add("*TCombobox*Listbox.selectBackground", DARK["accent"])
    s.configure("Muted.TLabel", foreground=DARK["muted"])
    s.configure("Head.TLabel", font=("Segoe UI", 14, "bold"))
    s.configure("Why.TLabel", foreground=DARK["flag"], font=("Segoe UI", 11))
    s.configure("Pos.TLabel", font=("Consolas", 12))
    s.configure("TNotebook", background=DARK["bg"], borderwidth=0, tabmargins=(2, 4, 2, 0))
    s.configure("TNotebook.Tab", background=DARK["button"], foreground=DARK["fg"], padding=(14, 4))
    s.map("TNotebook.Tab", background=[("selected", DARK["bg"]), ("active", DARK["hover"])],
          lightcolor=[("selected", DARK["bg"])])
    s.configure("TProgressbar", background=DARK["accent"], troughcolor=DARK["field"])


class Review(tk.Tk):
    exit_code = 0                    # 3: make the FamilyCut Edition now (the start screen does it)
    from_home = False                # opened from the start screen (familycut_home.py)

    def __init__(self, path):
        super().__init__()
        self.path = Path(path)
        self.data = fc.load(self.path)
        self.flags = self.data["flags"]
        self.movie = self.data["movie"]
        self.cues = fc.cues_of(self.data)                 # on the movie's own time
        self.step = float(self.data.get("frame_step", 3))
        self.frames = Path(self.data.get("frames_dir", ""))
        self.profmute = fc.find_profmute()
        self.language = None             # ProfMute's window while it is open: (process, its result file)
        # ProfMute's answer, if it came while this window was closed; save() writes the language only when this
        # window took one (otherwise the start screen may have taken a newer one meanwhile)
        self.took_language = bool(fl.take_result(self.path, self.data, fl.result_file(self.movie)))
        self.player = None
        self.mode = None                 # what the player has: "scene" (the movie), "preview", or None
        self.span = (0.0, 1.0)           # the stretch the seek bar shows (seconds, in what the player has)
        self.preview_at = None           # where the cut is in the preview
        self.making_preview = False
        self.last_seek = 0.0
        self.current = None
        self.thumb_refs = []
        self.word_pick = None            # (first, last) word numbers while choosing words
        self.picked_line = None          # the line clicked in "What was said" (Change a word in the picked line)
        self.preparing = set()           # flags of your own still getting their shot changes and pictures
        self.title(f"FamilyCut - {Path(self.movie).stem}")
        fs.fit(self, 1400, 800, 760, 520)
        fc.restore_window(self, "review_window", zoomed=True)   # maximized, until you choose otherwise
        self.configure(bg=DARK["bg"])
        for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont"):   # (not option_add("*Font"):
            tkfont.nametofont(name).configure(family="Segoe UI", size=10)            #  that beats the label styles)
        self.style()
        self.build()
        self.fill_list()
        self.bind_keys()
        self.after(300, self.start_player)
        if self.flags:
            first = next((f for f in self.flags if str(f["id"]) not in self.data["decisions"]), self.flags[0])
            self.tree.selection_set(str(first["id"]))
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.tick()

    # ------------------------------------------------------------------ look
    def style(self):
        dark_style(self)

    def build(self):
        left = ttk.Frame(self, padding=(10, 10, 0, 10))
        left.pack(side="left", fill="y")
        ttk.Label(left, text="Flagged scenes", style="Head.TLabel").pack(anchor="w", pady=(0, 6))
        self.tree = ttk.Treeview(left, columns=("time", "what", "choice"), show="headings", height=8,
                                 selectmode="extended")  # Ctrl/Shift-click: several cuts on the seek bar
        for col, text, w in (("time", "Time", 70), ("what", "What", 200), ("choice", "Your choice", 80)):
            self.tree.heading(col, text=text)
            self.tree.column(col, width=w, anchor="w")
        self.tree.pack(fill="y", expand=True)
        self.tree.bind("<<TreeviewSelect>>", lambda e: self.picked_changed())
        self.editing_font = tkfont.nametofont("TkDefaultFont").copy()   # the flag being changed: bold in the list
        self.editing_font.configure(weight="bold")
        self.tree.tag_configure("editing", font=self.editing_font)
        self.progress = ttk.Label(left, style="Muted.TLabel")
        self.progress.pack(anchor="w", pady=(6, 0))

        right = ttk.Frame(self, padding=(12, 10, 12, 10))
        right.pack(side="left", fill="both", expand=True)
        self.head = ttk.Label(right, style="Head.TLabel")
        self.head.pack(anchor="w")
        # several flags picked (Ctrl/Shift-click): which of them your choices go to
        self.picked_row = ttk.Frame(right)
        ttk.Label(self.picked_row, text="Several scenes are picked. Changing:").pack(side="left")
        self.picked_box = ttk.Combobox(self.picked_row, state="readonly", width=60)
        self.picked_box.pack(side="left", padx=(8, 0))
        self.picked_box.bind("<<ComboboxSelected>>", lambda e: self.change_picked())
        ttk.Label(self.picked_row, style="Muted.TLabel",
                  text="(all their cuts are on the bar; this one has a white edge)").pack(side="left", padx=(8, 0))
        self.why = ttk.Label(right, style="Why.TLabel", wraplength=1400, justify="left")
        self.why.pack(anchor="w", pady=(2, 6))
        # at the bottom, always in view (packed first, they keep their room): the next scene, the language, Done
        nav = ttk.Frame(right)
        nav.pack(side="bottom", anchor="w", fill="x", pady=(8, 0))
        ttk.Button(nav, text="Settings...", command=self.edit_settings).pack(side="right")
        ttk.Button(nav, text="◀  Previous scene", command=lambda: self.go(-1)).pack(side="left")
        ttk.Button(nav, text="Next scene  ▶", style="Big.TButton", command=lambda: self.go(1)).pack(side="left", padx=6)
        self.saved = ttk.Label(nav, style="Muted.TLabel")
        self.saved.pack(side="left", padx=12)
        self.done = ttk.Frame(right)     # Done: beside the language, or on a row of its own when there is no room
        if self.from_home:
            ttk.Button(self.done, text="Done: make the FamilyCut Edition", style="Big.TButton",
                       command=self.make_now).pack(side="right")
            ttk.Button(self.done, text="Done: back to the movie list", command=self.close).pack(side="right", padx=6)
        self.lang = lang = ttk.Frame(right)   # the language: ProfMute, in its own window (familycut_language)
        lang.pack(side="bottom", anchor="w", fill="x", pady=(8, 0))
        self.lang_btn = ttk.Button(lang, text="Clean the language (ProfMute)...", command=self.clean_language)
        self.lang_btn.pack(side="left")
        self.lang_note = ttk.Label(lang, style="Muted.TLabel", text=fl.summary(self.data), justify="left")
        self.done.pack(in_=lang, side="right", padx=(12, 0))
        self.done.lift(lang)          # (made before the row it sits in, so it would be drawn under it)
        self.lang_note.pack(side="left", padx=12)

        # the player and the cut, and beside them (or below, with no room beside) the scene and your choice:
        # scrolled when even so the window is too small for them
        self.body = fs.ScrollArea(right)
        self.body.pack(fill="both", expand=True)
        self.col_a = ttk.Frame(self.body.inner)           # the player
        self.col_cut = ttk.Frame(self.body.inner)         # the cut's ends and fade
        self.col_b = ttk.Frame(self.body.inner)           # the scene's pictures and lines, your choice
        self.arranged = self.fitted = self.done_beside = None
        self.screen_w, self.screen_h = SCREEN_W, SCREEN_H
        self.build_player(self.col_a)
        self.build_cut(self.col_cut)
        self.build_scene(self.col_b)
        self.body.canvas.bind("<Configure>", lambda e: self.after_idle(self.fit_layout), add="+")
        self.fit_layout()

    def build_player(self, parent):
        self.screen = tk.Frame(parent, bg="black", width=SCREEN_W, height=SCREEN_H)
        self.screen.pack(anchor="w")
        self.screen.pack_propagate(False)
        self.no_player = tk.Frame(self.screen, bg="black")
        self.no_player_text = tk.Label(self.no_player, bg="black", fg=DARK["muted"], justify="center",
                                       font=("Segoe UI", 11), wraplength=SCREEN_W - 80,
                                       text="The built-in player (mpv, in FamilyCut's tools folder) is missing, so "
                                            "scenes play in a separate window without a seek bar.\nInstall FamilyCut "
                                            "again to put the player back.")
        self.no_player_text.pack(pady=(int(130 * SCREEN_H / 367), 12))

        self.bar = tk.Canvas(parent, width=SCREEN_W, height=int(46 * fs.scale(self)), bg=DARK["field"], highlightthickness=0,
                             cursor="hand2")
        self.bar.pack(anchor="w", pady=(4, 0))
        self.bar.bind("<Button-1>", self.bar_seek)
        self.bar.bind("<B1-Motion>", self.bar_seek)

        ctl = fs.Flow(parent)            # (rows that wrap when the window has no room for them on one)
        ctl.pack(anchor="w", fill="x", pady=(4, 0))
        self.play_button = ctl.add(ttk.Button(ctl, text="▶ / ❚❚", width=7, command=self.toggle), 0)
        ctl.add(ttk.Button(ctl, text="◀ frame", command=lambda: self.frame(-1)), 6)
        ctl.add(ttk.Button(ctl, text="frame ▶", command=lambda: self.frame(1)), 2)
        self.pos_label = ctl.add(ttk.Label(ctl, style="Pos.TLabel", width=12, anchor="center"), 8)
        ctl.add(ttk.Button(ctl, text="Set cut start here", command=lambda: self.cut_here(0)), 8)
        ctl.add(ttk.Button(ctl, text="Set cut end here", command=lambda: self.cut_here(1)), 4)
        ctl.add(ttk.Button(ctl, text="Add a cut...", command=self.add_cut), 12)

        play = fs.Flow(parent)
        play.pack(anchor="w", fill="x", pady=(8, 0))
        play.add(ttk.Button(play, text="▶  Play the scene", style="Big.TButton", command=self.play_scene), 0)
        play.add(ttk.Button(play, text="▶  Preview the cut", command=self.preview_cut), 6)
        play.add(ttk.Button(play, text="■  Stop", command=self.stop), 6)
        self.play_note = ttk.Label(parent, style="Muted.TLabel", wraplength=SCREEN_W)
        self.play_note.pack(anchor="w", pady=(4, 0))

    def build_cut(self, parent):
        row_a = ttk.Frame(parent)
        row_a.pack(anchor="w", pady=(10, 2))
        self.cut_a = self.cut_end(row_a, "Cut from", 0)
        row_b = ttk.Frame(parent)
        row_b.pack(anchor="w", pady=(0, 2))
        self.cut_b = self.cut_end(row_b, "Cut to", 1)
        row_c = ttk.Frame(parent)
        row_c.pack(anchor="w", pady=(2, 0))
        self.cut_len = ttk.Label(row_c, style="Muted.TLabel")
        self.cut_len.pack(side="left")
        ttk.Button(row_c, text="Reset the cut", command=self.reset_cut).pack(side="left", padx=10)
        self.cut_row = row_a
        self.cut_hint = ttk.Label(parent, text="The numbers move that end of the cut by that many seconds;  ⏮ ⏭ jump "
                                  "it to the previous or next shot change (cuts look cleanest there).",
                                  style="Muted.TLabel", wraplength=SCREEN_W)
        self.cut_hint.pack(anchor="w")
        row_f = fs.Flow(parent, gap=8)
        row_f.pack(anchor="w", fill="x", pady=(8, 0))
        row_f.add(ttk.Label(row_f, text="Sound fade at the cut"), 0)
        self.fade = tk.StringVar()
        fade_box = row_f.add(ttk.Combobox(row_f, textvariable=self.fade, values=[fc.fade_text(x) for x in fc.FADES],
                                          width=6, state="readonly", font=("Segoe UI", 11)))
        fade_box.bind("<<ComboboxSelected>>", lambda e: self.set_fade())
        row_f.add(ttk.Label(row_f, text="out before the cut, and back in after it (an even, straight fade).",
                            style="Muted.TLabel"))

    def build_scene(self, parent):
        self.strip = tk.Frame(parent, bg=DARK["bg"])
        self.strip.pack(anchor="w", fill="x")
        ttk.Label(parent, text="Click a picture to play from there.", style="Muted.TLabel").pack(anchor="w")

        ttk.Label(parent, text="What was said", style="Muted.TLabel").pack(anchor="w", pady=(10, 2))
        self.lines = tk.Text(parent, height=8, width=30, bg=DARK["field"],  # width: as wide as the column
                             fg=DARK["fg"], relief="flat", wrap="word",
                             font=("Segoe UI", 11), padx=8, pady=6, cursor="arrow", insertwidth=0)
        self.lines.pack(fill="x")
        # words and lines are picked by clicking them (their tag bindings): the box's own text selection (drag,
        # Shift-, Ctrl-, double-click) would paint them blue over the picked words, so it is switched off
        for ev in ("<Button-1>", "<B1-Motion>", "<Shift-Button-1>", "<Control-Button-1>", "<Double-Button-1>",
                   "<Triple-Button-1>", "<Shift-B1-Motion>", "<Control-B1-Motion>", "<B1-Leave>"):
            self.lines.bind(ev, lambda e: "break")
        self.lines.tag_configure("time", foreground=DARK["muted"], font=("Consolas", 10))
        self.lines.tag_configure("flagged", background="#3a2a0a")
        self.lines.tag_configure("pick", background=DARK["pick"], foreground="white")
        self.lines.tag_configure("word")
        self.lines.tag_bind("word", "<Enter>", lambda e: self.lines.configure(cursor="hand2"))
        self.lines.tag_bind("word", "<Leave>", lambda e: self.lines.configure(cursor="arrow"))
        self.lines.tag_configure("linepick", background="#33415a")
        self.lines.tag_bind("line", "<Enter>", lambda e: self.lines.configure(cursor="hand2"))
        self.lines.tag_bind("line", "<Leave>", lambda e: self.lines.configure(cursor="arrow"))
        row_w = fs.Flow(parent, gap=8)
        row_w.pack(anchor="w", fill="x", pady=(4, 0))
        self.word_btn = row_w.add(ttk.Button(row_w, text="Change a word in the picked line", command=self.change_word), 0)
        self.word_note = row_w.add(ttk.Label(row_w, style="Muted.TLabel"))

        choice = ttk.Frame(parent)
        choice.pack(anchor="w", pady=(12, 0), fill="x")
        ttk.Label(choice, text="Your choice", style="Muted.TLabel").pack(anchor="w")
        row = self.choice_row = fs.Flow(choice, gap=14)
        row.pack(anchor="w", fill="x", pady=4)
        self.action = tk.StringVar()
        self.radios = {}
        for a in fc.ACTIONS:
            r = row.add(ttk.Radiobutton(row, text=ACTION_TEXT[a], value=a, variable=self.action, command=self.chose))
            self.radios[a] = r
        self.remove_btn = row.add(ttk.Button(row, text="Remove this flag", command=self.remove_own))   # your own flags
        row.show(self.remove_btn, False)
        say = ttk.Frame(choice)
        say.pack(anchor="w", pady=(4, 0))
        ttk.Label(say, text="Say instead:").pack(side="left")
        self.say = tk.StringVar()
        self.say_entry = ttk.Entry(say, textvariable=self.say, width=24, font=("Segoe UI", 11))
        self.say_entry.pack(side="left", padx=6)
        self.say.trace_add("write", lambda *_: self.save_choice())
        self.hint = ttk.Label(choice, style="Muted.TLabel", wraplength=560, justify="left")
        self.hint.pack(anchor="w", pady=(6, 0))
        self.overlap = ttk.Label(choice, style="Why.TLabel", wraplength=560, justify="left")
        self.overlap.pack(anchor="w", pady=(8, 0))
        self.join_btn = ttk.Button(choice, command=self.join_near)       # shown when a cut is close to another

    def fit_layout(self):
        """The screen fitted to the room there is (bigger Windows text, a small screen, a smaller window). Wide: the
        player with the cut under it, and the scene and your choice beside them (as at 100 % on a big screen). Less
        room: the cut's rows under both. Narrow: one under the other. The player as big as there is room for, up to
        its full size, and smaller (down to a third) to keep the cut under it in view; rows of buttons wrap. What
        still does not fit is scrolled to (self.body)."""
        c = self.body.canvas
        W, H = c.winfo_width(), c.winfo_height()
        if W <= 1 or H <= 1 or self.fitted == (W, H):
            return
        self.fitted = (W, H)
        self.body.hold()                  # (the scroll bars looked at once it is all fitted, not in between)
        try:
            self.fit_body(W, H)
        finally:
            self.body.release()

    def fit_body(self, W, H):
        s = fs.scale(self)
        gap, big = int(16 * s), int(SCREEN_W * s)
        need_b = int(320 * s)                                     # (your choice's buttons wrap when narrower)
        need_cut = self.cut_row.winfo_reqwidth()                  # the cut's ends do not wrap
        if W - gap - need_b >= need_cut:
            how, pw = "wide", W - gap - need_b
        elif W - gap - need_b >= int(380 * s):
            how, pw = "beside", W - gap - need_b
        else:
            how, pw = "under", W
        if how != self.arranged:
            self.arranged = how
            for w in (self.col_a, self.col_cut, self.col_b):
                w.grid_forget()
            inner = self.body.inner
            for i in range(3):
                inner.columnconfigure(i, weight=0)
                inner.rowconfigure(i, weight=0)
            self.col_a.grid(row=0, column=0, sticky="new" if how == "under" else "nw")
            if how == "under":
                self.col_cut.grid(row=1, column=0, sticky="new", pady=(4, 0))
                self.col_b.grid(row=2, column=0, sticky="nsew", pady=(gap, 0))
                inner.columnconfigure(0, weight=1)
                inner.rowconfigure(2, weight=1)
            else:
                self.col_b.grid(row=0, column=1, rowspan=2 if how == "wide" else 1, sticky="nsew", padx=(gap, 0))
                self.col_cut.grid(row=1, column=0, columnspan=1 if how == "wide" else 2, sticky="nw", pady=(4, 0))
                inner.columnconfigure(1, weight=1)
                inner.rowconfigure(1, weight=1)
        self.size_player(min(big, pw))
        self.update_idletasks()
        if how != "under":    # the player smaller, when that keeps the cut under it in view
            rest = self.col_a.winfo_reqheight() - self.screen_h + self.col_cut.winfo_reqheight()
        else:                 # (one under the other: the player and its buttons in at most half the height)
            rest = self.col_a.winfo_reqheight() - self.screen_h + H // 2
        if rest + self.screen_h > H:
            self.size_player(min(self.screen_w, max(big // 3, round((H - rest) * SCREEN_W / SCREEN_H))))
        self.update_idletasks()
        col_a = max(self.screen_w, self.col_a.winfo_reqwidth())
        self.play_note.configure(wraplength=col_a)
        self.cut_hint.configure(wraplength=max(col_a, need_cut) if how != "beside" else max(need_cut, W - 8))
        room_b = W if how == "under" else W - gap - max(col_a, need_cut if how == "wide" else 0)
        for label in (self.hint, self.overlap):
            label.configure(wraplength=max(200, room_b - 8))
        right = self.lang.master.winfo_width()
        self.why.configure(wraplength=max(300, right - 8))
        beside = self.lang_btn.winfo_reqwidth() + self.done.winfo_reqwidth() + int(220 * s) <= right
        if beside != self.done_beside:          # Done beside the language, or on a row of its own above Next scene
            self.done_beside = beside
            self.done.pack_forget()
            if beside:
                self.done.pack(in_=self.lang, side="right", padx=(12, 0), before=self.lang_note)
                self.done.lift(self.lang)
            else:
                self.done.pack(in_=self.lang.master, side="bottom", anchor="e", pady=(8, 0), before=self.lang)
        self.lang_note.configure(wraplength=max(200, right - self.lang_btn.winfo_reqwidth()
                                                - (self.done.winfo_reqwidth() if beside else 0) - 40))
        if self.current and abs(self.col_b.winfo_width() - getattr(self, "thumbs_for", 0)) > 40:
            self.show_thumbs()

    def fit_lines(self):
        """What was said: as tall as its lines (3 to 8 rows), so a short scene leaves room for the rest."""
        t = self.lines
        t.update_idletasks()
        try:
            rows = int(t.count("1.0", "end", "displaylines")[0])
        except (tk.TclError, TypeError, IndexError):
            rows = int(t.index("end-1c").split(".")[0])
        t.configure(height=min(8, max(3, rows)))

    def size_player(self, w):
        """The player (and the seek bar under it) w pixels wide, at the movie screen's shape."""
        self.screen_w, self.screen_h = w, round(w * SCREEN_H / SCREEN_W)
        self.screen.configure(width=self.screen_w, height=self.screen_h)
        self.bar.configure(width=self.screen_w)
        self.no_player_text.configure(wraplength=max(200, self.screen_w - 80))

    def cut_end(self, parent, text, end):
        """One end of the cut: label, shot jump back, steps back (big to small), the time, steps on, shot jump on."""
        ttk.Label(parent, text=text, width=9).pack(side="left")
        ttk.Button(parent, text="⏮", width=3, command=lambda: self.move(end, -1)).pack(side="left", padx=(0, 4))
        for step in sorted(fc.STEPS, reverse=True):
            ttk.Button(parent, text=f"−{step:g}", width=4,
                       command=lambda s=step: self.move(end, -1, s)).pack(side="left", padx=1)
        shown = ttk.Label(parent, width=11, anchor="center", font=("Consolas", 12))
        shown.pack(side="left", padx=4)
        for step in sorted(fc.STEPS):
            ttk.Button(parent, text=f"+{step:g}", width=4,
                       command=lambda s=step: self.move(end, 1, s)).pack(side="left", padx=1)
        ttk.Button(parent, text="⏭", width=3, command=lambda: self.move(end, 1)).pack(side="left", padx=(4, 0))
        return shown

    def bind_keys(self):
        """Space plays/pauses, left/right (or , and .) step one frame - wherever the keyboard is, except while
        typing. A clicked button keeps the keyboard, and space would press it again, so for buttons, choices, the
        fade box and the list these keys are taken over too ("break" stops their own handling)."""
        keys = {"space": self.toggle, "Left": lambda: self.frame(-1), "Right": lambda: self.frame(1),
                "comma": lambda: self.frame(-1), "period": lambda: self.frame(1)}
        for key, fn in keys.items():
            self.bind(f"<{key}>", lambda e, fn=fn: None if isinstance(e.widget, (tk.Entry, ttk.Entry)) else fn())
            if key in ("space", "Left", "Right"):
                for cls in ("TButton", "TRadiobutton", "TCombobox", "Treeview"):
                    self.bind_class(cls, f"<{key}>", lambda e, fn=fn: (fn(), "break")[1])

    # ------------------------------------------------------------------ the player
    def start_player(self):
        self.update_idletasks()
        self.player = fp.Player(self.screen.winfo_id())
        timing = self.data.get("srt_timing") or {}
        self.player.sub_delay = -timing.get("offset", 0.0) if timing.get("sure") else 0.0
        if self.player.embedded:
            self.no_player.place_forget()
        else:
            self.no_player.place(relx=0, rely=0, relwidth=1, relheight=1)

    def player_ready(self):
        if self.player:
            self.player.close()
        self.start_player()
        self.play_note.configure(text="The player is ready.")

    def tick(self):
        p = self.player
        if p:                                                    # keys pressed while the video had the keyboard
            while not p.keys.empty():
                {"space": self.toggle, "left": lambda: self.frame(-1), "right": lambda: self.frame(1)}.get(
                    p.keys.get_nowait(), lambda: None)()
        pos = p.pos if p and p.embedded and self.mode else None
        self.pos_label.configure(text="-" if pos is None else fc.stamp(pos, True))
        self.draw_bar(pos)
        self.after(100, self.tick)

    def draw_bar(self, pos=None):
        c = self.bar
        c.delete("all")
        w = int(c.winfo_width() or SCREEN_W)
        lo, hi = self.span
        x = lambda t: 8 + (w - 16) * (t - lo) / max(1e-3, hi - lo)
        c.create_rectangle(8, 14, w - 8, 30, fill="#3a3a3a", outline="")
        if self.current and self.mode != "preview":
            a, b = self.decision()["cut"]
            picked = [f for f in self.picked_flags() if f is not self.current]
            others = [(max(lo, oa), min(hi, ob)) for f, oa, ob in self.other_cuts()
                      if ob > lo and oa < hi and f not in picked]
            for oa, ob in others:                                # cut by another flag: dark red, striped
                x0, x1 = x(oa), x(ob)
                c.create_rectangle(x0, 14, x1, 30, fill=DARK["other_cut"], outline="")
                for sx in range(int(x0) - 16, int(x1), 7):
                    c.create_line(max(x0, sx), 30 - (max(x0, sx) - sx), min(x1, sx + 16), 30 - (min(x1, sx + 16) - sx),
                                  fill=DARK["bg"], width=2)
            for f in picked:                                     # the other picked flags (Ctrl/Shift-click): solid
                pa, pb = self.cut_of(f)
                act = (self.data["decisions"].get(str(f["id"])) or {}).get("action")
                c.create_rectangle(x(max(lo, pa)), 14, x(min(hi, pb)), 30, outline="",
                                   fill=DARK["cut"] if act in ("cut", None, "") else DARK["kept"])
            c.create_rectangle(x(max(lo, a)), 14, x(min(hi, b)), 30, fill=DARK["cut"] if self.cutting() else DARK["kept"],
                               outline="white" if picked else "", width=2 if picked else 1)
            taken = []                                           # the times under the bar, never on top of each other:
            for pa, pb in [(a, b)] + [self.cut_of(f) for f in picked]:          # this scene's first, then the others
                one, two = fc.stamp(pa, True), fc.stamp(pb, True)
                marks = [(x(pa), one), (x(pb), two)] if x(pb) - x(pa) > 7 * (len(one) + len(two)) / 2 + 8 else \
                    [((x(pa) + x(pb)) / 2, f"{one} - {two}")]   # a narrow cut: one label for both ends
                for mx, text in marks:
                    half = 3.5 * len(text) + 4
                    mx = min(max(mx, half), w - half)            # inside the bar, not cut off at its ends
                    if all(mx + half < l or mx - half > r for l, r in taken):
                        taken.append((mx - half, mx + half))
                        c.create_text(mx, 40, text=text, fill=DARK["muted"], font=("Consolas", 8))
        elif self.mode == "preview" and self.preview_at is not None:
            c.create_line(x(self.preview_at), 10, x(self.preview_at), 34, fill=DARK["cut"], width=3)
            c.create_text(x(self.preview_at), 40, text="the cut", fill=DARK["muted"], font=("Segoe UI", 8))
        c.create_text(10, 6, text=fc.stamp(lo, True) if self.mode != "preview" else "0:00", anchor="w",
                      fill=DARK["muted"], font=("Consolas", 8))
        c.create_text(w - 10, 6, text=fc.stamp(hi, True), anchor="e", fill=DARK["muted"], font=("Consolas", 8))
        if pos is not None and lo <= pos <= hi:
            c.create_line(x(pos), 8, x(pos), 36, fill="white", width=2)

    def bar_seek(self, event):
        if not (self.player and self.player.embedded and self.mode):
            self.play_note.configure(text="Play the scene first; the seek bar works with the built-in player.")
            return
        now = time.monotonic()
        if event.type == tk.EventType.Motion and now - self.last_seek < 0.08:
            return
        self.last_seek = now
        w = int(self.bar.winfo_width() or SCREEN_W)
        lo, hi = self.span
        t = lo + (hi - lo) * min(1, max(0, (event.x - 8) / max(1, w - 16)))
        self.player.seek(t)

    def toggle(self):
        if self.making_preview:
            return
        if self.player and self.player.embedded and self.mode:
            self.player.toggle()
        elif self.current:
            self.play_scene()

    def frame(self, direction):
        if self.player and self.player.embedded and self.mode:
            self.player.frame(direction)

    def cut_here(self, end):
        p = self.player
        if not (p and p.embedded and self.mode == "scene" and p.pos is not None):
            self.play_note.configure(text="Play the scene, stop where the cut should be, then press this.")
            return
        d = self.decision()
        new = list(d["cut"])
        new[end] = round(p.pos, 3)
        if new[1] - new[0] < 0.5:
            self.play_note.configure(text="That would put the cut's start after its end.")
            return
        d["cut"] = new
        self.cut_changed()
        self.play_note.configure(text=f"Cut {'start' if end == 0 else 'end'} set to {fc.stamp(new[end], True)}.")

    def scene_span(self):
        """The stretch played and shown on the seek bar: the cut and AROUND seconds either side; with several flags
        picked, from the first of their cuts to the last."""
        cuts = [self.decision()["cut"]] + [self.cut_of(f) for f in self.picked_flags() if f is not self.current]
        return min(a for a, _ in cuts) - AROUND, max(b for _, b in cuts) + AROUND

    def cut_of(self, f):
        """A flag's cut as chosen (or as flagged), without adding a decision for it."""
        return (self.data["decisions"].get(str(f["id"])) or {}).get("cut") or f["cut"]

    def play_scene(self, start=None):
        if not (self.player and self.current):
            return
        lo, hi = self.scene_span()
        self.mode, self.span = "scene", (lo, hi)
        self.player.play(self.movie, lo if start is None else start, hi)
        n = len(self.picked_flags())
        self.play_note.configure(text=f"Playing {fc.stamp(lo)} - {fc.stamp(hi)} (" + (
            f"the {n} picked scenes' cuts are on the bar; this scene's has a white edge" if n > 1 else
            f"{AROUND:.0f} s either side of the cut, which is red on the bar") +
            "). Space pauses; the arrow keys step one frame.")

    def play_from(self, t):
        lo, hi = self.scene_span()
        if self.mode == "scene" and self.player.embedded and lo <= t <= hi:
            self.player.seek(t)
            if self.player.paused:
                self.player.toggle()
        else:
            self.play_scene(start=min(max(t, lo), hi - 0.5))

    def stop(self):
        if self.player:
            self.player.stop()
        self.mode = None

    def preview_cut(self):
        a, b = self.decision()["cut"]
        out = Path(tempfile.gettempdir()) / "familycut-preview.mp4"
        self.play_note.configure(text="Making the preview...")
        self.making_preview = True
        self.stop()
        fade = fc.fade_of(self.decision())         # the same fade the cutter uses, so this sounds like the result
        side = max(PREVIEW_SIDE, fade + 3)         # room to hear the movie before the fade starts
        before = min(side, a)

        def work():
            cmd = [fc.tool("ffmpeg"), "-v", "error", "-y",
                   "-ss", f"{a - before:.3f}", "-t", f"{before:.3f}", "-i", self.movie,
                   "-ss", f"{b:.3f}", "-t", f"{side:.3f}", "-i", self.movie,
                   "-filter_complex", "[0:v]scale=1280:-2,setsar=1[v0];[1:v]scale=1280:-2,setsar=1[v1];"
                                      "[0:a:0]aformat=channel_layouts=stereo"
                                      + (f",afade=t=out:st={max(0, before - fade):.3f}:d={fade}:curve=tri" if fade else "")
                                      + "[a0];[1:a:0]aformat=channel_layouts=stereo"
                                      + (f",afade=t=in:st=0:d={fade}:curve=tri" if fade else "") + "[a1];"
                                      "[v0][a0][v1][a1]concat=n=2:v=1:a=1[v][a]",
                   "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", str(out)]
            r = subprocess.run(cmd, capture_output=True, text=True, creationflags=fc.NO_WINDOW)
            self.after(0, lambda: self.preview_ready(out, r, before, side, fade))

        threading.Thread(target=work, daemon=True).start()

    def preview_ready(self, out, r, before, side, fade):
        self.making_preview = False
        if r.returncode:
            self.play_note.configure(text="The preview could not be made: " + (r.stderr.strip().splitlines() or ["?"])[-1])
            return
        b = self.decision()["cut"][1]
        self.mode, self.span, self.preview_at = "preview", (0.0, before + side), before
        self.player.play(out)
        self.play_note.configure(text=f"Preview: {before:.0f} s before the cut, then straight on from {fc.stamp(b)} "
                                      "(the cut is the red mark, " + (f"with a {fade:g} s sound fade out and in)."
                                                                      if fade else "with no sound fade)."))

    # ------------------------------------------------------------------ list
    def describe(self, f):
        if f.get("own"):
            return "your cut" if f["kind"] == "visual" else "your word change: \u201c" + f["text"][:30] + "\u201d"
        if f["kind"] == "visual":
            return ", ".join(fc.reason_text(r) for r in f["reasons"])
        return fc.reason_text(f["reasons"][0]).split(":")[0] + ": \u201c" + f["text"][:40] + "\u201d"

    def fill_list(self):
        self.tree.delete(*self.tree.get_children())
        for f in self.flags:
            d = self.data["decisions"].get(str(f["id"]), {})
            self.tree.insert("", "end", iid=str(f["id"]),
                             values=(fc.stamp(f["start"]), self.describe(f), ACTION_SHORT[d.get("action")]))
        self.update_progress()

    def update_progress(self):
        done = sum(1 for f in self.flags if self.data["decisions"].get(str(f["id"]), {}).get("action"))
        self.progress.configure(text=f"{done} of {len(self.flags)} decided")

    def selected(self):
        """The flag being worked on: the one last clicked among those picked (Ctrl/Shift-click picks several, so
        that all their cuts are shown on the seek bar)."""
        sel = self.tree.selection()
        if not sel:
            return None
        focus = self.tree.focus()
        iid = focus if focus in sel else sel[0]
        return next((f for f in self.flags if str(f["id"]) == iid), None)

    def picked_flags(self):
        sel = set(self.tree.selection())
        return [f for f in self.flags if str(f["id"]) in sel]

    def picked_changed(self):
        f = self.selected()
        if f is None:
            return
        if f is not self.current:
            return self.show(f)
        self.stop()                                   # another flag picked or unpicked: only the seek bar changes
        self.span = self.scene_span()
        self.picked_note()

    def picked_note(self):
        """With several flags picked: the Changing row (which one your choices go to) and the note; and the flag
        being changed in bold in the list."""
        picked = self.picked_flags()
        for iid in self.tree.get_children():
            self.tree.item(iid, tags=("editing",) if self.current and iid == str(self.current["id"]) and len(picked) > 1
                           else ())
        if len(picked) > 1 and self.current in picked:
            self.picked_box.configure(values=[self.picked_label(f) for f in picked])
            self.picked_box.current(picked.index(self.current))
            self.picked_row.pack(anchor="w", pady=(2, 0), after=self.head)
        else:
            self.picked_row.pack_forget()
        self.play_note.configure(text=f"{len(picked)} scenes picked: Play the scene plays from the first cut to the "
                                      "last." if len(picked) > 1 else "")

    def picked_label(self, f):
        return f"Scene {self.flags.index(f) + 1}  ·  {fc.stamp(f['start'])}  ·  {self.describe(f)}"

    def change_picked(self):
        """Changing chosen: that picked flag is the one shown and changed; the others stay picked."""
        picked = self.picked_flags()
        i = self.picked_box.current()
        if 0 <= i < len(picked) and picked[i] is not self.current:
            self.tree.focus(str(picked[i]["id"]))
            self.show(picked[i])

    def go(self, delta):
        if not self.current:
            return
        i = self.flags.index(self.current) + delta
        if 0 <= i < len(self.flags):
            self.tree.selection_set(str(self.flags[i]["id"]))
            self.tree.see(str(self.flags[i]["id"]))

    # ------------------------------------------------------------------ one flag
    def decision(self, f=None):
        f = f or self.current
        d = self.data["decisions"].setdefault(str(f["id"]), {})
        d.setdefault("cut", list(f["cut"]))
        return d

    def show(self, f):
        if f is None:
            return
        self.stop()
        self.current = f
        d = self.decision(f)
        n = self.flags.index(f) + 1
        kind = ("added by you" if f.get("own") else "seen on screen" if f["kind"] == "visual" else "said")
        self.head.configure(text=f"Scene {n} of {len(self.flags)}  ·  {fc.stamp(f['start'])} - "
                                 f"{fc.stamp(f['end'])}  ·  {kind}")
        self.why.configure(text=("A cut of your own." if f["kind"] == "visual" else "A word change of your own.")
                           if f.get("own") else "Flagged for: " + "; ".join(fc.reason_text(r) for r in f["reasons"]))
        self.picked_line = None
        self.choice_row.show(self.remove_btn, bool(f.get("own")))
        self.word_pick = tuple(d["words"]) if d.get("words") else None
        self.action.set(d.get("action") or "")
        self.say.set(d.get("say", ""))
        self.span = self.scene_span()
        self.picked_note()
        self.show_cut()
        self.show_lines()
        self.show_thumbs()
        self.update_choices()

    def show_cut(self):
        a, b = self.decision()["cut"]
        self.cut_a.configure(text=fc.stamp(a, True))
        self.cut_b.configure(text=fc.stamp(b, True))
        self.cut_len.configure(text=f"{b - a:.1f} s cut")
        self.fade.set(fc.fade_text(fc.fade_of(self.decision())))

    def set_fade(self):
        self.decision()["fade"] = {fc.fade_text(x): x for x in fc.FADES}.get(self.fade.get(), fc.DEFAULT_FADE)
        self.save()
        self.saved.configure(text="Saved.")
        self.update_choices()

    def show_thumbs(self):
        for w in self.strip.winfo_children():
            w.destroy()
        self.thumb_refs = []
        f, (a, b) = self.current, self.decision()["cut"]
        flagged = {fr["t"] for fr in f.get("frames", [])}
        others, cutting = self.other_cuts(), self.cutting()
        lo, hi = a - self.step, b + self.step
        ks = list(range(int(lo // self.step) + 1, int(hi // self.step) + 1))
        if len(ks) > THUMBS:                                     # spread over the range, ends included
            ks = [ks[round(i * (len(ks) - 1) / (THUMBS - 1))] for i in range(THUMBS)]
        self.update_idletasks()
        per_row = (THUMBS + 1) // 2
        room = self.strip.master.winfo_width() or 600              # the column, not the strip (which may overflow)
        self.thumbs_for = room
        width = max(80, min(210, room // per_row - 18))
        for n, k in enumerate(ks):
            t = k * self.step
            p = self.frames / f"{k:05d}.jpg"
            if not p.exists():
                continue
            img = Image.open(p)
            img.thumbnail((width, width))
            inside = a <= t <= b
            cut_here = inside and cutting
            elsewhere = not cut_here and any(oa <= t <= ob for _, oa, ob in others)
            if not inside:
                img = ImageEnhance.Brightness(img).enhance(0.35)
            ref = ImageTk.PhotoImage(img)
            self.thumb_refs.append(ref)
            color = DARK["flag"] if t in flagged else (DARK["cut"] if cut_here else DARK["other_cut"] if elsewhere
                                                        else DARK["kept"] if inside else DARK["bg"])
            box = tk.Frame(self.strip, bg=color, padx=2, pady=2)
            box.grid(row=n // per_row, column=n % per_row, padx=3, pady=3)
            pic = tk.Label(box, image=ref, bg=color, cursor="hand2")
            pic.pack()
            pic.bind("<Button-1>", lambda e, t=t: self.play_from(t))
            tag = fc.stamp(t) + ("  flagged" if t in flagged else "  in the cut" if cut_here else
                                 "  cut (other flag)" if elsewhere else "  in the scene" if inside else "  kept")
            tk.Label(box, text=tag, bg=DARK["bg"], fg=DARK["muted"], font=("Segoe UI", 9)).pack(fill="x")

    def show_lines(self):
        t = self.lines
        t.configure(state="normal")
        t.delete("1.0", "end")
        f, (a, b) = self.current, self.decision()["cut"]
        near = [(i, c) for i, c in enumerate(self.cues) if c[1] >= a - 4 and c[0] <= b + 4]
        if not near:
            t.insert("end", "(no subtitles in this stretch)", "time")
        words_now = self.action.get() in ("replace", "mute")
        for i, (s, e, text) in near:
            mine = f["kind"] == "dialogue" and i == f["cue"]
            line = () if mine and words_now else ("line", f"line{i}") + (("linepick",) if i == self.picked_line else ())
            if line:
                t.tag_bind(f"line{i}", "<Button-1>", lambda e, i=i: self.pick_line(i))
            t.insert("end", fc.stamp(s) + "   ", ("time",) + line)
            if mine and not words_now:
                t.insert("end", text, ("flagged",) + line)
            elif mine:
                for w, word in enumerate(text.split()):
                    tags = ["flagged", "word", f"w{w}"]
                    if self.word_pick and self.word_pick[0] <= w <= self.word_pick[1]:
                        tags.append("pick")
                    t.insert("end", word, tuple(tags))
                    t.tag_bind(f"w{w}", "<Button-1>", lambda e, w=w: self.pick_word(w, e))
                    t.insert("end", " ", "flagged")
            else:
                t.insert("end", text, line)
            t.insert("end", "\n")
        t.configure(state="disabled")
        self.fit_lines()
        self.show_word_button()

    def pick_word(self, w, event):
        if self.action.get() not in ("replace", "mute"):
            return
        first, last = self.word_pick or (None, None)
        if self.word_pick and event.state & 0x0004 and first <= w <= last:  # Ctrl-click a picked word: take it off
            if first == last:
                self.word_pick = None
            elif w in (first, last):                                     # (from either end: the words stay together,
                self.word_pick = (first + 1, last) if w == first else (first, last - 1)  # as one phrase replaces them)
            else:
                self.play_note.configure(text="The picked words go together (one phrase replaces them): take words off "
                                              "from either end.")
                return
        elif self.word_pick and event.state & 0x0005:                    # Shift- or Ctrl-click: add, with those between
            self.word_pick = (min(first, w), max(last, w))
        else:
            self.word_pick = (w, w)
        self.save_choice()
        self.show_lines()
        self.update_choices()

    def other_cuts(self):
        """The cuts chosen for the other flags: [(flag, start, end)]."""
        out = []
        for f in self.flags:
            d = self.data["decisions"].get(str(f["id"])) or {}
            if f is not self.current and d.get("action") == "cut":
                a, b = d.get("cut") or f["cut"]
                out.append((f, a, b))
        return out

    def cutting(self):
        """This scene's stretch is cut (chosen, or not decided yet: then it is what would be cut)."""
        return self.action.get() in ("cut", "")

    def near_cuts(self):
        """Other flags' cuts that end or start within NEAR_GAP seconds of this cut, without touching it:
        [(flag, start, end, gap)]. Only when this scene is cut."""
        if self.action.get() != "cut":
            return []
        a, b = self.decision()["cut"]
        near = []
        for f, oa, ob in self.other_cuts():
            gap = a - ob if ob < a else oa - b if oa > b else None
            if gap is not None and gap < NEAR_GAP:
                near.append((f, oa, ob, gap))
        return sorted(near, key=lambda n: n[1])

    def join_near(self):
        """Stretch this cut to meet the cuts close to it, so each pair is made as one cut."""
        d = self.decision()
        a, b = d["cut"]
        near = self.near_cuts()
        a = min([a] + [ob for _, oa, ob, _ in near if ob < a])
        b = max([b] + [oa for _, oa, ob, _ in near if oa > b])
        d["cut"] = [a, b]
        self.cut_changed()
        self.play_note.configure(text=f"The cut now runs {fc.stamp(a, True)} - {fc.stamp(b, True)} and meets the "
                                      "cut next to it: they are made as one cut.")

    def show_overlap(self):
        """A warning when another flag's cut takes in part of this scene (it is cut whatever is chosen here), or
        when this cut comes so close to another that only a few seconds of movie would be left between them."""
        a, b = self.decision()["cut"]
        act = self.action.get()
        lines = []
        for f, oa, ob in sorted(self.other_cuts(), key=lambda o: o[1]):
            if (ob < a or oa > b) if act == "cut" else (ob <= a or oa >= b):    # a cut that touches this one joins it
                continue
            who = f"the flag at {fc.stamp(f['start'])}"
            if oa <= a and ob >= b:
                part = "All of this scene"
            else:
                part = f"{fc.stamp(max(a, oa), True)} - {fc.stamp(min(b, ob), True)} of this scene"
            if act == "cut":
                lines.append(f"This cut runs into the cut of {who}: they are made as one cut, "
                             f"{fc.stamp(min(a, oa), True)} - {fc.stamp(max(b, ob), True)}.")
            elif act == "leave":
                lines.append(f"{part} is cut anyway by {who} (striped on the bar)" + (
                    ", whatever is chosen here." if part.startswith("All") else "; Leave it in keeps only the rest."))
            else:
                lines.append(f"{part} is already cut by {who} (striped on the bar).")
        if lines and not act:       # no choice yet: the movie is not reviewed until there is one
            lines.append("Choose anyway: the movie counts as reviewed, and the choice holds if that other cut "
                         "changes.")
        near = self.near_cuts()
        for f, oa, ob, gap in near:
            side = "before" if ob < a else "after"
            lines.append(f"Only {gap:.1f} s of movie is kept between this cut and the cut of the flag at "
                         f"{fc.stamp(f['start'])}, just {side} it: the movie jumps out, shows that, and jumps again.")
        self.overlap.configure(text="\n".join(lines))
        if near:
            self.join_btn.configure(text="Join with that cut" if len(near) == 1 else "Join with those cuts")
            self.join_btn.pack(anchor="w", pady=(6, 0))
        else:
            self.join_btn.pack_forget()

    def update_choices(self):
        f = self.current
        audio_ok = self.profmute is not None
        for a in ("replace", "mute"):
            self.radios[a].configure(state="normal" if f["kind"] == "dialogue" and audio_ok else "disabled")
        act = self.action.get()
        self.say_entry.configure(state="normal" if act == "replace" else "disabled")
        words = self.cues[f["cue"]][2].split() if f["kind"] == "dialogue" and self.cues else []
        picked = " ".join(words[self.word_pick[0]:self.word_pick[1] + 1]) if self.word_pick and words else ""
        if f.get("own") and f["kind"] == "visual":
            hint = "A cut of your own: set where it starts and ends as for any cut."
        elif f.get("own") and audio_ok:
            hint = "Choose Replace a word or Mute a word, then click the word in the highlighted line."
        elif f["kind"] == "visual":
            hint = "Something seen on screen: it can be cut or left in."
        elif not audio_ok:
            hint = "Replacing or muting a word needs the audio option (ProfMute); it was not found on this PC."
        else:
            hint = ""
        if act in ("replace", "mute"):
            hint = (f"Word(s) chosen: \u201c{picked}\u201d. Click another word to change it; Ctrl- or Shift-click to "
                    "add words (Ctrl-click a picked one to take it off)." if picked else
                    "Click the word in the highlighted line (Ctrl- or Shift-click to take several).")
            if act == "replace":
                hint += ("  ProfMute says your word in the actor's voice; if it does not come out right, the spot is "
                         "muted instead.")
        elif act == "cut":
            a, b = self.decision()["cut"]
            fade = fc.fade_of(self.decision())
            hint = (f"{b - a:.1f} s will be cut, " + (f"with a {fade:g} s sound fade." if fade else
                                                       "with no sound fade (the sound cuts with the picture).")
                    + " Use \u201cPreview the cut\u201d to hear how the movie flows across it.")
        elif act == "leave":
            hint = "Left as it is."
        self.hint.configure(text=hint)
        self.show_overlap()

    # ------------------------------------------------------------------ flags of your own
    def pick_line(self, i):
        """A line clicked in "What was said": the one Change a word in the picked line works on."""
        self.picked_line = None if self.picked_line == i else i
        self.show_lines()

    def show_word_button(self):
        if self.profmute is None:
            self.word_btn.state(["disabled"])
            self.word_note.configure(text="(needs ProfMute)")
        elif self.picked_line is None:
            self.word_btn.state(["disabled"])
            self.word_note.configure(text="Click a line to pick it.")
        else:
            self.word_btn.state(["!disabled"])
            self.word_note.configure(text="")

    def change_word(self):
        """A flag of your own on the picked line, to replace or mute a word in it (another flag's line too: that flag
        keeps its own choice, a cut for example)."""
        i = self.picked_line
        if i is None or not (0 <= i < len(self.cues)):
            return
        there = next((f for f in self.flags if f.get("own") and f["kind"] == "dialogue" and f.get("cue") == i), None)
        if there:
            return self.select(there)
        s, e, text = self.cues[i]
        self.add_flag(fc.own_flag("dialogue", s, e, self.flags, cue=i, text=text), None)

    def add_cut(self):
        """A cut of your own, starting where the player is (or at a time you type), NEW_CUT seconds long to begin
        with; its ends are then set as for any cut."""
        p = self.player
        if p and p.embedded and self.mode == "scene" and p.pos is not None:
            start = p.pos
        else:
            start = self.decision()["cut"][1] if self.current else 0.0
        t = self.ask_time(start)
        if t is None:
            return
        end = min(t + NEW_CUT, float(self.data.get("duration") or t + NEW_CUT))
        if end - t < 0.5:
            return messagebox.showinfo("FamilyCut", "That is past the end of the movie.", parent=self)
        self.add_flag(fc.own_flag("visual", t, end, self.flags), "cut")

    def ask_time(self, start):
        """Where the new cut starts: a small window with the time, h:mm:ss. -> seconds, or None."""
        win = tk.Toplevel(self)
        win.title("FamilyCut - Add a cut")
        win.configure(bg=DARK["bg"])
        win.transient(self)
        win.resizable(False, False)
        box = ttk.Frame(win, padding=16)
        box.pack()
        ttk.Label(box, text="Start the new cut at (h:mm:ss):").grid(row=0, column=0, sticky="w")
        text = tk.StringVar(value=fc.stamp(start, True))
        entry = ttk.Entry(box, textvariable=text, width=12, font=("Segoe UI", 11))
        entry.grid(row=0, column=1, padx=8)
        note = ttk.Label(box, style="Muted.TLabel", wraplength=380, justify="left",
                         text=f"It starts {NEW_CUT:g} s long. Then set where it starts and ends as for any cut "
                              "(Play the scene, Set cut start here, the numbers).")
        note.grid(row=1, column=0, columnspan=2, sticky="w", pady=(8, 0))
        answer = []

        def ok(_e=None):
            t = fc.parse_stamp(text.get())
            if t is None:
                return note.configure(text="Type a time like 1:24:30.", style="Why.TLabel")
            answer.append(t)
            win.destroy()
        row = ttk.Frame(box)
        row.grid(row=2, column=0, columnspan=2, sticky="e", pady=(12, 0))
        ttk.Button(row, text="Add the cut", style="Big.TButton", command=ok).pack(side="left")
        ttk.Button(row, text="Cancel", command=win.destroy).pack(side="left", padx=(6, 0))
        win.bind("<Return>", ok)
        win.bind("<Escape>", lambda e: win.destroy())
        entry.focus_set()
        entry.select_range(0, "end")
        win.grab_set()
        self.wait_window(win)
        return answer[0] if answer else None

    def add_flag(self, f, action):
        self.flags.append(f)
        self.flags.sort(key=lambda x: x["start"])
        self.data["decisions"][f["id"]] = {"cut": list(f["cut"]), **({"action": action} if action else {})}
        self.save()
        self.fill_list()
        self.select(f)
        self.saved.configure(text="Saved.")
        self.prepare_own(f)

    def select(self, f):
        self.tree.selection_set(str(f["id"]))
        self.tree.see(str(f["id"]))

    def prepare_own(self, f):
        """A flag of your own gets, in the background, the shot changes near it (the ⏮ ⏭ buttons) and the pictures
        around it the scan did not keep."""
        fid, (a, b) = str(f["id"]), f["cut"]
        self.preparing.add(fid)
        movie, frames, step = self.movie, self.frames, self.step
        hdr = bool((self.data.get("video") or {}).get("hdr"))

        def work():
            try:
                shots = fc.shot_changes(movie, a - fc.SHOT_REACH, b + fc.SHOT_REACH)
            except Exception:
                shots = []
            try:
                if str(frames) not in ("", "."):
                    fc.grab_frames(movie, frames, step, a - 30, b + 30, hdr)
            except Exception:
                pass
            try:
                self.after(0, lambda: self.own_ready(f, shots))
            except (RuntimeError, tk.TclError):
                pass                                  # the window was closed meanwhile
        threading.Thread(target=work, daemon=True).start()

    def own_ready(self, f, shots):
        self.preparing.discard(str(f["id"]))
        if f not in self.flags:
            return
        f["shots"] = shots
        self.save()
        if self.current is f:
            self.show_thumbs()

    def remove_own(self):
        f = self.current
        if not (f and f.get("own")):
            return
        what = "cut" if f["kind"] == "visual" else "word change"
        if not messagebox.askyesno("FamilyCut", f"Remove this {what} of your own ({fc.stamp(f['start'])})?",
                                   parent=self):
            return
        i = self.flags.index(f)
        self.flags.remove(f)
        self.data["decisions"].pop(str(f["id"]), None)
        self.current = None
        self.save()
        self.fill_list()
        self.saved.configure(text="Removed.")
        if self.flags:
            self.select(self.flags[min(i, len(self.flags) - 1)])

    # ------------------------------------------------------------------ choices
    def chose(self):
        self.save_choice()
        self.update_choices()
        self.show_lines()                  # the flagged line's words are clickable only to replace or mute
        self.show_thumbs()                 # red (cut) or grey (left in)

    def save_choice(self):
        if not self.current:
            return
        d = self.decision()
        act = self.action.get() or None
        d["action"] = act
        if act in ("replace", "mute") and self.word_pick:
            d["words"] = list(self.word_pick)
        else:
            d.pop("words", None)
        if act == "replace":
            d["say"] = self.say.get().strip()
        else:
            d.pop("say", None)
        self.save()
        self.tree.set(str(self.current["id"]), "choice", ACTION_SHORT[act])
        self.update_progress()
        self.saved.configure(text="Saved.")

    def move(self, end, direction, by=None):
        """Move one end of the cut: by `by` seconds, or (by None) to the neighbouring shot change."""
        d = self.decision()
        if by is None:
            t = fc.neighbour_shot(self.current, d["cut"][end], direction)
            if t is None:
                self.play_note.configure(text="Still looking for the shot changes near this cut: try again in a "
                                              "moment." if str(self.current["id"]) in self.preparing else
                                         "No more shot changes known in that direction.")
                return
        else:
            t = round(d["cut"][end] + direction * by, 3)
        new = list(d["cut"])
        new[end] = max(0.0, t)
        if new[1] - new[0] < 0.5:
            return
        d["cut"] = new
        self.cut_changed()
        self.show_cut_frame(end)

    def show_cut_frame(self, end):
        """Put the player on that end of the cut, paused, so you see the exact frame the cut starts or ends on."""
        p = self.player
        if not (p and p.embedded):
            return
        t = self.decision()["cut"][end]
        lo, hi = self.span
        if self.mode == "scene" and lo <= t <= hi:
            p.pause()
            p.seek(t)
        else:                                                    # outside what is loaded: load the scene around it
            self.mode, self.span = "scene", self.scene_span()
            p.play(self.movie, *self.span, at=t, paused=True)
        self.play_note.configure(text="Showing the first frame of the cut." if end == 0 else
                                 "Showing the first frame after the cut (where the movie picks up again).")

    def reset_cut(self):
        self.decision()["cut"] = list(self.current["cut"])
        self.cut_changed()

    def cut_changed(self):
        self.save()
        self.saved.configure(text="Saved.")
        if self.mode != "scene":                      # a playing scene keeps its stretch; the red part follows
            self.span = self.scene_span()
        self.show_cut()
        self.show_thumbs()
        self.show_lines()
        self.update_choices()

    def clean_language(self):
        """ProfMute's window for this movie: listen, its questions, the transcript (familycut_language)."""
        if self.language:
            return
        self.save()    # the word swaps chosen so far go to ProfMute
        try:
            self.language = fl.open_profmute(self.path, self.data)
        except RuntimeError as e:
            return messagebox.showerror("FamilyCut", str(e))
        self.lang_btn.configure(state="disabled")
        self.lang_note.configure(text="ProfMute is open: press Start there, answer its questions and check the "
                                      "transcript. Its window closes by itself when you press Done.")
        self.after(500, self.language_wait)

    def language_wait(self):
        proc, result = self.language
        if proc.poll() is None:
            return self.after(500, self.language_wait)
        self.language = None
        self.lang_btn.configure(state="normal")
        got = fl.take_result(self.path, self.data, result)
        self.took_language = self.took_language or bool(got)
        self.lang_note.configure(text=fl.summary(self.data) if got else
                                 "ProfMute closed before the transcript was done, so nothing changed. "
                                 + fl.summary(self.data))

    def edit_settings(self):
        edit_settings(self, lambda: self.saved.configure(text="Settings saved."))

    def save(self):
        """Save the choices made here into the results file as it is now (a scan or a make may have written to it
        since this window opened: only what this window owns is replaced)."""
        try:
            fresh = fc.load(self.path)
        except (OSError, ValueError):
            fresh = dict(self.data)
        fresh["decisions"] = self.data["decisions"]
        fresh["flags"] = sorted([f for f in fresh.get("flags", []) if not f.get("own")]
                                + [f for f in self.flags if f.get("own")], key=lambda f: f["start"])
        if self.took_language and self.data.get("language"):
            fresh["language"] = {**(fresh.get("language") or {}), **self.data["language"]} \
                if (fresh.get("language") or {}).get("review") == self.data["language"].get("review") \
                else self.data["language"]
        fc.save(self.path, fresh)

    def make_now(self):
        """Close and have the start screen make the FamilyCut Edition (exit code 3: familycut_home.MAKE_NOW), after the
        same warnings the start screen's Make gives."""
        open_flags = sum(1 for f in self.flags if not self.data["decisions"].get(str(f["id"]), {}).get("action"))
        if not fc.cuts_chosen(self.data) and not self.data.get("language"):
            return messagebox.showinfo("FamilyCut", "Nothing is cut and the language has not been cleaned, so there "
                                       "is nothing to make: an edition would be the same as the movie.\n\nChoose "
                                       "\"Cut the scene\" for a flag, or press \"Clean the language\".", parent=self)
        warn = []
        if open_flags:
            warn.append(f"{open_flags} flag(s) have no choice yet and stay in the movie.")
        if not self.data.get("language"):
            warn.append("The language has not been cleaned (Clean the language).")
        if not fc.cuts_chosen(self.data):
            warn.append("Nothing is cut, only the language is cleaned (that takes minutes: the picture is copied as "
                        "it is).")
        made = fc.edition_made(self.data)
        if made:
            warn.append(f"This movie already has a {made['edition']} Edition; it will be replaced.")
        if warn and not messagebox.askyesno("FamilyCut", "\n".join(warn) + "\n\nMake the FamilyCut Edition anyway?",
                                            parent=self):
            return
        self.exit_code = 3
        self.close()

    def close(self):
        if self.player:
            self.player.close()
        self.save()
        fc.remember_window(self, "review_window")
        self.destroy()


def edit_settings(root, on_saved=None):
    """Settings that last: what the scan flags besides what it always flags (familycut.load_flag_options), the
    media server (Plex or Jellyfin: how editions are named, familycut.media_server) and where the libraries are, so
    each FamilyCut Edition goes to the right editions library (familycut.load_libraries; until set here, ProfMute's
    are used), the server told about each new copy (familycut.load_plex / load_jellyfin; likewise), and what encodes
    the edition's picture."""
    win = tk.Toplevel(root)
    win.title("FamilyCut - Settings")
    win.transient(root)
    win.configure(bg=DARK["bg"])
    area = fs.ScrollArea(win)            # scrolled when the screen is too small for it (Save and Cancel stay in view)
    area.pack(fill="both", expand=True)
    outer = ttk.Frame(area.inner, padding=(14, 14, 14, 0))
    outer.pack(fill="both", expand=True)
    tabs = ttk.Notebook(outer)
    tabs.pack(fill="both", expand=True)
    flag_tab, box, copy_tab, alerts = (ttk.Frame(tabs, padding=18) for _ in range(4))
    tabs.add(flag_tab, text="  What to flag  ")
    tabs.add(box, text="  Libraries  ")
    tabs.add(copy_tab, text="  Making the edition  ")
    tabs.add(alerts, text="  Notifications  ")
    alerts.columnconfigure(1, weight=1)
    ntfy = fc.load_ntfy()
    ntfy_get = notify.rows(alerts, 0, ntfy, "FamilyCut", NOTIFY_EVENTS, note=(
        "\nServer and topic filled in from ProfMute's settings." if ntfy and "ntfy" not in fc.load_settings() else ""))
    box.columnconfigure(1, weight=1)
    libs = fc.load_libraries()
    borrowed = libs and "libraries" not in fc.load_settings()

    # what the scan flags (familycut.FLAG_OPTIONS; the rest is always flagged)
    ttk.Label(flag_tab, text="What to flag", style="Head.TLabel").grid(row=0, column=0, sticky="w", pady=(0, 6))
    ttk.Label(flag_tab, wraplength=640, justify="left", text=(
        "Sex scenes and nudity are always flagged. Choose what else to flag below. A flag is only a question for "
        "you: for each one you choose to cut it, mute or replace a word, or leave it in.")).grid(
        row=1, column=0, sticky="w")
    flag_opts = fc.load_flag_options()
    flag_vars = {k: tk.BooleanVar(value=v) for k, v in flag_opts.items()}

    kisses = ttk.Frame(flag_tab)          # the same choices for every couple, side by side
    kisses.grid(row=2, column=0, sticky="w", pady=(16, 0))
    ttk.Label(kisses, text="Kissing").grid(row=0, column=0, sticky="w", padx=(0, 30))
    for c, text in ((1, "A man and a woman"), (2, "Two men or two women")):
        ttk.Label(kisses, text=text, style="Muted.TLabel").grid(row=0, column=c, padx=14)
    for r, (text, keys) in enumerate((("Any kiss", ("kiss_mixed", "kiss_same")),
                                      ("A passionate or long kiss", ("passionate_kiss", "passionate_same"))), 1):
        ttk.Label(kisses, text=text).grid(row=r, column=0, sticky="w", padx=(0, 30), pady=3)
        for c, key in enumerate(keys, 1):
            ttk.Checkbutton(kisses, variable=flag_vars[key]).grid(row=r, column=c, pady=3)
    ttk.Label(flag_tab, style="Muted.TLabel", wraplength=640, justify="left", text=(
        "Passionate: making out, or kissing as part of sex. Long: a kiss that goes on for 12 seconds or more. "
        "\"Any kiss\" also flags an ordinary movie kiss.")).grid(row=3, column=0, sticky="w", pady=(4, 0))

    others = (("orientation_talk", "Dialogue about a same-sex relationship or sexual orientation",
               "Someone talking about their husband or wife, boyfriend or girlfriend of the same sex, about being gay, "
               "lesbian or bisexual, or coming out, and slurs."),
              ("sexual_talk", "Sexual talk, whoever it is about",
               "Lines that describe sex, say or hint that people slept together (in plain words or slang), ask for "
               "or boast about it, or make a sexual joke or innuendo. Love, dating, marriage and swearing that is "
               "not about sex are not flagged (ProfMute takes care of the swearing)."),
              ("provocative", "Provocative dancing or posing, even by one person",
               "Stripping, pole or lap dancing, grinding, twerking, or posing in lingerie, even with clothes on. "
               "Ordinary dancing at a party or a wedding is not flagged."))
    for n, (key, text, hint) in enumerate(others):
        ttk.Checkbutton(flag_tab, variable=flag_vars[key], text=text).grid(row=4 + 2 * n, column=0, sticky="w",
                                                                          pady=(14, 0))
        ttk.Label(flag_tab, style="Muted.TLabel", wraplength=620, justify="left", text=hint).grid(
            row=5 + 2 * n, column=0, sticky="w", padx=(26, 0), pady=(2, 0))
    ttk.Label(flag_tab, style="Muted.TLabel", wraplength=640, justify="left", text=(
        "These choices are used the next time a movie is scanned. A movie already scanned keeps what it found; "
        "scan it again to use new choices. That is quick: what the AI saw and read is kept, and your choices "
        "for scenes still flagged are kept too.")).grid(row=10, column=0, sticky="w", pady=(18, 0))
    have_subsync = fc.find_subsync() is not None
    subsync_var = tk.BooleanVar(value=bool(fc.load_settings().get("subsync", True)) and have_subsync)
    ttk.Checkbutton(flag_tab, variable=subsync_var, text="Put the subtitles in step with the movie first (SubSync)",
                    state="normal" if have_subsync else "disabled").grid(row=11, column=0, sticky="w", pady=(18, 0))
    ttk.Label(flag_tab, style="Muted.TLabel", wraplength=620, justify="left", text=(
        "Subtitles that are late, early or made for another cut of the movie put the dialogue flags in the wrong "
        "places. SubSync fixes the subtitle file next to the movie before the scan reads it: about a minute, or a "
        "few more when it has to listen with Whisper. Whether the original is kept is set in SubSync." if have_subsync
        else "SubSync was not found. It comes with FamilyCut: run FamilyCut's installer again to put it back.")).grid(
        row=12, column=0, sticky="w", padx=(26, 0), pady=(2, 0))

    # the media server: how editions are named, and which server is told about them
    server = tk.StringVar(value=fc.media_server())
    ttk.Label(box, text="Media server", style="Head.TLabel").grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 6))
    choice = ttk.Frame(box)
    choice.grid(row=1, column=0, columnspan=3, sticky="w")
    ttk.Radiobutton(choice, variable=server, value="plex", text="Plex").pack(side="left")
    ttk.Radiobutton(choice, variable=server, value="jellyfin", text="Jellyfin (new, not tested yet)").pack(
        side="left", padx=(18, 0))
    ttk.Label(box, style="Muted.TLabel", wraplength=640, justify="left", text=(
        "Each server lists a clean copy best when it is named its own way, so FamilyCut and ProfMute name their "
        "editions for the one chosen here. Editions already made keep their names, and both programs still find "
        "them.")).grid(row=2, column=0, columnspan=3, sticky="w", pady=(4, 0))
    if fc.borrowed("media_server"):
        ttk.Label(box, style="Muted.TLabel", text="Chosen in ProfMute's settings.").grid(
            row=3, column=0, columnspan=3, sticky="w", pady=(4, 0))

    R = 4                     # the rows below start here
    ttk.Label(box, text="Libraries", style="Head.TLabel").grid(row=R, column=0, columnspan=3, sticky="w",
                                                              pady=(20, 6))
    naming = tk.StringVar()

    def show_naming(*_):
        naming.set(
            "Tell FamilyCut where your libraries are, and each FamilyCut Edition goes to the right editions library "
            "by itself (ProfMute Editions go there too).\n\n" + (
                "A movie goes into its own folder in the movie editions library, as \"Movie (Year) - FamilyCut.mkv\", "
                "which Jellyfin lists as a version of the movie. An episode goes into the same show and season "
                "folders in the TV editions library, as \"<episode> - FamilyCut.mkv\"; without a TV editions library, "
                "next to the episode." if server.get() == "jellyfin" else
                "A movie goes into its own folder in the movie editions library, as \"Movie (Year) {edition-FamilyCut}"
                ".mkv\". An episode goes into its show's folder and season folder in the TV editions library, as "
                "\"Show {edition-FamilyCut}\\Season 1\\<episode>.mkv\".") +
            " Anything in the TV library counts as an episode and anything in the movie library as a movie; a file "
            "from anywhere else is an episode when its name has an episode number (S01E02 or 1x02).")
    show_naming()
    server.trace_add("write", show_naming)
    ttk.Label(box, wraplength=640, justify="left", textvariable=naming).grid(row=R + 1, column=0, columnspan=3,
                                                                            sticky="w")
    if borrowed:
        ttk.Label(box, style="Muted.TLabel", text="Filled in from ProfMute's settings.").grid(
            row=R + 2, column=0, columnspan=3, sticky="w", pady=(6, 0))
    rows = (("movies", "Movies"), ("clean_movies", "Movie editions"), ("tv", "TV shows"), ("clean_tv", "TV editions"))
    vars_ = {}
    for r, (key, label) in enumerate(rows, R + 3):
        var = vars_[key] = tk.StringVar(value=libs.get(key, ""))
        ttk.Label(box, text=label).grid(row=r, column=0, sticky="w", pady=4)
        ttk.Entry(box, textvariable=var, width=60).grid(row=r, column=1, sticky="ew", padx=8, pady=(12 if r == R + 3 else 0, 0))

        def browse(var=var, label=label):
            p = filedialog.askdirectory(parent=win, title=f"Choose the {label.lower()} library folder",
                                        initialdir=var.get().strip() or None)
            if p:
                var.set(str(Path(p)))
        ttk.Button(box, text="Browse...", command=browse).grid(row=r, column=2, sticky="ew",
                                                               pady=(12 if r == R + 3 else 0, 0))
    ttk.Label(box, style="Muted.TLabel", text="Leave an editions library empty and those FamilyCut Editions go "
                                              "next to their originals.").grid(row=R + 7, column=1, columnspan=2, sticky="w",
                                                                       padx=8, pady=(4, 0))

    # what encodes the FamilyCut Edition's picture (familycut_cut.VIDEO)
    ttk.Label(copy_tab, text="Making the FamilyCut Edition", style="Head.TLabel").grid(row=0, column=0, sticky="w",
                                                                                 pady=(0, 6))
    gpu_ok = fc.gpu_can_encode()
    encoder = tk.StringVar(value=fc.load_encoder() if gpu_ok else "cpu")
    enc_box = ttk.Frame(copy_tab)
    enc_box.grid(row=1, column=0, sticky="w")
    ttk.Radiobutton(enc_box, variable=encoder, value="cpu", text="CPU: smaller file, slower (about the size of "
                    "the original; Eternals: about 19 min)").pack(anchor="w", pady=2)
    ttk.Radiobutton(enc_box, variable=encoder, value="gpu", state="normal" if gpu_ok else "disabled",
                    text="Graphics card: about twice as fast, but the file comes out about twice as big "
                         "(Eternals: about 8 min)").pack(anchor="w", pady=2)
    ttk.Label(copy_tab, style="Muted.TLabel", wraplength=640, justify="left", text=(
        "The picture looks the same either way." if gpu_ok else
        "The graphics card choice needs an NVIDIA card; none that can encode video was found.")).grid(
        row=2, column=0, sticky="w", pady=(4, 0))

    logins_of = server_rows(box, R + 8, server)

    def save():
        try:
            servers = logins_of()
        except (plexscan.PlexError, jellyfin.JellyfinError, ValueError) as e:
            return messagebox.showerror("FamilyCut", str(e), parent=win)
        try:
            alerts_now = ntfy_get()
        except notify.NotifyError as e:
            return messagebox.showerror("FamilyCut", str(e), parent=win)
        new = {k: str(Path(v.get().strip().strip('"'))) for k, v in vars_.items() if v.get().strip()}
        missing = [label for key, label in rows if key in new and not Path(new[key]).is_dir()]
        if missing and not messagebox.askyesno("FamilyCut", "These folders were not found: " + ", ".join(missing)
                                               + ".\n\nSave them anyway (a network drive that is offline)?", parent=win):
            return
        for a, b in (("movies", "clean_movies"), ("tv", "clean_tv")):
            if a in new and b in new and (fc.inside(new[b], new[a]) or fc.inside(new[a], new[b])):
                return messagebox.showerror("FamilyCut", "An editions library cannot be inside its original library "
                                            "(or the other way round).", parent=win)
        fc.save_settings(libraries=new, encoder=encoder.get(), flag={k: v.get() for k, v in flag_vars.items()},
                         **({"subsync": subsync_var.get()} if have_subsync else {}),
                         media_server=server.get(), **servers,
                         # no topic and none saved before: nothing saved, so ProfMute's are still used if set later
                         **({"ntfy": alerts_now} if alerts_now["topic"] or "ntfy" in fc.load_settings() else {}))
        if on_saved:
            on_saved()
        win.destroy()

    buttons = ttk.Frame(win, padding=(14, 12, 14, 14))
    buttons.pack(side="bottom", anchor="e", before=area)
    ttk.Button(buttons, text="Save", command=save).pack(side="left")
    ttk.Button(buttons, text="Cancel", command=win.destroy).pack(side="left", padx=(8, 0))
    fs.fit_dialog(win, area)
    win.grab_set()

def server_rows(box, row, server):
    """The media server rows of Settings (grid rows row .. row+5): address, token or API key (hidden unless "Show"),
    and a Test button, for the server chosen in `server` ("plex" / "jellyfin"); each keeps its own while the other is
    shown. Like ProfMute's (profmute_gui.server_rows). -> a function giving what to save, {"plex": {...},
    "jellyfin": {...}} ({} for one left empty); raises PlexError / JellyfinError / ValueError for what cannot be."""
    saved = {"plex": fc.load_plex(), "jellyfin": fc.load_jellyfin()}
    secret = {"plex": "token", "jellyfin": "key"}
    values = {k: (tk.StringVar(value=saved[k].get("url", "")), tk.StringVar(value=saved[k].get(secret[k], "")))
              for k in saved}
    head, about, secret_name, help_text, status = (tk.StringVar() for _ in range(5))
    ttk.Label(box, textvariable=head, style="Head.TLabel").grid(row=row, column=0, columnspan=3, sticky="w",
                                                                pady=(20, 6))
    ttk.Label(box, wraplength=640, justify="left", textvariable=about).grid(row=row + 1, column=0, columnspan=3,
                                                                          sticky="w")
    ttk.Label(box, text="Address").grid(row=row + 2, column=0, sticky="w", pady=(10, 4))
    url_entry = ttk.Entry(box, width=60)
    url_entry.grid(row=row + 2, column=1, sticky="ew", padx=8, pady=(10, 4))
    ttk.Label(box, textvariable=secret_name).grid(row=row + 3, column=0, sticky="w", pady=4)
    entry = ttk.Entry(box, width=60, show="•")
    entry.grid(row=row + 3, column=1, sticky="ew", padx=8)
    shown = tk.BooleanVar(value=False)
    ttk.Checkbutton(box, text="Show", variable=shown,
                    command=lambda: entry.configure(show="" if shown.get() else "•")).grid(
        row=row + 3, column=2, sticky="w")
    ttk.Label(box, style="Muted.TLabel", wraplength=560, justify="left", textvariable=help_text).grid(
        row=row + 4, column=1, columnspan=2, sticky="w", padx=8, pady=(4, 0))

    def show(*_):
        kind = server.get()
        url_entry.configure(textvariable=values[kind][0])
        entry.configure(textvariable=values[kind][1])
        borrowed = saved[kind] and kind not in fc.load_settings()
        name = "Jellyfin" if kind == "jellyfin" else "Plex"
        head.set(f"{name} server (optional)")
        secret_name.set("API key" if kind == "jellyfin" else "Token")
        about.set(
            f"{name} often does not notice new files on a network drive by itself. Give FamilyCut your {name} server's "
            "address and " + ("API key, and after each FamilyCut Edition it tells Jellyfin about the new file"
                              if kind == "jellyfin" else
                              "token, and after each FamilyCut Edition it asks Plex to scan just that edition's folder")
            + ", so it shows up within seconds. FamilyCut also reads the movie's cast from it, which helps it read "
            "the dialogue. Only your own server is contacted." + (
                "\nFilled in from ProfMute's settings." if borrowed else ""))
        help_text.set(
            "The address is like 192.168.1.20; Jellyfin's usual port, 8096, is added. If your server uses another "
            "port, add it after a colon: 192.168.1.20:8920. " + jellyfin.KEY_HELP.format(product="FamilyCut")
            if kind == "jellyfin" else
            "The address is like 192.168.1.20; Plex's usual port, 32400, is added. If your server uses another "
            "port, add it after a colon: 192.168.1.20:32401. " + plexscan.TOKEN_HELP)
        status.set("")
    show()
    server.trace_add("write", show)

    def test():
        kind = server.get()
        module = jellyfin if kind == "jellyfin" else plexscan
        try:
            address, key = module.server_url(values[kind][0].get()), values[kind][1].get().strip()
        except (plexscan.PlexError, jellyfin.JellyfinError) as e:
            return status.set(str(e))
        if not address or not key:
            return status.set(f"Fill in both the address and the {secret_name.get().lower()} first.")
        status.set(f"Asking {'Jellyfin' if kind == 'jellyfin' else 'Plex'}...")
        button.state(["disabled"])
        answer = []

        def work():
            try:
                name, titles = module.check(address, key, "FamilyCut")
                answer.append(f"Connected to \"{name}\". Its libraries: " + (", ".join(titles) or "none") + ".")
            except (plexscan.PlexError, jellyfin.JellyfinError) as e:
                answer.append(str(e))
        threading.Thread(target=work, daemon=True).start()

        def wait():
            if not box.winfo_exists():
                return
            if not answer:
                return box.after(100, wait)
            status.set(answer[0])
            button.state(["!disabled"])
        box.after(100, wait)

    button = ttk.Button(box, text="Test", command=test)
    button.grid(row=row + 5, column=0, sticky="w", pady=(10, 0))
    ttk.Label(box, textvariable=status, wraplength=560, justify="left").grid(row=row + 5, column=1, columnspan=2,
                                                                            sticky="w", padx=8, pady=(10, 0))

    def logins_now():
        out = {}
        for kind, module in (("plex", plexscan), ("jellyfin", jellyfin)):
            url, key = module.server_url(values[kind][0].get()), values[kind][1].get().strip()
            if bool(url) != bool(key):
                raise ValueError(f"For the {'Jellyfin' if kind == 'jellyfin' else 'Plex'} server, fill in both the "
                                 f"address and the {'API key' if kind == 'jellyfin' else 'token'}, or leave both empty.")
            if url or kind in fc.load_settings() or kind == "plex":
                out[kind] = {"url": url, secret[kind]: key} if url else {}
        return out
    return logins_now


def main():
    fc.mark_running()
    args = [a for a in sys.argv[1:] if a != "--from-home"]
    Review.from_home = "--from-home" in sys.argv
    arg = args[0] if args else None
    if not arg:
        tk.Tk().withdraw()
        arg = filedialog.askopenfilename(title="Open a movie's FamilyCut results",
                                         filetypes=[("FamilyCut results", "*.familycut.json"), ("All files", "*.*")])
        if not arg:
            return
    p = Path(arg)
    if not p.name.endswith(".familycut.json"):
        p = fc.results_path(p)
    if not p.exists():
        messagebox.showerror("FamilyCut", f"No results found: {p}\nScan the movie first.")
        return
    app = Review(p)
    app.mainloop()
    sys.exit(app.exit_code)


if __name__ == "__main__":
    main()
