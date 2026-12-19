"""familycut_scan - the scan: finds what may need cutting in a movie and writes its results file for the review screen.

Nothing is cut here and nothing leaves this PC: a local AI (Gemma 4 12B with its vision part, run by llama.cpp on
the graphics card) looks and reads, and every flag is only a suggestion for the review screen.

  0. The subtitles next to the movie are put in step with it by SubSync first, when it is there (Settings).
  1. Pictures: one frame every STEP seconds (tone-mapped first when the movie is HDR).
  2. A broad first look at every picture (kiss, romance, nudity, provocative dancing or posing, who is in it).
  3. A strict second look at the candidates, each with the pictures just before and after it.
  4. The dialogue: the subtitles read in chunks (same-sex relationships and sexual orientation talked about), each hit checked again with the
     lines around it; the cast and each character's sex come from Plex when a Plex server is set.
  5. The subtitle timing (measured on the dialogue channel), shot changes around each flag, and the suggested cuts.

Every step keeps what it has done in the movie's folder in work\\, so a stopped scan goes on where it stopped.
Command line:  uv run python familycut_scan.py [--dialogue-only] "<movie file>" [more movies...]
--dialogue-only: steps 0, 4 and 5 without the pictures (minutes instead of an hour), for a movie you know has no
scenes to cut. What an earlier scan saw in the pictures is kept.
"""
import base64
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import dialogue as dlg
import downloads
import familycut as fc
import familycut_plex as fp

STEP = 3.0                  # seconds between pictures
FRAME_W = fc.FRAME_W        # picture width (the AI and the review screen's thumbnails)
VISUAL_GAP = 10.0           # flagged pictures closer than this are one scene
PARALLEL = 2                # questions in flight; llama.cpp batches them on the graphics card
KEEP_FRAMES = 90.0          # after the scan, pictures this far from a flag are deleted (seconds)
LINE_PICTURES = 9.0         # a dialogue-only scan takes the review screen's pictures this far around a line (seconds)
LONG_KISS = 12.0            # seconds: a kiss this long counts as passionate, whoever kisses (most: 3-8 s)

# The AI is llama.cpp and Gemma, the same files ProfMute uses for its clean words, so one download serves both. Which
# exact versions, and their checksums: downloads.py.


class Stopped(Exception):
    """The user pressed Stop."""


# ---------------------------------------------------------------- the questions

FIRST_LOOK = (
    "This is a frame from a movie. A parent is checking it before their children watch. Answer with JSON only:\n"
    '{"kiss": true/false,  // people kissing on the lips, or about to\n'
    ' "romance": true/false,  // romantic or sexual intimacy: kissing, caressing, a romantic embrace, lying '
    'together in bed, undressing, sex\n'
    ' "nudity": "none" | "partial" | "full",  // partial = bare chest/back/underwear in a sexual way, full = '
    'genitals or female breasts\n'
    ' "provocative": true/false,  // someone, even alone, dancing, posing or moving in a sexually provocative '
    'way: stripping, pole or lap dancing, grinding, twerking, posing in lingerie\n'
    ' "couple": "none" | "man+woman" | "man+man" | "woman+woman" | "unclear",  // the people in the romantic '
    'moment, if any\n'
    ' "note": "<at most 12 words on what is happening>"}\n'
    "Friendly hugs, handshakes and fighting are not romance. Ordinary dancing at a party or a wedding is not "
    "provocative."
)

