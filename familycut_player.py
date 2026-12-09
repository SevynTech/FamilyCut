"""familycut_player - the video player inside the review screen: mpv, embedded in a window area, controlled over
its JSON IPC pipe (exact position to the millisecond, seeking, frame steps). Without mpv, play() falls back to an
ffplay window (no seek bar).

mpv is not part of FamilyCut; setup_mpv() downloads the official Windows build (shinchiro/mpv-winbuild-cmake on
GitHub) into tools\\mpv\\ when the user asks for it.
"""
import json
import os
import queue
import subprocess
import threading
import time
import urllib.request
from pathlib import Path

import familycut as fc

MPV_DIR = fc.HERE / "tools" / "mpv"
MPV_RELEASES = "https://api.github.com/repos/shinchiro/mpv-winbuild-cmake/releases/latest"


def find_mpv():
    for p in (MPV_DIR / "mpv.exe", Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "mpv" / "mpv.exe"):
        if p.exists():
            return p
    return None


def setup_mpv(say=print):
    """Download mpv (about 35 MB) into tools\\mpv\\ and unpack it with Windows' own tar. -> path of mpv.exe"""
    with urllib.request.urlopen(MPV_RELEASES, timeout=30) as r:
        release = json.load(r)
    asset = next(a for a in release["assets"]
                 if a["name"].startswith("mpv-x86_64-") and a["name"].endswith(".7z") and "-v3-" not in a["name"])
    MPV_DIR.mkdir(parents=True, exist_ok=True)
    archive = MPV_DIR / asset["name"]
    say(f"Downloading the player (mpv {release['tag_name']}, {asset['size'] / 1e6:.0f} MB)...")
    urllib.request.urlretrieve(asset["browser_download_url"], archive)
    say("Unpacking...")
    subprocess.run([str(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "tar.exe"), "-xf",
                    str(archive), "-C", str(MPV_DIR)], check=True, creationflags=fc.NO_WINDOW)
    archive.unlink()
    exe = MPV_DIR / "mpv.exe"
    if not exe.exists():
        raise RuntimeError("mpv.exe was not in the download")
    return exe


class _Pipe:
    """One client connection to mpv's IPC pipe; lines of JSON."""

    def __init__(self, name):
        for _ in range(100):
            try:
                self.f = open(name, "r+b", buffering=0)
                break
            except OSError:
                time.sleep(0.05)
        else:
            raise RuntimeError("could not talk to the player")
        self.buf = b""

    def send(self, *command):
        self.f.write(json.dumps({"command": list(command)}).encode() + b"\n")

    def line(self):
        while b"\n" not in self.buf:
            chunk = self.f.read(4096)
            if not chunk:
                raise EOFError
            self.buf += chunk
        line, self.buf = self.buf.split(b"\n", 1)
        return json.loads(line)

    def close(self):
        try:
            self.f.close()
        except OSError:
            pass


