#!/usr/bin/env python3
"""Cars 2 (Xbox 360) -> Nintendo Switch: cross-platform build driver.

Runs on Windows, Linux and macOS. No PowerShell and no .bat file is used.
The user supplies the game; this repository never contains it.

  python tools/cars2_build.py doctor
  python tools/cars2_build.py extract --iso "path/to/Cars 2.iso"
  python tools/cars2_build.py codegen
  python tools/cars2_build.py switch
  python tools/cars2_build.py package

The switch build needs devkitPro (devkitA64, libnx, deko3d) and CMake + Ninja.
The host tools (code generator, shader translator) need Clang 18+.
"""

from __future__ import annotations

import argparse
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "app"
SDK = ROOT / "sdk"
GAME = ROOT.parent / "game"
DEFAULT_ISO = ROOT.parent / "original rom" / "Cars 2.iso"


def run(cmd: list[str], cwd: Path | None = None, env: dict[str, str] | None = None) -> int:
    printable = " ".join(str(c) for c in cmd)
    print(f"> {printable}", flush=True)
    result = subprocess.run([str(c) for c in cmd], cwd=str(cwd) if cwd else None, env=env)
    if result.returncode != 0:
        print(f"command failed with exit code {result.returncode}", file=sys.stderr)
    return result.returncode


def tool(name: str, env_name: str | None = None) -> str | None:
    if env_name and os.environ.get(env_name):
        return os.environ[env_name]
    return shutil.which(name)


