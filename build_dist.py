"""Build what gets shared:  dist\\FamilyCut\\ (the program folder) and dist\\FamilyCut-Setup-<version>.exe (an
installer for it, with ProfMute's and SubSync's installers inside; needs Inno Setup 6 and their own builds, see
below).

Usage (from the project folder):  uv run python build_dist.py

ProfMute comes with FamilyCut: its installer, ..\\ProfMute\\dist\\ProfMute-Setup-<version>.exe, must be built first
(in ProfMute's folder: uv run python build_dist.py), at least version familycut.PROFMUTE_MIN. SubSync comes with it
too: ..\\SubSync\\dist\\SubSync-Setup-<version>.exe (built the same way in SubSync's folder, before ProfMute, whose
installer carries it as well).

Only the files listed below go in. Nothing personal can ride along: no movies, results, logs, settings or Python
environment, and the build stops if your Windows user folder (or any word listed in an optional .private-terms.txt,
one per line) shows up anywhere in the package.
"""
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import downloads
import familycut as fc

HERE = Path(__file__).resolve().parent
DIST = HERE / "dist"
APP = DIST / "FamilyCut"
CSC = Path(r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe")
PROFMUTE_DIST = HERE.parent / "ProfMute" / "dist"
SUBSYNC_DIST = HERE.parent / "SubSync" / "dist"

UV_SHA256 = "2bfbe53d3cc95799e98fa08323b04844fc01d4f8c87dd5c00089e43f6554f162"      # uv 0.13.0, official Windows build
COPY = ["familycut.py", "familycut_home.py", "familycut_gui.py", "familycut_scan.py", "familycut_cut.py",
        "familycut_language.py", "familycut_player.py", "familycut_plex.py", "editions.py", "libraryview.py", "fitscreen.py", "notify.py",
        "dialogue.py",
        "downloads.py", "logins.py", "familycut.ico",
        "pyproject.toml", "uv.lock", "README.md", "CHANGELOG.md", "LICENSE", "THIRD-PARTY-NOTICES.md",
        "launcher/FamilyCut.cs", "launcher/make_icon.py",
        "licenses/uv-LICENSE-MIT.txt", "licenses/uv-LICENSE-APACHE.txt", "licenses/mpv-GPL-3.0.txt"]
# the player, unchanged, from tools\mpv: shinchiro's mpv-x86_64-20261208-git-afd386480c
MPV = {"mpv.exe": "6b249132beaa46a5ca267196078d78a5f4a4d2b79b5c32e8ad3066247b6a01e7",
       "d3dcompiler_43.dll": "4b074a3976399dc735484f5d43d04b519b7bdee8ac719d9ab8ed6bd4e6be0345", "mpv/fonts.conf": None}


def build_launcher():
    if not (HERE / "familycut.ico").is_file():
        subprocess.run([sys.executable, str(HERE / "launcher" / "make_icon.py")], check=True)
    if not CSC.is_file():
        if not (HERE / "FamilyCut.exe").is_file():
            sys.exit(f"cannot build FamilyCut.exe: {CSC} not found")
        return print("  C# compiler not found, keeping the existing FamilyCut.exe")
    subprocess.run([str(CSC), "/nologo", "/target:winexe", "/optimize", "/win32icon:familycut.ico",
                    "/r:System.Windows.Forms.dll", "/out:FamilyCut.exe", r"launcher\FamilyCut.cs"], cwd=HERE, check=True)


def profmute_setup():
    """The newest ProfMute installer built in ProfMute's dist folder that is new enough for FamilyCut."""
    found = []
    for p in PROFMUTE_DIST.glob("ProfMute-Setup-*.exe"):
        m = re.match(r"ProfMute-Setup-([\d.]+)\.exe$", p.name)
        if m:
            found.append((tuple(int(x) for x in m.group(1).split(".")), p))
    found = [f for f in sorted(found) if f[0] >= fc.PROFMUTE_MIN]
    if fc.__version__.count(".") < 3:            # test builds (four numbers, 2.0.2.1) only go into test builds
        found = [f for f in found if len(f[0]) < 4]
    if not found:
        sys.exit(f"No ProfMute installer {'.'.join(map(str, fc.PROFMUTE_MIN))} or newer in {PROFMUTE_DIST}: build "
                 "ProfMute first (uv run python build_dist.py in its folder).")
    return found[-1]


def subsync_setup():
    """The newest SubSync installer built in SubSync's dist folder: (version, path)."""
    found = []
    for p in SUBSYNC_DIST.glob("SubSync-Setup-*.exe"):
        m = re.match(r"SubSync-Setup-([\d.]+)\.exe$", p.name)
        if m:
            found.append((tuple(int(x) for x in m.group(1).split(".")), p))
    if fc.__version__.count(".") < 3:            # test builds (four numbers, 1.0.2.1) only go into test builds
        found = [f for f in found if len(f[0]) < 4]
    if not found:
        sys.exit(f"No SubSync installer in {SUBSYNC_DIST}: build SubSync first (uv run python build_dist.py in its "
                 "folder).")
    return sorted(found)[-1]


def build_installer(pm_version, pm_setup, ss_version, ss_setup):
    places = [Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Inno Setup 6" / "ISCC.exe",
              Path(r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe"), Path(r"C:\Program Files\Inno Setup 6\ISCC.exe")]
    iscc = next((p for p in places if p.is_file()), None) or shutil.which("ISCC")
    if not iscc:
        print("  Inno Setup not found, so no installer was built (winget install --id JRSoftware.InnoSetup -e)")
        return None
    v = ".".join(map(str, pm_version))
    subprocess.run([str(iscc), "/Qp", f"/DAppVersion={fc.__version__}", f"/DProfMuteVersion={v}",
                    f"/DProfMuteSetup={pm_setup}", f"/DSubSyncVersion={'.'.join(map(str, ss_version))}",
                    f"/DSubSyncSetup={ss_setup}", str(HERE / "installer" / "FamilyCut.iss")], check=True)
    return DIST / f"FamilyCut-Setup-{fc.__version__}.exe"


def private_terms():
    home = str(Path.home())
    terms = {home, home.replace("\\", "/"), home.replace("\\", "\\\\"),
             "Users\\" + Path.home().name, "Users/" + Path.home().name}
    extra = HERE / ".private-terms.txt"
    if extra.is_file():
        terms |= {line.strip() for line in extra.read_text(encoding="utf-8").splitlines() if line.strip()}
    return sorted(terms)


def leaks(folder, skip=()):
    found = []
    for f in sorted(p for p in folder.rglob("*") if p.is_file()):
        if f.name in skip:
            continue
        data = f.read_bytes().lower()
        for term in private_terms():
            if term.lower().encode("utf-8") in data or term.lower().encode("utf-16-le") in data:
                found.append(f"{f.relative_to(folder)}: contains {term!r}")
    return found


def main():
    print("Building FamilyCut", fc.__version__)
    pm_version, pm_setup = profmute_setup()
    print(f"  with ProfMute {'.'.join(map(str, pm_version))}: {pm_setup.name}")
    ss_version, ss_setup = subsync_setup()
    print(f"  with SubSync {'.'.join(map(str, ss_version))}: {ss_setup.name}")
    build_launcher()
    if APP.exists():
        shutil.rmtree(APP)
    for name in COPY + ["FamilyCut.exe"]:
        target = APP / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(HERE / name, target)
    for name, sha in MPV.items():
        if sha and downloads.checksum(HERE / "tools" / "mpv" / name) != sha:
            sys.exit(f"tools\\mpv\\{name} is not the one this package is made with (see MPV).")
        target = APP / "tools" / "mpv" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(HERE / "tools" / "mpv" / name, target)
    uv = shutil.which("uv")
    if not uv:
        sys.exit("uv.exe not found on this PC; it is needed in the package for first-time setup")
    if downloads.checksum(uv) != UV_SHA256:
        sys.exit(f"{uv} is not the uv.exe this package is made with (uv 0.13.0). After updating uv, check the new one "
                 "against the checksum on uv's release page and change UV_SHA256.")
    shutil.copy2(uv, APP / "tools" / "uv.exe")

    problems = leaks(APP, skip={"mpv.exe", "d3dcompiler_43.dll", "uv.exe"})   # (other people's programs, unchanged)
    if problems:
        sys.exit("NOT SHAREABLE - personal information found in the package:\n  " + "\n  ".join(problems))
    total = sum(p.stat().st_size for p in APP.rglob("*") if p.is_file())
    print(f"  {APP}  ({total / 1e6:.0f} MB, {sum(1 for p in APP.rglob('*') if p.is_file())} files)")
    installer = build_installer(pm_version, pm_setup, ss_version, ss_setup)
    if installer:
        print(f"  {installer}  ({installer.stat().st_size / 1e6:.0f} MB)")
    print("  nothing personal found in FamilyCut's own files. Ready to share.")


if __name__ == "__main__":
    main()
