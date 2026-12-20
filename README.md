# Cars 2 — Nintendo Switch static recompilation

Cars 2 (Xbox 360, title `425607FE`) rebuilt for the Nintendo Switch as native
AArch64 code. The game's own PowerPC is not rewritten by hand: ReXGlue
translates `default.xex` into C++ before the build, and that C++ runs on the
renut ultimate base's deko3d renderer. A Rust tool reads the user's disc at
disk speed for the build.

**This repository contains no game files and no code generated from a game.**
You must supply your own legally obtained Xbox 360 disc image. Everything made
from it stays on your computer.

## Status (2026-12-20)

| Part | State |
| --- | --- |
| Disc reader / verifier (`tools/rust/cars2ctl`) | Works: XGD2 partition, 1,983 files, 3.07 GB, title ID, entry point and SHA-256 |
| Host tools (`python tools/cars2_build.py host`) | Works: base SDK generator, SPIRV-Cross, uam, glslangValidator, XenosRecomp, DXC binaries |
| ReXGlue code generation | Works: 355 files from the base SDK generator, image dump, all post-codegen passes run |
| Shaders | Works: 1,208 shader containers dumped from the disc's `.tfx` effects, 1,208 compiled, 0 failed; deko3d GLSL + SPIR-V caches built |
| Switch NRO | Built: `app/out/switch/cars2-nx.nro`, staged in `out/package/` |
| Game layer (D3D hooks, input, files, audio) | The base's Direct3D hooks and Cars 2's private fast paths are bound to Cars 2's functions. The game boots, plays the intro movies and the opening cutscene, draws the loading screen and the title screen text ("Press START"), and answers the game's own occlusion ring. The title's 3D scene draws with valid vertex streams and valid float constants, but renders black. The scene constants arrive by push and by the upload ring alike; the linearize target is solid cyan because its clamp census fires at nearly every pixel (NaN depth sample in pixel shader `7F07F7B6AA89F5EF`). The title runs at about 2-3 fps and the audio is choppy. |
| Eden test | Runs: logo movies, cutscene, loading screen text and the title screen ("Press START"); the 3D scene is still black with pushed constants and with the upload ring, the title runs at 1.7-3 fps. The main menu (C.H.R.O.M.E. Missions panels) was seen once in an unattended run; pressing Start on the title did not open it in my tests. |

This is an early port, not a playable release. The goal is to match the
original game logic 1:1 by recompiling the game's own code, never by guessing
what the game does.

## Progress

**13 of 20 milestones complete (65%).** The port boots, plays the intro and
renders the UI text, and reaches the title screen. The title's 3D scene still
renders black; the scene constants are valid and reach the shaders by push and
by the upload ring alike, so the fault is in the linearize/depth path (a NaN
depth sample in `7F07F7B6AA89F5EF`). The title runs at about 2 fps and the
audio is choppy. The next milestone is the main menu with its 3D scene.

```text
█████████████░░░░░░░  65%   (13 of 20 milestones)
```

| # | Milestone | State |
|---|-----------|:-----:|
| 1 | Repository layout and no game files | ✅ done |
| 2 | Rust disc reader and verifier (`cars2ctl`) | ✅ done |
| 3 | Host tools (SDK generator, SPIRV-Cross, uam, glslang, XenosRecomp, DXC) | ✅ done |
| 4 | ReXGlue code generation (355 files) and post-codegen passes | ✅ done |
| 5 | Shader dump: 1,208 containers, 1,208 compiled, 0 failed | ✅ done |
| 6 | First Switch NRO (`cars2-nx.nro`) and SD package | ✅ done |
| 7 | Game boots in Eden: fibers, threads and the first render frame | ✅ done |
| 8 | Cars 2 D3D device hooks and private fast paths bound | ✅ done |
| 9 | Pixar and Disney logo movies | ✅ done |
| 10 | Opening 3D cutscene with subtitles | ✅ done |
| 11 | Flash UI shapes (cyan frame, loading panel) | ✅ done |
| 12 | UI font atlas and loading screen text | ✅ done |
| 13 | Main menu and level select | 🔲 not started |
| 14 | First gameplay frame after the loading screen | 🔲 not started |
| 15 | Gameplay: driving, missions, garage | 🔲 not started |
| 16 | Save files and settings | 🔲 not started |
| 17 | Switch input in menus and gameplay | 🟡 partial |
| 18 | Audio: XMA music, speech and effects | 🟡 partial |
| 19 | Real Switch hardware test | 🔲 not started |
| 20 | Documentation (README, JOURNEY, build guide) | ✅ done |

