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

## Open questions

- Which XDK build produced Cars 2? The XEX's imports and library versions will
  say. This decides the D3D device layout.
- Is there an on-disc title update? The image carries `$SystemUpdate`, which is
  a system update, not a game title update. No TU package was supplied.
- The game reads its data through the Xbox 360 file APIs; the SDK maps those
  to the `game_root` folder. Check every path the game asks for in the log.
