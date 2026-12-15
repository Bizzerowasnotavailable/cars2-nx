# Cars 2 — Nintendo Switch static recompilation

Cars 2 (Xbox 360, title `425607FE`) rebuilt for the Nintendo Switch as native
AArch64 code. The game's own PowerPC is not rewritten by hand: ReXGlue
translates `default.xex` into C++ before the build, and that C++ runs on the
renut ultimate base's deko3d renderer. A Rust tool reads the user's disc at
disk speed for the build.

**This repository contains no game files and no code generated from a game.**
You must supply your own legally obtained Xbox 360 disc image. Everything made
from it stays on your computer.

## Status (2026-12-15)

| Part | State |
| --- | --- |
| Disc reader / verifier (`tools/rust/cars2ctl`) | Works: XGD2 partition, 1,983 files, 3.07 GB, title ID, entry point and SHA-256 |
| Host tools (`python tools/cars2_build.py host`) | Works: base SDK generator, SPIRV-Cross, uam, glslangValidator, XenosRecomp, DXC binaries |
| ReXGlue code generation | Works: 355 files from the base SDK generator, image dump, all post-codegen passes run |
| Shaders | Works: 1,208 shader containers dumped from the disc's `.tfx` effects, 1,208 compiled, 0 failed; deko3d GLSL + SPIR-V caches built |
| First Switch NRO | Built: `app/out/switch/cars2-nx.nro` (75,301,156 bytes), staged in `out/package/`; **waiting for the Eden boot test** |
| Game layer (D3D hooks, input, files, audio) | **Not finished.** The base's Direct3D hook layer is still bound to Beautiful Katamari's function addresses. Until Cars 2's own addresses are found and bound, the NRO is a boot test only and cannot render or play the game. |
| Eden test | Waiting for the user's result |

This is an early port, not a playable release. The goal is to match the
original game logic 1:1 by recompiling the game's own code, never by guessing
what the game does.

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
