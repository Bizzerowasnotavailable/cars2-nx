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

## 2026-12-16

### D3D hooks remapped to Cars 2 (XDK 2.0.20500.0)

- Root cause of the black screen: the base's 323 Renut D3D hooks were still at
  Beautiful Katamari's addresses. All were remapped with evidence to Cars 2
  addresses (tools/renut_hook_map and /tmp/state_map.json): device allocation
  **0x5F80**, `Device.CommandBuffer` **0x35E0** with hooked Begin/End/Run
  CommandBuffer at `0x827F1A48` / `0x827F2CF8` / `0x827F3118`, `kFormatTable`
  **0x82002BE8** (from SetDepthClear `0x827F5E20` and SetColorClear
  `0x827F63B8`), depth-clear offsets `0x2A2C`/`0x2A28` (dirty `0x300`),
  colour-clear offsets `0x2A30`/`0x2A34` (dirty `0xC0`), command-buffer ring
  fields (`0x3B64`=8, `0x3B58`=0, tiles at `0x3430`, pitch `0x346C`).
- Fixed build errors: queued delta read chunks 39 → 43;
  `GuestGetCurrentThreadId()` via PPC TLS; `XMemFree` import `sub_82212800`.
- `tools/direct_calls.py --redo`: 150,388 calls in 1 file; 638 hooked addresses
  respected.
- Added function boundary `0x82A23608` (leaf comparator called by qsort
  `0x827CBBE0` at `0x827CBCA0`); regenerated the tree and rebuilt.

### First runs with the remapped hooks

- Run 3 (`renut_003.log`): hooks active; Swapchain 1280x720; 140 game frames at
  13.97 fps, 522 draws, 261 pipeline binds; 30 `XGRegisterVertexShader ... no
  shader container` errors; fatal `Call to invalid or unregistered function at
  guest address 0x82A23608`. Screenshot still black.
