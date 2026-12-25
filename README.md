# Cars 2 — Nintendo Switch static recompilation

Cars 2 (Xbox 360, title `425607FE`) rebuilt for the Nintendo Switch as native
AArch64 code. The game's own PowerPC is not rewritten by hand: ReXGlue
translates `default.xex` into C++ before the build, and that C++ runs on the
renut ultimate base's deko3d renderer. A Rust tool reads the user's disc at
disk speed for the build.

**This repository contains no game files and no code generated from a game.**
You must supply your own legally obtained Xbox 360 disc image. Everything made
from it stays on your computer.

## Status (2026-12-25)

| Part | State |
| --- | --- |
| Disc reader / verifier (`tools/rust/cars2ctl`) | Works: XGD2 partition, 1,983 files, 3.07 GB, title ID, entry point and SHA-256 |
| Host tools (`python tools/cars2_build.py host`) | Works: base SDK generator, SPIRV-Cross, uam, glslangValidator, XenosRecomp, DXC binaries |
| ReXGlue code generation | Works: 355 files from the base SDK generator, image dump, all post-codegen passes run |
| Shaders | Works: 1,208 shader containers dumped from the disc's `.tfx` effects, 1,208 compiled, 0 failed; deko3d GLSL + SPIR-V caches built |
| Switch NRO | Built: `app/out/switch/cars2-nx.nro`, staged in `out/package/` |
| Game layer (D3D hooks, input, files, audio) | The base's Direct3D hooks and Cars 2's private fast paths are bound to Cars 2's functions. `cars2_emulator_shaders` (auto: on in emulators) keeps shader code to what Eden's translator can build. The audio was not checked after the latest changes. |
| Eden test, picture seen | Logo movies, opening cutscene, loading screens, title screen with its 3D scene, main menu with its 3D tunnel and skinned cars, and the first tutorial (little or no graphical problems; user's report, 2026-12-25) |
| Speed | Not playable yet: the main menu runs at 19-34 fps (half resolution) and the first tutorial at 15-25 fps on the test PC's GPU (user's report). A timing run puts 23 ms a frame of the menu in the memexport draw passes and 16 ms in copies and dispatches; no fix is in the code yet |
| Known problem | Seven test runs hung the PC's GPU, the latest with the current build (run 209, device loss 46 s in, half resolution). The cause is not proven, and both recent builds can hang the GPU. |

This is an early port, not a playable release. The goal is to match the
original game logic 1:1 by recompiling the game's own code, never by guessing
what the game does.

## Progress

**15 of 20 milestones are complete (75%), 3 are partial and 2 are not started.**

```text
███████████████▒▒▒░░  75%   (15 complete, 3 partial, 2 not started)
```

The percentage counts complete milestones. It does not mean that 75% of the
game is playable: most complete milestones are tools and start-up work, and no
milestone about playing the game is complete.

| Group | Milestones | Complete |
|-------|------------|----------|
| Build, tools and documentation | 1-6, 20 | 7 of 7 |
| Boot to the main menu | 7-13 | 7 of 7 |
| Playing the game | 14-19 | 1 of 6, 3 partial |

The next steps are a playable frame rate in the menu and in gameplay, and the
cause of the GPU hangs.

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
| 13 | Main menu and level select | ✅ done: the menu draws correctly; the first tutorial was chosen from it (user's report) |
| 14 | First gameplay frame after the loading screen | ✅ done: the user played the first tutorial (little or no graphical problems; 15-25 fps on the real GPU) |
| 15 | Gameplay: driving, missions, garage | 🟡 partial: the first tutorial plays (user's report); other missions, the garage and free play not checked |
| 16 | Save files and settings | 🔲 not started |
| 17 | Switch input in menus and gameplay | 🟡 partial: menus and the first tutorial (user's report) |
| 18 | Audio: XMA music, speech and effects | 🟡 partial: plays, was choppy; not checked since 2026-12-24 |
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
