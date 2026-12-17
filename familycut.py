"""familycut - the shared core: a movie's results (what the scans flagged, and your decisions), subtitles, shot
changes, and the default cut for each flag. The review screen is familycut_gui.py.

A movie's results live in one JSON file, <name>.familycut.json:
  {"movie", "srt", "frames_dir", "frame_step", "duration", "flag_options" (the Settings choices it was scanned with),
   "flags": [{"id", "kind": "visual" | "dialogue", "start", "end", "reasons": [...],
              "frames": [{"t", "file", "why", "note"}] (visual), "cue", "text" (dialogue),
              "shots": [times of shot changes near it], "cut": [start, end] (the suggested cut),
              "own": true (a flag you added in the review screen: id "u...", reasons [OWN]; kept when scanned again)}],
   "decisions": {"<id>": {"action": "cut" | "replace" | "mute" | "leave", "cut": [start, end],
                          "words": [first, last] (word numbers in the line), "say": "spouse"}}}
Nothing here changes the movie; cutting comes later.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import editions
import logins

__version__ = "1.0.2.1"
HERE = Path(__file__).resolve().parent
# Programs (ffmpeg and the like) are only run from where they are installed: without this, Windows looks in the current
# folder first. The programs started from here inherit it.
os.environ["NoDefaultCurrentDirectoryInExePath"] = "1"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
OWN = "added by you"         # the reason of a flag you add yourself in the review screen
FRAME_W = 960                # the scan's pictures: width (the AI and the review screen's thumbnails)
HDR_TO_SDR = ("zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,tonemap=tonemap=hable:desat=0,"
              "zscale=t=bt709:m=bt709:r=tv,format=yuv420p")   # HDR pictures look grey and flat without this
SHOT_SCORE = 0.3             # ffmpeg's scene-change score above which a frame starts a new shot (measured on frames
                             # with their brightness evened out first: dark scenes hide their cuts otherwise)
MIN_SHOT = 0.3               # "shot changes" closer together than this (s) are a flash: only the first counts
SHOT_REACH = 60.0            # shot changes are looked for this far around each flag (seconds)
ACTIONS = ("cut", "replace", "mute", "leave")
FADES = (0.0, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0, 4.5, 5.0)   # sound fade lengths to choose from, per cut (s):
DEFAULT_FADE = 1.0           # out before the cut and back in after it, linear; 0 = none, the sound cuts with the
                             # picture. The picture cuts straight across, on a shot change; the sound jumping is
                             # usually jarring, so a fade is the default.
STEPS = (0.1, 0.5, 1.0)      # seconds an end of the cut can be moved per click


def fade_of(decision):
    """The sound fade (s) a cut uses: the one chosen for it, or the default."""
    return float(decision.get("fade", DEFAULT_FADE))


def fade_text(seconds):
    """A fade length as the review screen shows it: "None" or "1.5 s"."""
    return f"{seconds:g} s" if seconds else "None"


def tool(name):
    """ffmpeg, ffprobe or ffplay: from PATH, else next to ffmpeg."""
    found = shutil.which(name)
    if found:
        return found
    ff = shutil.which("ffmpeg")
    if ff and (Path(ff).parent / f"{name}.exe").exists():
        return str(Path(ff).parent / f"{name}.exe")
    links = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Links" / f"{name}.exe"
    if links.exists():                     # just installed by winget: not on this process's PATH yet
        return str(links)
    raise FileNotFoundError(f"{name} not found; install ffmpeg (it comes with ffplay and ffprobe)")


def stamp(t, tenths=False):
    t = max(0.0, t)
    s = f"{int(t // 3600)}:{int(t % 3600 // 60):02d}:{int(t % 60):02d}"
    return s + f".{int(t * 10) % 10}" if tenths else s


def parse_srt(text):
    """-> [(start, end, text)], text on one line, tags removed."""
    cues = []
    for block in re.split(r"\n\s*\n", text.replace("\r", "").strip()):
        lines = block.split("\n")
        for i, line in enumerate(lines):
            m = re.match(r"(\d+):(\d+):(\d+)[,.](\d+)\s*-->\s*(\d+):(\d+):(\d+)[,.](\d+)", line)
            if m:
                g = [int(x) for x in m.groups()]
                words = re.sub(r"<[^>]+>", "", " ".join(l.strip() for l in lines[i + 1:] if l.strip()))
                if words:
                    cues.append((g[0] * 3600 + g[1] * 60 + g[2] + g[3] / 1000,
                                 g[4] * 3600 + g[5] * 60 + g[6] + g[7] / 1000, words))
                break
    return cues


def read_srt(path):
    return parse_srt(Path(path).read_text(encoding="utf-8-sig", errors="replace")) if path else []


TIMING_REACH = 15.0          # subtitles are looked for up to this far early or late (s)
TIMING_WINDOW = 1200.0       # measured in stretches this long (s), half overlapping, to see a drift too


def audio_layout(movie, index=0):
    """-> (channels, layout name) of an audio stream."""
    out = subprocess.run([tool("ffprobe"), "-v", "error", "-select_streams", f"a:{index}", "-show_entries",
                          "stream=channels,channel_layout", "-of", "json", str(movie)],
                         capture_output=True, text=True, creationflags=NO_WINDOW)
    s = (json.loads(out.stdout or "{}").get("streams") or [{}])[0]
    return int(s.get("channels") or 0), s.get("channel_layout") or ""


def subtitle_timing(movie, cues, say=print):
    """How far the subtitles are off the sound, measured: when someone speaks, the voice is loud in the dialogue
    channel (the centre of a surround track, else the whole track), and a line should be on screen. The loudness
    of the voice band is compared with the times lines are shown, for every shift up to TIMING_REACH, in
    stretches through the movie; a straight line through the stretches' shifts gives an offset and a drift
    (subtitles made for a slightly different speed of the movie).
    -> {"offset": s, "drift": per s, "stretches": [[middle, shift, sureness]], "sure": bool}
       subtitle time = movie time * (1 + drift) + offset"""
    import numpy as np
    channels, layout = audio_layout(movie)
    voice = "pan=mono|c0=FC" if "FC" in layout.upper() or channels == 6 else "pan=mono|c0=0.5*c0+0.5*c1"
    if channels == 1:
        voice = "anull"
    say("Measuring the subtitle timing (listening to the dialogue channel)...")
    out = subprocess.run([tool("ffmpeg"), "-v", "error", "-i", str(movie), "-map", "0:a:0", "-af",
                          f"{voice},highpass=f=250,lowpass=f=3500,aresample=8000", "-f", "s16le", "-ac", "1",
                          "-ar", "8000", "-"], capture_output=True, creationflags=NO_WINDOW)
    pcm = np.frombuffer(out.stdout, dtype=np.int16).astype(np.float32)
    step = 800                                                   # 10 measurements a second
    n = len(pcm) // step
    loud = np.log10(np.sqrt(np.mean(pcm[:n * step].reshape(n, step) ** 2, axis=1)) + 1.0)
    shown = np.zeros(n, dtype=np.float32)
    for s, e, _ in cues:
        shown[max(0, int(s * 10)):max(0, min(n, int(e * 10)))] = 1.0
    reach, win = int(TIMING_REACH * 10), int(TIMING_WINDOW * 10)
    stretches = []
    for a in range(reach, n - win - reach, win // 2):
        x = loud[a:a + win] - loud[a:a + win].mean()
        if shown[a:a + win].sum() < 300:                          # under 30 s of lines in it: nothing to go by
            continue
        scores = np.array([np.dot(x, shown[a + d:a + d + win] - shown[a + d:a + d + win].mean())
                           for d in range(-reach, reach + 1)])
        best = int(scores.argmax())
        sure = float((scores[best] - np.median(scores)) / (scores.std() + 1e-9))
        stretches.append([(a + win / 2) / 10, (best - reach) / 10, round(sure, 2)])
    good = [s for s in stretches if s[2] >= 3.0]
    if len(good) < 2:
        return {"offset": 0.0, "drift": 0.0, "stretches": stretches, "sure": False}
    t, d = np.array([s[0] for s in good]), np.array([s[1] for s in good])
    for _ in range(2):                                           # a straight line, ignoring stretches far off it
        k, o = np.polyfit(t, d, 1)
        keep = np.abs(d - (o + k * t)) <= 0.5
        if keep.sum() >= 2:
            t, d = t[keep], d[keep]
    k, o = np.polyfit(t, d, 1)
    return {"offset": round(float(o), 3), "drift": float(k), "stretches": stretches, "sure": True}


def movie_time(t, timing):
    """A subtitle time moved onto the movie's own time (see subtitle_timing)."""
    if not timing or not timing.get("sure"):
        return t
    return (t - timing["offset"]) / (1 + timing["drift"])