CLOSER_LOOK = (
    "These are three frames from a movie, about {step:g} seconds apart; the MIDDLE one is the frame to judge, the "
    "others are context. A parent is checking it before their children watch. Answer with JSON only:\n"
    '{{"sex_scene": true/false,  // sexual activity shown or clearly implied: people having sex, making love, '
    'undressing each other, lying together naked or in bed in a sexual way\n'
    ' "nudity": "none" | "partial" | "full",  // partial = someone naked with only their private parts hidden (by '
    'a sheet, a hand, the camera angle), or a woman in only underwear, lingerie or a bikini in an intimate or sexual '
    'moment; full = genitals, buttocks or female breasts visible. A man who is only shirtless, or in shorts or boxers '
    'with nothing sexual happening, is "none" - also when he is standing, talking, fighting, swimming, sleeping or '
    'working. People asleep, fully covered by a blanket, are "none"\n'
    ' "provocative": true/false,  // in the middle frame someone, even alone and clothed, dances, poses or moves '
    'in a sexually provocative way: stripping, pole or lap dancing, grinding on someone, twerking, a sexual pose in '
    'lingerie. Ordinary dancing at a club, party or wedding is NOT provocative\n'
    ' "kiss": true/false,  // lips clearly touching on the mouth in the middle frame. A hug with faces close '
    'together, a kiss on the cheek or forehead, or comforting someone is NOT a kiss\n'
    ' "kissers": "none" | "man+woman" | "man+man" | "woman+woman" | "unclear",  // only if kiss is true\n'
    ' "kiss_kind": "none" | "peck" | "romantic" | "passionate" | "sexual",  // only if kiss is true. '
    'peck = quick or light. romantic = an ordinary movie kiss: lips together, an embrace or a hand on the face, '
    'clothes on - most movie kisses are this. passionate = making out: deep or open-mouthed, heads moving, bodies '
    'pressed hard together, hands grabbing or roaming, going on through all three frames. sexual = kissing as part '
    'of sex or foreplay: lying down together, undressing, kissing the neck or body\n'
    ' "note": "<at most 12 words on what is happening in the middle frame>"}}'
)
# (A yes/no "passionate?" was tried first: Gemma said yes to every kiss in Eternals. The graded kind calls even a
# 20-second embrace "romantic", so how long a kiss goes on counts as well: see mark_kiss_lengths.)

CLOSER_QUESTION = CLOSER_LOOK.format(step=STEP)


OLD_QUESTIONS = {"first-look.jsonl": dlg.question_id(FIRST_LOOK)}    # answers kept before 1.0 carried no question id

def first_flagged(a):
    """A first-look answer worth a closer look."""
    return (a.get("kiss") is True or a.get("romance") is True or a.get("provocative") is True
            or a.get("nudity") in ("partial", "full") or a.get("couple") not in (None, "none"))


def mark_kiss_lengths(rows, step):
    """Give each kiss picture "kiss_secs": how long the kiss it belongs to goes on (kiss pictures one step apart are
    one kiss; each picture counts for one step). Also: within one kiss, when more pictures see a man and a woman than
    two men or two women, the odd pictures are a misreading of the same two people (a face half hidden in a car):
    they count as man+woman too, and the AI's own answer is kept in "kissers_ai". A same-sex kiss that no man+woman
    picture contradicts is left as it is, even a short one."""
    run = []
    for r in sorted(rows, key=lambda r: r["t"]) + [None]:
        if r is not None and r.get("kiss") is True and (not run or r["t"] - run[-1]["t"] <= step * 1.5):
            run.append(r)
            continue
        mixed = sum(1 for k in run if k.get("kissers") == "man+woman")
        same = sum(1 for k in run if k.get("kissers") in ("man+man", "woman+woman"))
        for k in run:
            k["kiss_secs"] = round(run[-1]["t"] - run[0]["t"] + step, 1)
            if mixed > same and k.get("kissers") != "man+woman":
                k.setdefault("kissers_ai", k.get("kissers"))
                k["kissers"] = "man+woman"
        run = [r] if r is not None and r.get("kiss") is True else []
    return rows


def flag_reasons(a, options=None):
    """Why FamilyCut flags this picture (empty: not flagged). options: familycut.load_flag_options() by default.
    Always: sex scenes and nudity. By choice (Settings): provocative dancing or posing, and kisses - any kiss, or only
    a passionate or long one (mark_kiss_lengths first) - with the same choices for a man and a woman as for two men
    or two women. A kiss where the AI could not tell who kisses is flagged when either couple's choice would flag it."""
    options = fc.load_flag_options() if options is None else options
    why = []
    if a.get("sex_scene") is True:
        why.append("sex scene")
    if a.get("nudity") in ("partial", "full"):
        why.append(f"nudity ({a['nudity']})")
    if a.get("provocative") is True and options.get("provocative"):
        why.append("provocative dancing or posing")
    if a.get("kiss") is True:
        kissers = a.get("kissers")
        couples = ["same"] if kissers in ("man+man", "woman+woman") else ["mixed"] if kissers == "man+woman" \
            else ["mixed", "same"]
        passionate = a.get("kiss_kind") in ("passionate", "sexual")
        long_kiss = (a.get("kiss_secs") or 0) >= LONG_KISS
        who = f" ({kissers})" if kissers in ("man+woman", "man+man", "woman+woman") else " (couple unclear)"
        strong_on = any(options.get("passionate_kiss" if c == "mixed" else "passionate_same") for c in couples)
        if (passionate or long_kiss) and strong_on:
            why.append(("passionate kiss" if passionate else "long kiss") + who)
        elif any(options.get(f"kiss_{c}") for c in couples):
            why.append("kiss" + who)
    return why


