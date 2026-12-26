"""familycut_cut - make the FamilyCut Edition of a movie from the choices in its results file.

    uv run python familycut_cut.py "C:\\path\\movie.familycut.json" [--part START END] [--encoder cpu|gpu] [--force]

What it writes (the original is never changed), in the movie's folder in the movie editions library set with "Plex
Settings..." in the review screen (an episode: "<show> {edition-FamilyCut}\\Season N\\" in the TV editions library),
or next to the movie when no editions library is set:
  <name> {edition-FamilyCut}.mkv     the movie with the chosen scenes cut. Plex shows it as an edition of the same
                                     movie ("FamilyCut"), with its own watch progress.
  <name> {edition-FamilyCut}.en.srt  the subtitles on the cut movie's time (and on the sound: subtitles that were
                                     off are put right first, see familycut.subtitle_timing), lines inside a cut gone.
How:
  - Each cut starts and ends exactly on a frame (the nearest frame at or after the time chosen), so picture and
    sound stay together however many cuts there are.
  - The picture cuts straight across; the sound fades out before each cut and back in after it, linearly, over the
    fade chosen for that cut.
  - The picture is encoded again, as H.264, on the CPU or the graphics card as chosen in Settings (VIDEO): the
    CPU (x264 "slow", quality 21) looks the same as the original and comes out about the same size; the graphics
    card (NVIDIA only) is about twice as fast for the same picture but the file about twice as big. The sound is decoded once, cut and faded here, and encoded again as AAC at the
    original's bitrate.
  - --part START END makes only that stretch of the movie (seconds), for a quick check of the cuts in it.
  - The language: when it was checked in ProfMute ("Clean the language (ProfMute)..." in the review screen, see
    familycut_language), ProfMute first writes the movie's cleaned sound, lossless, with every word you settled
    there (FamilyCut's own word swaps included); the scenes are cut from that sound, and the subtitles come from
    ProfMute's clean subtitles. Not checked: the movie's own sound and subtitles.
"""
import argparse
import json
import math
import os
import shutil
import subprocess
import sys
import threading
import time
from fractions import Fraction
from pathlib import Path

import numpy as np

import familycut as fc
import familycut_language as fl
import familycut_plex as fp

EDITION = "FamilyCut"
CRF, PRESET = 21, "slow"     # 21: about the size of the original, looks the same (tested)
# The picture encoder for each choice (familycut.ENCODERS). Tested on a minute of Eternals at the same picture
# quality (SSIM 0.996): the CPU (x264 slow CRF 21) ~19 min for the movie at 102% of the original's size; the GPU
# (NVENC H.264 p4, quality 24) ~8 min at 187%. H.264 either way, so every TV and Plex app plays it directly.
VIDEO = {
    "cpu": ["-c:v", "libx264", "-preset", PRESET, "-crf", str(CRF)],
    "gpu": ["-c:v", "h264_nvenc", "-preset", "p4", "-tune", "hq", "-rc", "vbr", "-cq", "24", "-b:v", "0",
            "-spatial-aq", "1", "-temporal-aq", "1", "-rc-lookahead", "32", "-bf", "3", "-b_ref_mode", "middle"],
}
SIZE = {"cpu": 1.1, "gpu": 2.0}   # about how big the edition comes out next to the original
# An HDR movie (PQ or HLG) stays HDR: HEVC 10-bit with its colour information and HDR10 brightness data (H.264 has
# no HDR). The CPU is slow at this (a 4K movie can take many hours), the graphics card fast. A 10-bit movie that is
# not HDR is made as ordinary 8-bit H.264, like any other.
HDR_VIDEO = {
    "cpu": ["-c:v", "libx265", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p10le",
            "-x265-params", "hdr10-opt=1:repeat-headers=1:log-level=error"],
    "gpu": ["-c:v", "hevc_nvenc", "-preset", "p5", "-tune", "hq", "-rc", "vbr", "-cq", "22", "-b:v", "0",
            "-profile:v", "main10", "-pix_fmt", "p010le", "-spatial-aq", "1", "-rc-lookahead", "32", "-bf", "3"],
}
HDR_SIZE = {"cpu": 0.8, "gpu": 1.4}