Detailed notes and logs live in [JOURNEY.md](JOURNEY.md).

## What is in the repository

| Folder | Contents |
| --- | --- |
| `app/` | Game layer, renderer, shader translator, CMake project |
| `sdk/` | ReXGlue SDK with the Switch/Horizon layer |
| `tools/` | Codegen, post-codegen passes, cross-platform build driver, disc/shader tools, Rust disc tool |
| `docs/` | Base documentation and `cars2-notes.md` for this port |
| `dist/` | Files that go on the SD card |
| `JOURNEY.md` | Progress log, decisions and open problems |

## Requirements

- Python 3.11 or newer (with `xxhash` and `Pillow`: `python -m pip install xxhash Pillow`)
- CMake 3.25 or newer and Ninja
- Clang 18 or newer (LLVM-MinGW works on Windows; on Windows unpack it under
  `../.toolchain/llvm-mingw/` or put Clang on `PATH`; no Visual Studio is
  required for the generator)
- Git (to fetch SPIRV-Cross and the DXC binaries when building the host tools)
- Rust (stable or nightly) for `cars2ctl`; optional, the Python extractor works too
- [devkitPro](https://devkitpro.org) with devkitA64, libnx and deko3d (for the Switch NRO)
- Your own Cars 2 Xbox 360 disc image (XGD2 `.iso`)

## Build

All commands run from this folder. They work in Git Bash, Linux and macOS
shells. No PowerShell and no `.bat` file is used.

```sh
# 0. Check the machine and the tools
python tools/cars2_build.py doctor

# 1. Read your disc into ../game (outside the repository)
python tools/cars2_build.py extract --iso "path/to/Cars 2.iso"

# 2. Optional: build the Rust disc tool into tools/bin/ (fast verifier and extractor)
python tools/cars2_build.py rust

# 3. Build the host tools once (Clang + CMake + Ninja + git)
#    SDK generator, SPIRV-Cross, uam, glslangValidator, XenosRecomp, DXC
python tools/cars2_build.py host

# 4. Translate the game's PowerPC into C++ and run the base's passes
python tools/cars2_build.py codegen

# 5. Dump the shader containers from your extracted disc and translate them
python tools/cars2_build.py shaders

# 6. Build the Switch NRO
python tools/cars2_build.py switch

# 7. Stage the SD-card files in out/package/
python tools/cars2_build.py package
```

The NRO is `app/out/switch/cars2-nx.nro` (also copied to `out/package/`).
The build turns `REX_SWITCH_OPUS` off: Cars 2's sound is XMA and it has no
Opus media, so devkitPro's optional `switch-libopus` is not needed.

`tools/deko3d_build_tools.py` builds only the shader host tools (SPIRV-Cross,
uam, glslangValidator, XenosRecomp) for scripts that need just those.

On Windows without MSVC, `python tools/cars2_build.py rust` builds the
`x86_64-pc-windows-gnu` target with LLVM-MinGW and copies the binary to
`tools/bin/`.

## SD card layout

```
sdmc:/switch/cars2-nx/cars2-nx.nro     the program
sdmc:/switch/cars2-nx/cars2.toml       settings
sdmc:/switch/cars2-nx/game_root/       your extracted disc (default.xex, assets/, data_xb360/, ...)
```

The game data is never packed into the NRO. The NRO reads it from `game_root`.
The log is written next to the NRO (`rex_stderr.log`, `rex_crash.log`).

## Legal and credits

No affiliation with Microsoft, Nintendo, Disney or Avalanche Software. This
project contains no game code or game data. Running homebrew needs custom
firmware, which can get a console banned; that is your choice.

Built on the [renut ultimate base](https://github.com/ChanseyIsTheBest/renut_nx_ultimate_base)
by ChanseyIsTheBest, [ReXGlue](https://github.com/rexglue/rexglue-sdk) by Tom
Clay and the Xenia team, [reNut](https://github.com/masterspike52/reNut) by
masterspike52, [deko3d](https://github.com/devkitPro/deko3d),
[plume](https://github.com/renderbag/plume), and the shader and SDK work named
in `THIRD_PARTY_NOTICES.md`. Source is GPL-3.0; the SDK keeps BSD-3-Clause.
