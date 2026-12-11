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
Command line:  uv run python familycut_scan.py "<movie file>" [more movies...]
"""
import base64
import hashlib
import json
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import familycut as fc
import familycut_plex as fp

STEP = 3.0                  # seconds between pictures
FRAME_W = fc.FRAME_W        # picture width (the AI and the review screen's thumbnails)
VISUAL_GAP = 10.0           # flagged pictures closer than this are one scene
PARALLEL = 2                # questions in flight; llama.cpp batches them on the graphics card
CHUNK, OVERLAP = 40, 6      # subtitle lines per question, and how many repeat from the previous chunk
KEEP_FRAMES = 90.0          # after the scan, pictures this far from a flag are deleted (seconds)
LONG_KISS = 12.0            # seconds: a kiss this long counts as passionate, whoever kisses (most: 3-8 s)

# the AI: the same llama.cpp build and Gemma file ProfMute uses for its clean words, so one download serves both
LLAMA_BUILD = "b11312"
LLAMA_URLS = [f"https://github.com/ggml-org/llama.cpp/releases/download/{LLAMA_BUILD}/llama-{LLAMA_BUILD}-bin-win-cuda-12.4-x64.zip",
              f"https://github.com/ggml-org/llama.cpp/releases/download/{LLAMA_BUILD}/cudart-llama-bin-win-cuda-12.4-x64.zip"]
GEMMA_REPO = "google/gemma-4-12B-it-qat-q4_0-gguf"
GEMMA_FILE = "gemma-4-12b-it-qat-q4_0.gguf"                 # 7 GB
MMPROJ_FILE = "mmproj-gemma-4-12b-it-qat-q4_0.gguf"         # 175 MB: lets Gemma see pictures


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


def question_id(question):
    """Kept answers carry the question they answer, so a better question is asked again on the next scan."""
    return hashlib.sha1(question.encode("utf-8")).hexdigest()[:8]


OLD_QUESTIONS = {"first-look.jsonl": question_id(FIRST_LOOK)}    # answers kept before 1.0 carried no question id

SAME_SEX = ("a same-sex couple: a man talking about his own husband or boyfriend, a woman about her own wife or "
            "girlfriend, or anyone talking about two men or two women as a couple (e.g. 'his husband', 'her "
            "girlfriend'). A woman's boyfriend or husband, or a man's girlfriend or wife, is NOT same-sex. Work out "
            "who is speaking and who is being talked to from the speaker names, the cast list and the surrounding "
            "lines; if the couple could be a man and a woman, do not flag it")
ORIENTATION = ("talk about being gay, lesbian, bisexual or homosexual: someone saying that they or another person is "
            "gay, lesbian or bisexual or attracted to their own sex (e.g. 'you're gay', 'I think I'm bisexual', 'he "
            "likes men'), coming out, gay rights or pride, or a slur for gay people. 'Gay' meaning happy or bright "
            "is NOT this")
SEXUAL_TALK = ("sexual talk, whoever it is about (a man and a woman, two men or two women): a line that describes sex "
               "or sexual acts; says or hints that people have sex, had sex or want to, in plain words, slang or a polite "
               "phrase (e.g. 'I slept with her', 'screwing her', 'banging', 'hooked up', 'got laid', 'a good shag', 'in "
               "bed with', 'he fucked me', 'spent the night together'); talks about sexual body parts in a sexual way, "
               "sexual desire or arousal ('horny'), virginity, strippers, private dances or prostitution; asks for, "
               "offers or boasts about sex; or makes a sexual joke or innuendo. Love, dating, marriage and kissing are "
               "NOT this, and neither is swearing that is not about sex ('fuck off', 'screw this up', 'what the hell')")
# the dialogue categories: all are always looked for, and the user's choices (familycut.FLAG_OPTIONS) decide which
# are flagged. The short names are the AI's and the results files' (the user sees familycut.REASON_WORDS instead).
DIALOGUE_KINDS = {"same-sex": SAME_SEX, "gay talk": ORIENTATION, "sexual talk": SEXUAL_TALK}
DIALOGUE_OPTION = {"same-sex": "orientation_talk", "gay talk": "orientation_talk", "sexual talk": "sexual_talk"}


def dialogue_prompt(cast):
    who = ""
    if cast:
        who = ("The characters (name - sex). Use this to work out whether a couple is a man and a woman or two people "
               "of the same sex; subtitles sometimes start with the speaker's name in capitals (e.g. SERSI:):\n"
               + "\n".join(f"- {c}" for c in cast) + "\n")
    return ("You help a parent review a movie before their children watch it. You get numbered subtitle lines. "
            "Point out every line that belongs to one of these categories:\n"
            + "".join(f"- {k}: {v}\n" for k, v in DIALOGUE_KINDS.items()) + who +
            "Nothing outside these categories is flagged. Only flag what the lines themselves show; do not invent. "
            "Sound descriptions in brackets or parentheses count too.\n"
            'Answer with JSON only: {"flags": [{"line": <number>, "category": "same-sex", "gay talk" or "sexual talk", '
            '"reason": "<a few words>"}]}. If nothing fits, answer {"flags": []}.')


DIALOGUE_ID = question_id(dialogue_prompt([]) + " checks 5")     # kept in dialogue.json: changed categories are read again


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


def fetch(url, target, what, say, stop=None):
    """Download url to target (resumes a broken download), saying how far it is."""
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + ".part")
    have = part.stat().st_size if part.exists() else 0
    req = urllib.request.Request(url, headers={"User-Agent": "FamilyCut", **({"Range": f"bytes={have}-"} if have else {})})
    with urllib.request.urlopen(req, timeout=60) as r:
        if have and r.status != 206:              # the server would not resume: start again
            have = 0
        total = have + int(r.headers.get("Content-Length") or 0)
        last = 0.0
        with open(part, "ab" if have else "wb") as f:
            while True:
                if stop is not None and stop.is_set():
                    raise Stopped()
                block = r.read(1 << 20)
                if not block:
                    break
                f.write(block)
                have += len(block)
                if time.time() - last > 2 and total:
                    say(f"  Downloading {what}: {have / 1e9:.2f} of {total / 1e9:.2f} GB", progress=have / total)
                    last = time.time()
    part.replace(target)


def models(say, stop=None):
    """-> (llama-server.exe, Gemma, its vision part), downloading what is missing (first use only)."""
    shared = shared_models()
    exe = shared / "llama" / "llama-server.exe"
    if not exe.is_file():
        say("Downloading llama.cpp, which runs the AI (first use only)...")
        for url in LLAMA_URLS:
            z = shared / "llama" / url.rsplit("/", 1)[1]
            fetch(url, z, "llama.cpp", say, stop)
            with zipfile.ZipFile(z) as f:
                f.extractall(shared / "llama")
            z.unlink()
    gemma = shared / "gemma" / GEMMA_FILE
    if not gemma.is_file():
        say("Downloading Gemma 4 12B, the AI that looks and reads (7 GB, first use only)...")
        fetch(f"https://huggingface.co/{GEMMA_REPO}/resolve/main/{GEMMA_FILE}", gemma, "Gemma", say, stop)
    mmproj = fc.HERE / "models" / "gemma" / MMPROJ_FILE
    if not mmproj.is_file():
        say("Downloading Gemma's vision part (175 MB, first use only)...")
        fetch(f"https://huggingface.co/{GEMMA_REPO}/resolve/main/{MMPROJ_FILE}", mmproj, "the vision part", say, stop)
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
        self.proc = subprocess.Popen([str(exe), "-m", str(model), "--mmproj", str(mmproj), "-ngl", "99",
                                      "-c", str(4096 * PARALLEL), "-np", str(PARALLEL), "--port", str(self.port),
                                      "--jinja", "--log-disable"], stdout=subprocess.DEVNULL,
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
                                     data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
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


def plex_cast(movie, say):
    """The movie's characters from Plex: ["Character (played by Actor)"], or [] without a Plex server or a match."""
    plex = fc.load_plex()
    if not plex:
        return []
    try:
        found = fp.find_section(Path(movie).parent, fp.sections(plex["url"], plex["token"], "FamilyCut"))
        if not found:
            return []
        section, folder = found
        m = re.match(r"(.+?)\s*\((\d{4})\)", Path(movie).parent.name)
        title = m.group(1) if m else Path(movie).stem
        import xml.etree.ElementTree as ET
        root = ET.fromstring(fp._get(plex["url"], plex["token"], f"/library/sections/{section['key']}/all",
                                     {"title": title}, "FamilyCut"))
        item = None
        for v in root.iter("Video"):
            files = [p.get("file") or "" for p in v.iter("Part")]
            if any(f.replace("\\", "/").rsplit("/", 1)[0].casefold() == folder.replace("\\", "/").casefold()
                   for f in files):
                item = v
                break
        if item is None:
            return []
        meta = ET.fromstring(fp._get(plex["url"], plex["token"], f"/library/metadata/{item.get('ratingKey')}",
                                     None, "FamilyCut"))
        cast = [f"{r.get('role')} (played by {r.get('tag')})" for r in meta.iter("Role") if r.get("role")]
        say(f"  Plex knows {len(cast)} character(s) in this movie.")
        return cast[:40]
    except Exception as e:
        say(f"  The cast could not be read from Plex ({str(e)[:120]}); the dialogue is read without it.")
        return []