def dolby_vision(video):
    """-> (profile, base-layer compatibility id) of a Dolby Vision stream, or (None, None)."""
    for d in video.get("side_data_list") or []:
        kind = (d.get("side_data_type") or "").lower()
        if "dovi" in kind or "dolby" in kind:
            return int(d.get("dv_profile") or 0), int(d.get("dv_bl_signal_compatibility_id") or 0)
    return None, None


def hdr_kind(video):
    """"pq", "hlg" or None. Dolby Vision 8.1 / 8.4 carries an HDR10 / HLG picture even when the stream's own colour
    tags are missing or wrong."""
    trc = video.get("color_transfer")
    if trc == "smpte2084":
        return "pq"
    if trc == "arib-std-b67":
        return "hlg"
    profile, compat = dolby_vision(video)
    if profile in (7, 8) and compat in (1, 6):
        return "pq"
    if profile == 8 and compat == 4:
        return "hlg"
    return None


CHUNK = 48000                    # sound samples handled at a time (per channel)


def out_path(movie, part=None):
    """Where the FamilyCut Edition goes: "<name> {edition-FamilyCut}.mkv" in the movie editions library (an episode: in
    "<show> {edition-FamilyCut}\\Season N\\" in the TV editions library), else next to the movie; see
    familycut.family_copy_path. A test part (--part) always stays next to the movie, out of the Plex library."""
    movie = Path(movie)
    if part:
        return movie.with_name(f"{fc.with_edition(movie.stem)}.part-{int(part[0])}-{int(part[1])}.mkv")
    return fc.family_copy_path(movie, fc.load_libraries())


def probe(movie):
    """-> (video stream, audio stream, duration) as ffprobe reports them."""
    r = subprocess.run([fc.tool("ffprobe"), "-v", "error", "-show_streams", "-show_format", "-of", "json", str(movie)],
                       capture_output=True, text=True, creationflags=fc.NO_WINDOW)
    info = json.loads(r.stdout)
    video = next(s for s in info["streams"] if s["codec_type"] == "video" and not s.get("disposition", {}).get("attached_pic"))
    audio = next(s for s in info["streams"] if s["codec_type"] == "audio")
    return video, audio, float(info["format"]["duration"])


class Frames:
    """The movie's frame times: frame k is shown at first + k / rate."""

    def __init__(self, video):
        self.rate = Fraction(video["r_frame_rate"])
        self.first = float(video.get("start_time") or 0.0)

    def at_or_after(self, t):
        k = math.ceil((t - self.first) * self.rate - 1e-6)
        return self.first + float(max(0, k) / self.rate)

    @property
    def half(self):
        return float(1 / self.rate) / 2


def plan_cuts(data, frames, start, end):
    """The cuts to make, in order, on frames: [{"a", "b", "out", "in"}] (out/in = the sound fade before/after, s).
    Cuts that touch or overlap are one; fades are shortened where the movie between two cuts is too short for both."""
    cuts = []
    for f in data["flags"]:
        d = data["decisions"].get(str(f["id"])) or {}
        if d.get("action") != "cut":
            continue
        a, b = (frames.at_or_after(t) for t in d.get("cut") or f["cut"])
        a, b = max(a, start), min(b, end)
        if b - a > 0.01:
            cuts.append({"a": a, "b": b, "out": fc.fade_of(d), "in": fc.fade_of(d)})
    cuts.sort(key=lambda c: c["a"])
    merged = []
    for c in cuts:
        if merged and c["a"] <= merged[-1]["b"] + 1e-6:
            m = merged[-1]
            if c["b"] > m["b"]:
                m["b"], m["in"] = c["b"], c["in"]
        else:
            merged.append(c)
    kept_from = start                                             # fades fit inside the stretch kept between cuts
    for i, c in enumerate(merged):
        room = c["a"] - kept_from
        prev_in = merged[i - 1]["in"] if i else 0.0
        if prev_in + c["out"] > room:
            scale = room / (prev_in + c["out"]) if prev_in + c["out"] > 0 else 0
            if i:
                merged[i - 1]["in"] = prev_in * scale
            c["out"] *= scale
        kept_from = c["b"]
    if merged and merged[-1]["in"] > end - merged[-1]["b"]:
        merged[-1]["in"] = max(0.0, end - merged[-1]["b"])
    return merged


