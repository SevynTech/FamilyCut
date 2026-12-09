"""FamilyCut test, step 2b: a strict second look at the frames the broad visual scan flagged.

Each candidate frame goes to Gemma together with the frames just before and after it (context: a hug is not a
kiss), and Gemma answers only what FamilyCut flags:
  - a sex scene, or nudity (with or without kissing)
  - two men or two women kissing
  - a passionate, sexual or long kiss between a man and a woman, only when chosen in Settings ("What to flag")
Any other kiss between a man and a woman is NOT flagged. What kind of kiss it is gets asked and kept every time,
so the choice can change later without asking Gemma again.

Usage: python verify_visual.py <frames folder> <seconds between frames> <first-pass name, no extension>
Reads <name>.jsonl from scan_visual.py; writes <name>.verified.jsonl and <name>.verified.html.
"""
import base64
import html
import json
import os
import re
import sys
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from scan_visual import PARALLEL, Gemma, stamp

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import familycut as fc

SCENE_GAP = 10.0

PROMPT = (
    "These are three frames from a movie, about {step:g} seconds apart; the MIDDLE one is the frame to judge, the "
    "others are context. A parent is checking it before their children watch. Answer with JSON only:\n"
    '{{"sex_scene": true/false,  // sexual activity shown or clearly implied: people having sex, making love, '
    'undressing each other, lying together naked or in bed in a sexual way\n'
    ' "nudity": "none" | "partial" | "full",  // partial = naked or nearly naked with private parts hidden, or '
    'only underwear; full = genitals, buttocks or female breasts visible. A shirtless man fighting, swimming or '
    'working is "none"\n'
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
LONG_KISS = 12.0      # seconds: a kiss between a man and a woman this long counts as passionate (most last 3-8 s)


def mark_kiss_lengths(rows, step):
    """Give each kiss frame "kiss_secs": how long the kiss it belongs to goes on (kiss frames one step apart are
    one kiss; each frame counts for one step)."""
    run = []
    for r in sorted(rows, key=lambda r: r["t"]) + [None]:
        if r is not None and r.get("kiss") is True and (not run or r["t"] - run[-1]["t"] <= step * 1.5):
            run.append(r)
            continue
        for k in run:
            k["kiss_secs"] = round(run[-1]["t"] - run[0]["t"] + step, 1)
        run = [r] if r is not None and r.get("kiss") is True else []
    return rows


def flag_reasons(a, options=None):
    """Why FamilyCut flags this frame (empty: not flagged). options: familycut.load_flag_options() by default.
    A man and a woman kissing is flagged only when chosen in Settings, and only when Gemma calls the kiss passionate
    or sexual, or it goes on for LONG_KISS seconds or more (mark_kiss_lengths first)."""
    options = fc.load_flag_options() if options is None else options
    why = []
    if a.get("sex_scene") is True:
        why.append("sex scene")
    if a.get("nudity") in ("partial", "full"):
        why.append(f"nudity ({a['nudity']})")
    if a.get("kiss") is True and a.get("kissers") in ("man+man", "woman+woman"):
        why.append(f"same-sex kiss ({a['kissers']})")
    elif a.get("kiss") is True and options.get("passionate_kiss"):
        who = " (man+woman)" if a.get("kissers") == "man+woman" else ""
        if a.get("kiss_kind") in ("passionate", "sexual"):
            why.append(f"passionate kiss{who}")
        elif (a.get("kiss_secs") or 0) >= LONG_KISS:
            why.append(f"long kiss{who}")
    return why


def look3(gemma, jpgs, step):
    content = [{"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,"
                                                  + base64.b64encode(j.read_bytes()).decode()}} for j in jpgs]
    content.append({"type": "text", "text": PROMPT.format(step=step)})
    body = {"messages": [{"role": "user", "content": content}],
            "temperature": 0, "max_tokens": 160, "response_format": {"type": "json_object"},
            "chat_template_kwargs": {"enable_thinking": False}, "logit_bias": [["<|channel>", False]]}
    req = urllib.request.Request(f"http://127.0.0.1:{gemma.port}/v1/chat/completions",
                                 data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=600) as r:
        text = json.loads(r.read())["choices"][0]["message"].get("content") or ""
    m = re.search(r"\{.*\}", text, re.S)
    try:
        return json.loads(m.group(0)) if m else {"error": text[:200]}
    except json.JSONDecodeError:
        return {"error": text[:200]}