def fix_cues(cues, timing):
    """Subtitle lines moved onto the movie's own time."""
    return [(movie_time(s, timing), movie_time(e, timing), text) for s, e, text in cues]


def cues_of(data):
    """A movie's subtitle lines, on the movie's own time (results made before the timing was measured: as they are)."""
    return fix_cues(read_srt(scanned_srt(data)), data.get("srt_timing"))


SCANNED_SRT = "subtitles.en.srt"


def scanned_srt(data):
    """The subtitles the scan read: FamilyCut's own copy in the movie's work folder, as the flags point at its lines
    and the file next to the movie can change later (SubSync puts it in sync, a better one is downloaded). Results
    from before the copy was kept: the file itself. None when the scan had no subtitles."""
    if not data.get("srt"):
        return None
    own = movie_dir(data["movie"]) / SCANNED_SRT
    return own if own.is_file() else Path(data["srt"])


def keep_scanned_subtitles(data):
    """Results from before FamilyCut kept its own copy of the subtitles: copy the file next to the movie now, while
    it is still the one that was scanned. -> True when a copy was made."""
    srt = data.get("srt")
    if not srt or not data.get("movie"):
        return False
    own = movie_dir(data["movie"]) / SCANNED_SRT
    if own.is_file() or not os.path.isfile(srt):
        return False
    try:
        own.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(srt, own)
    except OSError:
        return False
    return True


