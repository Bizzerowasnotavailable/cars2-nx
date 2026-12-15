# Journey — Cars 2 on the Nintendo Switch

Goal: match the Xbox 360 game logic 1:1. The game's own PowerPC is recompiled
to C++; it is not rewritten from guesses. Every game file stays on the user's
machine and never enters this repository.

Tools: ReXGlue SDK, the renut ultimate base (deko3d), and Rust disc tooling.

## 2026-12-14

### Input and identity

- Disc image: `Cars 2.iso`, 7,838,695,424 bytes, XDVDFS at `0x0FD90000`
  (XGD2 layout).
- File system: 1,983 files, 290 directories, 3,073,284,372 bytes.
- `default.xex`: 13,447,168 bytes; image base `0x82000000`, entry point
  `0x82806320`, image size `14,417,920` bytes.
- Title ID `425607FE`, media ID `0E47450D`, version `0.0.0.7`,
  file time 2011-05-17 18:11:40 UTC.
- SHA-256 of `default.xex`:
  `484a0b51aca60a0aac6dc507f3de1dca365416a827d3f8bdd563e5342d0dbf4c`.
- No title update or DLC was supplied. The port starts with the base disc.

### Base and toolchain

- Base: `renut_nx_ultimate_base`, commit `67a157676304f12ddbd9c90f8eb3380a40c0d081`
  (2026-12-14), which tracks ReXGlue v0.15.0's fixes. The app's internal
  project name stays `renut` so the base's CMake and post-codegen passes find
  `generated/renut_*`.
- Codegen config is deliberately conservative: the generator's exact defaults.
  No register diet, no floating-point lookahead, no local copies. Those options
  change the C++ and must be proved against this reference first.
- The prebuilt upstream ReXGlue v0.15.0 generator writes a newer project layout
  (`sources.cmake`, no `rexglue.cmake`) and does not write the base's image
  dump. The base's own SDK generator is being built instead. On Windows this
  needs LLVM-MinGW because no MSVC is installed.
- FFmpeg patch: the SDK's MSVC FFmpeg config defines `HAVE_LIBC_MSVCRT`, so
  `libavutil/internal.h` included the MSVC-only `crtversion.h` under MinGW.
  The include and the linker pragmas are now behind `_MSC_VER` too.
- Chrono patch: LLVM-MinGW's libc++ has no
  `std::chrono::clock_time_conversion`; the SDK's fallback now covers
  `_LIBCPP_VERSION` as well as Apple libc++ and older libstdc++.

### Rust tooling

- `tools/rust/cars2ctl` is a dependency-free Rust tool (no build scripts).
  It finds the game partition, walks XDVDFS, lists and extracts files, reads
  the XEX header and hashes `default.xex`.
- Verified output: 1,983 files, 3,073,284,372 bytes, title `425607FE`, entry
  `0x82806320`, SHA-256 above.
- It builds a native Windows binary with the `x86_64-pc-windows-gnu` target and
  LLVM-MinGW. `libgcc`/`libgcc_eh` come from LLVM's compiler-rt and
  `libunwind`; `python tools/cars2_build.py rust` does this.

### Code generation

- First run with the prebuilt upstream v0.15.0 generator: 339 files in 35 s,
  one unresolved tail branch (`0x828077C8 -> 0x8280D460`). The target is now
  listed in `app/overrides.toml`.
- Second run: 339 files, no unresolved branch. That output is the upstream
  0.15 layout: it has `sources.cmake` but no `generated/rexglue.cmake`, and it
  did not write `out/renut_image.bin`. It cannot feed the base's post-codegen
  passes as it is; the base's own generator must produce the final tree.
- The generated tree is 175 MB and is not committed (`.gitignore`).

### Host generator build (stopped)

- Configured the base SDK with LLVM-MinGW 23.1.7, Ninja and native CMake:
  D3D12 and Vulkan on, Tracy off, `-march=x86-64-v2`.
- Fixed two host-only portability faults: FFmpeg's `crtversion.h` include and
  libc++'s missing `clock_time_conversion` (see above).
- The `rexglue` target reached 525 of 804 build steps before the user stopped
  the session. No `sdk/out/win-amd64/rexglue.exe` exists yet.
- The next step is to finish that build, run the base's codegen and
  `tools/post_codegen.py`, then build the NRO.

### Decisions

- The game folder lives at `../game`, outside the repository. The manifest
  points there; `tools/cars2_build.py extract` fills it from the user's ISO.
- The NRO keeps the base's fixed-config design: `cars2.toml` is the only
  settings file it reads; the game data is at
  `sdmc:/switch/cars2-nx/game_root`.
- The Switch build uses deko3d only (`REXGLUE_SWITCH_NVK=OFF`). NVK is not
  linked.
- The base's Direct3D hooks are still at Beautiful Katamari's addresses. They
  are a scaffold, not Cars 2 data. No hook is claimed to work.

### Build state at the stop

- No NRO exists.
- No Eden test was run.
- The last verified item is the disc and the Rust verifier. The code
  generator's 339-file output is from the upstream tool, not yet the base's
  tool, so the base's post-codegen passes have not been run.

### Repository

- The user asked to push everything on 2026-12-14, before a working NRO.
- Created the private repository `Bizzerowasnotavailable/cars2-nx` and pushed
  `main` at commit `7e499c27`.
- The repository has no game files and no code generated from a game. It is
  private; make it public only when the user asks and the port is ready.

## 2026-12-15

### Host tools and codegen (done)