def find_rexglue() -> Path | None:
    override = os.environ.get("REXGLUE")
    if override and Path(override).is_file():
        return Path(override)
    candidates = [
        SDK / "out" / "win-amd64" / "rexglue.exe",
        SDK / "out" / "win-amd64" / "rexglue",
        SDK / "out" / "install" / "win-amd64" / "bin" / "rexglue.exe",
        SDK / "out" / "install" / "linux-amd64" / "bin" / "rexglue",
        SDK / "out" / "install" / "mac-arm64" / "bin" / "rexglue",
        SDK / "out" / "install" / "mac-amd64" / "bin" / "rexglue",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    found = shutil.which("rexglue")
    return Path(found) if found else None


def find_cmake() -> str | None:
    # Prefer a native CMake. MSYS2's CMake rewrites Windows paths and breaks
    # the devkitA64 toolchain, so it is only a last resort.
    for name in ("cmake", "cmake.exe"):
        path = shutil.which(name)
        if path and "msys2" not in path.lower():
            return path
    script_dir = Path(sys.executable).parent / "Scripts"
    for name in ("cmake.exe", "cmake"):
        candidate = script_dir / name
        if candidate.is_file():
            return str(candidate)
    return shutil.which("cmake")


def find_ninja() -> str | None:
    path = shutil.which("ninja")
    if path:
        return path
    script_dir = Path(sys.executable).parent / "Scripts"
    for name in ("ninja.exe", "ninja"):
        candidate = script_dir / name
        if candidate.is_file():
            return str(candidate)
    return None


def find_clang() -> tuple[str | None, str | None]:
    cc = tool("clang", "CLANG")
    cxx = tool("clang++", "CLANGXX")
    if cc and cxx:
        return cc, cxx
    llvm = ROOT.parent / ".toolchain" / "llvm-mingw"
    if llvm.is_dir():
        roots = sorted(llvm.glob("llvm-mingw-*"))
        if roots:
            base = roots[-1]
            for prefix in ("x86_64-w64-mingw32", "aarch64-w64-mingw32"):
                c = base / "bin" / f"{prefix}-clang.exe"
                x = base / "bin" / f"{prefix}-clang++.exe"
                if c.is_file() and x.is_file():
                    return str(c), str(x)
            c = base / "bin" / "clang.exe"
            x = base / "bin" / "clang++.exe"
            if c.is_file() and x.is_file():
                return str(c), str(x)
    return cc, cxx


def doctor() -> int:
    print(f"repository : {ROOT}")
    print(f"platform   : {platform.system()} {platform.machine()}")
    print(f"python     : {sys.version.split()[0]}")
    print(f"game root  : {GAME} {'(found)' if GAME.is_dir() else '(missing: run extract)'}")
    print(f"default.xex: {(GAME / 'default.xex').stat().st_size if (GAME / 'default.xex').is_file() else 'missing'}")
    print(f"rexglue    : {find_rexglue() or 'missing (build the SDK or run setup)'}")
    print(f"cmake      : {find_cmake() or 'missing'}")
    print(f"ninja      : {find_ninja() or 'missing'}")
    cc, cxx = find_clang()
    print(f"clang      : {cc or 'missing'}")
    devkit = os.environ.get("DEVKITPRO") or ("C:/devkitPro" if platform.system() == "Windows" else "/opt/devkitpro")
    print(f"devkitPro  : {devkit} {'(found)' if Path(devkit).is_dir() else '(missing)'}")
    return 0


def extract(iso: Path, out: Path) -> int:
    out.mkdir(parents=True, exist_ok=True)
    rust = ROOT / "tools" / "bin" / ("cars2ctl.exe" if platform.system() == "Windows" else "cars2ctl")
    if rust.is_file():
        return run([rust, "extract", iso, out])
    print("cars2ctl not built; using the Python extractor (slower, same result)")
    return run([sys.executable, ROOT / "tools" / "extract_iso.py", iso, "-o", out])


def codegen() -> int:
    rexglue = find_rexglue()
    if not rexglue:
        print("rexglue not found. Build sdk (see tools/setup.py) or set REXGLUE.", file=sys.stderr)
        return 1
    if not (GAME / "default.xex").is_file():
        print(f"missing {GAME / 'default.xex'}: extract your own disc first.", file=sys.stderr)
        return 1
    (ROOT / "out").mkdir(exist_ok=True)
    env = dict(os.environ)
    env["REXSDK_DIR"] = str(SDK)
    env["REXGLUE_DUMP_IMAGE"] = str(ROOT / "out" / "renut_image.bin")
    code = run([rexglue, "codegen", "--ignore-stamp", "renut_manifest.toml"], cwd=APP, env=env)
    if code != 0:
        return code
    return run([sys.executable, ROOT / "tools" / "post_codegen.py"], cwd=ROOT, env=env)


def configure_switch(build_dir: Path) -> int:
    cmake = find_cmake()
    ninja = find_ninja()
    if not cmake or not ninja:
        print("cmake and ninja are required for the Switch build.", file=sys.stderr)
        return 1
    devkit = os.environ.get("DEVKITPRO") or ("C:/devkitPro" if platform.system() == "Windows" else "/opt/devkitpro")
    env = dict(os.environ)
    env["DEVKITPRO"] = devkit
    cmd = [
        cmake, "-S", APP, "-B", build_dir, "-G", "Ninja",
        "-DCMAKE_BUILD_TYPE=Release",
        f"-DCMAKE_TOOLCHAIN_FILE={ROOT / 'tools' / 'switch' / 'cmake' / 'switch-devkitA64.cmake'}",
        f"-DREXSDK_DIR={SDK}",
        "-DREXGLUE_SWITCH_NVK=OFF",
        f"-DPython3_EXECUTABLE={sys.executable}",
    ]
    return run(cmd, env=env)


def switch(build_dir: Path) -> int:
    code = configure_switch(build_dir)
    if code != 0:
        return code
    code = run([find_cmake(), "--build", build_dir, "-j", str(max(2, (os.cpu_count() or 4)))])
    if code != 0:
        return code
    nro = build_dir / "renut.nro"
    if nro.is_file():
        target = build_dir / "cars2-nx.nro"
        shutil.copy2(nro, target)
        print(f"NRO: {target} ({target.stat().st_size} bytes)")
        return 0
    print("build finished but renut.nro was not produced", file=sys.stderr)
    return 1


def build_rust() -> int:
    cargo = shutil.which("cargo")
    if not cargo:
        print("cargo is not installed: install Rust from https://rustup.rs", file=sys.stderr)
        return 1
    manifest = ROOT / "tools" / "rust" / "cars2ctl" / "Cargo.toml"
    out_dir = ROOT / "tools" / "bin"
    out_dir.mkdir(parents=True, exist_ok=True)
    if platform.system() == "Windows" and not shutil.which("link.exe"):
        llvm_root = ROOT.parent / ".toolchain" / "llvm-mingw"
        roots = sorted(llvm_root.glob("llvm-mingw-*")) if llvm_root.is_dir() else []
        if not roots:
            print("no MSVC linker and no LLVM-MinGW: unpack llvm-mingw under ../.toolchain/", file=sys.stderr)
            return 1
        base = roots[-1]
        cc = base / "bin" / "x86_64-w64-mingw32-clang.exe"
        if not cc.is_file():
            cc = base / "bin" / "clang.exe"
        rustlibs = Path(os.environ.get("TEMP", ".")) / "cars2-rustlibs"
        rustlibs.mkdir(parents=True, exist_ok=True)
        builtins = list((base / "lib" / "clang").glob("*/lib/windows/libclang_rt.builtins-x86_64.a"))
        unwind = base / "x86_64-w64-mingw32" / "lib" / "libunwind.a"
        if not builtins or not unwind.is_file():
            print("LLVM-MinGW is incomplete (builtins or libunwind missing)", file=sys.stderr)
            return 1
        shutil.copy2(builtins[0], rustlibs / "libgcc.a")
        shutil.copy2(unwind, rustlibs / "libgcc_eh.a")
        run([cargo, "+nightly", "target", "add", "x86_64-pc-windows-gnu"]) if shutil.which("rustup") else None
        env = dict(os.environ)
        env["CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER"] = str(cc)
        env["RUSTFLAGS"] = f"-L {rustlibs}"
        code = run([cargo, "build", "--release", "--target", "x86_64-pc-windows-gnu", "--manifest-path", manifest], env=env)
        binary = ROOT / "tools" / "rust" / "cars2ctl" / "target" / "x86_64-pc-windows-gnu" / "release" / "cars2ctl.exe"
    else:
        code = run([cargo, "build", "--release", "--manifest-path", manifest])
        binary = ROOT / "tools" / "rust" / "cars2ctl" / "target" / "release" / ("cars2ctl.exe" if platform.system() == "Windows" else "cars2ctl")
    if code != 0 or not binary.is_file():
        return code or 1
    shutil.copy2(binary, out_dir / binary.name)
    print(f"cars2ctl: {out_dir / binary.name}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("doctor")
    sub.add_parser("rust")
    sub.add_parser("codegen")
    p_extract = sub.add_parser("extract")
    p_extract.add_argument("--iso", type=Path, default=DEFAULT_ISO)
    p_extract.add_argument("--out", type=Path, default=GAME)
    p_switch = sub.add_parser("switch")
    p_switch.add_argument("--build-dir", type=Path, default=APP / "out" / "switch")
    sub.add_parser("package")
    args = parser.parse_args()

    if args.command == "doctor":
        return doctor()
    if args.command == "rust":
        return build_rust()
    if args.command == "codegen":
        return codegen()
    if args.command == "extract":
        return extract(args.iso, args.out)
    if args.command == "switch":
        return switch(args.build_dir)
    if args.command == "package":
        nro = APP / "out" / "switch" / "cars2-nx.nro"
        if not nro.is_file():
            print("no NRO yet: run `python tools/cars2_build.py switch` first", file=sys.stderr)
            return 1
        dist = ROOT / "dist" / "switch" / "cars2-nx"
        out = ROOT / "out" / "package"
        if out.exists():
            shutil.rmtree(out)
        shutil.copytree(dist, out)
        shutil.copy2(nro, out / nro.name)
        print(f"package: {out}")
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
