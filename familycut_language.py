"""familycut_language - the movies' language cleaned by ProfMute, in ProfMute's own window.

FamilyCut opens ProfMute (profmute_gui.py --familycut <request>) with one movie (from its review screen) or several
(from the start screen) filled in. The user sees all of ProfMute's settings and presses Start there; ProfMute
listens to each movie, asks about the words it is not sure of, and shows each transcript to check, with FamilyCut's
word swaps (dialogue flags set to "Replace a word" / "Mute a word") already in it on the words Whisper heard.
Nothing is written then: for each movie, as soon as its transcript is checked, ProfMute hands back its saved
analysis and the command that writes the clean sound from it (work\\<movie>-<hash>\\language-result.json), kept in
the results as "language", and FamilyCut runs that command when it makes the FamilyCut Edition.

The analysis, its Play clips and that later write live in FamilyCut's work folder (work\\<movie>-<hash>\\), not
next to the movie, so nothing lands in a Plex library.
"""
import bisect
import hashlib
import json
import os
import subprocess
import time
from pathlib import Path

import familycut as fc

WORK = fc.WORK


def profmute_python(pm):
    for p in (pm / ".venv" / "Scripts" / "python.exe", pm / ".venv" / "bin" / "python"):
        if p.exists():
            return p
    return None


def word_changes(data, cues):
    """The dialogue flags set to replace or mute a word: -> ([{"flag", "cue", "words": (first, last), "text",
    "say"}], [(flag, why left out)])."""
    out, skipped = [], []
    for f in data["flags"]:
        d = data["decisions"].get(str(f["id"])) or {}
        act = d.get("action")
        if act not in ("replace", "mute"):
            continue
        if f["kind"] != "dialogue" or not d.get("words") or f.get("cue") is None or f["cue"] >= len(cues):
            skipped.append((f, "no word was chosen in the line"))
            continue
        if act == "replace" and not (d.get("say") or "").strip():
            skipped.append((f, "no word to say was typed"))
            continue
        a, b = d["words"]
        out.append({"flag": f, "cue": f["cue"], "words": (a, b), "text": " ".join(cues[f["cue"]][2].split()[a:b + 1]),
                    "say": (d.get("say") or "").strip() if act == "replace" else ""})
    return out, skipped


def work_dir(movie):
    return fc.movie_dir(movie)


def seeds(data):
    """FamilyCut's word swaps for ProfMute: the dialogue flags set to replace or mute a word, each with the line's
    time on the movie and roughly where in the line the word is said. -> ([seed], [(flag, why left out)])"""
    cues = fc.cues_of(data)
    changes, skipped = word_changes(data, cues)
    out = []
    for c in changes:
        s, e, line = cues[c["cue"]]
        n = max(1, len(line.split()))
        out.append({"start": round(s, 3), "end": round(e, 3), "words": c["text"], "say": c["say"],
                    "near": round(s + (e - s) * (c["words"][0] + 0.5) / n, 3), "flag": str(c["flag"]["id"])})
    return out, skipped


def result_file(movie):
    """Where ProfMute puts its answer for a movie (take_result picks it up)."""
    return work_dir(movie) / "language-result.json"


def movie_request(data):
    """One movie for ProfMute: its work places in FamilyCut's work folder and FamilyCut's word swaps. Its earlier
    answer and sound files are cleared (ProfMute would ask before replacing them); its saved analysis is kept, so
    ProfMute carries on from it."""
    movie = Path(data["movie"])
    work = work_dir(movie)
    work.mkdir(parents=True, exist_ok=True)
    result = result_file(movie)
    out = work / "clean-sound.mkv"
    for old in (result, out, work / "clean-sound.en.srt"):
        old.unlink(missing_ok=True)
    seed, _ = seeds(data)
    return {"movie": str(movie), "srt": str(fc.scanned_srt(data) or ""), "title": movie.name,
            "review": str(work / "language-review.json"), "out": str(out),
            "out_srt": str(work / "clean-sound.en.srt"), "seed": seed, "result": str(result),
            "edition": made_edition(data)}


def made_edition(data):
    """The FamilyCut Edition last made with the language cleaned, for ProfMute's Review... (what it muted in it, heard
    there): {"file", "cuts" (the scenes cut out, [start, end] on the movie's time)}, or None."""
    for m in reversed(data.get("made") or []):
        if not m.get("part") and Path(m["file"]).is_file():
            return {"file": m["file"], "cuts": m.get("cuts") or []} if m.get("language") else None
    return None