- Run 4 (`renut_004.log`, after the 0x82A23608 boundary): **no fatal**; the
  game boots further, creates 1280x720 colour/depth targets, loads startup
  assets and FMV, renders 128 game frames at 12.85 fps and 297 presents, but
  **0 draws**; 9 `no shader container` errors; then hangs before/at the intro
  movie (`pixar_logo.bik`, fell back from `...\fmv\wsigned\` to
  `data_xb360\FMV\pixar_logo.bik`).
- The hang was identified from the stall dump: the main thread was stuck in
  `sub_827E9618`'s `memcpy`, called from the game's shader clone helper
  `0x8235A3F0` (path `0x82357410 → 0x8235A708 → 0x8235A568 → 0x8235A3F0`).
  That clone code reads a shader's container at `+0x368` and physical pointer
  at `+0x20`; the hooked `D3DDevice_CreateVertexShader` returned a Renut host
  `ShaderRecord` (host fields right after the D3D header), so the clone read
  garbage `virtualSize` and its `memcpy` never finished.

### Cars 2 shader object layout and hooks

- Cars 2's own `D3DDevice_CreateVertexShader` (`0x827E9750`) and
  `CreatePixelShader` (`0x827E9528`) build real guest shader objects:
  - vertex: `0x368`-byte header, physical pointer at `+0x20`, container
    virtual part at `+0x368`;
  - pixel: `0x28`-byte header, physical pointer at `+0x18`, container virtual
    part at `+0x28`.
  - container flag bit 0 is **1 for vertex shaders**, **0 for pixel shaders**
    (verified against the disc's containers: `0x102A1101`/`0x102A1111` vs
    `0x102A1100`).
  - objects and physical copies are allocated with XMemAlloc `0x82212688`
    (header attrs `0x24800000`, physical `0xB5800000`); the guest's
    `D3DResource_Destroy` frees them with XMemFree `0x82212800`
    (`0x24800000` / `0xB1800000`).
- Rewrote `CreateShaderRecord` in `hooks/shader.cpp` to build that guest object
  (XMemAlloc, zero header, copy container, copy physical, call the
  XGRegister*Shader hooks, set the `0x100000` created bit) and to keep the host
  `ShaderRecord` in `g_guest_shaders` (RegisterGuestShader) keyed by object
  address. Bound `XGRegisterPixelShader` at `0x827E7AA0` (was unhooked at a
  Katamari address). `XGRegisterVertexShader` is `0x827E9658`.
- `D3DVertexShader_Bind` is still unhooked (old Katamari `sub_8263FBD0`); the
  real Cars 2 address is not found yet. The game's own Bind now works on real
  guest shader objects, but Renut does not record bound declarations/strides.

### Shader cache gap

- `tools/cars2_shader_dump.py` scanned only 4-byte-aligned containers. Cars 2's
  `.tfx` files pack containers at any byte (e.g. `effects/text.tfx` at 1685),
  so 137 runtime shaders were missing from the cache (all captured to
  `shader_capture/` by run 4). Switched the scan to `aligned=False`:
  13,751 vertex + 13,812 pixel occurrences, **5,121 unique containers**
  (was 1,208), 0 errors; runtime hashes now match (e.g.
  `vs_59a7b14c0c9c8df8`, `ps_3458ab332a0bce63` from `startup.zip!effects/text.tfx`).
- 43 more are Flash UI pixel shaders generated at runtime (`cxadd`, `cxmul`,
  `tex0`, `ps_3_0.2.0.20500.0` strings; not found in `flash.zip`). Copied the 43
  captured containers into `out/renut_shader_dump` → 5,164 containers.

### Shader bind and fast paths (runs 5–29)

- Rebuilt the shader cache (5,164 containers) and the NRO with the guest shader
  object layout. The clone memcpy hang and `no shader container` errors were
  gone; the game reached the intro movie, but the screen stayed black.
- Cars 2 bypasses the standard Renut D3D hooks with private fast paths:
  - `0x827DFF00`: writes shader float constants straight into the GPU ring
    (SET_SHADER_CONSTANTS packet). Hooked: remember the packet payload and copy
    it into the device's `m_Constants` at the next D3D hook (`DrainConstPackets`).
  - `0x8232DFA8`: fast texture bind. It merges the texture header's fetch
    constant with a 6-word sampler override into the render context
    (`gctx+396..416`) and never calls `D3DDevice_SetTexture`. Hooked: copy the
    merged fetch words and texture pointer into the device's fetch slot.
  - `0x827E0368`: fast shader-pair setter. Hooked (`FastShaderPair_hook`): it
    writes the shaders into the device's SetVertexShader/SetPixelShader slots.
  - `0x827E0710` (BeginVertices) is now a RAW hook that calls
    `D3DDevice_BeginVertices_hook`.
- Committed `ea2b208d` (shader bind fix) so the movie draws reached the renderer.
- **Black movie frames root cause**: the game's sprite/shader-state cache
  (`0x8235A568`, reached through `0x8235A708`, handle returned) stores a 20-byte
  entry at `LoadU32(0x82CAC844) + 0x14F6C + handle*20`:
  `+0`=hash, `+4`=8226BD20, `+8`=VS VA, `+12`=vertex declaration VA,
  `+16`=PS VA. The game calls `0x8235A808(handle)` (which calls the fast shader
  pair `0x827E0368`) and never calls `D3DDevice_SetVertexDeclaration` with the
  movie declaration. Fix: in the `0x8235A808` RAW hook, read `entry+12` and call
  `native::SetVertexDeclaration(native::DeviceAt(dev_va), decl)`.
- Run 28: movie draws now use `decl=B0BF4CF0` (POSITION FLOAT3 o0, COLOR o12,
  TEXCOORD FLOAT2 o16) and show the full-screen color Pixar logo FMV at 30 FPS.
- Run 29: Pixar logo (27 s), Disney Interactive Studios logo (41 s, 43 FPS),
  then the opening 3D cutscene in the warehouse at 30 FPS (55 s screenshot).
- Run 30 (2 minutes): 300 game frames at 29.97 FPS, 544 draws, no fatal in the
  log tail. Screenshots were captured but not viewed.

### Menu after the cutscenes (run 32)

- The user's run reached the main menu after the three cutscenes, but the menu
  was mostly black with a cyan frame, a white button and scattered dots.
- The log showed 64 `[flash] ... resolve destination 82D05948/82D05998
  (1280x720 fmt 6) dropped for a fetch of other data` warnings. The fetch
  constant differed only in dword 1: `0B6C0006` (the resolve's GPU address)
  vs `AB6C0006` (the CPU address).
- Cause: the fast texture bind hook (`0x8232DFA8`) copied the merged fetch
  words from the render context (`gctx+396..416`) into the device fetch slot
  without the CPU-to-GPU address conversion that the game's ring helper
  `0x827E0108` applies to dwords 1 and 5. The renderer therefore did not find
  the resolve destination and made an empty texture from guest memory.
- Fix: convert dwords 1 and 5 with `native::GpuAddress` in the `0x8232DFA8`
  hook before storing them in the device fetch slot.
- Rebuilt and packaged; waiting for the user's test.

### Menu text: the format table (2026-12-17)

- The loading/menu UI drew its cyan frame and shapes, but its text was
  dashes: the 1024x512 R8 font atlas (created by `D3DDevice_CreateTexture`,
  written by the game's CPU through lock/unlock, read by the UI shaders
  `4D656C70` / `4D657F60` / `4D657E30`) held only short gradient dashes.
  Every glyph row was written with a stride of 12,928 (`0x3280`) bytes
  instead of 1024.
- Cause: `FormatBitsPerPixel` in `gpu/d3d/hooks/resource.cpp` read the
  format table at `0x820FA9D0`, a Katamari address. In Cars 2 that address
  holds the text "pedMedia...", so format 2 (R8) reported 101 bpp. The
  atlas got row pitch `0x3280` and base size `0x650000`, and the lock
  reported `0x3280` to the game.
- Fix: point `kFormatTable` at Cars 2's own table `0x82002BE8` (the same
  address `d3d_native_state.cpp` already uses). The table was read in a
  run: format 2 = `0x2008` (8 bpp), 3 = `0x2010` (16), 6 = `0x3020` (32),
  matching the static bits-per-pixel table.
- Verified: with the fix the lock pitch is `0x400`, the base size is 524,288
  (`0x80000`), and the loading screen draws legible text ("LOADING",
  "C.H.R.O.M.E. Training Facility", the description and the hint line).
- Commits: `8de8f551` (the fix with the temporary diagnostics in place) and
  the next commit (all temporary diagnostics removed: draw/constant/shader/
  atlas logs and the input autoskip).

### Clean build after the fix (2026-12-17)

- The clean build (no diagnostics, no input autoskip) plays the intro normally
  in Eden: Pixar logo, Disney logo, the warehouse cutscene with Finn
  McMissile, the street chase, the helicopter scene and Lightning McQueen's
  scene, all at 30 FPS with subtitles.
- Then the loading screen for "C.H.R.O.M.E. Training Facility" appears with
  legible text, and the game stops when the first gameplay frame is drawn
  (about 3 minutes after launch). Log signature: flash frame 6290, resolve
  destination `4D5E3DB4` dropped, first texture of format 26
  (16_16_16_16), "nvservices: a GPU submission of 200 gpfifo entries, the
  most so far", then no more renderer or latency logs (the present counter
  stops; the audio threads keep running).
- With the temporary diagnostics and the input autoskip the same stop came
  about 41 s after launch (the autoskip skipped the cutscenes). So the
  diagnostics did not cause it.
- Open: find what blocks at that first gameplay frame.

### Build state at this stop

- Temporary diagnostic logs and the input autoskip are removed.
- On top of `24562a34` the only change is the format table fix in
  `resource.cpp`.
- Rebuilt and packaged the NRO; committed and pushed.
- No game files in the repository.

## 2026-12-18/19

### First gameplay frame: the ZPD sample-count ring

- With the format table fix the game stopped at the first gameplay frame: the
  render thread spun for ever in `0x827E2610`.
- Cause: the game's own ZPD sample-count ring, not `D3DQuery_Issue`. The render
  thread creates 4096 32-byte blocks at thread context +616 (`0x8235B168` ->
  `0x827E3C80`), fills every word with D3D's `0xFFFFFEED` sentinel each frame
  (`0x8235B1D8` -> `0x827E25F8` -> `0x827E1AB8`), and for each check calls
  `0x827E23B0`: it writes a ring event and advances the ring. `0x8235EEA0`
  waits for the last block's ZPass_A to leave the sentinel (`0x827E2610`),
  then subtracts ZPass_A+ZPass_B of adjacent blocks.
- Fix: hook `0x827E23B0` (RAW, `AnswerZpdIssue` in `hooks/state.cpp`). After
  the game's call, answer each block the way the GPU would: zero it, write a
  growing count (1000 samples a check) to Total_A (+0) and ZPass_A (+16).
  Adjacent blocks then differ by 1000 samples and no sentinel word is left.
- Result: the game no longer stops at the first gameplay frame. The frontend
  world loads (`assets\worlds\frontend.zip`, `hollyfrontend.tszip`) and the
  title screen appears: the "Press START / (c) 2011 Disney/Pixar" text on a
  black background. Pressing Start skips the intro FMV to it.

### 3D vertex streams (still black)

- Every 3D draw read an empty vertex fetch (`fetch 95` words `00000001
  00000000`). Cars 2 never calls `D3DDevice_SetStreamSource`: it calls
  `0x8232DF38` -> runtime `0x827DFF88`, which writes a ring SET_CONSTANT
  packet (type 0x2D00) with three vertex fetch pairs (address, size).
- The `0x827DFF88` hook never ran because `tools/direct_calls.py` had
  rewritten the call at `0x8232DF90` to `__imp__sub_827DFF88`, which skips the
  hook (`tools/hook_bypass_check.py` reported the bypass). Fix: reran
  `python tools/direct_calls.py --redo` (now 363 hooked addresses, 0
  bypassed; `app/generated/renut_recomp.97.cpp` calls `sub_827DFF88`). The
  generated tree is not committed: rerun `--redo` and check
  `hook_bypass_check.py` after adding or moving hooks.
- New hook `sub_827DFF88` in `hooks/draw.cpp`: after the original call, read
  the six payload words at `ring_before+12` and mirror them into the device's
  vertex fetch constants (fetch index 95-stream, first = ((95-stream)/3)*3),
  set `StreamSources` from r5/r7/r9 (the three vertex buffer objects), and set
  `StreamStrides` from the device's bound vertex declaration
  (`layout.streams[s].guest_vertex_bytes`, fallback per-element sizes).
- Verified with `banjo_renut_diag_stream_dump_vs`: the title's draws
  (`vs 5AD88E1E61591946`, declaration `B0BF3670`) now convert real vertices.
  Stream 0: POSITION `32_32_32_FLOAT` + TEXCOORD0 `16_16`, stride 16 (e.g.
  position (-18.28, 41.80, 0.001)). Stream 1: NORMAL `10_11_11` (expanded to
  float4) + COLOR0 `8_8_8_8`, stride 8 (normal (0.796, -0.603, 0, 1)).
- The vertex and pixel shader float constants of the title draws are valid
  (logged `[vsconst]`/`[psconst]`): the vertex shader reads a projection
  matrix (rows 1.358, 2.41421, -1.00001, -0.1) and the pixel shader reads
  non-zero parameters. The `0x827DFF00` constant packet hook and the
  `0x827E0368`/`0x8235A808` shader/declaration hooks work for these draws.
- The title screen is still black behind the text. The title frame has 1282
  draws: shadow depth-only passes, the scene into a 1280x720
  `16_16_16_16_FLOAT` target `B0BF1DF0`, bloom/downsample passes, and a
  composite into `B0BF02F0` (8_8_8_8). GPU time is 2.28 ms a frame; the render
  thread takes 73 ms a frame. Open: which pass loses the 3D scene. The
  screenshots of intermediate targets (`banjo_renut_diag_show_texture`) were
  taken but not yet viewed.
- Speed problem: the fetch size word the game writes is `0x13FFFFFE` (size
  field `0x3FFFFFC` = 64 MB - 4, endian 2) for every stream. The renderer
  takes it as the stream's size (`vertex_count = size / stride` = 4,194,303
  vertices) and checks about 1.3 GB of stream data per 10 s, so the title runs
  at 1.5 fps. Open: clamp the vertex range to the index buffer's maximum
  index (or the draw's vertex count) for these streams.

### Build state at this stop

- Temporary diagnostics removed: `[fetch88]` logs in `hooks/draw.cpp` and the
  `renut_diag_vs_constants` log in `render/draw.cpp`.
- Committed and pushed: the ZPD hook (`hooks/state.cpp`) and the `0x827DFF88`
  stream hook (`hooks/draw.cpp`, with `guest/resources.h`), plus this log and
  README.
- Clean NRO rebuilt and staged. The user playtests the NROs from now on.
- No game files in the repository.

### Title's 3D scene black: which pass loses it (2026-12-19)

- Viewed the `banjo_renut_diag_show_texture` screenshots (run 109, frame
  2509): the scene resolve `4D5E3A44` and the composite `4D5E39A4` are black;
  the UI text draws after them. The linearize target `4D5E39F4` (1280x720
  `32_FLOAT`, draw 408, before the scene) is solid `FLT_MAX` (white; cyan with
  the clamp census): it is `clamp(1 / ((1 - depth) * v64.z + v64.w))` of pixel
  shader `7F07F7B6AA89F5EF`, so pixel shader constant register 64 is zero (or
  the depth is 1 and `v64.w` is 0).
- The scene draws (719..1115, 1280x720 7e3 target `B0BF1DF0`, GEQUAL, no depth
  write) use pixel shaders `D852B92F6AE73E99`, `6138E64A16C8340A` and
  `7DA542E3A81624B4`; all three read pixel shader float constants at registers
  94 and 96..108. `D852B92F6AE73E99` outputs `material * v94.x` (with
  `v96.xyz`, `v97.x`), so zero there gives black. Vertex shader
  `5AD88E1E61591946` reads only registers 1, 20-23, 36, 37, 40-42, 44-46.
- The `[psconst]`/`[vsconst]` dumps of run 109 were valid, but only covered
  registers 0-15 (PS) and 0-23 (VS), so "the constants are valid" was never
  checked for the registers the scene shaders read (64 and above).
- Read and found correct: the `0x827DFF00` hook that copies the payload into
  the device's constants, the group model (`UsedGroups`, `MakeGroupSummary`,
  `PushFloatConstantsGroups`, offsets) and the uniform bindings (0 = VS, 1 =
  PS, 2 = shared).
- Next: with `renut_diag_ps_constants` (now a comma-separated `HASH:FIRST-LAST`
  list) and the new `renut_diag_vs_constants`, dump the scene pixel shader's
  registers 25-97, the linearize pixel shader's 60-70 and the scene vertex
  shader's 36-46. Non-zero in the guest state: the upload is at fault; zero:
  the game's writes or their mirror are. NRO: `cars2-nx-constdiag.nro`.

### The constants are valid and pushed; the title after the diagnostics (2026-12-19)

- The user's run 112 (clean toml, the old `cars2-nx.nro` with the `[fetch88]`
  log): the "Press START" title loads, the screen is black, 1.7-2.3 fps (19-24
  game frames per 10 s), render thread 42-72 ms a frame, GPU 0.05-0.3 ms a
  frame, about 1,250 draws a frame; the XMA audio data arrives late (up to
  1.2 s), so the audio is choppy; 64 `[flash]` drop warnings.
- Run 113 (the `constdiag` NRO, my own Eden run with the diagnostic cvars in
  `cars2.toml`): the guest device holds valid values at every register the
  title's shaders read: `D852B92F6AE73E99` c25..c97 (c94 = (0.225 0 0.2 0.2),
  c96 = (0.054965 0.054965 0.0549717 0), c97 = (1 0 0 0)), `7F07F7B6AA89F5EF`
  c64 = (0.1 10000 -99999 100000). Bug found and fixed: the time slots of the
  constant diagnostics were one shared static, so `[vsconst]` never logged in
  run 113; now each cvar has its own slots.
- Run 114 (`[vsconst]` working): vertex shader `5AD88E1E61591946` c36..c46 is
  valid too (c36/c37 = 0, the UV scroll speeds). Screenshots of the title with
  `banjo_renut_diag_show_texture`: the frame is black, the linearize target
  `4D5E39F4` is solid cyan (clamped), the scene resolve `4D5E3A44` is black,
  `4D5DFA70` is yellow: the same as run 109, so the values do not change the
  result.
- Run 115 (a temporary `[pushg]` log in `PushFloatConstantsGroups`): the
  float constant pushes at the title carry the groups at registers 64 and up
  with the right values (e.g. PS group 16: (0.1 10000 -99999 100000), pending
  all groups, not tracked). So the group model and the push input are right.
  Open: whether the shader reads the pushed values (the PS uniform buffer
  binding at slot 1, next to the push) or whether the sampled depth in the
  linearize shader is out of range.
- The push log is removed again; the constant diagnostics (list form and
  `renut_diag_vs_constants`) stay. The clean NRO is rebuilt as `cars2-nx.nro`
  in the SD folder (the `constdiag` NROs are removed); `cars2.toml` is clean.

### The upload ring, the hand-overs and the texture size push (2026-12-20)

- Runs 118-119 (my Eden runs with `banjo_deko3d_push_constants = false`, the
  upload ring for the scene constants; 119 also `renut_constants_by_group =
  false`): the title is the same as with the pushes: the frame is black with
  "Press START", the linearize target `4D5E39F4` is solid cyan (98.6% of its
  pixels (0,255,255)), the depth resolve `4D5E3814` the large grey wedge
  image, the scene resolve `4D5E3A44` black. The ring path pushes no scene
  constants at all, so losing the pushed constants at offsets of 1024 bytes
  and up is not the cause of the black 3D scene.
- Run 120: `banjo_deko3d_depth_handover = false`, `banjo_deko3d_color_handover
  = false`, `banjo_deko3d_depth_handover_sampled = false` and
  `banjo_deko3d_depth_handover_readonly = false`: no change. The 10 s report
  shows the hand-overs never trigger at the title (0 resolves not drawn, 0
  binds of a target's image, 0 images taken at a whole clear).
- The depth prepass does draw (the depth resolve has real gradients), but the
  cyan is the clamp census of pixel shader `7F07F7B6AA89F5EF`: the clamp
  bounds are `-flt_max` and `flt_max` (SharedConstants `flt_max` = v[83].w,
  FLT_MAX in every draw), so the census fires at nearly every pixel only when
  `1 / ((1 - d) * v64.z + v64.w)` is NaN: the depth sample `d` is NaN. The
  depth texture `4D5E3814` holds finite values (the wedges). `7F07` is the
  only title shader with a tsx read (`g_UboTexSize.v[65]`, the texel step and
  reciprocals of its depth texture), pushed at offset 1040 bytes, the one
  push above 1024 bytes left in the ring path.
- Experiment (my build, not kept): `bindTextures` in
  `thirdparty/plume/plume_deko3d_commands.cpp` pushed the whole texture size
  buffer (1536 bytes) from offset 0 whenever a tsx entry changed. The depth
  resolve image changed (a bright pinwheel instead of the darker shards) and
  `4D5E39F4` stayed solid cyan, `4D5E3A44` black, the title frame black with
  "Press START" (run 127). The texSize pushes do affect the depth resolve's
  sampling, but do not explain the NaN linearize. The experiment is reverted;
  the tree is at `8b70483d` again.
- Pressing "m" (Start) on the "Press START" screen leads to no menu within
  20 s in either constant path; the main menu (C.H.R.O.M.E. Missions with its
  neon panels, run 116) appeared only in an unattended run at about 162 s.
  Run 126 (push path, no presses) reached the title at 229 s and stayed on
  "Press START" after 80 s; runs 124-125 (with the three "m" presses and 80 s
  idle) stayed on "Press START" in both paths. Whether the main menu needs
  the ring path is not proven, so `dist/switch/cars2-nx/cars2.toml` is
  unchanged.
- The clean NRO is rebuilt and deployed with the clean `cars2.toml`.

### The depth test is the cause of the black 3D scene (2026-12-20)

- Run 139 (a build with the depth test off, `desc.depthEnabled = false`; the
  earlier probe build added a description of the fullscreen pass): the
  loading screen shows its textured 3D background, and the title frame (1282
  draws, 1.57 fps) shows the 3D scene: the teal ribbed tunnel panels and the
  red spheres. With the depth test on, the scene resolve `4D5E3A44` and the
  composite `4D5E39A4` are black. So the scene draws (719..1115, depth test
  GEQUAL, no depth write, dc 00700762) are rejected by the depth test.
- The title frame's pass order (frame 1497, `[drawlog]`): 0..5 memexport;
  clear flags 30 clears depth `B0BF1570` to 0.0; 6..401 the depth prepass into
  `B0BF1570` (396 draws, 391 of vertex shader `5BFF81FE660F1C2C`, dc
  00708767: GEQUAL, depth write on); resolve depth `B0BF1570` -> `4D5E3814`
  (flags 14); 402..407 `B0BF1770`; 408..412 bloom; a clear flags A0 (colour
  `B0BF02F0` yellow, stencil 0; it does not clear depth); 413..416 fullscreen
  draws into `B0BF02F0` with depth `B0BF1570` attached (dc 00708765 /
  00700261 / 00700265: ZENABLE off, ZWRITE on for 413, 415 and 416); 417..710
  a 640x360 pass; 713..716 128x128; 717; 718 depth-only dc 00700706 (compare
  NEVER, a no-op); 719..1115 the scene into `B0BF1DF0` with depth `B0BF1570`
  (dc 00700762: GEQUAL, no write); 1116..1252 overlays; 1253 composite;
  1278..1281 UI text.
- Runs 141-142 (diagnostic builds, frame 1500, `[vsmat]` and the viewport log):
  the prepass draws 6..396 (VS `5BFF81FE`, world matrix rows c36..c38) and
  the scene draws 719..1115 (397 draws, 9 vertex shaders, world matrix rows
  c40..c42) read the same view-projection rows c20..c23; all 92 unique prepass
  world matrices are among the scene's 95; viewport and scissor are 0 0 1280
  720, the host viewport depth range is 1..0, the depth remap constant v94 is
  (0, 0) for both. The GLSL of the prepass vertex shader
  (`vs_5BFF81FE660F1C2C.glsl`) and of the scene vertex shader
  (`vs_5AD88E1E61591946.glsl`) compute the clip position with the same rows and
  the same operations. So the transforms, the viewport and the shader math
  agree; a constant or matrix fault is ruled out.
- Run 143 (`desc.depthWriteEnabled = (dc & 4) && (dc & 2)`, the D3D9 rule that
  ZWRITE is ignored while ZENABLE is off): the title is still black. The
  fullscreen draws 413/415/416 with ZWRITE on and ZENABLE off are not the
  cause.
- Run 144 (`desc.depthFunction = ALWAYS` for draws without a depth write,
  depth test still enabled): the title's 3D scene renders again (the teal
  tunnel, red spheres), so the depth comparison is what rejects the scene,
  not a broken depth target binding.
- Run 145 (the prepass vertex shader GLSL nudged with `gl_Position.z +=
  0.000001 * gl_Position.w`, shader package and NRO rebuilt, base GLSL hash
  `eaef60d9787454c0` confirmed in `deko3d.log`): the title is still black. The
  mismatch is larger than 1e-6 in NDC depth, or the depth target at scene time
  is not the prepass depth.
- Run 146 (`banjo_renut_diag_show_texture = "4D5E3814@64,..."`, title period):
  the depth resolve image shows bright radial streaks that converge at the
  centre (the tunnel's vanishing point). 73.5 % of its pixels are 0; the rest
  range from 0.5 to 1.0 after the 64th power, i.e. the raw host depth of the
  tunnel geometry is about 0.96..1.0. The depth resolve shader
  (`depth_resolve.hlsli`) writes the raw host depth value. A reversed depth
  range (z 1..0, GEQUAL) would give host depth = 1 - z_ndc, about 0.0034 at
  this view; the values near 1.0 look like z_ndc itself. Not yet explained;
  next: check which depth transform the host target really receives, and
  whether the scene draws' depth differs by a real bias (a run with
  `rr6_depth_bias = false` was started but stopped before any result).
- All diagnostic source edits and the temporary shader edits are reverted.
  The clean NRO is rebuilt and deployed with the clean `cars2.toml`: SHA-1
  `942514535caeb3625571bd48cc7c6894ad098fa7` (it differs from the earlier clean
  NRO `196a199f...` only in build stamps: 49 bytes).

## 2026-12-24

### The title scene, the main menu and the skinned cars render

- Run 160 (renut_160, first run with the changes below): the title screen
  renders its 3D scene: the tunnel and the globe, with "Press START" and
  "(c) 2011 Disney/Pixar", at 23-24 fps (10 s reports after the load: 231 game
  frames, 22.95 fps; 238 frames, 23.75 fps). Before this day the title's 3D
  scene was black and the frame ran at 1.6 fps.
- Run 161 (renut_161, 44 scripted presses): title, the main menu "C.H.R.O.M.E.
  Missions" with the 3D tunnel and Francesco Bernoulli, then the menu
  selection ("C.H.R.O.M.E. Basic Training / New Agent Training") and the
  loading screen "LOADING C.H.R.O.M.E. Basic Training (London)" with its text;
  19-21 fps. No gameplay yet.
- Run 163 (renut_163): main menu with Francesco Bernoulli, then Mater; 19-23
  fps. Run 165 (renut_165, the final build with `banjo_renut_draw_log` on, so
  the full draw path): reached the menu at about 75 s; 17-23 fps on the menu;
  no error and no device loss. Runs 160-165 log 0 "draw waits for memexport
  results" (the 560 ms mid-frame wait is gone); 90 % of the draws come from
  whole-buffer copies.
- Which single change fixed the black title scene is not isolated by an A/B
  test. The depth prepass and the scene draws now get the strides the game
  binds: `D3DVertexShader_Bind` at `0x827F5B48` is hooked, and the game binds
  one position-only declaration with strides 12, 16 and 24 for the depth
  prepass and the shadow maps. Before, the strides were guessed from the
  declaration's elements per stream. The earlier depth-test finding (the
  scene draws rejected by GEQUAL against the prepass depth) is still
  recorded above.

### Changes

- Shader code for emulators (`cars2_emulator_shaders`: auto, on or off; auto is
  on when `splGetConfig(HardwareType)` fails, as on Eden, and off on a
  console). Eden's shader translator (seen in e6bedeeef9) cannot build a
  pipeline with PRMT, with FMUL's power-of-two scale in FMZ mode, or with a
  clip distance read in a geometry shader. It skipped 29 graphics pipelines of
  the title, its two rectangle lists under a clip plane, and
  `stream_convert_cs`, so skinned meshes read garbage vertices; run 162 lost
  the GPU at 75.6 s ("Device loss occurred!"). With the mode on:
  - uam writes no PRMT (flag 1 off) and no folded power-of-two scale (new
    flag 1073741824, uam patch 16 in `PATCHES.md`). Checked on 430 of Cars 2's
    shaders: 35 scaled FMULs -> 0, PRMT 0, DKSH 2,797,824 -> 2,798,080 bytes;
    with the default flags all 430 are byte-identical. The DKSH cache file in
    the SD folder is `deko3d_shaders_f1073743294.bin` (2.4 MB).
  - Host shaders compile at run time from their GLSL (`Deko3DOptions::
    hostShaderDksh = false`), not from the build's DKSH.
  - Geometry shaders carry no clip distance (`gs_no_clip` in `pipeline.cpp`).
  - `stream_convert_cs.hlsl` is rewritten: constant indices for the two
    export buffers, one decoder for all formats (was a switch written out 25
    times: 400 KB of SPIR-V in Eden, more than 1.5 min in AMD's compiler), and
    the four-word swap and component pick with selects. The same values.
- Real vertex buffer sizes (`guest/stream_sizes.h`, hooks on the mesh record
  builder `0x82349D08` and the stream hook `0x827DFF88`). The game writes one
  size, 64 MB - 4, in two permanent stream headers, and declares a skinned
  mesh's memexport window as index count times stride, over memory that is
  not the buffer's. The mesh record holds the real size of each stream
  (record = mesh + 128: stream addresses +4/+8, strides +16/+18 halfwords,
  skinned source +52/+56/+64, blocks +260, vertex count at block +20); the
  stream hook cuts the fetch size word to it. The stream hook also reads its
  packet words from the end of the ring (`ring - 36`): the call can move to a
  new ring segment before it writes.
- `D3DVertexShader_Bind` at `0x827F5B48` (the form with Flags) is hooked: it
  records the declaration and the stream strides of each shader. The stream
  hook uses those strides; `0x8235A808` clears the device declaration when the
  shader has a bind.
- Skinning texel nudge (`XenosRecomp/shader_common.h`, `texelToUV1D/2D/3D`):
  1.5/1024 of a texel added to the coordinate. Cars 2's skinning reads row r
  of bone b's matrix at (b, r) of a 41x3 texture, where the coordinate is an
  exact texel edge; after the division and the GPU's multiply by the size it
  can fall on the texel before (AMD returned the wrong one for 121 of 123;
  Xenia saw it on NVIDIA). Before the nudge the menu car was a skewed thin
  polygon (run 158); after it the menu cars render with correct skinning
  (Francesco Bernoulli, Mater).
- Memexport formats at registers 32 and up. Cars 2's memexport shaders write
  from c36-c49, past the c0-c30 the old code looked at, so the generic
  pipeline packed every value through the switch over all formats (7,000
  phis in Eden's SPIR-V, two minutes in AMD's compiler).
  `SasrtExportFormatWords` now takes the first non-zero word of the 7
  `memExportConstants` words; the word index goes in bits 24-26 of
  `sasrt_words[9]` (constant 946, and 941 is masked to its low 24 bits),
  `deko3d_glsl_opt.py` handles registers 32 and up (`g_cars2ExpWord`), and
  the export format words [8]-[11] and [7] bit 2 stay in the generic pipeline
  key (`ExportWord`, `kExportWord7`). Pipeline lists are version 10; a
  converted list leaves out memexport jobs that lack their formats.
- Draw log additions (under `banjo_renut_draw_log`): mode control, alpha test
  and color control words, and per stream the draw range, fetch address and
  size, strides and whether an export supplies it; the memexport wait warning
  names the texture or stream that caused it.

### Build state at this stop

- Source: the 14 changed files above and the new `guest/stream_sizes.h`.
- NRO built: `out/package/cars2-nx.nro`, 83,759,396 bytes, SHA-1
  `b4802be2d118404fb961bb81e739a49fd98f7998`; deployed to the SD folder with
  the clean `cars2.toml`.
- The shader package was rebuilt with the `pass_expfmt` change (5,164
  shaders, 98 MB -> 6,211 KB GLSL).
- Runs 160, 161 and 163-165: no device loss; run 162 lost the GPU (see above).
  64 `[flash] frame ... resolve destination 4D5E3DB4 (640x360 fmt 26) dropped
  for a fetch of other data` warnings at the menu remain. The audio was not
  checked in these runs. (Corrected 2026-12-25: this line said that none of
  the runs 160-165 lost the GPU. This build can hang the GPU; see 2026-12-25.)

## 2026-12-25

### The loading screen and the menu cars are correct

- Loading screen between the opening cutscene and the main menu ("C.H.R.O.M.E.
  Training Facility"): it was missing parts of its Flash shapes. The game's
  Flash renderer (`0x827AE0B8`) draws them with
  `D3DDevice_DrawIndexedVerticesUP` at `0x827E1158`, which was not hooked, so
  the draws never reached the renderer. With the hook the screen is complete:
  frame, world map, Professor Z, gear and tip text (run 173 on the GPU; again
  on a CPU-only Vulkan driver, run 190).
- Main menu: the wheels of the purple car (Holley Shiftwell) showed on top of
  the body. The car's draws used wrong shader constants in the depth prepass.
  The game fills its constants in the GPU ring through `0x827DFF00`; the hook
  copied them out at a later D3D call, when a newer packet could already have
  overwritten them. The hook now returns the address of the device's own
  constant registers, so the game writes them there and nothing is copied. The
  game's call that clears the device's "changed" marks before the draw
  (`0x8235AB78`) is hooked and does nothing. The renderer's own check
  (`banjo_renut_snapshot_deltas_verify`, Null renderer) finds 0 of 1.07 million
  draws with old constants; without the second hook it finds 153,613 of
  486,351. The wheels are behind the body in runs 171, 173, 195 and 202.
- The `[flash] ... dropped for a fetch of other data` warnings do not appear
  any more in runs 184-195.

### Basic Training loads and its game loop runs (no picture yet)

- Run 186 (240 s, Eden's Null renderer: the game and the renderer's CPU work
  run, nothing is drawn): the game leaves the "C.H.R.O.M.E. Basic Training"
  loading screen, loads `tutorial.tszip` and the tutorial's sound banks and
  runs to the end of the test. The first 10 s run at 16 fps, because shaders
  are compiled at their first use; after that it holds the 60 fps cap with
  about 275-295 draws a frame.
- Nobody has seen a gameplay frame yet, on the GPU or on the CPU driver.
  Milestone 14 is therefore partial, not done.

### First tutorial played (user's report)

- On 2026-12-25 the user ran the build in Eden's SD card on the real GPU and
  played the first tutorial: it has little or no graphical problems and runs at
  15-25 fps. I did not see this run; no screenshot was kept. Its log
  (`renut_214.log`, 11:28:58-11:32:12) shows 10 s windows of 13-33 fps on the
  boot and title screens (render thread busy 0.9-6.3 ms a frame), then a 4.25
  fps window at 1,105 draws a frame, then 13-27 fps with 6-24 ms busy a frame,
  130-460 draws a frame and 2,088 memexport draws (about 8 a frame) in the
  last 10 s. The level keeps the menu's memexport load.
- Milestone 14 (first gameplay picture) is therefore done, and milestone 15
  (gameplay) is partial.

### Speed

- CPU side of the menu, measured with the Null renderer: 20-24 fps before the
  two changes below (runs 176, 177), 31-42 fps after them (runs 185, 187,
  192). This is not what a player gets; it only shows that the CPU limits less
  than before. The changes:
  - `rex_spin_hint`: the Xenon's spin-wait hint (`db16cyc`) yielded the core
    each time, and the yield's backoff turned a short wait for a lock into 8 ms
    of sleep or more. On the Switch one hint in 100 yields now, the others are
    a short pause.
  - The texture bind hook (`0x8232DFA8`) returns at once when the slot already
    has that texture and sampler, as the game's own function does.
- Real GPU (the test PC's AMD card, Eden at half resolution, 640x360): the menu
  ran at 28 fps, then 19 fps in run 195, and at 31 fps, then 26 fps in run 202,
  with the GPU 86-95 % busy. The earlier builds ran at 17-23 fps at full
  resolution (runs 165-171). So the menu is limited by the GPU, also at half
  resolution, and is **not at a playable frame rate yet**.
- One captured menu frame has 1,360 draws, 46 resolves, 21 clears and 1.56
  million indices; its largest targets are 1280x720 and one 1024x2048 shadow
  map. That is little work for this card; where the time goes is below.
- `cpu_profiler_switch.cpp`: the CPU profiler now takes samples under Eden,
  which reports 0 CPU ticks for every thread but the caller.

### What keeps the GPU busy in the menu

- Run 205 (the build of run 202, half resolution 640x360, guarded, 75 s, no
  hang): the menu ran at 33.6, 31.7 and 31.4 frames/s in the 5 s windows from
  50 to 65 s, then at 20.4 and 19.0 frames/s. The GPU work was 19-43 ms a
  frame.
- A temporary Vulkan layer (not in the repo) timed every render pass and copy
  on the GPU with timestamps. In the menu, 60.5-70.5 s:
  - `PASS 640x360 f51+D32S8` (RGBA8 colour and D32S8 depth) is the largest
    cost: 43.7 passes and 159.9 draws a frame, 23.0 ms a frame. In the
    captured frame (50.1 ms), 12 of its 45 such passes hold one memexport draw
    each (skinning): 0.5-12.3 ms each, 26.2 ms in all.
  - `between` (copies, dispatches and barriers outside a pass) is second:
    16.3 ms a frame, 90 buffer copies (55 MB), 13.5 dispatches. After 11 of
    the 12 single-draw export passes there are 2 buffer copies of 4,096 KB
    together: 0.95-2.1 ms each pair, 13.7 ms in the frame.
  - The scene's own pass `PASS 640x360 rgba16f+D32S8` draws 820 draws a frame
    in 1.23 ms. Every other pass costs less than 0.6 ms a frame.
- CPU-only tests on 2026-12-25 (Eden's Null renderer and llvmpipe, no real
  GPU; the runner kept the NRO in a separate SD folder, `switch/cars2-test`,
  and swapped `cars2.toml` for the length of the run, because the game reads
  its settings and writes its logs under `switch/cars2-nx` wherever its NRO
  is):
  - The renderer records the export draws with the rasterizer off already:
    in a llvmpipe title-screen run the sasrt GPU round count of
    `sasrt_gpu_export_raster_discard` (132 per 10 s) equals
    `sasrt_gpu_export_no_point_gs`, and `sasrt_gpu_skip_inert_draws` alone is
    0. Eden's source hands that state to Vulkan
    (`rasterizerDiscardEnable`); it was not measured in a running Eden. If it
    works, the pass cost is the vertex work and the exports only.
  - Skinning (memexport) draws are all point lists (primitive 1, about 1,500
    vertices a draw). With the diagnostic `sasrt_gpu_diag_export_dupes` on
    and tagged with the renderer's frame number (`TextureFrameLocked`; this
    port never advances the diagnostic's own `g_sasrt_game_frames`, so it
    counted repeats across frames before), a Null run (menu at 19-49 fps,
    Basic Training at the 60 fps cap) logs 2,310-6,650 memexport draws per
    10 s in the menu and 4,635-10,038 per 10 s in Basic Training (8-17 a
    frame), with **0 repeats within a frame**: every export draw of a frame
    has its own inputs (vertex shader, draw call, stream sizes, float, bool
    and loop constants, vertex fetch constants; the vertex data is not
    compared). With the old frame tag the same diagnostic counted 99.6-100 %
    repeats: those are the same draws again in later frames (the menu
    re-skins the same meshes each frame with the same inputs, into new
    windows), not repeats inside one frame.
  - The two copies after each export pass do not come from the renderer's
    own copy calls: a temporary diagnostic at every `copyBufferRegion` site
    in `render/draw.cpp` logged none of 256 KB or more in a llvmpipe
    title-screen run in which the timing layer saw the 4,096 KB pairs. The
    layer shows each pair as two copies from a 4,259,840-byte buffer into a
    4,194,304-byte buffer whose sizes sum to 4 MiB (2,560,000 + 1,634,304;
    2,756,608 + 1,437,696). What issues them is in "The
    copy pairs and the export loops" below.
- What the 4 MiB copy pairs are, and the change against them: "The copy pairs
  and the export loops" below. The plan to copy the result of a repeated
  skinning draw instead of running the draw again has no target: no skinning
  draw repeats within a frame (see above). Reusing a result from an earlier
  frame would also need a check of the vertex data, which the export
  signature does not make.

### The export passes and copies of one menu frame, in detail

- From the real-GPU half-resolution menu frame dump (`cars2tmp/g4/frame.txt`,
  frame 1517, 50.1 ms; the same frame the 26.2 ms and 13.7 ms above come
  from): the frame starts with 12 export draws (index counts 18, 36, 50, 50,
  73, 88, 200, 1359, 2344, 2527, 5053, 5733), each in its own Vulkan command
  buffer: a small copy (the seed, 0.28-134 KB) before, then its own
  `PASS 640x360 f51+D32S8` (load op LOAD for colour and depth), then a 4 MiB
  copy pair. 11 pairs follow the 12 passes in that frame; the 12th export
  draw's pair is not in the frame.
- The cost does not follow the vertex count. The two draws with pipeline
  handle `...dc720` (2,527 and 5,733 vertices; windows 59.23 and 134.4 KB =
  24 bytes a vertex) cost 8.2 ms and 12.3 ms: 20.5 ms of the 26.2 ms. The
  other ten passes (16 bytes a vertex) cost 0.50-1.18 ms each: about 0.5 ms
  floor plus about 0.1 us a vertex, the console's figure in the sasrt notes
  (120 ns a point). 5,053 vertices with pipeline `...ded40` cost 1.18 ms.
  So the two slow passes follow their pipeline (shader), not their size.
- The 11 copy pairs after the passes cost 13.7 ms in that frame (0.95-2.1 ms
  a pair; the pairs after the two slow passes cost 2.0-2.1 ms). A segment of
  1 dispatch and 11 copies of 12,280 KB together costs 3.66 ms.
- The llvmpipe title dump (`cars2tmp/lp1/vkt.txt`, frame 899) shows the same
  shape: each export pass in its own command buffer with a small copy before
  and the 4 MiB pair (4,259,840-byte buffer into a 4,194,304-byte buffer)
  after. In that run the two slow passes were 5,053 and 2,527 vertices with
  other pipeline handles: llvmpipe's pass times do not name the GPU's slow
  shader.

### The copy pairs and the export loops

- **Cause of the copy pairs** (from the sources of Eden `e6bedeeef9` and
  deko3d; not traced in a running Eden): `DkBarrier_Full` writes a
  `SetReference` command. Eden answers it with `SignalReference`, which
  downloads every buffer range the GPU wrote since the last time to the CPU
  and submits once more. Eden counts a storage buffer that a shader can write
  as written over its whole bound range, and renut bound its export,
  readback, converted-stream and fetch-data buffers whole, 4 MiB each. So a
  full barrier after an export draw copies 4 MiB or more. The runs below fit
  this: with the two changes the pairs are gone.
- Two changes in `render/draw.cpp`, each with a key (default on):
  - `cars2_gpu_small_export_buffers`: those buffers start at 512 KB on deko3d
    and grow when a frame needs more (logged as `[cars2] ... grows from`).
  - `cars2_gpu_pending_seed_compute`: an export window's start content that
    comes from an earlier window is copied by a compute dispatch
    (`fetch_copy_cs`) and not by the copy engine. The copy engine needed a
    full barrier before and after.
- Measured on the CPU-only runners:
  - Title on llvmpipe, from 119 s on: 1.4-1.7 MB of buffer copies a frame
    (runs `s21` and `s31`, half resolution), against 30-33 MB before (run
    `lp1`, full resolution). No 4 MiB pair is left; the largest copy is
    512 KB in `s21` and 572 KB in `s31`. While the title loads there are
    still single copies of up to 16 MB. The title picture is right in both
    runs.
  - Menu on the Null renderer (run `n20`): 0 engine buffer copies; 3.2 full
    barriers a frame, against 9.1 before (run `c5`).
- **The export loops.** Each value that a skinning shader exports ran three
  loops in its GLSL (pack the components, find the window, store the words)
  over arrays indexed at run time. The new pass `expflat` in
  `tools/deko3d_glsl_opt.py` writes the same work as straight-line code. All
  707 exports in the 168 export shaders had one shape and are rewritten:
  - loops in uam's TGSI for the 168 shaders: 2,828 before, 0 after;
  - scratch memory of the shaders without draw constants: 6-12 KB a warp
    before, 0 after (with the draw constants set it was 0 already);
  - the slow draws' shader with its draw constants: 18 loops and 27,072 bytes
    before, 0 loops and 24,064 bytes after.
  - `tools/expflat_check.py` runs the old and the new GLSL text on random
    inputs and compares every stored word: 168 shaders, 50,400 runs, 0
    differences. It finds 11 of 12 errors put in on purpose; the 12th does
    not change a result (a negative float converts to 0 with or without the
    `max`).
  - The pass leaves constant 944 (`sasrt_gpu_export_window_ubo`) without an
    effect in these shaders: there is no window array any more.
- Measured with the build that has both the copy changes and `expflat`:
  - Run `s31` (llvmpipe, 145 s): the title is right, 0 failed shader
    compiles, no device loss.
  - Run `n30` (Null, 135 s, the script to Basic Training): no crash, 9 shader
    compiles at run time, 0 failed, 0 engine buffer copies. It was **not
    confirmed** that this run reached Basic Training.
- **Still a guess:** that the loops are why the two slow passes cost 8-12 ms.
  Their cost on the real GPU was not measured again, and llvmpipe's times say
  nothing about it.
- The gain on the real GPU: see the next section.

### The user's real-GPU runs of these changes

The user played the build with the copy changes and `expflat` (`0c5789e4...`)
in Eden on the real GPU: the first tutorial and a race. No GPU hang and no
wrong picture was reported. Eden's resolution setting was 1x when it was read
after the runs. The logs (10 s windows):

| Part | Frames a second | Before |
|---|---|---|
| First tutorial (`renut_230.log`) | 46-60 | 15-25 |
| Menu (`renut_231.log`) | 25-48 | 19-33 (half resolution) |
| Countdown before the race (`renut_231.log`) | 17-19 | not measured |
| Race (`renut_231.log`) | 29-37 (the user saw about 40) | not measured |

- The menu, the countdown and the race are now limited by the **render
  thread**, not by the GPU. Its time a frame fits 4.6 ms + 7.2 us a draw +
  0.79 ms a skinning (memexport) draw (12 windows, r2 0.97). The countdown has
  41-54 skinning draws a frame, the race 23-28, the menu 6-16.

### The user's runs of the newest build

The user played the newest build (`18b5978b...`: base shaders in the NRO,
single export read, `expflat`, copy changes) in Eden on the real GPU on
2026-12-25 (`renut_247.log`, 15:35-15:43; `renut_248.log`, 15:59). The user's
report: "performance improved a lot, there are still some slowdowns in some
areas".

- 0 "a draw waits" lines and 0 device-loss lines in both logs; `eden_log.txt`
  has no device loss. Windows's list of old GPU reports was not checked again.
- Frames a second (10 s windows): `renut_247.log` 46 windows, 13.4-60.0 fps,
  median 38.7; `renut_248.log` 58 windows, 13.9-60.2 fps, median 36.6. Which
  window is which part of the game was not read out for this note.
- The CPU time of the exports on the real GPU is in the `memexport GPU work`
  lines; it was not read out for this note.

### The FPS counter off

- The FPS counter is reNut's Dear ImGui overlay (`FpsOverlayDialog`, key
  `banjo_show_fps`, default on). The port's UI thread made an ImGui frame
  every 16 ms and the overlay drew the counter over every frame.
- Change: `banjo_show_fps = false` in `app/katamari_switch_defaults.toml`,
  the settings file compiled into the NRO. `banjo_show_fps = true` in
  `cars2.toml` turns the counter back on.
- Check on llvmpipe (CPU only, run `f1`, 140 s, to the title and the
  cutscene): 0 errors, 0 waits, 0 device loss; the screenshot has no counter
  (earlier screenshots showed "2 FPS" in the top-left corner).
- The user's real-GPU runs had `frame_cap = "30"` in `cars2.toml`:
  - `renut_249.log` (the build before, counter on): 50 windows, 13.5-30.0
    fps, median 29.5.
  - `renut_251.log` (counter off): 37 windows, 13.7-30.0 fps, median 29.2.
  - `renut_252.log` (counter off): 85 windows, 13.7-30.0 fps, median 29.3.
  - `renut_253.log` (counter off, 3 min 12 s): 18 windows, 13.6-28.8 fps,
    median 24.1.
  - No "a draw waits" line and no device loss in the three runs.
- The counter off did not change the frame rate: with the 30 fps cap both
  builds hold close to 30 fps in most windows, and the render thread is the
  limit. The user tested the two builds and said the change is good.

### Hangs: draws that waited for the shader compiler

- Every long stop in the two logs with the render thread busy was a draw that
  waited for uam, the shader compiler: 125 waits, 13.9 s in the race run (one
  frame of 5.4 s at the countdown) and 3.5 s in the tutorial run. A draw whose
  own shader variant is not ready takes the shader's base variant meanwhile;
  these waits were for the base variants themselves, which nothing had
  compiled yet. Once in the cache file, they do not come back.
- Fix: `tools/cars2_base_dksh.py` compiles the base variant of each of the
  1,603 different game shaders on the PC, plus the 24 variants with constants
  that a draw cannot do without (gamma targets, export registers), and the
  build puts them into the NRO (2.1 MB). Key `cars2_base_shaders` (default
  on). All 125 shaders of the logs are in the package.
- Measured (Null renderer, **empty** shader cache, start to the level, run
  `n41`): 15 waits, 0.9 s in all, every one in the first 17 seconds (the
  port's own helper shaders). In the run before the 24 extra variants it was
  24 waits and 4.8 s.
- The code from the PC and from the game was compared for 352 shaders: 295 are
  the same byte for byte, 57 are not. The cause of the 57 is not known. It is
  not the quick first compile of a waiting draw: 30 of the 57 are not among
  the waits in the logs.
- The picture with these shaders (llvmpipe, **empty** shader cache, run
  `s45`): the title scene is right (tunnel, globe, logo, text, reflections).
  The menu, the tutorial and a race were not looked at with them.

### The CPU time of a skinning draw

- Cause (from Eden's sources, not traced in a running Eden): a CPU read from
  memory that the GPU wrote does not take Eden's fast path; each such load is
  a call into the emulator. The renderer read every export window about eight
  times that way (a copy, the compares, the write-back to the game's memory).
- Change: key `cars2_export_read_once` (default on; only under an emulator).
  The results are copied out once, 32 bytes at a time, and the rest works on
  the copy.
- Measured on llvmpipe (title scene, 84-156 skinning draws in 10 s, five
  windows each): reading, comparing and writing takes 0.30 ms a skinning draw
  with it (run `s46`) and 0.85 ms without it (`s47`). The user's real-GPU logs
  gave 0.79 ms a draw before the change. **The gain on a real GPU is not
  measured.**
- Preparing the draw is not the cost: 0.02 ms each (Null, `n41`).

### Loading screens

- A CPU profile (`banjo_cpu_profiler`, Null, run `n41`) of the level's loading
  screen: the thread that draws spends 90 % of the slow frames asleep, in the
  game's own loop at `0x82356240`. It waits there for the loading thread's
  next picture and shows the last one again after 60 ms (constant at
  `0x8210F538`). So 33 and 62 ms a frame are the game's design; the picture
  moves when the loading thread, 83 % busy with the game's own code, gives a
  new one. No single function of it takes more than 2 %.
- The first 30 seconds are a Bink movie decoded by the game's main thread (97
  % busy).
- One stop of 1.5-1.7 s before the title stays: game code on both threads
  (the Flash menu is built there).

### Frame cap

- `frame_cap = "30"` in `cars2.toml` caps the game, for a console at stock
  clocks. The key came with the base. The default "Game" is no cap here: Cars
  2 asks for immediate presentation. Checked on the Null renderer in the level: 58.6 fps
  without it (`n41`), 29.8 fps with it (`n43`, median 33.4 ms). Not checked on
  a console.
- The user's real-GPU runs with the cap (`renut_249.log`, `renut_251.log`,
  `renut_252.log`): median 29.2-29.5 fps, up to 30.0, and 13.5-13.7 fps in
  the slow windows. Runs 247 and 248, without the cap, went up to 60 fps.

### GPU hangs on the test PC

- Seven test runs hung the PC's GPU (Windows `LiveKernelEvent` 141, a GPU
  engine timeout; `Device loss occurred!` in Eden's log): runs 93, 113, 155,
  162, 170, 175 and 209. Run 170 used the 2026-12-24 code with a frame
  capture, run 175 a diagnostic build made between two of the changes above.
- Run 209 (the build of run 202, half resolution, guarded, with the timing
  layer): Eden logged `Device loss occurred!` 46.4 s after start and Windows
  logged `LiveKernelEvent` 141 at 11:10:32. The test script saw the device
  loss at 46.9 s and ended Eden. The game's log covers 38 s (11:09:46-11:10:24);
  it ends with an EDRAM resolve warning and two image heap chunks.
- The cause is not proven. The earlier suspicion (meshes torn over the whole
  screen by the overwritten constants) does not explain run 209: that build
  has the constant fix and the renderer's self-check finds no stale constants
  in it.
- Runs 195, 202 and 205 (75 s each) did not hang, but run 209 did. Short runs
  do not prove that the problem is gone. Test runs on the real GPU are
  therefore short and end by themselves when the GPU stays fully loaded for a
  second or when Eden reports the device loss.
- Windows still lists 14 of these reports again and again (686 entries since
  2026-12-15), so a new entry in the Application log need not be a new hang;
  the dump's name has the real date. Seven are code 141, from 2026-12-18 21:55 to
  2026-12-25 11:10 (run 209). Five are older than these notes' first entry
  (dumps of 2026-11-08, 2026-11-26 and 2026-12-11; codes `a1000001`, `1a8`,
  `1b8`; one more pair of `1a8` and `1b8` is from 2026-12-25 08:43).

### The test PC's power-off on 2026-12-25

This is not one of the GPU hangs above.

- Measured (Windows logs, read again after the restart):
  - The PC went off without a shutdown during a CPU-only run (Eden with
    llvmpipe, with the logging layer `vkt3.dll`). The game's log ends at
    12:59:15.894; the next start logged Kernel-Power 41 at 12:59:55.
  - That event has bugcheck code 0. There is no BugCheck event, no
    `MEMORY.DMP`, and `C:\Windows\Minidump` is empty, although Windows is set
    to write a dump.
  - There is no display driver event and no hardware error (WHEA) event from
    12:30 to 13:10, and no GPU report newer than run 209 (11:10).
  - The same kind of event (Kernel-Power 41, bugcheck 0) is logged on
    2026-11-24 at 18:40, before these notes' first entry.
- What follows from that: the power was cut suddenly. It was not a blue
  screen, and nothing points to the GPU driver.
- Still a guess: power supply or heat under full CPU load. llvmpipe ran with 6
  threads at that time. Temperatures and voltages were not logged, and the
  event does not name a cause.
- Since then the test runner keeps the load low: Eden runs at below-normal
  priority on 3 logical CPUs (llvmpipe) or 6 (Null), and the runner stops a
  run when the CPU stays over 96 % for more than 15 s or less than 5 GB of
  memory is free. Builds run at below-normal priority on 4 logical CPUs. Five
  runs of 72-146 s (`n20`, `s20`, `s21`, `n30`, `s31`) and three builds ended
  without a power-off. That does not prove that it cannot happen again.

### Build state at this stop

| Build | Where | SHA-1 | Tested on |
|---|---|---|---|
| Newest: the FPS counter off | `app/out/switch/cars2-nx.nro` and Eden's `switch/cars2-dev/cars2-nx.nro` (the build before, counter on, is `cars2-dev/cars2-nx-fps-on.nro`), 85,516,580 bytes | `c30d75ed6fedd34e0c988f8b33d0db57943e2b6d` | llvmpipe, 140 s, to the title and the cutscene (`f1`, `renut_250.log`): no counter in the screenshot, 0 errors. The user's real-GPU runs (`renut_251.log`, `renut_252.log`, `renut_253.log`, `frame_cap = "30"`): 30 fps in most windows, no shader wait, no device loss |
| Before it: also the base shaders in the NRO and the single export read | Eden's `switch/cars2-dev/cars2-nx-fps-on.nro`, 85,516,580 bytes | `18b5978bd20fff7878cad16ce49474cc9d1bea78` | Null, 70 s, empty shader cache (`n50`): no crash, 15 waits. Title scene on llvmpipe (`s45`). The user's real-GPU runs (`renut_247.log`, `renut_248.log`, `renut_249.log`): no shader wait, no device loss |
| Before it: copy changes and `expflat` | Eden's `switch/cars2-test/`, 83,366,180 bytes | `0c5789e47f8af50e853dbe4d6cc3e492fe20b2f6` | the user's real-GPU runs: first tutorial, menu, race |
| Old: loading screen fix, wheel fix, simplified hooks | `out/package/` and Eden's `switch/cars2-nx/`, 83,759,396 bytes | `0431000c9609eec295c483fea2f1b6649c81cdb1` | same source as the build of runs 202 and 209 (209 hung the GPU) |

- All the builds read `cars2.toml` and the shader cache in `switch/cars2-nx/`.
  The user's `cars2.toml` (`eebbfc17...`) has `frame_cap = "30"` since run
  249; runs 247 and 248 had no cap. `game_root` in `cars2-dev` and
  `cars2-test` is a link (junction) to the one real copy: remove the link
  first when you delete such a folder.
- The newest build (`c30d75ed...`) comes from the source of the current
  commit on `main` (2026-12-25): the source of `18b5978b...` plus
  `app/katamari_switch_defaults.toml` with `banjo_show_fps = false`. It was
  built before the commit, so its log line says `6dbd283d01+changes`. The
  source of `18b5978b...` is the commit before it (`6dbd283d`):
  `render/draw.cpp`, `backend/video.h`, `banjo_renut_deko3d.cpp`,
  `banjo_renut_gpu.cmake`, `dist/switch/cars2-nx/cars2.toml`,
  `tools/deko3d_glsl_opt.py`, `tools/switch_shaders.py`,
  `tools/cars2_base_dksh.py` and `tools/expflat_check.py`.
- After an update run `python tools/cars2_build.py shaders` before the build:
  the `expflat` text and the base shaders are made there (the base shaders
  take about 7 minutes the first time and need Python 3.14).
- The hooks at `0x827E1158` and `0x8235AB78` need the post-codegen pass
  `tools/direct_calls.py` to see them: generated code from before 2026-12-25
  calls the game's functions directly and goes past the hooks
  (`python tools/hook_bypass_check.py` finds such calls). Run
  `python tools/cars2_build.py codegen` again after an update.
- The audio, save files and a console were not tested.
- Temporary test files (not in the repo, `C:/Users/Charlie/AppData/Local/Temp/cars2tmp`):
  `runt.py` (the CPU-only runner), `cold.sh` and `warm.sh` (a run with an
  empty or the player's shader cache; the player's is put back after it), the
  timing layer `layer2`, the logging layer `layer3`, the run folders named
  above, and the shader set and package from before `expflat`
  (`glsl_opt_old/`, `renut_switch_old/`).

## Open work, in order

Where the frame rate stands on the test PC's GPU: "The user's real-GPU runs of
these changes" and "The user's runs of the newest build" above. The game is
playable there: the menu, the first tutorial and a race. Slowdowns stay in
some areas (the menu, loading screens and the race countdown), and there the
renderer's CPU thread is the limit, not the GPU. CPU-only runners cannot give
real-GPU speeds: they show commands, counts, and that the picture did not
change.

1. Find where the newest build still slows down, from the user's logs
   (`renut_247.log`, `renut_248.log`; with `frame_cap = "30"`: `renut_249.log`,
   `renut_251.log`, `renut_252.log`, `renut_253.log`; with the cap on, a gain
   above 30 fps cannot show in the logs): the `memexport GPU work` lines (CPU
   time of the exports), the render-thread time a frame, and a CPU profile
   (`banjo_cpu_profiler = true`). The user tests the GPU builds; each change
   has a key in `cars2.toml` to switch it off (`cars2_base_shaders`,
   `cars2_export_read_once`, `cars2_gpu_small_export_buffers`,
   `cars2_gpu_pending_seed_compute`). The `expflat` shaders have none: compare
   with the old NRO.
2. If the countdown is still slow after item 1: the CPU time of a skinning
   draw was 0.79 ms on the render thread, 32-43 ms a frame there (41-54
   draws). The single export read is made against this. Take a CPU profile of
   the countdown on the real GPU (`banjo_cpu_profiler = true`) to see what is
   left.
3. Copy the previous frame's result for skinning draws that repeat with the
   same inputs. Measured: in the menu all 12 export draws repeat every frame.
   Not known: the gain at the countdown and in a race (moving cars change the
   matrices). The signature does not compare vertex and index data, so a safe
   version needs a check that the fetched data did not change. Check: extend
   `sasrt_gpu_diag_export_dupes` to count "same inputs as the previous frame"
   on Null runs to the menu and to Basic Training; a self-check under
   llvmpipe.
4. Find the cause of the GPU hangs (7 in runs 93-209), or show with longer
   runs that they are gone. The PC's power-off is a separate problem without
   a proven cause (see its section); keep the test load low.
5. Check the other menu entries and missions, the garage and free play; fix
   the rendering gaps seen there.
6. Check audio (XMA music, speech, effects; it was choppy before the 2026-12-24
   changes and was not checked since) and save files.
7. CPU speed: profile-guided and link-time optimisation, the audio threads on
   core 3.
8. Test on the console, with and without `frame_cap = "30"`.

If the GPU becomes the limit again (at a higher resolution, or on the
console): the export passes are recorded with the game's 640x360 target bound
although the rasterizer is off, and each has its own pass. Drawing them
without a target, or several in one pass, was not tried. The passes were not
timed again after `expflat`.

## Test plan

- Eden emulator: launch `cars2-nx.nro` with `game_root` filled, capture the
  log and a screenshot.
- A correct first milestone is the game's own boot code reaching its first
  frame, then the title screen. Gameplay is a later milestone.
- This first NRO is a boot test: expect missing rendering hooks, so a log
  showing the game's own code running (and where it stops) is the useful
  result, even if the screen is black.