# ---------------------------------------------------------------- the AI: download on first use, run while needed

def shared_models():
    """Where llama.cpp and Gemma live: ProfMute's speak-models folder (one copy for both programs), else FamilyCut's."""
    pm = fc.find_profmute()
    return pm / "speak-models" if pm else fc.HERE / "models"


def models(say, stop=None):
    """-> (llama-server.exe, Gemma, its vision part): what is missing is downloaded (first use only), and every file
    is checked before it is used (downloads.py)."""
    def tell(what):
        return lambda done, total: say(f"  Downloading {what}: {done / 1e9:.2f} of {total / 1e9:.2f} GB",
                                       progress=done / total) if total else None

    def stopped():
        if stop is not None and stop.is_set():
            raise Stopped()
    shared = shared_models()
    if not (shared / "llama" / "llama-server.exe").is_file():
        say("Downloading llama.cpp, which runs the AI (first use only)...")
    exe = downloads.llama(shared / "llama", tell("llama.cpp"), stopped)
    gemma = shared / "gemma" / downloads.GEMMA_FILE
    if not gemma.is_file():
        say("Downloading Gemma 4 12B, the AI that looks and reads (7 GB, first use only)...")
    downloads.hugging_face(downloads.GEMMA, downloads.GEMMA_FILE, gemma, tell("Gemma"), stopped)
    mmproj = fc.HERE / "models" / "gemma" / downloads.MMPROJ_FILE
    if not mmproj.is_file():
        say("Downloading Gemma's vision part (175 MB, first use only)...")
    downloads.hugging_face(downloads.GEMMA, downloads.MMPROJ_FILE, mmproj, tell("the vision part"), stopped)
    return exe, gemma, mmproj


class Gemma:
    """Gemma with vision behind llama.cpp's OpenAI-style server, for the time of a `with` block. The server starts
    with the first question, so a scan whose answers are all kept from before never loads the AI."""

    def __init__(self, say, stop=None):
        self.say, self.stop = say, stop
        self.proc = None
        self.lock = threading.Lock()

    def __enter__(self):
        return self

    def start(self):
        with self.lock:
            if self.proc is None:
                self._start()

    def _start(self):
        exe, model, mmproj = models(self.say, self.stop)
        self.say("Starting the AI on the graphics card...")
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.key = secrets.token_urlsafe(32)       # only FamilyCut may ask it: not other programs, not a web page
        self.proc = subprocess.Popen([str(exe), "-m", str(model), "--mmproj", str(mmproj), "-ngl", "99",
                                      "-c", str(4096 * PARALLEL), "-np", str(PARALLEL), "--host", "127.0.0.1",
                                      "--port", str(self.port), "--no-webui", "--jinja", "--log-disable"],
                                     env=dict(os.environ, LLAMA_API_KEY=self.key), stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL, creationflags=fc.NO_WINDOW)
        for _ in range(600):
            if self.stop is not None and self.stop.is_set():
                self.__exit__()
                raise Stopped()
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/health", timeout=2) as r:
                    if json.loads(r.read()).get("status") == "ok":
                        return self
            except Exception:
                if self.proc.poll() is not None:
                    raise RuntimeError("The AI could not be started (llama.cpp stopped). Is another program using "
                                       "the graphics card's memory, like ProfMute?")
                time.sleep(1)
        self.__exit__()
        raise RuntimeError("The AI did not start in time.")

    def __exit__(self, *_):
        if self.proc is None:
            return
        if self.proc.poll() is None:
            self.proc.kill()
        self.proc.wait()

    def ask(self, content, max_tokens, system=None):
        """One question (text, or a list of pictures and text). -> the JSON answer, or {"error": ...}."""
        self.start()
        messages = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": content}]
        body = {"messages": messages, "temperature": 0, "max_tokens": max_tokens,
                "response_format": {"type": "json_object"}, "chat_template_kwargs": {"enable_thinking": False},
                "logit_bias": [["<|channel>", False]]}            # a Gemma 4 quirk ProfMute works around too
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/v1/chat/completions",
                                     data=json.dumps(body).encode(), headers={
                                         "Content-Type": "application/json", "Authorization": f"Bearer {self.key}"})
        try:
            with urllib.request.urlopen(req, timeout=600) as r:
                text = json.loads(r.read())["choices"][0]["message"].get("content") or ""
        except Exception as e:
            return {"error": str(e)[:200]}
        m = re.search(r"\{.*\}", text, re.S)
        try:
            return json.loads(m.group(0)) if m else {"error": text[:200]}
        except json.JSONDecodeError:
            return {"error": text[:200]}

    def look(self, jpgs, text, max_tokens):
        content = [{"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,"
                                                      + base64.b64encode(j.read_bytes()).decode()}} for j in jpgs]
        return self.ask(content + [{"type": "text", "text": text}], max_tokens)