PROFMUTE_SHUTS_DOWN = 75     # ProfMute's exit code: it stopped for "Shut down the PC..." (FamilyCut shuts it down)
WAITING = WORK / "language-waiting.json"   # the movies left for you when the PC was shut down (the reminder)


def open_profmute_for(datas, request, can_shut_down=False):
    """Open ProfMute's window for these movies (their results data) with the request written to `request`.
    can_shut_down: ProfMute offers "Shut down the PC..." (it closes with PROFMUTE_SHUTS_DOWN and FamilyCut does it).
    -> the process, or raises RuntimeError with what is wrong."""
    problem = fc.profmute_problem()
    if problem:
        raise RuntimeError(problem)
    pm = fc.find_profmute()
    py = profmute_python(pm)
    if not py:
        raise RuntimeError("ProfMute is installed but has not been set up yet: start ProfMute once from its desktop "
                           "shortcut (it finishes setting itself up), then try again.")
    pyw = py.with_name("pythonw.exe")
    request = Path(request)
    request.parent.mkdir(parents=True, exist_ok=True)
    request.write_text(json.dumps({"version": 2, "movies": [movie_request(d) for d in datas],
                                   "can_shut_down": can_shut_down}, indent=1), encoding="utf-8")
    return subprocess.Popen([str(pyw if pyw.exists() else py), str(pm / "profmute_gui.py"), "--familycut",
                             str(request)], cwd=str(pm), creationflags=fc.NO_WINDOW)


def open_profmute(results, data):
    """Open ProfMute's window for this movie (the review screen). -> (process, result file) or raises RuntimeError."""
    proc = open_profmute_for([data], work_dir(data["movie"]) / "language-request.json")
    return proc, result_file(data["movie"])


def open_profmute_batch(datas):
    """Open ProfMute's window for several movies (the start screen): it listens to each, asks its questions
    together and shows each transcript; each answer comes back by itself (take_pending). -> the process."""
    return open_profmute_for(datas, WORK / "language-batch.json", can_shut_down=True)


def read_waiting():
    """The reminder: {"when", "movies": [movie, ...]}, or None."""
    try:
        data = json.loads(WAITING.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) and data.get("movies") else None
    except (OSError, ValueError):
        return None


def remember_waiting(movies):
    """The PC is shut down with these movies' language not checked yet: reminded at the next start."""
    old = (read_waiting() or {}).get("movies", [])
    keys = {os.path.normcase(str(m)) for m in movies}
    try:
        WAITING.write_text(json.dumps({"when": time.strftime("%Y-%m-%d %H:%M"), "movies": [
            m for m in old if os.path.normcase(m) not in keys] + [str(m) for m in movies]}, indent=1), encoding="utf-8")
    except OSError:
        pass


def forget_waiting(movies=None):
    """These movies (all: None) are not waiting any more: ProfMute opened with them again."""
    data = read_waiting()
    if not data:
        return
    keys = None if movies is None else {os.path.normcase(str(m)) for m in movies}
    left = [] if keys is None else [m for m in data["movies"] if os.path.normcase(m) not in keys]
    try:
        if left:
            if len(left) < len(data["movies"]):
                WAITING.write_text(json.dumps(dict(data, movies=left), indent=1), encoding="utf-8")
        else:
            WAITING.unlink(missing_ok=True)
    except OSError:
        pass


def take_pending(results):
    """Pick up ProfMute's answer for a movie if one is waiting (it may have been written while FamilyCut was closed).
    -> the "language" entry taken, or None."""
    try:
        data = fc.load(results)
    except (OSError, ValueError):
        return None
    result = result_file(data["movie"])
    return take_result(results, data, result) if result.exists() else None


