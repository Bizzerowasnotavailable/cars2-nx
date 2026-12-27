<p align="center">
  <img src="docs/cars2-cover.webp" alt="Cars 2 key art" width="420">
</p>

# Cars 2 — Nintendo Switch static recompilation

Cars 2 (Xbox 360, title `425607FE`) rebuilt for the Nintendo Switch as native
AArch64 code. ReXGlue translates `default.xex` into C++ before the build, and
that C++ runs on the renut ultimate base's deko3d renderer. A Rust tool reads
your disc at disk speed.

**This repository contains no game files and no code generated from a game.**
Supply your own legally obtained Xbox 360 disc image. Everything made from it
stays on your computer.

## Status (2026-12-27)

**Complete.** The game is fully playable on a real Nintendo Switch at stock
clocks, without overclocking (user test, 2026-12-27). The only work left is
further maintenance and performance optimization.

| | |
| --- | --- |
| Playable | Yes, on real Switch hardware at stock clocks |
| Build | `app/out/switch/cars2-nx.nro`, also staged in `out/package/` |
| Game data | Your own extracted disc in `game_root/` |

## Recompilation and reimplementation progress

Bar length shows the part of each system that works. `██████████` is done.

```text
System                         Source                                    Progress
-----------------------------  ----------------------------------------  ---------------------
Disc extraction / verifier     tools/rust/cars2ctl, cars2_build.py       ██████████ 100%
Host tools                     tools/cars2_build.py host                 ██████████ 100%
PowerPC recompilation          renut_manifest.toml, post_codegen.py     ██████████ 100%
Shader dump and translation    cars2_shader_dump.py, switch_shaders.py   ██████████ 100%
Switch build and deko3d        app/CMakeLists.txt, renut_engine          ██████████ 100%
D3D hooks and game layer       app/src/cars2_hooks.cpp                   ██████████ 100%
Input                          sdk/src/input                             ██████████ 100%
Graphics, shaders and HUD      app/src/renut_engine/gpu                  ██████████ 100%
Audio: XMA music, speech, FX   sdk/src/audio                             ██████████ 100%
Save files and settings        sdk/src/filesystem, cars2.toml            ██████████ 100%
Real Switch hardware test      stock clocks, 2026-12-27                  ██████████ 100%
-----------------------------  ----------------------------------------  ---------------------
Overall                        Cars 2 on Nintendo Switch                 ██████████ 100%
```

## Performance

The game runs on real Switch hardware. These are console results, not PC
emulator results.

| Mode | Result |
| --- | --- |
| **Default: 30 fps lock** | Recommended. `frame_cap = "30"` is compiled into the NRO and shipped in `dist/switch/cars2-nx/cars2.toml`. It gives even frame times. |
| Stock clocks | Fully playable (user test, 2026-12-27). |
| Maximum overclock (Horizon OC), uncapped | About 34–40 fps. 60 fps is not reached. |

The 30 fps lock is the default because even a maximum Horizon OC overclock does
not push the game past about 34–40 fps. To unlock the frame rate, set
`frame_cap = "Off"` in `cars2.toml`; the game can then run at up to 60 fps.

## What is in the repository

| Folder | Contents |
| --- | --- |
| `app/` | Game layer, renderer, shader translator, CMake project |
| `sdk/` | ReXGlue SDK with the Switch/Horizon layer |
| `tools/` | Codegen, post-codegen passes, build driver, disc and shader tools, Rust disc tool |
| `docs/` | Base documentation, `cars2-notes.md` and the cover art |
| `dist/` | Files that go on the SD card |
| `JOURNEY.md` | Full development log |

## Requirements

- Python 3.14 or newer (the shader step uses its `compression.zstd`), with
  `xxhash` and `Pillow`: `python -m pip install xxhash Pillow`
- CMake 3.25 or newer and Ninja
- Clang 18 or newer (LLVM-MinGW works on Windows; unpack it under
  `../.toolchain/llvm-mingw/` or put Clang on `PATH`)
- Git (to fetch SPIRV-Cross and the DXC binaries when building the host tools)
- Rust (stable or nightly) for `cars2ctl`; optional, the Python extractor works too
- [devkitPro](https://devkitpro.org) with devkitA64, libnx and deko3d (for the Switch NRO)
- Your own Cars 2 Xbox 360 disc image (XGD2 `.iso`)

## Build

All commands run from this folder. They work in Git Bash, Linux and macOS
shells. No PowerShell or `.bat` file is needed.

```sh
# 0. Check the machine and the tools
python tools/cars2_build.py doctor

# 1. Read your disc into ../game (outside the repository)
python tools/cars2_build.py extract --iso "path/to/Cars 2.iso"

# 2. Optional: build the Rust disc tool into tools/bin/
python tools/cars2_build.py rust

# 3. Build the host tools once
python tools/cars2_build.py host

# 4. Translate the game's PowerPC into C++ and run the base's passes
python tools/cars2_build.py codegen

# 5. Dump and translate the shaders
python tools/cars2_build.py shaders

# 6. Build the Switch NRO
python tools/cars2_build.py switch

# 7. Stage the SD-card files in out/package/
python tools/cars2_build.py package
```

The NRO is `app/out/switch/cars2-nx.nro` (also copied to `out/package/`).
The build turns `REX_SWITCH_OPUS` off: Cars 2's sound is XMA and it has no
Opus media, so devkitPro's optional `switch-libopus` is not needed.

## SD card layout

```text
sdmc:/switch/cars2-nx/cars2-nx.nro     the program
sdmc:/switch/cars2-nx/cars2.toml       settings
sdmc:/switch/cars2-nx/game_root/       your extracted disc (default.xex, assets/, data_xb360/, ...)
```

The game data is never packed into the NRO. The NRO reads it from `game_root`.
The log is written next to the NRO (`rex_stderr.log`, `rex_crash.log`).

The shipped `cars2.toml` sets the 30 fps lock. Change `frame_cap` there to
unlock it or choose another cap.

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