def new_time(t, cuts, start):
    """Where time t of the movie is in the cut copy (a time inside a cut: where the cut is)."""
    return t - start - sum(min(max(t - c["a"], 0.0), c["b"] - c["a"]) for c in cuts)


KEEP_PART = 0.35              # a subtitle line partly inside a cut stays when at least this much of it is left


def overlap(a, b, c, d):
    return max(0.0, min(b, d) - max(a, c))


def cut_for_lines(data):
    """The dialogue flags whose scene is cut: [(line start, line end, cut start, cut end)]."""
    out = []
    for f in data["flags"]:
        d = data["decisions"].get(str(f["id"])) or {}
        if f["kind"] == "dialogue" and d.get("action") == "cut":
            a, b = d.get("cut") or f["cut"]
            out.append((f["start"], f["end"], a, b))
    return out


def cut_subtitles(cues, cuts, start, end, cut_for=()):
    """-> (SRT text on the cut copy's time, [(time, line, why left out)]). A line partly inside a cut stays at the
    join, for the time it has left, when at least KEEP_PART of it is left; a flagged line whose scene is cut
    (cut_for, see cut_for_lines) goes whenever its cut reaches it, so its words are never read after the cut."""
    out, dropped = [], []
    for s, e, text in cues:
        if e <= start or s >= end:
            continue
        removed = sum(overlap(s, e, c["a"], c["b"]) for c in cuts)
        if removed > 0:
            if any(overlap(s, e, fs, fe) >= 0.5 * (e - s) and overlap(s, e, a, b) > 0 for fs, fe, a, b in cut_for):
                dropped.append((s, text, "the line the scene was cut for"))
                continue
            if e - s > 0 and 1 - removed / (e - s) < KEEP_PART:
                dropped.append((s, text, "inside a cut" if removed >= (e - s) - 1e-6 else
                                f"only {max(0.0, 1 - removed / (e - s)):.0%} of it left after the cut"))
                continue
        ns, ne = new_time(max(s, start), cuts, start), new_time(min(e, end), cuts, start)
        if ne - ns < 0.2:                                         # all (or nearly all) of it was cut
            if removed > 0:
                dropped.append((s, text, "inside a cut"))
            continue
        out.append((ns, ne, text))

    def ts(t):
        ms = int(round(max(0.0, t) * 1000))
        return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"
    srt = "".join(f"{n}\n{ts(s)} --> {ts(e)}\n{text}\n\n" for n, (s, e, text) in enumerate(out, 1))
    return srt, dropped


def gains(first, count, rate, segments):
    """The sound's gain for samples first .. first+count-1 (whole movie numbering): 0 inside cuts, fading linearly
    to 0 into each cut and up from 0 after it. segments = [(start, end, fade in, fade out)] kept, in samples."""
    i = np.arange(first, first + count, dtype=np.float64)
    g = np.zeros(count, dtype=np.float32)
    for s, e, fin, fout in segments:
        if e <= first or s >= first + count:
            continue
        inside = (i >= s) & (i < e)
        part = np.ones(count, dtype=np.float64)
        if fin > 0:
            part = np.minimum(part, (i - s) / fin)
        if fout > 0:
            part = np.minimum(part, (e - i) / fout)
        g[inside] = np.clip(part[inside], 0.0, 1.0)
    return g