def take_result(results, data, result):
    """After ProfMute's window closed: keep its answer in the results. -> the "language" entry, or None when the
    transcript was not finished (nothing changes then)."""
    try:
        r = json.loads(Path(result).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    data["language"] = {"review": r["review"], "write_cmd": r["write_cmd"], "speak": r.get("speak", False),
                        "spots": r.get("spots", 0), "said": r.get("said", 0), "profmute": r.get("profmute"),
                        "seeded": r.get("seeded", []), "when": time.strftime("%Y-%m-%d %H:%M")}
    fc.save(results, data)
    Path(result).unlink(missing_ok=True)     # taken: not again at the next start
    return data["language"]


# what ProfMute's write command may have after the movie: options with a value, and options without one
WITH_VALUE = {"--words", "--model", "--pad-before", "--pad-after", "--unresolved", "--voice-model", "--conflicts",
              "--device", "--audio-index", "--srt", "--log-dir", "--out", "--out-srt", "--from-review"}
ALONE = {"--confirm", "--no-fade", "--all-channels", "--no-front-check", "--no-separate", "--speak", "--no-srt",
         "--keep-review", "--no-copy-unchanged"}
IN_WORK = {"--log-dir", "--out", "--out-srt", "--from-review"}     # files ProfMute writes: only in the work folder


def write_command(data):
    """The command that writes the checked language, from the results. A results file can come from anywhere (one can
    be opened by hand), so it never says which program is run: that is always the ProfMute on this PC, with this movie
    and only options ProfMute's window gives, writing only in FamilyCut's work folder. -> [python, "-u", profmute.py,
    movie, options...]; raises RuntimeError when it is anything else."""
    again = " Press \"Clean the language (ProfMute)...\" again."
    problem = fc.profmute_problem()
    if problem:
        raise RuntimeError(problem)
    pm = fc.find_profmute()
    py = profmute_python(pm)
    if not py:
        raise RuntimeError("ProfMute is installed but has not been set up yet: start it once, then try again.")
    lang = data["language"]
    saved = [str(x) for x in lang["write_cmd"]]
    given, options = saved[4:], []
    work = os.path.realpath(WORK)
    i = 0
    while i < len(given):
        name = given[i]
        n = 2 if name in WITH_VALUE else 1 if name in ALONE else 0
        if not n or i + n > len(given):
            raise RuntimeError("The saved language check of this movie is not one ProfMute made." + again)
        if name in IN_WORK:
            if not os.path.normcase(os.path.realpath(given[i + 1])).startswith(os.path.normcase(work + os.sep)):
                raise RuntimeError("The saved language check of this movie is not in FamilyCut's work folder." + again)
        options += given[i:i + n]
        i += n
    value = {a: b for a, b in zip(options, options[1:]) if a in IN_WORK}
    if "--out" not in value or value.get("--from-review") != str(lang["review"]):
        raise RuntimeError("The saved language check of this movie is not complete." + again)
    return [str(py), "-u", str(pm / "profmute.py"), str(data["movie"])] + options


def write_sound(results, data, say=print):
    """ProfMute writes the movie's cleaned sound from the checked analysis (--sound-only: the cleaned track alone,
    lossless, sample for sample on the movie's sound), or the one written for the last copy is used again when
    nothing changed since. -> (sound file, or None when ProfMute found nothing to clean; ProfMute's clean subtitle
    file or None). Raises RuntimeError when ProfMute fails: a copy with the swearing still in is not made quietly."""
    lang = data["language"]
    review, cmd = Path(lang["review"]), write_command(data)
    if not review.exists():
        raise RuntimeError("ProfMute's check of this movie's language is gone from FamilyCut's work folder. Press "
                           "\"Clean the language (ProfMute)...\" again.")
    sound = Path(cmd[cmd.index("--out") + 1])
    subs = Path(cmd[cmd.index("--out-srt") + 1]) if "--out-srt" in cmd else None
    key = f"{review.stat().st_mtime_ns}|{hashlib.sha1(json.dumps(lang["write_cmd"]).encode()).hexdigest()[:12]}"
    if lang.get("written") == key and (sound.exists() or lang.get("nothing")):
        say("  The cleaned sound from last time is used again (nothing changed since).")
    else:
        for old in (sound, subs):
            if old:
                old.unlink(missing_ok=True)
        log = sound.with_name("clean-sound.log")
        say("  ProfMute writes the cleaned sound (a few minutes; longer when it speaks clean words)...")
        env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1")
        tail = []
        with open(log, "w", encoding="utf-8") as f:
            p = subprocess.Popen(cmd + ["--sound-only"], cwd=str(Path(cmd[2]).parent), stdin=subprocess.DEVNULL,
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                                 errors="replace", env=env, creationflags=fc.NO_WINDOW)
            for line in p.stdout:
                f.write(line)
                line = line.rstrip()
                tail = (tail + [line])[-8:]
                if line.startswith(("Found ", "    said", "    Speaking", "    The voice model")) or "failed" in line:
                    say("    " + line.strip())
            code = p.wait()
        if code:
            raise RuntimeError(crashed(code) + "ProfMute could not write the cleaned sound (see " + str(log) + "):\n" + "\n".join(tail))
        lang["written"], lang["nothing"] = key, not sound.exists()
        fc.save(results, data)
    return (sound if sound.exists() else None), (subs if subs and subs.exists() else None)


def crashed(code):
    """Said first when ProfMute crashed (it then says nothing itself); "" when it ended with a reason of its own."""
    code &= 0xFFFFFFFF
    return "" if code < 0xC0000000 else (
        f"ProfMute crashed (Windows error 0x{code:08X}), most often because the PC ran out of memory. Close other "
        "programs, then make it again.\n")


def unshift(clean, original):
    """ProfMute's clean subtitle lines, back on the time of the subtitle file it was given. ProfMute moves lines that
    are out of step with the sound by its own measure, and FamilyCut moves them by its own (fix_cues): undone here,
    so they are moved once. The amount is found from the lines themselves (every line moved by the same amount):
    the difference that most lines share with a line of the original. Nothing moved: as they are."""
    if not clean or not original:
        return clean
    starts = sorted(s for s, _, _ in original)
    votes = {}
    for s, _, _ in clean:
        lo, hi = bisect.bisect_left(starts, s - 125), bisect.bisect_right(starts, s + 125)
        for k in {round((s - o) * 100) for o in starts[lo:hi]}:
            votes[k] = votes.get(k, 0) + 1
    best = max(votes, key=lambda k: votes.get(k - 1, 0) + votes[k] + votes.get(k + 1, 0))
    if abs(best) < 5 or votes.get(best - 1, 0) + votes[best] + votes.get(best + 1, 0) < len(clean) / 2:
        return clean
    near = sorted(s - o for s, _, _ in clean for o in starts[bisect.bisect_left(starts, s - best / 100 - 0.015):
                                                            bisect.bisect_right(starts, s - best / 100 + 0.015)])
    shift = near[len(near) // 2] if near else best / 100
    return [(s - shift, e - shift, text) for s, e, text in clean]


def write_profmute_edition(data, out, say=print):
    """Nothing is cut: ProfMute writes the FamilyCut Edition from the checked analysis, the picture copied as it is
    (no new encode), with its clean subtitles beside it ("<edition>.en.srt"). -> out. Raises RuntimeError when
    ProfMute fails."""
    lang = data["language"]
    review, cmd = Path(lang["review"]), write_command(data)
    if not review.exists():
        raise RuntimeError("ProfMute's check of this movie's language is gone from FamilyCut's work folder. Press "
                           "\"Clean the language (ProfMute)...\" again.")
    for opt in ("--out", "--out-srt"):            # FamilyCut's own sound files: the edition goes to its place instead
        if opt in cmd:
            i = cmd.index(opt)
            del cmd[i:i + 2]
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    cmd += ["--out", str(out)]       # ProfMute writes it as "<edition>.part" and puts it in place once complete
    say("ProfMute writes the FamilyCut Edition with the clean language (a few minutes; longer when it speaks clean "
        "words)...")
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1")
    tail = []
    p = subprocess.Popen(cmd, cwd=str(Path(cmd[2]).parent), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", env=env,
                         creationflags=fc.NO_WINDOW)
    for line in p.stdout:
        line = line.rstrip()
        tail = (tail + [line])[-8:]
        if line.startswith(("Found ", "Done:", "Plex", "    said", "    Speaking")) or "failed" in line:
            say("  " + line.strip())
    code = p.wait()
    if code or not out.exists():
        raise RuntimeError(crashed(code) + "ProfMute could not write the FamilyCut Edition:\n" + "\n".join(tail))
    return out


def summary(data):
    """One line for the review screen about the language."""
    lang = data.get("language")
    if not lang:
        return "Language: not cleaned yet."
    said = f", {lang['said']} said in the actor's voice" if lang.get("said") else ""
    return f"Language: checked in ProfMute {lang['when']} - {lang['spots']} spot(s) to clean{said}."
