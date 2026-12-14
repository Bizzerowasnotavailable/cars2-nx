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

## Open work, in order

1. Finish `rexglue` host build and run the base's codegen + `post_codegen.py`.
2. Build the SPIRV-Cross and uam host tools, then the Switch NRO with
   devkitA64. The first NRO is a boot test, not a playable port.
3. Find and bind Cars 2's Direct3D 9 device functions. The base's hooks use
   Beautiful Katamari's addresses; Cars 2 is a different XDK build. Use the
   base's `tools/xdk_sigmatch.py` on the image dump and the generated code,
   and record every address with its evidence. Do not copy addresses.
4. Dump every shader container from the disc, translate them, and build the
   deko3d shader package. Renut skips draws whose shader is missing.
5. Bind input, file system paths, XAM and audio to the game's own calls.
6. Test on the user's Eden emulator, then on the console.
7. Make the repository public when the user asks and the port is ready.

## Test plan

- Eden emulator: launch `cars2-nx.nro` with `game_root` filled, capture the
  log and a screenshot.
- A correct first milestone is the game's own boot code reaching its first
  frame, then the title screen. Gameplay is a later milestone.
