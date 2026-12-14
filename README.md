# Cars 2 — Nintendo Switch static recompilation

Cars 2 (Xbox 360, title `425607FE`) rebuilt for the Nintendo Switch as native
AArch64 code. The game's own PowerPC is not rewritten by hand: ReXGlue
translates `default.xex` into C++ before the build, and that C++ runs on the
renut ultimate base's deko3d renderer. A Rust tool reads the user's disc at
disk speed for the build.

**This repository contains no game files and no code generated from a game.**
You must supply your own legally obtained Xbox 360 disc image. Everything made
from it stays on your computer.

## Status (2026-12-14)

| Part | State |
| --- | --- |
| Disc reader / verifier (`tools/rust/cars2ctl`) | Works: XGD2 partition, 1,983 files, 3.07 GB, title ID, entry point and SHA-256 |
| ReXGlue code generation | Works: 339 C++ files, no unresolved branch |
| Base + deko3d build system | Present; the Switch NRO build is the current step |
| Game layer (D3D hooks, shaders, input, files) | **Not finished.** The base's Direct3D hook layer is still bound to Beautiful Katamari's function addresses. Until Cars 2's own addresses are found and bound, an NRO cannot render or play the game. |
| Eden test | Waiting for a complete NRO |

This is an early port, not a playable release. The goal is to match the
original game logic 1:1 by recompiling the game's own code, never by guessing
what the game does.

## What is in the repository

| Folder | Contents |
| --- | --- |
| `app/` | Game layer, renderer, shader translator, CMake project |
| `sdk/` | ReXGlue SDK with the Switch/Horizon layer |
| `tools/` | Codegen, post-codegen passes, cross-platform build driver, Rust disc tool |
| `docs/` | Base documentation and `cars2-notes.md` for this port |
| `dist/` | Files that go on the SD card |
| `JOURNEY.md` | Progress log, decisions and open problems |

## Requirements

- Python 3.11 or newer
- CMake 3.25 or newer and Ninja
- Clang 18 or newer (LLVM-MinGW works on Windows; no Visual Studio is required for the generator)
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

# 2. Build the code generator once (host Clang + CMake + Ninja)
#    Windows example with LLVM-MinGW unpacked in ../.toolchain:
cmake -S sdk -B ../.toolchain/sdk-host -G Ninja \
  -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_C_COMPILER="C:/path/to/llvm-mingw/bin/x86_64-w64-mingw32-clang.exe" \
  -DCMAKE_CXX_COMPILER="C:/path/to/llvm-mingw/bin/x86_64-w64-mingw32-clang++.exe" \
  -DREXGLUE_USE_D3D12=ON -DREXGLUE_USE_VULKAN=ON -DREXGLUE_ENABLE_TRACY=OFF
cmake --build ../.toolchain/sdk-host --target rexglue -j 10

# 3. Translate the game's PowerPC into C++ and run the base's passes
python tools/cars2_build.py codegen

# 4. Build the Switch NRO
python tools/cars2_build.py switch
```

The NRO is `app/out/switch/cars2-nx.nro`.

To make the optional Rust disc tool (fast extractor and verifier):

```sh
cargo build --release --manifest-path tools/rust/cars2ctl/Cargo.toml
```

On Windows without MSVC, `python tools/cars2_build.py rust` builds the MinGW
target with LLVM's unwinder and copies the binary to `tools/bin/`.

## SD card layout

```
sdmc:/switch/cars2-nx/cars2-nx.nro     the program
sdmc:/switch/cars2-nx/cars2.toml       settings
sdmc:/switch/cars2-nx/game_root/       your extracted disc (default.xex, assets/, data_xb360/, ...)
```

The game data is never packed into the NRO. The NRO reads it from `game_root`.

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
