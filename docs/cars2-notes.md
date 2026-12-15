# Cars 2 — port notes

## Identity

| Field | Value |
| --- | --- |
| Title ID | `425607FE` |
| Media ID | `0E47450D` |
| Version | `0.0.0.7` |
| XEX | `default.xex`, 13,447,168 bytes |
| Image base | `0x82000000` |
| Entry point | `0x82806320` |
| Image size | 14,417,920 bytes |
| Disc layout | XGD2, XDVDFS at `0x0FD90000` |
| SHA-256 (XEX) | `484a0b51aca60a0aac6dc507f3de1dca365416a827d3f8bdd563e5342d0dbf4c` |

The disc holds 1,983 files in 3,073,284,372 bytes. The main data folders are
`assets/` (1.7 GB, mostly zipped character, track and UI data) and
`data_xb360/` (1.3 GB). `indexmapping.dat`, `Memory.xml` and `cmdline.var` sit
at the root next to `default.xex`.

## Code generation

- Manifest: `app/renut_manifest.toml`; internal name `renut`.
- Config: `app/renut_config.toml`, empty of optimisation keys on purpose.
- First result: 339 files, one unresolved tail branch at `0x8280D460`.
  `app/overrides.toml` declares it; the second run had no unresolved branch.
- The generator's image dump is `out/renut_image.bin`; the post-codegen passes
  read it.

## Rendering

The base's renderer intercepts the game's Direct3D 9 device. Its hook table is
bound to Beautiful Katamari's addresses (XDK 2.0.5632). Cars 2 is a 2011 title
on a later XDK. Before the renderer can draw, the port needs:

1. The D3D device creation path in Cars 2 (`D3DDevice_Create`, the device
   vtable, `Present`, `Swap`).
2. The constant, texture and draw calls the renderer hooks, each with its
   address and the evidence (import thunk, vtable slot, call site).
3. Every shader container on the disc, scanned and translated.

Do not copy Katamari's addresses. Treat the base's hook files as the shape to
fill, not as data.

## Runtime layout on the Switch

```
sdmc:/switch/cars2-nx/cars2-nx.nro
sdmc:/switch/cars2-nx/cars2.toml
sdmc:/switch/cars2-nx/game_root/default.xex
sdmc:/switch/cars2-nx/game_root/assets/...
sdmc:/switch/cars2-nx/game_root/data_xb360/...
```

The executable folder is found through the SDK's fallback path when a loader
starts the NRO without argv. The fallback is
`/switch/cars2-nx/cars2-nx.nro` (`app/CMakeLists.txt`).

## Shaders (2026-12-15)

Cars 2's shader containers are not in `default.xex`. They are embedded in the
`.tfx` effect files inside the game's zip archives. `tools/cars2_shader_dump.py`
walks the extracted game folder (skipping texture/audio/video extensions by
default) and validates containers with the same rules as
`tools/renut_shader_dump.py`:

- 1,862 archives, 45,801 scanned entries, 0 errors.
- 2,492 vertex + 3,436 pixel container occurrences; 1,208 unique containers
  (named `vs_<xxh3>.bin` / `ps_<xxh3>.bin` in `out/renut_shader_dump`).
- `tools/switch_shaders.py`: 1,208 compiled, 0 failed; 24 MB of GLSL packaged
  into `app/out/renut_switch/deko3d_glsl.bin` (1,655 KB) plus
  `shader_cache_switch.cpp` and `spirv_cache.zst`.

## Build results (2026-12-15)

- Host tools (all built with LLVM-MinGW on Windows): base `rexglue.exe`,
  SPIRV-Cross, uam, host `glslangValidator`, XenosRecomp, DXC binaries.
- Generator + `post_codegen.py`: 355 files in `app/generated`; all passes ran.
  `app/overrides.toml` holds four boundary declarations (`0x8280D460`,
  `0x8283F40C`, `0x8283F2F4`, `0x82825D14`), each with its branch evidence.
- Runs on the Switch: `REX_SWITCH_OPUS=OFF` (XMA audio, no Opus media),
  `REXGLUE_SWITCH_NVK=OFF` (deko3d only).
- NRO: `app/out/switch/cars2-nx.nro` (75,301,156 bytes), packaged in
  `out/package/` with `cars2.toml` and `README.txt`. No game files are in the
  repository or package.

## Portability fixes (2026-12-15)

- `tools/gen_card_runs.py`: its statement-start regex matched the trailing
  `:` of `std::`, wrapping `std::atomic_thread_fence(...)` into invalid
  `std::{ REX_CARD_FLUSH_G(); ... }` in 9,629 places. Fixed the regex and
  repaired the generated files.
- `app/cmake/banjo_renut_gpu.cmake` and `app/CMakeLists.txt`: host tool paths
  use the host executable suffix (`.exe` on Windows) instead of the cross
  target's empty `CMAKE_EXECUTABLE_SUFFIX`.
- `tools/cars2_build.py host` builds/fetches every host tool; `shaders` runs
  the disc dump and full shader translation; `switch` configures and builds;
  `package` stages the SD-card folder.

## Open questions

- Which XDK build produced Cars 2? The XEX's imports and library versions will
  say. This decides the D3D device layout.
- The base's D3D hook addresses are still Beautiful Katamari's. Cars 2's
  device and draw functions need to be found with `tools/xdk_sigmatch.py` and
  verified against Cars 2's own code before rendering can work.
- Is there an on-disc title update? The image carries `$SystemUpdate`, which is
  a system update, not a game title update. No TU package was supplied.
- The game reads its data through the Xbox 360 file APIs; the SDK maps those
  to the `game_root` folder. Check every path the game asks for in the log.