class Player:
    """mpv inside a window area (wid = its window handle). pos/paused are kept up to date from mpv's events."""

    def __init__(self, wid):
        self.exe = find_mpv()
        self.proc = None                 # mpv
        self.ff = None                   # an ffplay window, when there is no mpv
        self.pos = None
        self.paused = True
        self.source = None
        self.lo = self.hi = None         # the stretch being played (None = the file's own start/end)
        self.sub_delay = 0.0             # seconds the movie's subtitles are moved (they can be off the sound)
        self.keys = queue.Queue()        # keys pressed while the video has the keyboard: "space", "left", "right"
        self.wid = wid
        self.cmd_pipe = None
        if self.exe:
            try:
                self.start()
            except (RuntimeError, OSError, EOFError, ValueError):
                if self.proc:                # no talking to it: don't leave it running; scenes use ffplay instead
                    self.proc.kill()
                self.proc = None

    @property
    def embedded(self):
        return self.proc is not None and self.proc.poll() is None

    def start(self):
        name = rf"\\.\pipe\familycut-mpv-{os.getpid()}"
        self.proc = subprocess.Popen([str(self.exe), f"--wid={self.wid}", f"--input-ipc-server={name}",
                                      "--idle=yes", "--keep-open=yes", "--force-window=yes", "--osc=no",
                                      "--osd-level=1", "--hr-seek=yes", "--no-terminal", "--cursor-autohide=no",
                                      "--input-default-bindings=no", "--background=color", "--background-color=#000000"],
                                     creationflags=fc.NO_WINDOW)
        self.cmd_pipe = _Pipe(name)
        self.cmd_pipe.send("disable_event", "all")       # this connection only gets answers to its commands
        self.cmd_pipe.line()
        # mpv's own keys are off; these are passed back to the review screen, so they mean the same in the video
        for key, what in (("SPACE", "space"), ("LEFT", "left"), ("RIGHT", "right"), (",", "left"), (".", "right")):
            self.command("keybind", key, f"script-message familycut {what}")
        events = _Pipe(name)
        events.send("observe_property", 1, "time-pos")
        events.send("observe_property", 2, "pause")
        threading.Thread(target=self._listen, args=(events,), daemon=True).start()

    def _listen(self, pipe):
        try:
            while True:
                m = pipe.line()
                if m.get("event") == "property-change":
                    if m["name"] == "time-pos":
                        self.pos = m.get("data")
                    elif m["name"] == "pause":
                        self.paused = bool(m.get("data"))
                elif m.get("event") == "client-message":
                    args = m.get("args") or []
                    if len(args) == 2 and args[0] == "familycut":
                        self.keys.put(args[1])
        except (EOFError, OSError, ValueError):
            pass
        finally:
            pipe.close()

    def command(self, *command):
        if not self.embedded:
            return None
        try:
            self.cmd_pipe.send(*command)
            return self.cmd_pipe.line()
        except (OSError, EOFError, ValueError):
            return None

    # ---------------------------------------------------------------- what the review screen uses
    def play(self, source, start=None, end=None, at=None, paused=False):
        """Play source from start to end (seconds; None = the file's own start/end), stopping at the end.
        at: where to begin instead of start (still inside start-end); paused: show that frame and wait."""
        self.source = str(source)
        self.lo, self.hi = start, end
        begin = at if at is not None else start
        if not self.embedded:
            self._ffplay(source, begin, end)
            return
        self.command("set_property", "start", f"{begin:.3f}" if begin is not None else "none")
        self.command("set_property", "end", f"{end:.3f}" if end is not None else "none")
        self.command("set_property", "pause", paused)
        self.command("set_property", "sub-delay", self.sub_delay)
        self.command("loadfile", str(source), "replace")

    def seek(self, t):
        self.command("seek", f"{t:.3f}", "absolute+exact")

    def pause(self):
        self.command("set_property", "pause", True)

    def toggle(self):
        paused = self.command("get_property", "pause")
        if paused and paused.get("data") is True:
            eof = self.command("get_property", "eof-reached")
            at_end = (eof and eof.get("data") is True) or (
                self.hi is not None and self.pos is not None and self.pos >= self.hi - 0.1)
            if at_end:                   # at the end of the stretch: play it again rather than doing nothing
                self.seek(self.lo or 0.0)
            self.command("set_property", "pause", False)
        else:
            self.pause()

    def frame(self, direction):
        self.command("frame-step" if direction > 0 else "frame-back-step")

    def stop(self):
        if self.embedded:
            self.command("stop")
            self.pos = None
        if self.ff and self.ff.poll() is None:
            self.ff.kill()
        self.source = None
        self.lo = self.hi = None

    def close(self):
        if self.embedded:
            self.command("quit")
            try:
                self.proc.wait(2)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        if self.ff and self.ff.poll() is None:
            self.ff.kill()
        if self.cmd_pipe:
            self.cmd_pipe.close()

    def _ffplay(self, source, start, end):
        if self.ff and self.ff.poll() is None:
            self.ff.kill()
        cmd = [fc.tool("ffplay"), "-hide_banner", "-loglevel", "error", "-autoexit", "-window_title", "FamilyCut",
               "-x", "1280", "-y", "534"]
        if start is not None:
            cmd += ["-ss", f"{max(0, start):.2f}"]
        if end is not None:
            cmd += ["-t", f"{end - (start or 0):.2f}"]
        self.ff = subprocess.Popen(cmd + [str(source)], creationflags=fc.NO_WINDOW)