# ---------------------------------------------------------------- the movie

def probe(movie):
    """-> {"duration", "width", "height", "codec", "pix_fmt", "transfer", "hdr": bool, "dolby_vision": bool}."""
    out = subprocess.run([fc.tool("ffprobe"), "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "stream=codec_name,width,height,pix_fmt,color_transfer,color_primaries:"
                          "stream_side_data=side_data_type:format=duration", "-of", "json", str(movie)],
                         capture_output=True, text=True, creationflags=fc.NO_WINDOW)
    j = json.loads(out.stdout or "{}")
    s = (j.get("streams") or [{}])[0]
    transfer = s.get("color_transfer") or ""
    side = " ".join(d.get("side_data_type", "") for d in s.get("side_data_list") or [])
    return {"duration": float((j.get("format") or {}).get("duration") or 0), "width": s.get("width"),
            "height": s.get("height"), "codec": s.get("codec_name"), "pix_fmt": s.get("pix_fmt") or "",
            "transfer": transfer, "primaries": s.get("color_primaries") or "",
            "hdr": transfer in ("smpte2084", "arib-std-b67") or "DOVI" in side.upper() or "Dolby" in side,
            "dolby_vision": "DOVI" in side.upper() or "Dolby" in side}


SUB_LANGS = ("en", "eng", "english")


def find_subtitles(movie):
    """The movie's English subtitle file next to it (Plex's naming: Movie.en.srt, Movie.eng.srt, Movie.srt; forced
    and SDH files last), else None."""
    movie = Path(movie)
    found = []
    for p in movie.parent.glob("*.srt"):
        name = p.name.lower()
        if not name.startswith(movie.stem.lower()):
            continue
        tags = name[len(movie.stem):-4].strip(".").split(".")
        if tags != [""] and not any(t in SUB_LANGS for t in tags):
            continue
        found.append((("forced" in tags) * 2 + ("sdh" in tags or "cc" in tags or "hi" in tags), len(name), p))
    return sorted(found)[0][2] if found else None


def embedded_subtitles(movie, target):
    """The movie's own English text subtitles (subrip, ass, mov_text), saved as an .srt. -> path, or None."""
    out = subprocess.run([fc.tool("ffprobe"), "-v", "error", "-select_streams", "s", "-show_entries",
                          "stream=index,codec_name:stream_tags=language,title:stream_disposition=forced",
                          "-of", "json", str(movie)], capture_output=True, text=True, creationflags=fc.NO_WINDOW)
    best = None
    for s in json.loads(out.stdout or "{}").get("streams") or []:
        lang = ((s.get("tags") or {}).get("language") or "").lower()
        if s.get("codec_name") in ("subrip", "ass", "ssa", "mov_text", "webvtt") and lang in ("eng", "en", ""):
            forced = (s.get("disposition") or {}).get("forced")
            if best is None or (not forced and best[1]):
                best = (s["index"], forced)
    if best is None:
        return None
    r = subprocess.run([fc.tool("ffmpeg"), "-v", "error", "-y", "-i", str(movie), "-map", f"0:{best[0]}", str(target)],
                       capture_output=True, creationflags=fc.NO_WINDOW)
    return target if r.returncode == 0 and target.exists() and target.stat().st_size else None


# ---------------------------------------------------------------- the scan

