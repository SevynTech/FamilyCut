"""FamilyCut test, step 1: read a movie's subtitles with a local AI (Gemma 4 12B, run by llama.cpp) and flag
candidate scenes for a parent to review. Nothing is cut and nothing leaves this PC.

Usage: python scan_dialogue.py "<movie>.srt" [output.txt] [cast.txt]

cast.txt: one character per line, "Name - man/woman/boy/girl" (optional, but it is how the AI knows who is who).

For the test it borrows ProfMute's already-downloaded llama.cpp and Gemma instead of downloading them again.
"""
import json
import re
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

PROFMUTE_MODELS = Path(r"C:\Projects\ProfMute\speak-models")
LLAMA = PROFMUTE_MODELS / "llama" / "llama-server.exe"
GEMMA = PROFMUTE_MODELS / "gemma" / "gemma-4-12b-it-qat-q4_0.gguf"
NO_WINDOW = 0x08000000

CHUNK, OVERLAP = 40, 6          # subtitle lines per question, and how many repeat from the previous chunk
SCENE_GAP = 30.0                # flagged lines closer than this (seconds) are one scene

CATEGORIES = {
    "same-sex": "a same-sex couple: a man talking about his own husband or boyfriend, a woman about her own wife "
                "or girlfriend, or anyone talking about two men or two women as a couple (e.g. 'his husband', "
                "'her girlfriend'). A woman's boyfriend or husband, or a man's girlfriend or wife, is NOT same-sex. "
                "Work out who is speaking and who is being talked to from the speaker names, the cast list and the "
                "surrounding lines; if the couple could be a man and a woman, do not flag it",
    "political": "real-world political or social-issue statements: lines that take a side on issues debated in "
                 "today's real world, such as gender identity, sexuality, race, immigration, abortion, guns, climate "
                 "change, capitalism or socialism, religion in public life, colonialism, real wars or real "
                 "politicians. NOT the movie's own story: fictional wars, gods, aliens, villains, saving the world, "
                 "or characters debating their mission are not political unless a line clearly points at the real "
                 "world",
}
SHELVED = {"political"}         # shelved 2026-12-07 (Curtis: focus on the sexual content for now); kept to bring back
ACTIVE = {k: v for k, v in CATEGORIES.items() if k not in SHELVED}


def system_prompt(cast):
    who = ""
    if cast:
        who = ("The characters (name - sex). Use this to work out whether a couple is a man and a woman or two people "
               "of the same sex; subtitles sometimes start with the speaker's name in capitals (e.g. SERSI:):\n"
               + "\n".join(f"- {c}" for c in cast) + "\n")
    return (
        "You help a parent review a movie before their children watch it. You get numbered subtitle lines. "
        "Point out every line that belongs to "
        + ("this category" if len(ACTIVE) == 1 else "one of these categories") + ":\n"
        + "".join(f"- {k}: {v}\n" for k, v in ACTIVE.items())
        + who
        + "Nothing else is flagged: romance, love talk or kissing between a man and a woman is fine. Only flag what "
          "the lines themselves show; do not invent. Sound descriptions in brackets or parentheses count too.\n"
          'Answer with JSON only: {"flags": [{"line": <number>, "category": "<category>", "reason": "<a few '
          'words>"}]}. If nothing fits, answer {"flags": []}.'
    )


def parse_srt(text):
    cues = []
    for block in re.split(r"\n\s*\n", text.replace("\r", "").strip()):
        lines = block.split("\n")
        for i, line in enumerate(lines):
            m = re.match(r"(\d+):(\d+):(\d+)[,.](\d+)\s*-->\s*(\d+):(\d+):(\d+)[,.](\d+)", line)
            if m:
                g = [int(x) for x in m.groups()]
                start = g[0] * 3600 + g[1] * 60 + g[2] + g[3] / 1000
                end = g[4] * 3600 + g[5] * 60 + g[6] + g[7] / 1000
                words = " ".join(l.strip() for l in lines[i + 1:] if l.strip())
                words = re.sub(r"<[^>]+>", "", words)
                if words:
                    cues.append((start, end, words))
                break
    return cues


def stamp(t):
    return f"{int(t // 3600)}:{int(t % 3600 // 60):02d}:{int(t % 60):02d}"


class Gemma:
    def __enter__(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.proc = subprocess.Popen([str(LLAMA), "-m", str(GEMMA), "-ngl", "99", "-c", "8192", "--port",
                                      str(self.port), "--jinja", "--log-disable"],
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)
        for _ in range(600):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/health", timeout=2) as r:
                    if json.loads(r.read()).get("status") == "ok":
                        return self
            except Exception:
                if self.proc.poll() is not None:
                    raise RuntimeError("llama.cpp could not start Gemma")
                time.sleep(1)
        raise RuntimeError("Gemma did not start in time")

    def __exit__(self, *_):
        self.proc.kill()
        self.proc.wait()

    def ask(self, system, user):
        body = {"messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                "temperature": 0, "max_tokens": 1200, "response_format": {"type": "json_object"},
                "chat_template_kwargs": {"enable_thinking": False},
                "logit_bias": [["<|channel>", False]]}      # same Gemma 4 quirk ProfMute works around
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/v1/chat/completions",
                                     data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=600) as r:
            text = json.loads(r.read())["choices"][0]["message"].get("content") or ""
        m = re.search(r"\{.*\}", text, re.S)
        try:
            return json.loads(m.group(0)) if m else {}
        except json.JSONDecodeError:
            print("  (could not read the answer:", text[:200].replace("\n", " "), ")")
            return {}