# ---------------------------------------------------------------- the scan

class Scan:
    """One movie's scan. say(text, progress=None) gets every message; progress is 0..1 within the current step.
    stop: a threading.Event; set it to stop at the next safe point (Stopped is raised; the work so far is kept)."""

    def __init__(self, movie, say=None, stop=None):
        self.movie = Path(movie)
        self.say = say or (lambda text, progress=None: print(text, flush=True))
        self.stop = stop or threading.Event()
        self.dir = fc.movie_dir(self.movie)
        self.frames = self.dir / "frames"

    def check_stop(self):
        if self.stop.is_set():
            raise Stopped()

    def run(self):
        t0 = time.time()
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / fc.SCAN_OF).write_text(str(self.movie.absolute()), encoding="utf-8")
        info = probe(self.movie)
        if not info["duration"]:
            raise RuntimeError(f"{self.movie.name} could not be read as a movie.")
        self.say(f"Scanning {self.movie.name} ({fc.stamp(info['duration'])}"
                 + (", HDR" if info["hdr"] else "") + ")")
        srt = find_subtitles(self.movie)
        if srt and fc.load_settings().get("subsync", True):
            self.sync_subtitles(srt)
        srt = srt or embedded_subtitles(self.movie, self.dir / fc.SCANNED_SRT)
        self.srt_bytes = srt.read_bytes() if srt else None     # the file as read: kept with the results
        self.say(f"  Subtitles: {srt.name}" if srt else
                 "  No English subtitles found: only the pictures are checked, not the dialogue. (Put an .srt file "
                 "next to the movie and scan again to check the dialogue too.)")
        self.take_pictures(info)
        timing = {}
        cues = fc.read_srt(srt) if srt else []
        timer = None
        if cues:                                    # the CPU measures the subtitle timing while the AI looks
            def measure():
                timing.update(fc.subtitle_timing(self.movie, cues, say=lambda *_: None))
            timer = threading.Thread(target=measure, daemon=True)
            timer.start()
        cast = plex_cast(self.movie, self.say) if cues else []
        with Gemma(self.say, self.stop) as gemma:
            first = self.first_look(gemma)
            closer = self.closer_look(gemma, first)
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
        q, out = question_id(question), {}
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
                    r = {"frame": frame, "t": t, "q": question_id(question), **a}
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
        if keep.exists():
            kept = json.loads(keep.read_text(encoding="utf-8"))
            if kept.get("q") == DIALOGUE_ID:
                return kept
        if cast:
            cast = self.cast_sexes(gemma, cast)
        system = dialogue_prompt(cast)
        self.say(f"The AI reads the {len(cues)} subtitle lines...")
        flags = {}
        starts = list(range(0, max(1, len(cues) - OVERLAP), CHUNK - OVERLAP))
        for n, s in enumerate(starts, 1):
            self.check_stop()
            part = cues[s:s + CHUNK]
            user = "\n".join(f"{s + i + 1}. [{fc.stamp(c[0])}] {c[2]}" for i, c in enumerate(part))
            for f in gemma.ask(user, 2000, system).get("flags") or []:
                try:
                    idx = int(f.get("line")) - 1
                except (TypeError, ValueError, AttributeError):
                    continue
                kind = str(f.get("category", "")).strip().lower()
                if s <= idx < s + len(part) and kind in DIALOGUE_KINDS:
                    flags.setdefault(idx, (kind, str(f.get("reason", "")).strip()))
            self.say(f"  dialogue: {n} of {len(starts)} parts, {len(flags)} line(s) so far", progress=n / len(starts))
        dropped, kept = [], {}
        for idx in sorted(flags):
            self.check_stop()
            kind = flags[idx][0]
            check = {"same-sex": self.check_same_sex, "gay talk": self.check_orientation,
                     "sexual talk": self.check_sexual_talk}[kind]
            ok, why = check(gemma, cues, idx, cast)
            if not ok and kind == "same-sex" and why.endswith("unclear"):    # maybe still about sexual orientation
                ok2, why2 = self.check_orientation(gemma, cues, idx, cast)
                if ok2:
                    ok, why, kind = ok2, why2, "gay talk"
            if ok:
                kept[idx] = (kind, why)
            else:
                dropped.append(f"{fc.stamp(cues[idx][0])}  {cues[idx][2]}  ({why})")
        result = {"q": DIALOGUE_ID, "cast": cast, "dropped": dropped,
                  "flags": [{"cue": i, "start": cues[i][0], "end": cues[i][1], "text": cues[i][2],
                             "why": {kept[i][0]: kept[i][1]}} for i in sorted(kept)]}
        keep.write_text(json.dumps(result, indent=1), encoding="utf-8")
        self.say(f"  {len(kept)} line(s) flagged" + (f"; {len(dropped)} more dropped by the double-check" if dropped
                                                      else ""))
        return result

    def cast_sexes(self, gemma, cast):
        """["Character (played by Actor)"] -> ["Character - man/woman/boy/girl"] (Gemma knows most actors)."""
        a = gemma.ask("For each movie character below, say whether the character is a man, woman, boy or girl, "
                      "using what you know about the actor and the name. Answer with JSON only: "
                      '{"cast": [{"character": "<name>", "sex": "man|woman|boy|girl|unknown"}]}\n'
                      + "\n".join(cast), 1500)
        out = [f"{c.get('character')} - {c.get('sex')}" for c in a.get("cast") or []
               if isinstance(c, dict) and c.get("character") and c.get("sex") in ("man", "woman", "boy", "girl")]
        return out or cast

    def check_same_sex(self, gemma, cues, idx, cast):
        """Second look at a same-sex line: name the person and the partner and each one's sex, from 15 lines either
        side. -> (keep, explanation)."""
        lo, hi = max(0, idx - 15), min(len(cues), idx + 16)
        lines = "\n".join(f"{'>>' if i == idx else '  '} [{fc.stamp(cues[i][0])}] {cues[i][2]}" for i in range(lo, hi))
        system = ("You check one movie subtitle line, marked >>, that may mention a same-sex couple. "
                  + ("The characters (name - sex):\n" + "\n".join(f"- {c}" for c in cast) + "\n" if cast else "")
                  + "Work it out step by step from the speaker names, the cast list and the lines around it: who speaks "
                    "the marked line, who they are talking to, and which two people form the couple being mentioned "
                    "(e.g. 'your ex-boyfriend' = the person spoken to and their ex-boyfriend). Answer with JSON only: "
                    '{"speaker": "<name or unknown>", "listener": "<name or unknown>", "person": "<name or '
                    'description>", "person_sex": "man|woman|unclear", "partner": "<name or description>", '
                    '"partner_sex": "man|woman|unclear"}')
        a = gemma.ask(lines, 300, system)
        ps, qs = a.get("person_sex"), a.get("partner_sex")
        why = f"{a.get('person', '?')} ({ps}) + {a.get('partner', '?')} ({qs})"
        if ps in ("man", "woman") and qs in ("man", "woman"):
            return ps == qs, why
        return False, why + ", unclear"

    def check_orientation(self, gemma, cues, idx, cast):
        """Second look at a line that may be about sexual orientation: is it really, from 10 lines either side?
        -> (keep, explanation)."""
        lo, hi = max(0, idx - 10), min(len(cues), idx + 11)
        lines = "\n".join(f"{'>>' if i == idx else '  '} [{fc.stamp(cues[i][0])}] {cues[i][2]}" for i in range(lo, hi))
        system = ("You check one movie subtitle line, marked >>, for a parent. Does the marked line itself talk about "
                  "being gay, lesbian, bisexual or homosexual - someone saying they or another person is, or is "
                  "attracted to their own sex, coming out, gay rights or pride, or a slur for gay people? 'Gay' "
                  "meaning happy or bright does not count, nor does a man and a woman as a couple (her boyfriend, his "
                  "wife), nor a line that only follows such talk "
                  "without saying it. Answer with JSON only: {\"gay_talk\": true/false, \"about\": \"<who or "
                  "what, a few words>\"}")
        a = gemma.ask(lines, 200, system)
        return a.get("gay_talk") is True, f"about {a.get('about') or '?'}"

    def check_sexual_talk(self, gemma, cues, idx, cast):
        """Second look at a line that may be sexual talk, from 10 lines either side. It only drops a line whose words
        clearly mean something else ("screw this up", "a bang-up job"): a parent would rather see one flag too many
        than miss one. -> (keep, explanation)."""
        lo, hi = max(0, idx - 10), min(len(cues), idx + 11)
        lines = "\n".join(f"{'>>' if i == idx else '  '} [{fc.stamp(cues[i][0])}] {cues[i][2]}" for i in range(lo, hi))
        system = ("You check one movie subtitle line, marked >>, for a parent who wants to know about any talk of sex. "
                  "Could the marked line be about sex, whoever it is about? It is when it describes sex or sexual acts; "
                  "says or hints that people have sex, had sex or want to, in plain words, slang or a polite phrase "
                  "('slept with her', 'screwing her', 'hooked up', 'got laid', 'shag', 'in bed with'); talks about "
                  "sexual body parts in a sexual way, desire or arousal, virginity, strippers, private dances or "
                  "prostitution; asks for, offers or boasts about sex; or is a sexual joke or innuendo, including a "
                  "line that carries on such an exchange from the lines around it. When in doubt, it is. It is not "
                  "only when the words clearly mean something else: swearing that is not about sex ('fuck off', "
                  "'screw this up'), 'bang' or 'laid' in another sense ('a bang-up job', 'laid waste'), 'sleep' meaning "
                  "rest, or love, dating, marriage or a kiss without sex. Answer with JSON only: "
                  "{\"sexual\": true/false, \"about\": \"<who or what, a few words>\"}")
        a = gemma.ask(lines, 200, system)
        return a.get("sexual") is True, f"about {a.get('about') or '?'}"

    # 5. the results
    def write_results(self, info, srt, timing, closer, dialogue, cast):
        self.say("Finding the shot changes around each flag...")
        options = fc.load_flag_options()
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
        for f in dialogue["flags"]:
            why = {k: v for k, v in f["why"].items() if options.get(DIALOGUE_OPTION.get(k, ""), True)}
            if why:
                flags.append({"kind": "dialogue", "start": fc.movie_time(f["start"], timing),
                              "end": fc.movie_time(f["end"], timing), "cue": f["cue"], "text": f["text"],
                              "reasons": [f"{k}: {v}" for k, v in why.items()]})
        flags.sort(key=lambda f: f["start"])
        for n, f in enumerate(flags, 1):
            self.check_stop()
            f["id"] = fc.flag_id(f)
            f["shots"] = fc.shot_changes(self.movie, f["start"] - fc.SHOT_REACH, f["end"] + fc.SHOT_REACH)
            f["cut"] = fc.suggest_cut(f, STEP)
            self.say(f"  {n} of {len(flags)}: {f['kind']} {fc.stamp(f['start'])}  "
                 f"{', '.join(fc.reason_text(r) for r in f['reasons'])}",
                     progress=n / len(flags))
        out = fc.results_path(self.movie)
        # (absolute, not resolve: resolve turns a mapped drive like Z:\ into \\server\share, and the Plex libraries
        # in the settings would no longer contain the movie)
        data = {"movie": str(self.movie.absolute()), "srt": str(srt.absolute()) if srt else None,
                "frames_dir": str(self.frames), "frame_step": STEP, "duration": info["duration"],
                "video": info, "srt_timing": timing or None, "flag_options": options, "cast": dialogue.get("cast") or cast,
                "dialogue_dropped": dialogue.get("dropped") or [], "scanned": time.strftime("%Y-%m-%d %H:%M"),
                "flags": flags, "decisions": {}}
        if out.exists():
            keep_decisions(fc.load(out), data, self.say)
        own = self.dir / fc.SCANNED_SRT                 # the flags point at the lines of this copy (fc.scanned_srt)
        if srt and self.srt_bytes is not None and srt.absolute() != own.absolute():
            own.write_bytes(self.srt_bytes)
        fc.save(out, data)
        self.prune_frames(flags)
        self.say(f"{len(flags)} flag(s) to review.")
        return out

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
    key = lambda f: ("dialogue", f.get("cue")) if f["kind"] == "dialogue" else ("visual", round(f["start"], 1))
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
    movies = [Path(a) for a in args if a != "--gui"]
    if not movies:
        sys.exit(__doc__)

    def say(text, progress=None):
        print(f"@{progress:.3f}|{text}" if gui and progress is not None else text, flush=True)
    failed = 0
    for m in movies:
        try:
            print(Scan(m, say).run(), flush=True)
        except (RuntimeError, OSError) as e:
            print(f"{m.name}: {e}", flush=True)
            failed += 1
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