class Scan:
    """One movie's scan. say(text, progress=None) gets every message; progress is 0..1 within the current step.
    stop: a threading.Event; set it to stop at the next safe point (Stopped is raised; the work so far is kept).
    dialogue_only: the subtitles are read, the pictures are not looked at."""

    def __init__(self, movie, say=None, stop=None, dialogue_only=False):
        self.movie, self.dialogue_only = Path(movie), dialogue_only
        self.say = say or (lambda text, progress=None: print(text, flush=True))
        self.stop = stop or threading.Event()
        self.dir = fc.movie_dir(self.movie)
        self.frames = self.dir / "frames"

    def check_stop(self):
        if self.stop.is_set():
            raise Stopped()

    def run(self):
        t0 = time.time()
        new = not self.dir.exists()
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / fc.SCAN_OF).write_text(str(self.movie.absolute()), encoding="utf-8")
        info = probe(self.movie)
        if not info["duration"]:
            raise RuntimeError(f"{self.movie.name} could not be read as a movie.")
        self.say(f"Scanning {'the dialogue of ' if self.dialogue_only else ''}{self.movie.name} ({fc.stamp(info['duration'])}"
                 + (", HDR" if info["hdr"] else "") + ")")
        srt = find_subtitles(self.movie)
        if srt and fc.load_settings().get("subsync", True):
            self.sync_subtitles(srt)
        srt = srt or embedded_subtitles(self.movie, self.dir / fc.SCANNED_SRT)
        self.srt_bytes = srt.read_bytes() if srt else None     # the file as read: kept with the results
        cues = fc.read_srt(srt) if srt else []
        if self.dialogue_only and not cues:
            if new:                                 # nothing was done: the movie stays "Not scanned"
                shutil.rmtree(self.dir, ignore_errors=True)
            raise RuntimeError("No English subtitles were found, so there is no dialogue to read. Put an accurate .srt "
                               "file next to the movie and scan again. (ProfMute's FamilyCut check can listen to the "
                               "movie instead, but by hearing alone it misses far more.)")
        self.say(f"  Subtitles: {srt.name}" if srt else
                 "  No English subtitles found: only the pictures are checked, not the dialogue. (Put an .srt file "
                 "next to the movie and scan again to check the dialogue too.)")
        if not self.dialogue_only:
            self.take_pictures(info)
        timing = {}
        timer = None
        if cues:                                    # the CPU measures the subtitle timing while the AI looks
            def measure():
                timing.update(fc.subtitle_timing(self.movie, cues, say=lambda *_: None))
            timer = threading.Thread(target=measure, daemon=True)
            timer.start()
        cast = dlg.plex_cast(self.movie, fc.load_plex(), fp, "FamilyCut", self.say) if cues else []
        with Gemma(self.say, self.stop) as gemma:
            closer = [] if self.dialogue_only else self.closer_look(gemma, self.first_look(gemma))
            dialogue = self.read_dialogue(gemma, cues, cast) if cues else {"flags": [], "dropped": []}
        if timer:
            self.say("Measuring the subtitle timing...")
            timer.join()
            self.say(f"  The subtitles are {timing['offset']:+.2f} s off the sound." if timing.get("sure") else
                     "  The subtitle timing could not be measured; they are used as they are.")
        out = self.write_results(info, srt, timing, closer, dialogue, cast)
        self.say(f"Done in {(time.time() - t0) / 60:.0f} min.")
        return out

    # 0. the subtitles in step (SubSync)
    def sync_subtitles(self, srt):
        """SubSync puts the subtitle file in step with this movie (Quick; Thorough, with Whisper on the graphics card,
        when Quick is not sure), so the dialogue flags land on the right moments. SubSync's own setting decides
        whether the original is kept. Its trouble never stops the scan: the subtitles are then used as they are."""
        found = fc.find_subsync()
        if not found:
            return
        self.say("  Putting the subtitles in step with the movie (SubSync)...")
        py, script = found
        self.dir.mkdir(parents=True, exist_ok=True)
        out, log = self.dir / "subsync.json", self.dir / "subsync.log"      # its answer, and all it said
        out.unlink(missing_ok=True)
        try:
            with open(log, "w", encoding="utf-8") as said:
                proc = subprocess.Popen([str(py), "-u", str(script), str(self.movie), "--srt", str(srt), "--method",
                                         "auto", "--keep-as-set", "--json", str(out)], cwd=str(script.parent),
                                        stdout=said, stderr=subprocess.STDOUT, creationflags=fc.NO_WINDOW)
                while proc.poll() is None:
                    if self.stop.wait(0.5):
                        proc.kill()
                        proc.wait()
                        raise Stopped()
        except OSError as e:
            self.say(f"  SubSync could not be started ({e}); the subtitles are used as they are.")
            return
        try:
            r = json.loads(out.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            r = {"error": f"it stopped with code {proc.returncode}; see {log}"}
        if r.get("error"):
            self.say(f"  SubSync could not check them ({r['error']}); they are used as they are.")
        else:
            self.say(f"  SubSync: {r['text']}" + (" The file was put in step." if r.get("written") else ""))

    # 1. pictures
    def take_pictures(self, info):
        done = self.frames / "done.txt"
        if done.exists():
            return
        self.frames.mkdir(parents=True, exist_ok=True)
        for old in self.frames.glob("*.jpg"):
            old.unlink()
        self.say(f"Taking a picture every {STEP:g} seconds...")
        vf = f"fps=1/{STEP:g}"
        if info["hdr"]:                 # HDR looks grey and flat to the AI unless mapped to ordinary colours
            vf += "," + fc.HDR_TO_SDR
        vf += f",scale={FRAME_W}:-2"
        cmd = [fc.tool("ffmpeg"), "-hide_banner", "-nostats", "-v", "error", "-progress", "pipe:1"]
        if fc.gpu_can_encode():         # an NVIDIA card decodes much faster (the pictures come back to the CPU)
            cmd += ["-hwaccel", "cuda"]
        cmd += ["-i", str(self.movie), "-map", "0:v:0", "-an", "-sn", "-vf", vf, "-q:v", "3", "-start_number", "0",
                str(self.frames / "%05d.jpg")]
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                             creationflags=fc.NO_WINDOW)
        last = 0.0
        for line in p.stdout:
            if self.stop.is_set():
                p.kill()
                p.wait()
                raise Stopped()
            if line.startswith("out_time_us=") and time.time() - last > 1:
                try:
                    t = int(line.split("=")[1]) / 1e6
                except ValueError:
                    continue
                self.say(f"  pictures: {fc.stamp(t)} of {fc.stamp(info['duration'])}", progress=t / info["duration"])
                last = time.time()
        err = p.stderr.read()
        if p.wait() != 0:
            if "-hwaccel" in cmd and not list(self.frames.glob("*.jpg")):
                raise RuntimeError("The pictures could not be taken: " + (err.strip().splitlines() or ["?"])[-1])
            if not list(self.frames.glob("*.jpg")):
                raise RuntimeError("The pictures could not be taken: " + (err.strip().splitlines() or ["?"])[-1])
        done.write_text(str(len(list(self.frames.glob("*.jpg")))), encoding="utf-8")

    def answers(self, name, question):
        """The answers kept in <name> to this very question (a changed question is asked again)."""
        p = self.dir / name
        if not p.exists():
            return {}
        q, out = dlg.question_id(question), {}
        for line in p.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
                if "error" not in r and r.get("q", OLD_QUESTIONS.get(name)) == q:
                    out[r["frame"]] = r
            except (json.JSONDecodeError, KeyError):
                pass
        return out

    def ask_all(self, gemma, todo, name, question, what):
        """Ask about each item of todo [(frame name, t, [jpgs])] in parallel, keeping answers in <name> as they come."""
        done = self.answers(name, question)
        todo = [x for x in todo if x[0] not in done]
        if not todo:
            return done
        lock, t0, count = threading.Lock(), time.time(), 0
        total = len(todo)
        with open(self.dir / name, "a", encoding="utf-8") as log:
            def one(item):
                nonlocal count
                if self.stop.is_set():
                    return
                frame, t, jpgs = item
                a = gemma.look(jpgs, question, 160)
                with lock:
                    r = {"frame": frame, "t": t, "q": dlg.question_id(question), **a}
                    if "error" not in a:
                        done[frame] = r
                    log.write(json.dumps(r) + "\n")
                    log.flush()
                    count += 1
                    if count % 10 == 0 or count == total:
                        per = (time.time() - t0) / count
                        self.say(f"  {what}: {count} of {total}, about {per * (total - count) / 60:.0f} min left",
                                 progress=count / total)

            with ThreadPoolExecutor(PARALLEL) as pool:
                list(pool.map(one, todo))
        self.check_stop()
        return done

    # 2. the first look
    def first_look(self, gemma):
        frames = sorted(self.frames.glob("*.jpg"))
        left = len(set(f.name for f in frames) - set(self.answers("first-look.jsonl", FIRST_LOOK)))
        self.say(f"The AI looks at {left} pictures..." if left else "The first look is kept from the last scan.")
        todo = [(f.name, int(f.stem) * STEP, [f]) for f in frames]
        return self.ask_all(gemma, todo, "first-look.jsonl", FIRST_LOOK, "pictures")

    # 3. the closer look
    def closer_look(self, gemma, first):
        cand = sorted((r for r in first.values() if first_flagged(r)), key=lambda r: r["t"])
        left = len(set(r["frame"] for r in cand) - set(self.answers("closer-look.jsonl", CLOSER_QUESTION)))
        self.say(f"A closer look at {left} picture(s), each with the ones around it..." if left else
                 f"The closer look at {len(cand)} picture(s) is kept from the last scan.")
        todo = []
        for r in cand:
            k = int(Path(r["frame"]).stem)
            jpgs = [self.frames / f"{i:05d}.jpg" for i in (k - 1, k, k + 1) if (self.frames / f"{i:05d}.jpg").exists()]
            if jpgs:                      # (a picture removed after an earlier scan cannot be asked about again)
                todo.append((r["frame"], r["t"], jpgs))
        done = self.ask_all(gemma, todo, "closer-look.jsonl", CLOSER_QUESTION, "closer look")
        return mark_kiss_lengths(sorted(done.values(), key=lambda r: r["t"]), STEP)

    # 4. the dialogue
    def read_dialogue(self, gemma, cues, cast):
        keep = self.dir / "dialogue.json"
        text = dlg.question_id("\n".join(c[2] for c in cues))
        if keep.exists():
            kept = json.loads(keep.read_text(encoding="utf-8"))
            # the same subtitles as then (answers kept before 1.0.3 do not say: their flagged lines are compared)
            same = kept.get("lines", text) == text and all(
                f["cue"] < len(cues) and cues[f["cue"]][2] == f["text"] for f in kept.get("flags") or [])
            if kept.get("q") == dlg.DIALOGUE_ID and same:
                for f in kept["flags"]:                  # (SubSync may have moved them since)
                    f["start"], f["end"] = cues[f["cue"]][:2]
                return kept
        if cast:
            cast = dlg.cast_sexes(gemma.ask, cast)
        result = dlg.read_lines(gemma.ask, cues, cast, self.say, self.check_stop, "subtitle lines")
        result["lines"] = text
        keep.write_text(json.dumps(result, indent=1), encoding="utf-8")
        return result

    # 5. the results
    def write_results(self, info, srt, timing, closer, dialogue, cast):
        self.say("Finding the shot changes around each flag...")
        options = fc.load_flag_options()
        out = fc.results_path(self.movie)
        old = fc.load(out) if out.exists() else None
        # the pictures were looked at before and not now: what was found in them then still holds
        seen = old if self.dialogue_only and old and not old.get("dialogue_only") else None
        if seen:
            options = {**options, **{k: v for k, v in (seen.get("flag_options") or {}).items()
                                     if k not in dlg.DIALOGUE_OPTION.values()}}
        hits = [r for r in closer if flag_reasons(r, options)]
        groups, cur = [], []
        for r in hits:
            if cur and r["t"] - cur[-1]["t"] > VISUAL_GAP:
                groups.append(cur)
                cur = []
            cur.append(r)
        if cur:
            groups.append(cur)
        flags = [{"kind": "visual", "start": g[0]["t"], "end": g[-1]["t"],
                  "reasons": sorted({w for r in g for w in flag_reasons(r, options)}),
                  "frames": [{"t": r["t"], "file": r["frame"], "why": flag_reasons(r, options),
                              "note": r.get("note", "")} for r in g]} for g in groups]
        if seen:
            flags = [f for f in seen["flags"] if f["kind"] == "visual" and not f.get("own")]
        for f in dialogue["flags"]:
            why = {k: v for k, v in f["why"].items() if options.get(dlg.DIALOGUE_OPTION.get(k, ""), True)}
            if why:
                flags.append({"kind": "dialogue", "start": fc.movie_time(f["start"], timing),
                              "end": fc.movie_time(f["end"], timing), "cue": f["cue"], "text": f["text"],
                              "reasons": [f"{k}: {v}" for k, v in why.items()]})
        flags.sort(key=lambda f: f["start"])
        for n, f in enumerate(flags, 1):
            self.check_stop()
            if "shots" in f:                        # (a scene kept from an earlier scan)
                continue
            f["id"] = fc.flag_id(f)
            f["shots"] = fc.shot_changes(self.movie, f["start"] - fc.SHOT_REACH, f["end"] + fc.SHOT_REACH)
            f["cut"] = fc.suggest_cut(f, STEP)
            self.say(f"  {n} of {len(flags)}: {f['kind']} {fc.stamp(f['start'])}  "
                 f"{', '.join(fc.reason_text(r) for r in f['reasons'])}",
                     progress=n / len(flags))
        # (absolute, not resolve: resolve turns a mapped drive like Z:\ into \\server\share, and the Plex libraries
        # in the settings would no longer contain the movie)
        data = {"movie": str(self.movie.absolute()), "srt": str(srt.absolute()) if srt else None,
                "frames_dir": str(self.frames), "frame_step": STEP, "duration": info["duration"],
                "video": info, "srt_timing": timing or None, "flag_options": options, "cast": dialogue.get("cast") or cast,
                "dialogue_dropped": dialogue.get("dropped") or [], "scanned": time.strftime("%Y-%m-%d %H:%M"),
                "flags": flags, "decisions": {}}
        if self.dialogue_only and not seen:
            data["dialogue_only"] = True
        if old:
            keep_decisions(old, data, self.say)
        own = self.dir / fc.SCANNED_SRT                 # the flags point at the lines of this copy (fc.scanned_srt)
        if srt and self.srt_bytes is not None and srt.absolute() != own.absolute():
            own.write_bytes(self.srt_bytes)
        fc.save(out, data)
        if self.dialogue_only:          # the review screen's pictures around each line (nothing is deleted: a scan
            self.line_pictures(flags, info)      # of the pictures stopped partway still needs the ones it has)
        else:
            self.prune_frames(flags)
        self.say(f"{len(flags)} flag(s) to review.")
        return out

    def line_pictures(self, flags, info):
        lines = [f for f in flags if f["kind"] == "dialogue"]
        for n, f in enumerate(lines, 1):
            self.check_stop()
            self.say(f"  pictures to show with the lines: {n} of {len(lines)}", progress=n / len(lines))
            fc.grab_frames(self.movie, self.frames, STEP, f["cut"][0] - LINE_PICTURES, f["cut"][1] + LINE_PICTURES,
                           info["hdr"])

    def prune_frames(self, flags):
        """Keep only the pictures near a flag (the review screen's thumbnails); the rest are not needed again."""
        near = [(f["start"] - KEEP_FRAMES, f["end"] + KEEP_FRAMES) for f in flags]
        for p in self.frames.glob("*.jpg"):
            t = int(p.stem) * STEP
            if not any(a <= t <= b for a, b in near):
                p.unlink()


