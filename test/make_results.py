"""Test bridge: turn the test scans of a movie into its FamilyCut results file (<movie>.familycut.json), for the
review screen. The real scan (one button) will write that file itself.

Usage: python make_results.py <movie> <srt> <frames folder> <seconds between frames> <visual name> <dialogue json>
  visual name: the scan_visual/verify_visual output name, no extension (reads <name>.verified.jsonl)
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import familycut as fc
from verify_visual import flag_reasons, mark_kiss_lengths

VISUAL_GAP = 10.0            # flagged frames closer than this are one scene


def main():
    movie, srt, frames, step, vname, djson = (Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]),
                                              float(sys.argv[4]), Path(sys.argv[5]), Path(sys.argv[6]))
    flags = []
    timing = fc.subtitle_timing(movie, fc.read_srt(srt))   # the dialogue flags go on the movie's own time
    print(f"  subtitles {timing['offset']:+.2f} s off the sound (drift {timing['drift'] * 3600:+.3f} s an hour)"
          if timing["sure"] else "  subtitle timing could not be measured; used as they are")
    rows = mark_kiss_lengths([json.loads(l) for l in (vname.parent / (vname.name + ".verified.jsonl")).read_text(encoding="utf-8").splitlines()], step)
    hits = sorted((r for r in rows if flag_reasons(r)), key=lambda r: r["t"])
    groups, cur = [], []
    for r in hits:
        if cur and r["t"] - cur[-1]["t"] > VISUAL_GAP:
            groups.append(cur)
            cur = []
        cur.append(r)
    if cur:
        groups.append(cur)
    for g in groups:
        flags.append({"kind": "visual", "start": g[0]["t"], "end": g[-1]["t"],
                      "reasons": sorted({w for r in g for w in flag_reasons(r)}),
                      "frames": [{"t": r["t"], "file": r["frame"], "why": flag_reasons(r), "note": r.get("note", "")}
                                 for r in g]})
    for f in json.loads(djson.read_text(encoding="utf-8"))["flags"]:
        start, end = fc.movie_time(f["start"], timing), fc.movie_time(f["end"], timing)
        flags.append({"kind": "dialogue", "start": start, "end": end, "cue": f["cue"], "text": f["text"],
                      "reasons": [f"{k}: {v}" for k, v in f["why"].items()]})
    flags.sort(key=lambda f: f["start"])
    for n, f in enumerate(flags, 1):
        f["id"] = fc.flag_id(f)
        f["shots"] = fc.shot_changes(movie, f["start"] - fc.SHOT_REACH, f["end"] + fc.SHOT_REACH)
        f["cut"] = fc.suggest_cut(f, step)
        print(f"  {n}: {f['kind']:8s} {fc.stamp(f['start'])} - {fc.stamp(f['end'])}  {len(f['shots'])} shot changes "
              f"nearby; suggested cut {fc.stamp(f['cut'][0], True)} - {fc.stamp(f['cut'][1], True)}  {f['reasons']}")
    out = fc.results_path(movie)
    data = {"movie": str(movie.resolve()), "srt": str(srt.resolve()), "frames_dir": str(frames.resolve()),
            "frame_step": step, "duration": fc.duration(movie), "srt_timing": timing,
            "flag_options": fc.load_flag_options(), "flags": flags, "decisions": {}}
    if out.exists():                       # keep decisions already made: a scene by its time, a line by its number
        old = fc.load(out)
        key = lambda f: ("dialogue", f["cue"]) if f["kind"] == "dialogue" else ("visual", round(f["start"], 1))
        before = {key(f): old["decisions"][str(f["id"])] for f in old["flags"] if old["decisions"].get(str(f["id"]))}
        for f in flags:
            d = before.get(key(f))
            if d is None:
                continue
            if f["kind"] == "dialogue" and "srt_timing" not in old and "cut" in d:   # made on the subtitles' time
                d["cut"] = [round(fc.movie_time(t, timing), 3) for t in d["cut"]]
            data["decisions"][f["id"]] = d
        print(f"  kept {len(data['decisions'])} earlier choice(s)")
        now = {key(f) for f in flags}
        for f in old["flags"]:
            if old["decisions"].get(str(f["id"])) and key(f) not in now:
                into = next((n for n in flags if n["kind"] == f["kind"] and n["start"] <= f["end"] and n["end"] >= f["start"]), None)
                print(f"  NOT kept: your choice for the {f['kind']} flag at {fc.stamp(f['start'])} - "
                      + (f"that scene now runs {fc.stamp(into['start'])} - {fc.stamp(into['end'])}; review it again"
                         if into else "it is no longer flagged"))
    fc.save(out, data)
    print(f"{len(flags)} flag(s) -> {out}")


if __name__ == "__main__":
    main()
