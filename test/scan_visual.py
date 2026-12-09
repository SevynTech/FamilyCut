"""FamilyCut test, step 2: show a local vision AI (Gemma 4 12B + its vision projector, run by llama.cpp) one frame
every few seconds and flag romance, kissing and nudity, noting whether the couple looks like a man and a woman or
two people of the same sex. Nothing is cut and nothing leaves this PC.

Usage: python scan_visual.py <frames folder> <seconds between frames> <output name, no extension>

The frames folder holds 00000.jpg, 00001.jpg, ... (frame k is at k * seconds), made by ffmpeg with fps=1/<seconds>
and -start_number 0. Answers go to <output>.jsonl as they come (a stopped run resumes); the report is <output>.html.
"""
import base64
import html
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
LLAMA = Path(r"C:\Projects\ProfMute\speak-models\llama\llama-server.exe")          # borrowed for the test
GEMMA = Path(r"C:\Projects\ProfMute\speak-models\gemma\gemma-4-12b-it-qat-q4_0.gguf")
MMPROJ = HERE.parent / "models" / "gemma" / "mmproj-gemma-4-12b-it-qat-q4_0.gguf"
NO_WINDOW = 0x08000000
PARALLEL = 2                     # requests in flight; llama.cpp batches them on the GPU
SCENE_GAP = 10.0                 # flagged frames closer than this (seconds) are one scene

PROMPT = (
    "This is a frame from a movie. A parent is checking it before their children watch. Answer with JSON only:\n"
    '{"kiss": true/false,  // people kissing on the lips, or about to\n'
    ' "romance": true/false,  // romantic or sexual intimacy: kissing, caressing, a romantic embrace, lying '
    'together in bed, undressing, sex\n'
    ' "nudity": "none" | "partial" | "full",  // partial = bare chest/back/underwear in a sexual way, full = '
    'genitals or female breasts\n'
    ' "couple": "none" | "man+woman" | "man+man" | "woman+woman" | "unclear",  // the people in the romantic '
    'moment, if any\n'
    ' "note": "<at most 12 words on what is happening>"}\n'
    "Friendly hugs, handshakes and fighting are not romance."
)