def keep_decisions(old, data, say):
    """A movie scanned again keeps the choices already made: a scene by its start, a line by its number. The flags you
    added yourself are kept as they are, with their choices."""
    key = lambda f: ("dialogue", f.get("cue"), f.get("text")) if f["kind"] == "dialogue" else ("visual", round(f["start"], 1))
    mine = [f for f in old.get("flags", []) if f.get("own")]
    for f in mine:
        data["flags"].append(f)
        if old["decisions"].get(str(f["id"])):
            data["decisions"][f["id"]] = old["decisions"][str(f["id"])]
    data["flags"].sort(key=lambda f: f["start"])
    if mine:
        say(f"  Kept {len(mine)} flag(s) of your own.")
    before = {key(f): old["decisions"][str(f["id"])] for f in old.get("flags", [])
              if old["decisions"].get(str(f["id"])) and not f.get("own")}
    kept = 0
    for f in data["flags"]:
        if f.get("own"):
            continue
        d = before.get(key(f))
        if d is not None:
            data["decisions"][f["id"]] = d
            kept += 1
    for k in ("language", "made"):
        if k in old:
            data[k] = old[k]
    if kept:
        say(f"  Kept {kept} earlier choice(s).")
    now = {key(f) for f in data["flags"]}
    lost = [f for f in old.get("flags", []) if old["decisions"].get(str(f["id"])) and key(f) not in now
            and not f.get("own")]
    for f in lost:
        say(f"  Not kept: your choice for the {f['kind']} flag at {fc.stamp(f['start'])} (that scene changed or is "
            f"no longer flagged): review it again.")


def main():
    args = sys.argv[1:]
    gui = "--gui" in args                     # for the start screen: progress as "@0.42|what it is doing"
    dialogue_only = "--dialogue-only" in args
    movies = [Path(a) for a in args if a not in ("--gui", "--dialogue-only")]
    if not movies:
        sys.exit(__doc__)

    def say(text, progress=None):
        print(f"@{progress:.3f}|{text}" if gui and progress is not None else text, flush=True)
    failed = 0
    for m in movies:
        try:
            print(Scan(m, say, dialogue_only=dialogue_only).run(), flush=True)
        except (RuntimeError, OSError) as e:
            print(f"{m.name}: {e}", flush=True)
            failed += 1
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