def check_same_sex(gemma, cues, idx, cast):
    """Second look at a same-sex flag: name the person and the partner and each one's sex, from 15 lines either side.
    Returns (keep, explanation)."""
    lo, hi = max(0, idx - 15), min(len(cues), idx + 16)
    lines = "\n".join(f"{'>>' if i == idx else '  '} [{stamp(cues[i][0])}] {cues[i][2]}" for i in range(lo, hi))
    system = ("You check one movie subtitle line, marked >>, that may mention a same-sex couple. "
              + ("The characters (name - sex):\n" + "\n".join(f"- {c}" for c in cast) + "\n" if cast else "")
              + "Work it out step by step from the speaker names, the cast list and the lines around it: who speaks "
                "the marked line, who they are talking to, and which two people form the couple being mentioned "
                "(e.g. 'your ex-boyfriend' = the person spoken to and their ex-boyfriend). Answer with JSON only: "
                '{"speaker": "<name or unknown>", "listener": "<name or unknown>", "person": "<name or description>", '
                '"person_sex": "man|woman|unclear", "partner": "<name or description>", '
                '"partner_sex": "man|woman|unclear"}')
    a = gemma.ask(system, lines)
    ps, qs = a.get("person_sex"), a.get("partner_sex")
    why = f"{a.get('person', '?')} ({ps}) + {a.get('partner', '?')} ({qs})"
    if ps in ("man", "woman") and qs in ("man", "woman"):
        return ps == qs, why
    return False, why + ", unclear"


def main():
    srt = Path(sys.argv[1])
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else Path(__file__).with_name(srt.stem + ".dialogue-flags.txt")
    cast_file = Path(sys.argv[3]) if len(sys.argv) > 3 else None
    cast = [l.strip() for l in cast_file.read_text(encoding="utf-8").splitlines() if l.strip()] if cast_file else []
    system = system_prompt(cast)
    cues = parse_srt(srt.read_text(encoding="utf-8-sig", errors="replace"))
    print(f"{len(cues)} subtitle lines in {srt.name}; {len(cast)} cast entries")

    flags = {}                                       # cue index -> {category: reason}
    t0 = time.time()
    with Gemma() as gemma:
        print(f"Gemma ready after {time.time() - t0:.0f} s")
        starts = range(0, len(cues), CHUNK - OVERLAP)
        for n, s in enumerate(starts, 1):
            part = cues[s:s + CHUNK]
            user = "\n".join(f"{s + i + 1}. [{stamp(c[0])}] {c[2]}" for i, c in enumerate(part))
            for f in gemma.ask(system, user).get("flags", []):
                try:
                    idx = int(f.get("line")) - 1
                except (TypeError, ValueError):
                    continue
                cat = str(f.get("category", "")).strip().lower()
                if s <= idx < s + len(part) and cat in ACTIVE:
                    flags.setdefault(idx, {}).setdefault(cat, str(f.get("reason", "")).strip())
            print(f"  chunk {n}/{len(starts)} done, {len(flags)} line(s) flagged so far")
            if s + CHUNK >= len(cues):
                break
        dropped = []
        for idx in sorted(i for i in flags if "same-sex" in flags[i]):
            keep, why = check_same_sex(gemma, cues, idx, cast)
            print(f"  same-sex check {stamp(cues[idx][0])} {cues[idx][2]!r}: {why} -> {'kept' if keep else 'dropped'}")
            if keep:
                flags[idx]["same-sex"] = why
            else:
                dropped.append(f"{stamp(cues[idx][0])}  {cues[idx][2]}  ({why})")
                del flags[idx]["same-sex"]
                if not flags[idx]:
                    del flags[idx]
    took = time.time() - t0

    # flagged lines -> scenes; show a few unflagged lines around each for context
    scenes, cur = [], []
    for idx in sorted(flags):
        if cur and cues[idx][0] - cues[cur[-1]][1] > SCENE_GAP:
            scenes.append(cur)
            cur = []
        cur.append(idx)
    if cur:
        scenes.append(cur)

    rep = [f"FamilyCut dialogue test - {srt.name}",
           f"{len(cues)} subtitle lines read by Gemma 4 12B in {took / 60:.1f} min; {len(flags)} line(s) flagged "
           f"in {len(scenes)} scene(s).",
           "Times are subtitle times (ProfMute found this file runs about 2 s off the audio).",
           f"Cast list given to the AI: {cast_file.name if cast_file else 'none'}.",
           "Flagged lines are marked >>; the others are context.", ""]
    if dropped:
        rep += ["Same-sex flags dropped by the double-check (a man and a woman, or unclear) - listed so you can glance at them:"]
        rep += [f"   {d}" for d in dropped] + [""]
    for n, sc in enumerate(scenes, 1):
        cats = sorted({c for i in sc for c in flags[i]})
        rep.append(f"=== Scene {n}: {stamp(cues[sc[0]][0])} - {stamp(cues[sc[-1]][1])}   [{', '.join(cats)}]")
        for i in range(max(0, sc[0] - 2), min(len(cues), sc[-1] + 3)):
            if i in flags:
                why = "; ".join(f"{c}: {r}" for c, r in flags[i].items())
                rep.append(f">> {stamp(cues[i][0])}  {cues[i][2]}\n                 ({why})")
            else:
                rep.append(f"   {stamp(cues[i][0])}  {cues[i][2]}")
        rep.append("")
    out.write_text("\n".join(rep), encoding="utf-8")
    # the same results as data, for the review screen
    out.with_suffix(".json").write_text(json.dumps({
        "srt": str(srt), "cast": cast,
        "flags": [{"cue": i, "start": cues[i][0], "end": cues[i][1], "text": cues[i][2], "why": flags[i]}
                  for i in sorted(flags)],
        "dropped": dropped}, indent=1), encoding="utf-8")
    print(f"Done in {took / 60:.1f} min: {len(flags)} line(s), {len(scenes)} scene(s). Report: {out}")


if __name__ == "__main__":
    main()