def make(results, part=None, force=False, say=print, encoder=None, out=None):
    data = fc.load(results)
    movie = Path(data["movie"])
    video, audio, length = probe(movie)
    hdr = hdr_kind(video)
    dv = dolby_vision(video)[0]
    if dv == 5:
        sys.exit("This movie is Dolby Vision profile 5, which has no ordinary HDR picture underneath: FamilyCut "
                 "cannot keep its colours right. A copy of the movie in HDR10 or SDR can be cut.")
    encoder = encoder or fc.load_encoder()
    if encoder == "gpu" and not fc.gpu_can_encode():
        say("The graphics card cannot encode video on this computer (it needs an NVIDIA card); using the CPU.")
        encoder = "cpu"
    if hdr:
        say("This movie is HDR: the FamilyCut Edition stays HDR (HEVC 10-bit)" + (", with the Dolby Vision layer left out (the "
            "HDR10 picture under it is kept)" if dv else "") + "." + (" On the CPU that is slow: the graphics card "
            "(Settings) is much faster for HDR." if encoder == "cpu" and fc.gpu_can_encode() else ""))
    frames = Frames(video)
    start = frames.at_or_after(part[0] if part else frames.first)
    end = frames.at_or_after(min(length, part[1])) if part else length
    cuts = plan_cuts(data, frames, start, end)
    if not cuts and not part:
        return language_only(results, data, movie, force, say, out)

    out = Path(out) if out else out_path(movie, part)
    out_srt = out.with_name(out.stem + ".en.srt")
    if out.exists() and not force:
        sys.exit(f"{out} is already there; use --force to make it again.")
    out.parent.mkdir(parents=True, exist_ok=True)
    need = movie.stat().st_size * ((HDR_SIZE if hdr else SIZE)[encoder] + 0.4) * ((part[1] - part[0]) / length if part else 1)
    if shutil.disk_usage(out.parent).free < need + 500e6:
        sys.exit(f"Not enough free space in {out.parent}: about {need / 1e9:.1f} GB is needed.")
    kept = (end - start) - sum(c["b"] - c["a"] for c in cuts)
    say(f"{movie.name}: {len(cuts)} cut(s), {sum(c['b'] - c['a'] for c in cuts):.1f} s taken out"
        + (f" (only {fc.stamp(start)} - {fc.stamp(end)})" if part else ""))
    for c in cuts:
        fades = (f"sound fades {c['out']:g} s out, {c['in']:g} s in" if c["out"] or c["in"] else "no sound fade")
        say(f"  {fc.stamp(c['a'], True)} - {fc.stamp(c['b'], True)}  ({c['b'] - c['a']:.1f} s; {fades})")
    undecided = [f for f in data["flags"] if not (data["decisions"].get(str(f["id"])) or {}).get("action")]
    if undecided:
        say(f"  {len(undecided)} flagged scene(s) not decided: left in.")
    rate, channels, layout = int(audio["sample_rate"]), int(audio["channels"]), audio.get("channel_layout") or ""

    # the language: ProfMute's cleaned sound (and subtitles), written before the long encode
    cues = fc.cues_of(data) if data.get("srt") else []
    sound, lang = movie, data.get("language")
    if lang:
        say(f"The language: checked in ProfMute {lang['when']}, {lang['spots']} spot(s) to clean.")
        given = {s["key"].split("|", 1)[1] for s in lang.get("seeded") or []}
        for s in fl.seeds(data)[0]:                     # word swaps chosen after the language was checked
            if f"{s['words'].lower()}|{s['say']}" not in given:
                say(f"  NOTE: the word change at {fc.stamp(s['start'])} (\"{s['words']}\"" + (f" -> \"{s['say']}\"" if s["say"]
                    else ", muted") + ") was chosen after the language was checked, so it is not in this copy. "
                    "Press \"Clean the language (ProfMute)...\" again to add it.")
        try:
            clean, clean_srt = fl.write_sound(results, data, say)
        except RuntimeError as e:
            sys.exit(str(e))
        if clean:
            sound = clean
            if clean_srt:
                scanned = fc.scanned_srt(data)
                cues = fc.fix_cues(fl.unshift(fc.read_srt(clean_srt), fc.read_srt(scanned) if scanned else []),
                                   data.get("srt_timing"))
        else:
            say("  ProfMute found nothing to clean: the movie's own sound is used.")
    else:
        swaps, _ = fl.word_changes(data, cues)
        say("The language was not cleaned (\"Clean the language (ProfMute)...\" in the review screen): the movie's "
            "own sound is used" + (f", and the {len(swaps)} word change(s) chosen are left out." if swaps else "."))

    # the sound, in samples of the whole movie (sample 0 = time 0)
    a0, a1 = round(start * rate), round(end * rate)
    segments, at = [], a0
    for c in cuts:
        segments.append((at, round(c["a"] * rate), (0 if at == a0 else round(prev_in * rate)), round(c["out"] * rate)))
        at, prev_in = round(c["b"] * rate), c["in"]
    segments.append((at, a1, 0 if at == a0 else round(prev_in * rate), 0))
    bitrate = int(audio.get("bit_rate") or 64000 * channels)

    # picture: keep the frames outside the cuts (frame times compared half a frame early: no rounding trouble)
    keep = [f"gte(t,{start - frames.half:.6f})", f"lt(t,{end - frames.half:.6f})"]
    keep += [f"not(between(t,{c['a'] - frames.half:.6f},{c['b'] - frames.half - 1e-6:.6f}))" for c in cuts]
    seek = ["-ss", f"{max(0.0, start - 1):.3f}", "-t", f"{end - start + 2:.3f}", "-copyts"] if part else []
    color = []
    for k, opt in (("color_primaries", "-color_primaries"), ("color_transfer", "-color_trc"),
                   ("color_space", "-colorspace"), ("color_range", "-color_range")):
        if video.get(k) and video[k] != "unknown":
            color += [opt, video[k]]
    if hdr:                       # HDR colours said plainly (Dolby Vision files are often tagged wrong underneath)
        color = ["-color_primaries", "bt2020", "-color_trc", "smpte2084" if hdr == "pq" else "arib-std-b67",
                 "-colorspace", "bt2020nc", "-color_range", "tv"]
    work = out.with_name(out.stem + ".log")
    # encoded as "<edition>.part" and put in place only once complete: a stopped or failed make leaves no broken
    # FamilyCut Edition for Plex to list (and one being made again stays as it was until the new one is done)
    unfinished = out.with_name(out.name + ".part")
    unfinished.unlink(missing_ok=True)
    enc = [fc.tool("ffmpeg"), "-y", "-nostats", "-progress", "pipe:1"] + seek + [
        "-i", str(movie),
        "-f", "f32le", "-ar", str(rate)] + (["-ch_layout", layout] if layout else ["-ac", str(channels)]) + [
        "-i", "pipe:0",
        "-map", "0:v:0", "-map", "1:a:0",
        "-vf", f"select='{'*'.join(keep)}',setpts=N/FRAME_RATE/TB",
        "-fps_mode", "cfr"] + (HDR_VIDEO[encoder] if hdr else VIDEO[encoder] + ["-pix_fmt", "yuv420p"]) + color + [
        "-c:a", "aac", "-b:a", str(bitrate),
        "-map_metadata", "-1", "-map_chapters", "-1", "-metadata", f"title={movie.stem} ({EDITION})",
        "-metadata:s:a:0", f"language={(audio.get('tags') or {}).get('language', 'und')}",
        "-max_muxing_queue_size", "4096", "-f", "matroska", str(unfinished)]
    dec = [fc.tool("ffmpeg"), "-v", "error", "-ss", f"{start:.6f}", "-i", str(sound), "-map", "0:a:0", "-vn",
           "-af", "aresample=async=1:first_pts=0", "-f", "f32le", "-ac", str(channels), "-ar", str(rate), "pipe:1"]
    # (decoded from `start`: sample 0 of the pipe is sample a0 of the movie; ProfMute's cleaned sound is decoded
    # the same way, so its samples are the movie's)

    say(f"Making {out.name} (about {kept / 60:.0f} min of movie; the picture is encoded again on the "
        f"{'graphics card' if encoder == 'gpu' else 'CPU'}, which takes a while)...")
    t0 = time.time()
    with open(work, "w", encoding="utf-8") as log:
        log.write("encoder: " + subprocess.list2cmdline(enc) + "\n\n")
        log.flush()
        e = subprocess.Popen(enc, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, creationflags=fc.NO_WINDOW)
        d = subprocess.Popen(dec, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=fc.NO_WINDOW)
        threading.Thread(target=progress, args=(e.stdout, kept, t0, say), daemon=True).start()
        pos, written = a0, 0
        try:
            while pos < a1:
                raw = d.stdout.read(CHUNK * channels * 4)
                if not raw:
                    break
                x = np.frombuffer(raw, dtype=np.float32)
                x = x[:len(x) - len(x) % channels].reshape(-1, channels)
                x = x[:a1 - pos]
                g = gains(pos, len(x), rate, segments)
                y = (x[g > 0] * g[g > 0, None]).astype(np.float32)
                e.stdin.write(y.tobytes())
                written += len(y)
                pos += len(x)
            short = round(kept * rate) - written
            if 0 < short < rate * 2:                              # the movie's sound ends a little before its picture
                e.stdin.write(np.zeros((short, channels), dtype=np.float32).tobytes())
                written += short
        finally:
            d.kill()
            e.stdin.close()
        code = e.wait()
    if code:
        unfinished.unlink(missing_ok=True)
        sys.exit(f"The encoder failed (exit {code}); see {work}")
    os.replace(unfinished, out)
    # subtitles (ProfMute's clean ones when it cleaned the sound), on the cut copy's time
    srt_text, dropped = None, []
    if cues:
        srt_text, dropped = cut_subtitles([l for l in cues if l[2].strip()], cuts, start, end, cut_for_lines(data))
        out_srt.write_text(srt_text, encoding="utf-8")
    vdur, adur = check(out)
    say(f"Done in {(time.time() - t0) / 60:.1f} min: {out}")
    say(f"  {out.stat().st_size / 1e9:.2f} GB; picture {vdur:.3f} s, sound {adur:.3f} s (expected {kept:.3f} s)")
    say("  sound: " + ("cleaned by ProfMute" if sound != movie else "the movie's own"))
    if srt_text is not None:
        say(f"  subtitles: {out_srt.name}" + (f" ({len(dropped)} line(s) at cuts left out)" if dropped else ""))
        for s, text, why in dropped:
            say(f"    {fc.stamp(s)}  {' '.join(text.split())}  ({why})")
    data.setdefault("made", []).append({"file": str(out), "when": time.strftime("%Y-%m-%d %H:%M"),
                                        "cuts": [[c["a"], c["b"]] for c in cuts], "part": part, "encoder": encoder,
                                        "language": ({k: lang.get(k) for k in ("when", "spots", "said", "speak")}
                                                     if sound != movie else None)})
    fc.save(results, data)
    work.unlink(missing_ok=True)
    tell_plex(out, say)
    return out