def duration(movie):
    out = subprocess.run([tool("ffprobe"), "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                          str(movie)], capture_output=True, text=True, creationflags=NO_WINDOW)
    return float(out.stdout.strip() or 0)


def shot_changes(movie, a, b):
    """Times (s) where a new shot starts between a and b, found by ffmpeg's scene-change score. Checked by eye on a dark
    minute of Eternals: 19 of 20 found were real cuts (plain scene scores found 0 there)."""
    a = max(0.0, a)
    out = subprocess.run([tool("ffmpeg"), "-hide_banner", "-nostats", "-ss", f"{a:.3f}", "-t", f"{b - a:.3f}",
                          "-i", str(movie), "-an", "-sn",
                          "-vf", f"scale=160:-2,histeq=strength=0.5,select='gt(scene,{SHOT_SCORE})',"
                                 "metadata=print:file=-",
                          "-f", "null", "-"], capture_output=True, text=True, creationflags=NO_WINDOW)
    shots = []
    for t in re.findall(r"pts_time:([\d.]+)", out.stdout):
        t = round(a + float(t), 3)
        if not shots or t - shots[-1] >= MIN_SHOT:      # a flash (muzzle, lightning) is not a new shot
            shots.append(t)
    return shots


def own_flag(kind, start, end, flags, cue=None, text=None):
    """A flag you add yourself in the review screen: a cut of your own (kind "visual") or a line to change a word in
    (kind "dialogue", on subtitle line `cue`). Its id starts with "u" and is unique among `flags`."""
    base = f"u{kind[0]}{start:.1f}"
    ids, fid, n = {str(f["id"]) for f in flags}, base, 1
    while fid in ids:
        n += 1
        fid = f"{base}-{n}"
    f = {"id": fid, "kind": kind, "own": True, "start": round(start, 3), "end": round(end, 3), "reasons": [OWN],
         "shots": [], "cut": [round(start, 3), round(end, 3)]}
    if kind == "dialogue":
        f.update(cue=cue, text=text)
    return f


def parse_stamp(text):
    """"1:24:30", "84:30.5" or "5070" -> seconds, or None."""
    parts = text.strip().split(":")
    try:
        nums = [float(p) for p in parts]
    except ValueError:
        return None
    if not 1 <= len(nums) <= 3 or any(n < 0 for n in nums):
        return None
    t = 0.0
    for n in nums:
        t = t * 60 + n
    return t


def grab_frames(movie, frames, step, a, b, hdr=False):
    """The review screen's pictures between a and b (one every `step` s, named as the scan names them) that are not
    there yet: for a flag of your own where the scan kept none."""
    frames = Path(frames)
    frames.mkdir(parents=True, exist_ok=True)
    vf = (HDR_TO_SDR + "," if hdr else "") + f"scale={FRAME_W}:-2"
    for k in range(max(0, int(a // step)), int(b // step) + 1):
        p = frames / f"{k:05d}.jpg"
        if not p.exists():
            subprocess.run([tool("ffmpeg"), "-v", "error", "-y", "-ss", f"{k * step:.3f}", "-i", str(movie),
                            "-map", "0:v:0", "-frames:v", "1", "-an", "-sn", "-vf", vf, "-q:v", "3", str(p)],
                           capture_output=True, creationflags=NO_WINDOW)


def flag_id(flag):
    """A flag's id: its kind and start time ("v1809.0"), so it stays the same when other flags come or go."""
    return f"{flag['kind'][0]}{flag['start']:.1f}"


def suggest_cut(flag, step):
    """The cut a flag starts with: from a shot change to a shot change. A visual flag's content began somewhere
    after the last unflagged frame (one step before its first flagged frame) and ended before the next one, so the
    cut snaps to a shot change inside those windows (the widest choice: it is better to cut a moment too much than to
    leave a bit in), or falls in the middle of the window when there is none. A dialogue flag snaps to the shot
    changes around its line."""
    shots = flag.get("shots", [])
    s, e = flag["start"], flag["end"]
    if flag["kind"] == "visual":
        first = [t for t in shots if s - step < t <= s]
        last = [t for t in shots if e < t <= e + step]
        return [round(first[0] if first else s - step / 2, 3), round(last[-1] if last else e + step / 2, 3)]
    before = [t for t in shots if s - 10 <= t <= s]
    after = [t for t in shots if e <= t <= e + 10]
    return [round(before[-1] if before else s - 0.5, 3), round(after[0] if after else e + 0.5, 3)]


def neighbour_shot(flag, t, direction):
    """The shot change before (direction -1) or after (+1) time t, among the flag's known shot changes."""
    shots = flag.get("shots", [])
    if direction < 0:
        earlier = [x for x in shots if x < t - 0.05]
        return earlier[-1] if earlier else None
    later = [x for x in shots if x > t + 0.05]
    return later[0] if later else None


WORK = HERE / "work"


def movie_dir(movie):
    """A movie's own folder in FamilyCut's work folder: its results, the scan's pictures and answers, and the
    language check. Never next to the movie, so nothing lands in a Plex library."""
    movie = Path(movie)
    key = hashlib.sha1(os.path.normcase(os.path.abspath(movie)).encode()).hexdigest()[:8]
    return WORK / f"{movie.stem[:40]}-{key}"


SCAN_OF = "movie.txt"         # in a movie's work folder from the scan's start: which movie it is (a scan stopped before
                             # its results has nothing else that says so)


def stopped_scans():
    """Scans stopped partway (their work is kept, so the next scan goes on from there; no results yet).
    -> (set of normcase movie paths, from movie.txt; set of their work folders' names, for older ones without it)"""
    movies, names = set(), set()
    try:
        folders = [d for d in WORK.iterdir() if d.is_dir()]
    except OSError:
        return movies, names
    for d in folders:
        if any(d.glob("*.familycut.json")) or not re.search(r"-[0-9a-f]{8}$", d.name):
            continue
        try:
            movies.add(os.path.normcase((d / SCAN_OF).read_text(encoding="utf-8").strip()))
        except OSError:
            names.add(d.name)
    return movies, names


def results_path(movie):
    """The movie's results file, in its work folder. One next to the movie is never used: it could have come with the
    movie from somewhere else, and results say what FamilyCut does."""
    movie = Path(movie)
    return movie_dir(movie) / (movie.stem + ".familycut.json")


def load(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    data.setdefault("decisions", {})
    return data


def save(path, data):
    path = Path(path)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    os.replace(tmp, path)


PROFMUTE_MIN = (2, 0, 0)     # the first ProfMute with FamilyCut mode (--keep-review, --sound-only, the shutdown hand-over)


def profmute_version(folder):
    """ProfMute's version in a folder, as numbers ((0,) when it cannot be read)."""
    try:
        m = re.search(r'^__version__\s*=\s*"([\d.]+)"', (Path(folder) / "profmute.py").read_text(encoding="utf-8"), re.M)
        return tuple(int(x) for x in m.group(1).split(".")) if m else (0,)
    except OSError:
        return (0,)


def profmute_places():
    """Where ProfMute may be: PROFMUTE_DIR, where its installer puts it, and next to this program's folder."""
    places = [os.environ.get("PROFMUTE_DIR"), Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "ProfMute",
              HERE.parent / "ProfMute"]
    return [Path(d) for d in places if d and (Path(d) / "profmute.py").exists()]


def find_profmute():
    """ProfMute's program folder (it cleans the language and runs the AI models FamilyCut shares): the first one new
    enough for FamilyCut (PROFMUTE_MIN), else the first found (too old: FamilyCut says so), else None."""
    places = profmute_places()
    good = [d for d in places if profmute_version(d) >= PROFMUTE_MIN]
    return (good or places or [None])[0]


def find_subsync():
    """SubSync (it puts subtitles in step with their movie; it comes with FamilyCut): (its Python, subsync.py), from
    SUBSYNC_DIR, where its installer puts it, or next to this program's folder. None when it is not there."""
    for d in (os.environ.get("SUBSYNC_DIR"), Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "SubSync",
              HERE.parent / "SubSync"):
        if not d or not (Path(d) / "subsync.py").exists():
            continue
        for py in (Path(d) / ".venv" / "Scripts" / "python.exe", Path(d) / ".venv" / "bin" / "python"):
            if py.exists():
                return py, Path(d) / "subsync.py"
    return None


def profmute_problem():
    """Why the language cannot be cleaned, in words for the user, or None when ProfMute is ready."""
    pm = find_profmute()
    if pm is None:
        return ("ProfMute was not found. It cleans the language and comes with FamilyCut: run FamilyCut's installer "
                "again to put it back.")
    if profmute_version(pm) < PROFMUTE_MIN:
        have = ".".join(map(str, profmute_version(pm)))
        need = ".".join(map(str, PROFMUTE_MIN))
        return (f"The ProfMute on this PC is version {have}; FamilyCut needs {need} or newer. Run FamilyCut's "
                f"installer again to update it.")
    return None


# ---------------------------------------------------------------- settings and where a FamilyCut Edition goes
# The same rules as ProfMute Editions, with FamilyCut's own edition mark, named for the media server chosen in Settings
# (editions.py). Plex: a movie's edition is a Plex edition, "Iron Man (2008) {edition-FamilyCut}.mkv", in its own
# folder in the movie editions library; an episode keeps its name and goes in "<show> {edition-FamilyCut}\Season N\"
# in the TV editions library (Plex keeps editions per show, set on the show's folder). Without an editions library:
# next to the original (an episode: next to the show's folder). Jellyfin: a version of the movie, "Iron Man (2008) -
# FamilyCut.mkv", in the same place; an episode's version goes in the same show and season folders of the TV editions
# library, or next to the episode.

APP_MUTEX = "SevynTech.FamilyCut"
_running_mark = None


def mark_running():
    """Hold a named mark while a FamilyCut window is open; the installer and uninstaller see it (AppMutex) and ask
    for FamilyCut to be closed first, so no file is in use while they work. Also gives the window its own taskbar
    button (with FamilyCut's icon) instead of Python's."""
    global _running_mark
    if os.name == "nt" and _running_mark is None:
        import ctypes
        _running_mark = ctypes.windll.kernel32.CreateMutexW(None, False, APP_MUTEX)
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("SevynTech.FamilyCut")
        except Exception:
            pass


SETTINGS = HERE / "familycut_settings.json"
EDITION = "FamilyCut"
EPISODE = re.compile(r"(?i)\bs(\d{1,3})[ ._-]?e\d{1,4}\b|\b(\d{1,2})x\d{2,3}\b")   # S01E02, s01.e02, 1x02
SEASON = re.compile(r"(?i)^(season[ ._-]*\d+|specials?|s\d{1,3})$")
LIBRARIES = ("movies", "clean_movies", "tv", "clean_tv")


def load_settings():
    try:
        return logins.read(SETTINGS)
    except Exception:
        return {}


def save_settings(**changes):
    logins.write(SETTINGS, {**load_settings(), **changes})          # the Plex token and ntfy login encrypted


def fits_screen(widget, geometry):
    """A remembered window size and place ("WxH+X+Y") is still on the screens there are now (one may be unplugged)."""
    m = re.fullmatch(r"(\d+)x(\d+)([+-]+\d+)([+-]+\d+)", geometry or "")
    if not m:
        return False
    w, h, x, y = (int(v.replace("+", "")) for v in m.groups())
    try:   # all monitors together
        import ctypes
        metric = ctypes.windll.user32.GetSystemMetrics
        left, top, width, height = metric(76), metric(77), metric(78), metric(79)
    except Exception:
        left, top, width, height = 0, 0, widget.winfo_screenwidth(), widget.winfo_screenheight()
    return (w <= width and h <= height and left - 20 <= x and x + 100 <= left + width
            and top - 20 <= y and y + 50 <= top + height)


def restore_window(win, key, zoomed=False):
    """A window's size, place and maximized state from the last time (settings key), if it still fits the screens;
    zoomed: maximized the first time."""
    saved = load_settings().get(key)
    saved = saved if isinstance(saved, dict) else {}
    if fits_screen(win, saved.get("geometry")):
        win.geometry(saved["geometry"])
    if saved.get("zoomed", zoomed):
        win.state("zoomed")


def remember_window(win, key):
    """Kept for restore_window. Maximized: the size it had before is kept for when it is restored down."""
    try:
        state = win.state()
    except Exception:
        return
    if state == "iconic":     # minimized: its size and place say nothing
        return
    saved = load_settings().get(key)
    saved = dict(saved) if isinstance(saved, dict) else {}
    saved["zoomed"] = state == "zoomed"
    if state == "normal":
        saved["geometry"] = win.geometry()
    try:
        save_settings(**{key: saved})
    except OSError:
        pass


def _libraries_in(data):
    saved = data.get("libraries") if isinstance(data, dict) else None
    saved = saved if isinstance(saved, dict) else {}
    return {k: str(saved[k]).strip() for k in LIBRARIES if isinstance(saved.get(k), str) and saved[k].strip()}


def load_libraries():
    """The Plex library folders {"movies", "clean_movies", "tv", "clean_tv"}: FamilyCut's own, or (none set yet)
    ProfMute's, so they are only typed in once."""
    own = _libraries_in(load_settings())
    if own or "libraries" in load_settings():
        return own
    pm = find_profmute()
    try:
        return _libraries_in(logins.read(pm / "profmute_gui.json")) if pm else {}
    except Exception:
        return {}


def _plex_in(data):
    plex = data.get("plex") if isinstance(data, dict) else None
    ok = isinstance(plex, dict) and all(isinstance(plex.get(k), str) and plex[k].strip() for k in ("url", "token"))
    return {"url": plex["url"].strip(), "token": plex["token"].strip()} if ok else {}


def _own_or_profmute(key, convert):
    """A setting: FamilyCut's own, or (none set here yet) ProfMute's, so it is only typed in once."""
    if key in load_settings():
        return convert(load_settings())
    pm = find_profmute()
    try:
        return convert(logins.read(pm / "profmute_gui.json")) if pm else convert({})
    except Exception:
        return convert({})


def borrowed(key):
    """True when a setting is not set in FamilyCut yet and comes from ProfMute's settings."""
    if key in load_settings():
        return False
    pm = find_profmute()
    try:
        return bool(pm) and key in logins.read(pm / "profmute_gui.json")
    except Exception:
        return False


def load_plex():
    """The Plex server, asked to scan each new copy's folder (familycut_plex): {"url", "token"} or {} when not set."""
    return _own_or_profmute("plex", _plex_in)


def _jellyfin_in(data):
    jf = data.get("jellyfin") if isinstance(data, dict) else None
    ok = isinstance(jf, dict) and all(isinstance(jf.get(k), str) and jf[k].strip() for k in ("url", "key"))
    return {"url": jf["url"].strip(), "key": jf["key"].strip()} if ok else {}


def load_jellyfin():
    """The Jellyfin server, told about each new copy (jellyfin.py): {"url", "key"} or {} when not set."""
    return _own_or_profmute("jellyfin", _jellyfin_in)


def media_server():
    """"plex" or "jellyfin": the media server chosen in Settings, which decides how editions are named (editions.py)
    and which server is told about them. Plex until Jellyfin is chosen."""
    return _own_or_profmute("media_server", lambda d: "jellyfin" if isinstance(d, dict) and
                            d.get("media_server") == "jellyfin" else "plex")


def load_ntfy():
    """Notifications through ntfy (notify.py): {"server", "topic", "user", "password", "events"} as saved, or {}.
    FamilyCut's own, or (none set here yet) ProfMute's server and topic, so they are only typed in once (what to be
    told about is each program's own)."""
    own = load_settings().get("ntfy")
    if isinstance(own, dict):
        return own
    pm = find_profmute()
    try:
        theirs = logins.read(pm / "profmute_gui.json").get("ntfy") if pm else None
    except Exception:
        return {}
    return {k: v for k, v in theirs.items() if k != "events"} if isinstance(theirs, dict) else {}


# What the scan flags besides sex scenes and nudity (always): choices in Settings, used when a movie's results are
# written. Every choice about couples comes in a pair, a man and a woman / two men or two women, with the same
# default, so both are treated alike.
FLAG_OPTIONS = {"kiss_mixed": True,          # any kiss between a man and a woman
                "kiss_same": True,           # any kiss between two men or two women
                "passionate_kiss": True,     # a passionate, sexual or long kiss between a man and a woman
                "passionate_same": True,     # the same between two men or two women
                "orientation_talk": True,    # dialogue about a same-sex relationship or sexual orientation
                "sexual_talk": True,         # sexual talk, whoever it is about
                "provocative": True}         # sexually provocative dancing or posing, even by one person


# How a flag's reason is shown. The scan's own short names stay in the results files and in the AI's instructions
# (so saved scans stay valid); the user sees these words instead.
REASON_WORDS = {"same-sex": "same-sex relationship", "gay talk": "sexual orientation", "sexual talk": "sexual talk"}
COUPLE_WORDS = {"(man+woman)": "(a man and a woman)", "(man+man)": "(two men)", "(woman+woman)": "(two women)"}


def cuts_chosen(data):
    """How many flags the user chose to cut (word changes are the language's: ProfMute does those)."""
    return sum(1 for f in data.get("flags") or [] if (data["decisions"].get(str(f["id"])) or {}).get("action") == "cut")


def edition_made(data):
    """The edition last made from these results and still on the disk: {"file", "edition", ...} or None. (An edition
    deleted since is not made any more: the movie can be made again.)"""
    made = [m for m in data.get("made") or [] if not m.get("part")]
    if made and Path(made[-1]["file"]).exists():
        return dict(made[-1], edition=made[-1].get("edition") or EDITION)
    return None


def reason_text(reason):
    """A flag's reason as the user sees it: "gay talk: about Freddie" -> "sexual orientation: about Freddie",
    "same-sex kiss (man+man)" (results written before 1.0.0) -> "kiss (two men)"."""
    head, sep, rest = reason.partition(": ")
    if sep and head in REASON_WORDS:
        return f"{REASON_WORDS[head]}: {rest}"
    for a, b in COUPLE_WORDS.items():
        reason = reason.replace(a, b)
    return reason.replace("same-sex kiss", "kiss")


def load_flag_options():
    saved = load_settings().get("flag")
    saved = saved if isinstance(saved, dict) else {}
    return {k: bool(saved.get(k, v)) for k, v in FLAG_OPTIONS.items()}


ENCODERS = ("cpu", "gpu")   # what encodes the FamilyCut Edition's picture: x264 on the CPU, or NVENC on an NVIDIA card
_gpu_ok = None


def load_encoder():
    e = load_settings().get("encoder")
    return e if e in ENCODERS else "cpu"


def gpu_can_encode():
    """True when this computer's ffmpeg can encode with NVENC (an NVIDIA card with a recent enough driver): a
    tenth of a second of black picture is encoded to find out, once."""
    global _gpu_ok
    if _gpu_ok is None:
        try:
            r = subprocess.run([tool("ffmpeg"), "-v", "error", "-f", "lavfi", "-i", "color=black:s=256x144:d=0.1",
                                "-c:v", "h264_nvenc", "-f", "null", "-"], capture_output=True, timeout=30,
                               creationflags=NO_WINDOW)
            _gpu_ok = r.returncode == 0
        except Exception:
            _gpu_ok = False
    return _gpu_ok


def _key(p):
    return os.path.normcase(os.path.abspath(str(p))).rstrip("\\/")


def inside(path, root):
    """path is root or below it (no resolving: a mapped network drive stays a drive letter)."""
    if not root:
        return False
    p, r = _key(path), _key(root)
    if p == r or p.startswith(r + os.sep):
        return True
    p, r = _key(os.path.realpath(path)), _key(os.path.realpath(root))  # one written as Z:\..., the other \\server\...
    return p == r or p.startswith(r + os.sep)


def _parts(path, root):
    path, root = str(path), str(root)
    if os.path.splitdrive(_key(path))[0] != os.path.splitdrive(_key(root))[0]:   # Z:\... against \\server\share\...
        path, root = os.path.realpath(path), os.path.realpath(root)
    return list(Path(os.path.relpath(os.path.abspath(path), os.path.abspath(root))).parts) \
        if _key(path) != _key(root) else []


def with_edition(name, edition=EDITION):
    """name with FamilyCut's edition tag (or ProfMute's); an edition it has keeps it ({edition-Extended FamilyCut})."""
    m = re.search(r"\{edition-([^}]*)\}", name, re.IGNORECASE)
    if m:
        if edition.lower() in m.group(1).lower():
            return name
        return f"{name[:m.start()]}{{edition-{m.group(1).strip()} {edition}}}{name[m.end():]}"
    return f"{name} {{edition-{edition}}}"


def _title(name):
    return re.sub(r"[^a-z0-9]", "", re.split(r"[([{]", name.lower())[0])


def is_episode(src, libraries=None):
    """A TV episode (else a movie): inside the TV library, or (outside both) S01E02 / 1x02 in its name."""
    libs = libraries or {}
    if inside(src, libs.get("tv")):
        return True
    if inside(src, libs.get("movies")):
        return False
    return EPISODE.search(Path(src).stem) is not None


def _show(src, libs):
    """-> (show folder or None, show name, the folders below the show: its season folder)."""
    src = Path(src)
    m = EPISODE.search(src.stem)
    season = int(m.group(1) or m.group(2)) if m else None
    if inside(src, libs.get("tv")) and _parts(src.parent, libs["tv"]):
        parts = _parts(src.parent, libs["tv"])
        show, below = Path(libs["tv"]) / parts[0], parts[1:]
    elif SEASON.match(src.parent.name) and src.parent.parent != src.parent.parent.parent:
        show, below = src.parent.parent, [src.parent.name]
    elif _title(src.parent.name) and _title(src.stem).startswith(_title(src.parent.name)) \
            and src.parent != src.parent.parent:
        show, below = src.parent, []
    else:
        show, below = None, []
    name = show.name if show else (re.sub(r"[ ._-]+$", "", src.stem[:m.start()]).replace(".", " ").strip() if m else "")
    if not below and season is not None:
        below = [f"Season {season}"]
    return show, name, below


def family_copy_path(src, libraries=None, edition=EDITION, style=None):
    """Where the FamilyCut Edition of src goes (see above); edition="ProfMute": where a ProfMute Edition made by
    FamilyCut goes (a movie with nothing to cut, see familycut_cut.make). style: "plex" or "jellyfin" (default: the
    media server chosen in Settings)."""
    src, libs = Path(src), libraries or {}
    style = style or media_server()
    if is_episode(src, libs):
        show, name, below = _show(src, libs)
        if style == "jellyfin":                 # a version of the episode, beside it or in the same folders there
            file = editions.with_edition(src.stem, edition, style) + ".mkv"
            if libs.get("clean_tv") and name:
                return Path(libs["clean_tv"]).joinpath(name, *below, file)
            return src.with_name(file)
        file = src.stem + ".mkv"
        if libs.get("clean_tv") and name:
            return Path(libs["clean_tv"]).joinpath(with_edition(name, edition), *below, file)
        if show:
            return show.parent.joinpath(with_edition(show.name, edition), *below, file)
        return src.with_name(f"{src.stem} {{edition-{edition}}}.mkv")
    if libs.get("clean_movies"):
        if inside(src, libs.get("movies")) and _parts(src.parent, libs["movies"]):
            folders = _parts(src.parent, libs["movies"])
        elif _title(src.parent.name) and _title(src.stem).startswith(_title(src.parent.name)):
            folders = [src.parent.name]
        else:
            folders = [src.stem.rstrip(". ") or src.stem]
        return Path(libs["clean_movies"]).joinpath(*folders, editions.movie_stem(src.stem, folders[-1], edition, style)
                                                   + ".mkv")
    return src.with_name(editions.movie_stem(src.stem, src.parent.name, edition, style) + ".mkv")
