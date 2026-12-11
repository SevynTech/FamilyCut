# Third-party software

FamilyCut itself is MIT licensed (see `LICENSE`). It relies on the software below.

## Included in the package

**mpv** (`tools\mpv\`), the video player inside the review screen. This is the unchanged Windows build from
<https://github.com/shinchiro/mpv-winbuild-cmake>, which runs as a separate program. mpv is free software,
licensed under the GNU General Public License, and this build is distributed under the GPL version 3. The full text
is in `licenses\mpv-GPL-3.0.txt`. The source code is at <https://github.com/mpv-player/mpv>, and the build scripts
are at <https://github.com/shinchiro/mpv-winbuild-cmake>.

**uv** (`tools\uv.exe`), by Astral Software Inc. Used once, to download Python and the libraries on first run.
Licensed under either the MIT license or the Apache License 2.0; both texts are in the `licenses` folder.
<https://github.com/astral-sh/uv>

**ProfMute**, which cleans the language. Its installer comes inside FamilyCut's installer and installs it as a program
of its own. MIT licensed. <https://github.com/SevynTech/ProfMute> (see its own third-party notices).

**SubSync**, which puts the subtitles in step with the movie. ProfMute's installer installs it as a program of its
own. MIT licensed. <https://github.com/SevynTech/SubSync> (see its own third-party notices).

## Downloaded to your PC when first needed

These are not part of the package. Each comes with its own license.

| Software | Used for | License |
|---|---|---|
| [Python](https://www.python.org) | running FamilyCut | PSF License |
| [NumPy](https://numpy.org) | sound and picture arrays | BSD 3-Clause |
| [Pillow](https://python-pillow.org) | pictures in the review screen | MIT-CMU (HPND) |
| [llama.cpp](https://github.com/ggml-org/llama.cpp), build b11312 with NVIDIA's CUDA runtime | running the AI on the graphics card | MIT (the CUDA runtime under NVIDIA's license agreement) |
| [Gemma 4 12B](https://huggingface.co/google/gemma-4-12B-it-qat-q4_0-gguf) by Google, with its vision part | looking at the pictures and reading the subtitles | Apache 2.0 |
| [ffmpeg](https://ffmpeg.org) (installed with winget if missing) | reading and writing video | LGPL / GPL |

llama.cpp and Gemma are the same copies ProfMute uses to choose its clean words, so they are downloaded once for both.