def language_only(results, data, movie, force, say, out=None):
    """Nothing is cut: the only change is the language. Still a FamilyCut Edition (named and placed as every other),
    but written by ProfMute itself with the picture copied as it is: minutes, not a long encode. With nothing to change
    at all, a copy of the movie (see copy_movie), or nothing when that is turned off."""
    why = fc.nothing_to_make(data)
    if why:
        sys.exit(why[0].upper() + why[1:] + ": an edition would be the same as the movie. Choose \"Cut the scene\" for a "
                 "flag, or press \"Clean the language (ProfMute)...\" in the review screen.")
    out = Path(out) if out else out_path(movie)
    if out.exists() and not force:
        sys.exit(f"{out} is already there; use --force to make it again.")
    if not data.get("language"):
        return copy_movie(results, data, movie, out, say)
    undecided = sum(1 for f in data["flags"] if not (data["decisions"].get(str(f["id"])) or {}).get("action"))
    lang = data["language"]
    say(f"{movie.name}: nothing is cut" + (f" ({undecided} flag(s) not decided: left in)" if undecided else "")
        + (", so only the language is cleaned and the picture is copied as it is (minutes, not a long encode)."
           if lang.get("spots") else " and ProfMute found nothing to clean, so it copies the movie as it is (minutes)."))
    try:
        fl.write_profmute_edition(data, out, say)
    except RuntimeError as e:
        sys.exit(str(e))
    say(f"Done: {out}")
    data.setdefault("made", []).append({"file": str(out), "when": time.strftime("%Y-%m-%d %H:%M"), "cuts": [],
                                        "part": None, "edition": fc.EDITION,
                                        "language": {k: lang.get(k) for k in ("when", "spots", "said", "speak")}})
    fc.save(results, data)
    return out