class Gemma:
    def __enter__(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.proc = subprocess.Popen([str(LLAMA), "-m", str(GEMMA), "--mmproj", str(MMPROJ), "-ngl", "99",
                                      "-c", str(4096 * PARALLEL), "-np", str(PARALLEL), "--port", str(self.port),
                                      "--jinja", "--log-disable"],
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)
        for _ in range(600):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/health", timeout=2) as r:
                    if json.loads(r.read()).get("status") == "ok":
                        return self
            except Exception:
                if self.proc.poll() is not None:
                    raise RuntimeError("llama.cpp could not start Gemma with vision")
                time.sleep(1)
        raise RuntimeError("Gemma did not start in time")

    def __exit__(self, *_):
        self.proc.kill()
        self.proc.wait()

    def look(self, jpg):
        b64 = base64.b64encode(jpg.read_bytes()).decode()
        body = {"messages": [{"role": "user", "content": [
                    {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
                    {"type": "text", "text": PROMPT}]}],
                "temperature": 0, "max_tokens": 120, "response_format": {"type": "json_object"},
                "chat_template_kwargs": {"enable_thinking": False},
                "logit_bias": [["<|channel>", False]]}
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/v1/chat/completions",
                                     data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=600) as r:
            text = json.loads(r.read())["choices"][0]["message"].get("content") or ""
        m = re.search(r"\{.*\}", text, re.S)
        try:
            return json.loads(m.group(0)) if m else {"error": text[:200]}
        except json.JSONDecodeError:
            return {"error": text[:200]}


def stamp(t):
    return f"{int(t // 3600)}:{int(t % 3600 // 60):02d}:{int(t % 60):02d}"


def flagged(a):
    return a.get("kiss") is True or a.get("romance") is True or a.get("nudity") in ("partial", "full")


def main():
    frames_dir, step, out = Path(sys.argv[1]), float(sys.argv[2]), Path(sys.argv[3])
    frames = sorted(frames_dir.glob("*.jpg"))
    jsonl = out.parent / (out.name + ".jsonl")
    page = out.parent / (out.name + ".html")
    done = {}
    if jsonl.exists():
        for line in jsonl.read_text(encoding="utf-8").splitlines():
            r = json.loads(line)
            done[r["frame"]] = r
    todo = [f for f in frames if f.name not in done]
    print(f"{len(frames)} frames ({step:g} s apart), {len(done)} already done, {len(todo)} to go")

    if todo:
        lock = threading.Lock()
        t0 = time.time()
        count = 0
        with Gemma() as gemma, open(jsonl, "a", encoding="utf-8") as log:
            print(f"Gemma with vision ready after {time.time() - t0:.0f} s")
            t0 = time.time()

            def one(f):
                nonlocal count
                a = gemma.look(f)
                r = {"frame": f.name, "t": int(f.stem) * step, **a}
                with lock:
                    done[f.name] = r
                    log.write(json.dumps(r) + "\n")
                    log.flush()
                    count += 1
                    if count % 50 == 0 or count == len(todo):
                        per = (time.time() - t0) / count
                        hits = sum(flagged(x) for x in done.values())
                        print(f"  {count}/{len(todo)}  {per:.2f} s/frame  ~{per * (len(todo) - count) / 60:.0f} min "
                              f"left  {hits} flagged so far", flush=True)

            with ThreadPoolExecutor(PARALLEL) as pool:
                list(pool.map(one, todo))
        print(f"Scanned {len(todo)} frames in {(time.time() - t0) / 60:.1f} min")

    # flagged frames -> scenes
    rows = sorted(done.values(), key=lambda r: r["t"])
    hits = [r for r in rows if flagged(r)]
    scenes, cur = [], []
    for r in hits:
        if cur and r["t"] - cur[-1]["t"] > SCENE_GAP:
            scenes.append(cur)
            cur = []
        cur.append(r)
    if cur:
        scenes.append(cur)
    errors = sum("error" in r for r in rows)

    rel = os.path.relpath(frames_dir, out.parent).replace("\\", "/")
    h = ["<!DOCTYPE html><meta charset=utf-8><title>FamilyCut visual test</title><style>"
         "body{font:14px system-ui;background:#111;color:#ddd;margin:20px}h2{margin:28px 0 6px;font-size:16px}"
         ".s{display:flex;flex-wrap:wrap;gap:8px}.f{width:320px}.f img{width:320px;border-radius:4px}"
         ".f div{font-size:12px;color:#aaa}.same{color:#f90;font-weight:bold}.ctx img{opacity:.45}</style>",
         f"<h1>FamilyCut visual test - {html.escape(frames_dir.name)}</h1>",
         f"<p>{len(rows)} frames, one every {step:g} s. {len(hits)} flagged in {len(scenes)} scene(s). "
         f"{errors} unreadable answer(s). Faded frames are the ones just before/after, for context.</p>"]
    by_t = {r["t"]: r for r in rows}
    for n, sc in enumerate(scenes, 1):
        couples = sorted({r.get("couple") for r in sc if r.get("couple") not in (None, "none")})
        same = any(c in ("man+man", "woman+woman") for c in couples)
        h.append(f"<h2>Scene {n}: {stamp(sc[0]['t'])} - {stamp(sc[-1]['t'])}  "
                 f"<span class={'same' if same else ''}>[{', '.join(couples) or 'no couple'}]</span></h2><div class=s>")
        show = [sc[0]["t"] - step] + [r["t"] for r in sc] + [sc[-1]["t"] + step]
        for t in show:
            r = by_t.get(t)
            if not r:
                continue
            tags = [k for k in ("kiss", "romance") if r.get(k) is True]
            if r.get("nudity") in ("partial", "full"):
                tags.append(f"nudity:{r['nudity']}")
            cls = "f" if flagged(r) else "f ctx"
            h.append(f"<div class='{cls}'><img src='{rel}/{r['frame']}' loading=lazy><div>{stamp(t)} "
                     f"{' '.join(tags)} {html.escape(str(r.get('couple', '')))}<br>"
                     f"{html.escape(str(r.get('note', r.get('error', ''))))}</div></div>")
        h.append("</div>")
    page.write_text("\n".join(h), encoding="utf-8")
    print(f"{len(hits)} flagged frame(s) in {len(scenes)} scene(s), {errors} unreadable. "
          f"Report: {page}")


if __name__ == "__main__":
    main()