def main():
    frames_dir, step, name = Path(sys.argv[1]), float(sys.argv[2]), Path(sys.argv[3])
    first = [json.loads(l) for l in (name.parent / (name.name + ".jsonl")).read_text(encoding="utf-8").splitlines()]
    cand = sorted((r for r in first if r.get("kiss") is True or r.get("romance") is True
                   or r.get("nudity") in ("partial", "full") or r.get("couple") not in (None, "none")),
                  key=lambda r: r["t"])
    out_jsonl = name.parent / (name.name + ".verified.jsonl")
    page = name.parent / (name.name + ".verified.html")
    print(f"{len(first)} frames in the first pass, {len(cand)} candidates to check again")

    results, lock, t0 = {}, threading.Lock(), time.time()
    with Gemma() as gemma:
        def one(r):
            k = int(Path(r["frame"]).stem)
            jpgs = [frames_dir / f"{i:05d}.jpg" for i in (k - 1, k, k + 1) if (frames_dir / f"{i:05d}.jpg").exists()]
            a = look3(gemma, jpgs, step)
            with lock:
                results[r["frame"]] = {"frame": r["frame"], "t": r["t"], **a}
                if len(results) % 50 == 0:
                    print(f"  {len(results)}/{len(cand)}", flush=True)

        with ThreadPoolExecutor(PARALLEL) as pool:
            list(pool.map(one, cand))
    rows = mark_kiss_lengths(sorted(results.values(), key=lambda r: r["t"]), step)
    out_jsonl.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    print(f"Checked {len(rows)} frames in {(time.time() - t0) / 60:.1f} min")

    hits = [r for r in rows if flag_reasons(r)]
    scenes, cur = [], []
    for r in hits:
        if cur and r["t"] - cur[-1]["t"] > SCENE_GAP:
            scenes.append(cur)
            cur = []
        cur.append(r)
    if cur:
        scenes.append(cur)
    errors = sum("error" in r for r in rows)

    rel = os.path.relpath(frames_dir, page.parent).replace("\\", "/")
    h = ["<!DOCTYPE html><meta charset=utf-8><title>FamilyCut visual test (strict)</title><style>"
         "body{font:14px system-ui;background:#111;color:#ddd;margin:20px}h2{margin:28px 0 6px;font-size:16px}"
         ".s{display:flex;flex-wrap:wrap;gap:8px}.f{width:320px}.f img{width:320px;border-radius:4px}"
         ".f div{font-size:12px;color:#aaa}.same{color:#f90;font-weight:bold}</style>",
         f"<h1>FamilyCut visual test, strict check - {html.escape(frames_dir.name)}</h1>",
         f"<p>{len(rows)} candidate frames re-checked with the frames around them. {len(hits)} flagged in "
         f"{len(scenes)} scene(s). {errors} unreadable answer(s). Flagged: sex scenes, nudity, same-sex kisses"
         f"{', passionate kisses' if fc.load_flag_options()['passionate_kiss'] else ''}.</p>"]
    for n, sc in enumerate(scenes, 1):
        why = sorted({w for r in sc for w in flag_reasons(r)})
        same = any("same-sex" in w for w in why)
        h.append(f"<h2>Scene {n}: {stamp(sc[0]['t'])} - {stamp(sc[-1]['t'])}  "
                 f"<span class={'same' if same else ''}>[{', '.join(why)}]</span></h2><div class=s>")
        for r in sc:
            h.append(f"<div class=f><img src='{rel}/{r['frame']}' loading=lazy><div>{stamp(r['t'])} "
                     f"{html.escape(', '.join(flag_reasons(r)))}<br>{html.escape(str(r.get('note', '')))}</div></div>")
        h.append("</div>")
    page.write_text("\n".join(h), encoding="utf-8")
    print(f"{len(hits)} flagged frame(s) in {len(scenes)} scene(s), {errors} unreadable. Report: {page}")
    for n, sc in enumerate(scenes, 1):
        print(f"  Scene {n}: {stamp(sc[0]['t'])} - {stamp(sc[-1]['t'])}  "
              f"{sorted({w for r in sc for w in flag_reasons(r)})}  | {sc[0].get('note', '')}")


if __name__ == "__main__":
    main()