def copy_movie(results, data, movie, out, say=print):
    """Nothing is cut and the language was not cleaned: the FamilyCut Edition is the movie copied as it is (the
    picture and every sound track, minutes: nothing is encoded again), with the subtitles FamilyCut read next to it,
    as for an edition with cuts. -> out"""
    undecided = sum(1 for f in data["flags"] if not (data["decisions"].get(str(f["id"])) or {}).get("action"))
    say(f"{movie.name}: nothing is cut" + (f" ({undecided} flag(s) not decided: left in)" if undecided else "")
        + " and the language is not cleaned, so the movie is copied as it is (minutes: nothing is encoded again).")
    out.parent.mkdir(parents=True, exist_ok=True)
    need = movie.stat().st_size
    if shutil.disk_usage(out.parent).free < need + 500e6:
        sys.exit(f"Not enough free space in {out.parent}: about {need / 1e9:.1f} GB is needed.")
    unfinished = out.with_name(out.name + ".part")
    unfinished.unlink(missing_ok=True)
    cmd = [fc.tool("ffmpeg"), "-y", "-v", "error", "-i", str(movie), "-map", "0:V", "-map", "0:a", "-c", "copy",
           "-map_metadata", "0", "-map_chapters", "0", "-metadata", f"title={movie.stem} ({EDITION})",
           "-f", "matroska", str(unfinished)]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       creationflags=fc.NO_WINDOW)
    if r.returncode or not unfinished.exists():
        unfinished.unlink(missing_ok=True)
        sys.exit(f"The movie could not be copied (exit {r.returncode}): " + ((r.stderr or "").strip().splitlines() or [""])[-1])
    os.replace(unfinished, out)
    cues = fc.cues_of(data) if data.get("srt") else []
    if cues:
        srt_text, _ = cut_subtitles([l for l in cues if l[2].strip()], [], 0.0, float("inf"))
        out.with_name(out.stem + ".en.srt").write_text(srt_text, encoding="utf-8")
    say(f"Done: {out}")
    if cues:
        say(f"  subtitles: {out.stem}.en.srt")
    data.setdefault("made", []).append({"file": str(out), "when": time.strftime("%Y-%m-%d %H:%M"), "cuts": [],
                                        "part": None, "edition": fc.EDITION, "copied": True, "language": None})
    fc.save(results, data)
    tell_plex(out, say)
    return out


