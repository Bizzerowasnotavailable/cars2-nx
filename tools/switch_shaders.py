#!/usr/bin/env python3
"""The Switch build's game shaders, without PowerShell: a portable port of
tools/switch_shaders.ps1 for Cars 2 (Windows, Linux and macOS).

  python tools/switch_shaders.py [--root DIR] [--jobs N]

Inputs (all made from the user's own disc, never in the repository):
  out/renut_shader_dump/   the shader containers (tools/renut_shader_dump.py)
  app/out/pc/xenos_recomp/ XenosRecomp built for the host
  out/deko3d_tools/        SPIRV-Cross and uam (tools/deko3d_build_tools.py)

Steps:
  1. XenosRecomp with BANJO_HLSL_DUMP_ONLY dumps the pixel shaders' HLSL.
  2. tools/renut_early_alpha.py writes the alpha-tested shaders' early-alpha copies.
  3. tools/pgr3_no_fallthrough.py trims the switch fallthrough blow-up.
  4. XenosRecomp with BANJO_HLSL_OVERRIDE and BANJO_DEKO3D_SPIRV_DIR compiles every
     shader to deko3d SPIR-V and writes the shader cache for the Switch table.
  5. tools/deko3d_shaders.py: SPIRV-Cross -> GLSL -> uam DKSH check.
  6. tools/deko3d_glsl_opt.py and tools/deko3d_shader_package.py:
     app/out/renut_switch/deko3d_glsl*.{bin,cpp}; tools/cars2_base_dksh.py:
     deko3d_base_dksh*.{bin,cpp}, so that no draw waits for the shader compiler.
  7. tools/renut_switch_shader_cache.py: app/out/renut_switch/shader_cache_switch.cpp.
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "app"


def run(cmd: list[str], env: dict[str, str] | None = None) -> None:
    print("> " + " ".join(str(c) for c in cmd), flush=True)
    r = subprocess.run([str(c) for c in cmd], cwd=str(ROOT), env=env)
    if r.returncode != 0:
        sys.exit(f"command failed with exit code {r.returncode}: {cmd[0]}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", type=Path, default=ROOT, help="repository root")
    parser.add_argument("--jobs", type=int, default=max(2, os.cpu_count() or 4))
    parser.add_argument("--original", action="store_true", help="write unoptimised GLSL only, package nothing")
    parser.add_argument("--skip-cache", action="store_true", help="skip renut_switch_shader_cache.py")
    args = parser.parse_args()

    root = args.root.resolve()
    exe = root / "app" / "out" / "pc" / "xenos_recomp" / "build" / "XenosRecomp" / ("XenosRecomp.exe" if os.name == "nt" else "XenosRecomp")
    common = root / "app" / "thirdparty" / "reblue-XenosRecomp" / "XenosRecomp" / "shader_common.h"
    dump = root / "out" / "renut_shader_dump"
    work = root / "out" / ("deko3d_shaders_original" if args.original else "deko3d_shaders")
    pkg = root / "app" / "out" / "renut_switch"
    early = work / "early_alpha_hlsl"
    spirv = work / "spirv"
    pc_cache = root / "app" / "out" / "pc" / "renut_gpu" / "shader_cache.cpp"

    if not exe.is_file():
        sys.exit(f"no {exe}: build XenosRecomp first (python tools/cars2_build.py host-tools)")
    if not common.is_file():
        sys.exit(f"no {common}")
    if not dump.is_dir() or not any(dump.glob("*.bin")):
        sys.exit(f"no shader containers in {dump}: run tools/renut_shader_dump.py --image out/renut_image.bin --out out/renut_shader_dump")
    for name, tool in (("SPIRV-Cross", root / "out" / "deko3d_tools" / "spirv-cross-build" / ("spirv-cross.exe" if os.name == "nt" else "spirv-cross")),
                       ("uam", root / "out" / "deko3d_tools" / "uam-build" / ("uam.exe" if os.name == "nt" else "uam"))):
        if not tool.is_file():
            sys.exit(f"no {name} at {tool}: run python tools/deko3d_build_tools.py")

    for d in (early, spirv):
        if d.exists():
            shutil.rmtree(d)
        d.mkdir(parents=True)
    pc_cache.parent.mkdir(parents=True, exist_ok=True)

    py = sys.executable
    base_env = dict(os.environ)

    # 1. HLSL dump of the pixel shaders.
    env = dict(base_env, BANJO_HLSL_DUMP_ONLY="1")
    run([exe, dump, work / "early_alpha_pass1.cpp", common, early], env=env)

    # 2. Early-alpha copies.
    run([py, root / "tools" / "renut_early_alpha.py", early], env=base_env)

    # 3. Trim switch fallthrough blow-up.
    if not args.original:
        hashes = root / "tools" / "pgr3_no_fallthrough_hashes.txt"
        cmd = [py, root / "tools" / "pgr3_no_fallthrough.py", early]
        if hashes.is_file():
            cmd += ["--hash-file", hashes]
        run(cmd, env=base_env)

    # 4. deko3d SPIR-V and the shader-cache source.
    env = dict(base_env, BANJO_HLSL_OVERRIDE=str(early), BANJO_DEKO3D_SPIRV_DIR=str(spirv))
    run([exe, dump, pc_cache, common], env=env)

    # 5. SPIR-V -> GLSL -> DKSH.
    cmd = [py, root / "tools" / "deko3d_shaders.py", "--spirv", spirv, "--out", work, "--jobs", str(args.jobs)]
    if args.original:
        cmd.append("--no-uam")
    run(cmd, env=base_env)

    # 6. GLSL passes and package.
    run([py, root / "tools" / "deko3d_glsl_opt.py", "--in", work / "glsl", "--out", work / "glsl_opt"], env=base_env)
    if args.original:
        return 0
    run([py, root / "tools" / "deko3d_shader_package.py", "--glsl", work / "glsl_opt", "--out", pkg], env=base_env)

    # Cars 2 (2026-12-25): the variants a draw would wait for, compiled for the NRO (about 7 minutes the first time).
    run([py, root / "tools" / "cars2_base_dksh.py", "--glsl", work / "glsl_opt", "--work", work / "base_dksh",
         "--out", pkg, "--jobs", str(args.jobs)], env=base_env)

    # 7. Switch shader cache from the cache XenosRecomp wrote under app/out/pc.
    if not args.skip_cache:
        run([py, root / "tools" / "renut_switch_shader_cache.py", "--pc", root / "app" / "out" / "pc"], env=base_env)
    print(f"shaders ready: {pkg}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