- Finished the base SDK's `rexglue.exe` host build with LLVM-MinGW 23.1.7,
  native CMake 4.0.2 and Ninja. Host-only portability patches: `threading_win.cpp`
  (MinGW has no `__try/__except`), `d3d12_provider.cpp` (explicit `ID3D12Device`
  GUID), `xinput_input_driver.cpp` (`FARPROC` cast), `dxc_compiler.cpp`
  (`__CRT_UUID_DECL` for four DXC interfaces). Restored nine FFmpeg generated
  files the SDK build expected (`config.h`, `avconfig.h`, `ffversion.h`, the
  codec/parser/bsf/demuxer/muxer/protocol lists).
- Built SPIRV-Cross, uam, XenosRecomp, and added a host `glslangValidator`
  build (`out/glslang/StandAlone/glslangValidator.exe`), which the base only
  had a `.bat` script for. Fetched the DXC binaries from `renderbag/dxc-bin`.
- Base SDK generator: 339 files, no unresolved branches; four total function
  boundaries now declared in `app/overrides.toml` (the original `0x8280D460`
  plus three shared `li r3,0; blr` tail-target stubs, each with its branch
  evidence). `post_codegen.py` ran every step to completion: 355 generated
  files, imported-call census clean, `unhooked_d3d_check` found no D3D import
  that needs its own hook.
- Bug found and fixed in the base's `tools/gen_card_runs.py`: its statement-start
  regex matched `std::` as a label, so every `std::atomic_thread_fence(...)`
  line (9,629 lines in 166 generated files) became the invalid
  `std::{ REX_CARD_FLUSH_G(); ... }`. The regex now requires `:` not preceded
  by `:`; the generated files were repaired in place.
- `tools/cars2_build.py` is now a complete cross-platform driver (`doctor`,
  `host`, `rust`, `extract`, `codegen`, `shaders`, `switch`, `package`), plus
  `tools/deko3d_build_tools.py`. `python tools/cars2_build.py rust` builds
  `tools/bin/cars2ctl.exe` with the nightly GNU target and LLVM-MinGW; the
  Rust verifier reports the correct disc identity, title and entry point.

### Shaders (done)

- Cars 2 keeps no shader containers in `default.xex` (the existing image
  scanner found none). They live inside `.tfx` effect files in the game's zip
  archives. `tools/cars2_shader_dump.py` scans the user's game folder:
  45,801 entries in 1,862 archives, 2,492 vertex and 3,436 pixel container
  occurrences, 1,208 unique containers written to `out/renut_shader_dump`
  (0 errors).
- `tools/switch_shaders.py` ran the full chain: 1,208 shaders compiled, 0
  failed; early-alpha pass (little 31, unsupported 594); GLSL optimiser; shader
  package 24 MB GLSL into 1,655 KB `deko3d_glsl.bin`; `shader_cache_switch.cpp`
  and `spirv_cache.zst` written for the Switch build.

### Switch build and first NRO

- Configure fixes: `REX_SWITCH_OPUS=OFF` (Cars 2 uses XMA audio and has no
  Opus `.opcm`/`.xmo`; this devkitPro has no `switch-libopus`); host tools in
  CMake use the host `.exe` suffix instead of the cross target's
  `CMAKE_EXECUTABLE_SUFFIX` (empty for the Switch ELF); a host
  `glslangValidator` is built by `tools/cars2_build.py host`.
- `python tools/cars2_build.py switch` finished with exit code 0: 1,226 build
  steps, NRO at `app/out/switch/cars2-nx.nro` (75,301,156 bytes: `HOMEBREW`
  asset header, `NRO0` header, embedded GLSL package and shader cache).
  `python tools/cars2_build.py package` staged it with `cars2.toml` and
  `README.txt` in `out/package/` (no game files).
- The base's D3D hooks are still at Beautiful Katamari's addresses; nothing
  else in the game layer (input, files, audio) is bound yet. This NRO is a
  boot test, not a playable port. Renut will skip draws until Cars 2's own
  device/draw hooks are found and bound with evidence.

### Build state at this stop

- First NRO built and staged for the user's Eden emulator test (requested
  2026-12-15). No Eden test has been run here.
- Nothing has been committed or pushed since `ea8a1f7e`; these 2026-12-15
  changes wait for the user's Eden result. Local changes: host portability
  patches, `app/overrides.toml`, `app/CMakeLists.txt`,
  `app/cmake/banjo_renut_gpu.cmake`, `dxc_compiler.cpp`,
  `tools/cars2_build.py`, `tools/gen_card_runs.py`, and the new portable
  `tools/cars2_shader_dump.py`, `tools/deko3d_build_tools.py`,
  `tools/switch_shaders.py`.

## Open work, in order

1. Test the first NRO in Eden (boot test), read `rex_stderr.log` and
   `rex_crash.log`, and fix any boot problem.
2. Find and bind Cars 2's Direct3D 9 device functions. The base's hooks use
   Beautiful Katamari's addresses; Cars 2 is a different XDK build. Use the
   base's `tools/xdk_sigmatch.py` on the image dump and the generated code,
   and record every address with its evidence. Do not copy addresses.
3. Confirm the embedded shader cache and GLSL package resolve the game's own
   shaders at draw time (Renut skips draws whose shader key has no hook yet).
4. Bind input, file system paths, XAM and audio to the game's own calls.
5. Test on the user's Eden emulator, then on the console.
6. Push the waiting changes once the user confirms the NRO works; make the
   repository public when the user asks and the port is ready.

## Test plan

- Eden emulator: launch `cars2-nx.nro` with `game_root` filled, capture the
  log and a screenshot.
- A correct first milestone is the game's own boot code reaching its first
  frame, then the title screen. Gameplay is a later milestone.
- This first NRO is a boot test: expect missing rendering hooks, so a log
  showing the game's own code running (and where it stops) is the useful
  result, even if the screen is black.