def tell_plex(out, say=print):
    """The FamilyCut Edition is made: ask the Plex server, when one is set (Settings), to scan its folder so it shows up at once.
    Never fails the make: the edition is there either way."""
    plex = fc.load_plex()
    if not plex:
        return
    try:
        said = fp.scan(plex["url"], plex["token"], Path(out).parent, "FamilyCut")
        say("  " + (said or "Plex: the edition is not in one of the server's libraries, so Plex was not asked to scan."))
    except fp.PlexError as e:
        say(f"  Plex could not be told about the edition: {e}")


def progress(pipe, total, t0, say):
    last = 0.0
    for line in iter(pipe.readline, b""):
        if line.startswith(b"out_time_us="):
            try:
                done = int(line.split(b"=")[1]) / 1e6
            except ValueError:
                continue
            if time.time() - last >= 30 and done > 0:
                last = time.time()
                left = (time.time() - t0) / done * (total - done)
                say(f"  {done / total * 100:4.1f}%  ({fc.stamp(done)} of {fc.stamp(total)}, about {left / 60:.0f} min left)")


def check(out):
    """-> (picture, sound) length of the written copy, from its packets."""
    lens = []
    for sel in ("v:0", "a:0"):
        r = subprocess.run([fc.tool("ffprobe"), "-v", "error", "-select_streams", sel, "-show_entries",
                            "packet=pts_time,duration_time", "-of", "csv=p=0", str(out)],
                           capture_output=True, text=True, creationflags=fc.NO_WINDOW)
        rows = [l.split(",") for l in r.stdout.split() if l.count(",") == 1 and "N/A" not in l]
        lens.append(max((float(p) + float(dt) for p, dt in rows), default=0.0))
    return lens


def main():
    ap = argparse.ArgumentParser(description="Make the FamilyCut Edition of a movie from its FamilyCut results.")
    ap.add_argument("results", help="the movie's .familycut.json (or the movie)")
    ap.add_argument("--part", nargs=2, type=float, metavar=("START", "END"), help="only this stretch (seconds)")
    ap.add_argument("--force", action="store_true", help="make it again if it is already there")
    ap.add_argument("--out", help="where to write the edition (default: the editions library, see out_path)")
    ap.add_argument("--encoder", choices=fc.ENCODERS, help="encode the picture on the CPU (smaller file) or the "
                    "graphics card (faster, bigger file); default: the choice saved in Settings (CPU at first)")
    a = ap.parse_args()
    p = Path(a.results)
    if not p.name.endswith(".familycut.json"):
        p = fc.results_path(p)
    sys.stdout.reconfigure(errors="replace", line_buffering=True)
    make(p, a.part, a.force, encoder=a.encoder, out=a.out)


if __name__ == "__main__":
    main()
