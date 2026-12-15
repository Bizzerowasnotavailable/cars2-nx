#!/usr/bin/env python3
"""Cars 2 (Xbox 360) -> Nintendo Switch: cross-platform build driver.

Runs on Windows, Linux and macOS. No PowerShell and no .bat file is used.
The user supplies the game; this repository never contains it.

  python tools/cars2_build.py doctor
  python tools/cars2_build.py host        build the host tools (rexglue, shader tools, XenosRecomp)
  python tools/cars2_build.py rust        build the optional Rust disc tool (cars2ctl)
  python tools/cars2_build.py extract --iso "path/to/Cars 2.iso"
  python tools/cars2_build.py codegen     translate default.xex to C++ and run the post-codegen passes
  python tools/cars2_build.py shaders     dump the disc's shader containers and translate them
  python tools/cars2_build.py switch      build the Switch NRO
  python tools/cars2_build.py package     copy the NRO and settings into out/package

The switch build needs devkitPro (devkitA64, libnx, deko3d) and CMake + Ninja.
The host tools need Clang 18+ (LLVM-MinGW on Windows), CMake, Ninja and git.
"""
from __future__ import annotations

import argparse
import os
import platform
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "app"
SDK = ROOT / "sdk"
GAME = ROOT.parent / "game"
DEFAULT_ISO = ROOT.parent / "original rom" / "Cars 2.iso"
TOOLCHAIN = ROOT.parent / ".toolchain"
OUT_TOOLS = ROOT / "out" / "deko3d_tools"
OUT_GLSLANG = ROOT / "out" / "glslang"
IS_WINDOWS = platform.system() == "Windows"
EXE = ".exe" if IS_WINDOWS else ""
JOBS = max(2, os.cpu_count() or 4)


def run(cmd: list, cwd: Path | None = None, env: dict[str, str] | None = None) -> int:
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


def llvm_mingw_bin() -> Path | None:
    """LLVM-MinGW's bin folder, in ../.toolchain, ../../.toolchain or $HOME/.toolchain."""
    bases = [ROOT.parent / ".toolchain" / "llvm-mingw", ROOT.parent.parent / ".toolchain" / "llvm-mingw",
             Path.home() / ".toolchain" / "llvm-mingw"]
    for base in bases:
        if not base.is_dir():
            continue
        roots = sorted(base.glob("llvm-mingw-*")) or [base]
        for root in reversed(roots):
            b = root / "bin" if (root / "bin").is_dir() else root
            for prefix in ("x86_64-w64-mingw32-", "aarch64-w64-mingw32-", ""):
                c = b / f"{prefix}clang{EXE}"
                x = b / f"{prefix}clang++{EXE}"
                if c.is_file() and x.is_file():
                    return b
    return None


def find_cmake() -> str | None:
    # Prefer a native CMake on Windows. MSYS2's CMake rewrites Windows paths and breaks
    # the devkitA64 toolchain, so it is only a last resort.
    paths = []
    for name in ("cmake", "cmake.exe"):
        path = shutil.which(name)
        if path:
            paths.append(path)
    script_dir = Path(sys.executable).parent / "Scripts"
    for name in ("cmake.exe", "cmake"):
        candidate = script_dir / name
        if candidate.is_file():
            paths.append(str(candidate))
    if IS_WINDOWS:
        for path in paths:
            if "msys" not in path.lower():
                return path
        return paths[0] if paths else None
    return paths[0] if paths else None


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


def host_compilers() -> tuple[str | None, str | None, Path | None]:
    """(C compiler, C++ compiler, compiler bin folder) for host builds."""
    cc, cxx = tool("clang", "CLANG"), tool("clang++", "CLANGXX")
    if cc and cxx and Path(cc).is_file() and Path(cxx).is_file():
        return cc, cxx, Path(cc).parent
    if IS_WINDOWS:
        b = llvm_mingw_bin()
        if b:
            return str(b / "x86_64-w64-mingw32-clang.exe"), str(b / "x86_64-w64-mingw32-clang++.exe"), b
    return cc, cxx, None


def find_clang() -> tuple[str | None, str | None]:
    cc, cxx, _ = host_compilers()
    return cc, cxx


def find_rexglue() -> Path | None:
    override = os.environ.get("REXGLUE")
    if override and Path(override).is_file():
        return Path(override)
    candidates = [
        SDK / "out" / "win-amd64" / "rexglue.exe",
        SDK / "out" / "win-amd64" / "rexglue",
        SDK / "out" / "linux-amd64" / "rexglue",
        SDK / "out" / "linux-arm64" / "rexglue",
        SDK / "out" / "mac-arm64" / "rexglue",
        SDK / "out" / "mac-amd64" / "rexglue",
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


def devkitpro_root() -> str:
    env = os.environ.get("DEVKITPRO")
    if IS_WINDOWS:
        # Git Bash rewrites DEVKITPRO=/opt/devkitpro into a Git install path
        # when it starts a native program; trust it only when the folder is real.
        if env and not env.startswith("/") and Path(env).is_dir():
            return env
        if Path("C:/devkitPro").is_dir():
            return "C:/devkitPro"
    elif env:
        return env
    return "/opt/devkitpro"


def doctor() -> int:
    print(f"repository : {ROOT}")
    print(f"platform   : {platform.system()} {platform.machine()}")
    print(f"python     : {sys.version.split()[0]}")
    print(f"game root  : {GAME} {'(found)' if GAME.is_dir() else '(missing: run extract)'}")
    print(f"default.xex: {(GAME / 'default.xex').stat().st_size if (GAME / 'default.xex').is_file() else 'missing'}")
    print(f"rexglue    : {find_rexglue() or 'missing (run host)'}")
    print(f"cmake      : {find_cmake() or 'missing'}")
    print(f"ninja      : {find_ninja() or 'missing'}")
    cc, cxx = find_clang()
    print(f"clang      : {cc or 'missing (LLVM-MinGW under ../.toolchain/llvm-mingw or clang in PATH)'}")
    devkit = devkitpro_root()
    print(f"devkitPro  : {devkit} {'(found)' if Path(devkit).is_dir() else '(missing)'}")
    print(f"git        : {shutil.which('git') or 'missing'}")
    return 0


def build_rexglue(force: bool = False) -> int:
    existing = find_rexglue()
    if existing and not force:
        print(f"rexglue already built: {existing} (use host --force to rebuild)")
        return 0
    cmake, ninja = find_cmake(), find_ninja()
    cc, cxx, cbin = host_compilers()
    if not cmake or not ninja or not cc or not cxx:
        print("host build needs cmake, ninja and clang (see doctor)", file=sys.stderr)
        return 1
    build_dir = TOOLCHAIN / "sdk-host"
    flags = "-fms-extensions" if IS_WINDOWS else ""
    if IS_WINDOWS and platform.machine().lower() in ("amd64", "x86_64"):
        flags = "-march=x86-64-v2 " + flags
    cmd = [cmake, "-S", SDK, "-B", build_dir, "-G", "Ninja",
           "-DCMAKE_BUILD_TYPE=Release",
           f"-DCMAKE_C_COMPILER={cc}", f"-DCMAKE_CXX_COMPILER={cxx}",
           "-DREXGLUE_USE_D3D12=" + ("ON" if IS_WINDOWS else "OFF"),
           "-DREXGLUE_USE_VULKAN=ON", "-DREXGLUE_ENABLE_TRACY=OFF"]
    if flags:
        cmd += [f"-DCMAKE_C_FLAGS={flags}", f"-DCMAKE_CXX_FLAGS={flags}"]
    code = run(cmd)
    if code != 0:
        return code
    code = run([cmake, "--build", build_dir, "--target", "rexglue", "-j", str(JOBS)])
    if code != 0:
        return code
    rexglue = find_rexglue()
    if not rexglue:
        print("rexglue was built but was not found", file=sys.stderr)
        return 1
    if IS_WINDOWS and cbin:
        for dll in ("libc++.dll", "libunwind.dll"):
            if (cbin / dll).is_file():
                shutil.copy2(cbin / dll, rexglue.parent / dll)
    print(f"rexglue: {rexglue}")
    return 0


def git_clone(url: str, dest: Path) -> int:
    git = shutil.which("git")
    if not git:
        print("git is required to fetch third-party sources", file=sys.stderr)
        return 1
    if dest.exists():
        shutil.rmtree(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    return run([git, "clone", "--depth", "1", url, dest])


def build_shader_tools() -> int:
    cmake, ninja = find_cmake(), find_ninja()
    cc, cxx, cbin = host_compilers()
    if not cmake or not ninja or not cc or not cxx:
        print("host build needs cmake, ninja and clang (see doctor)", file=sys.stderr)
        return 1
    flags = "-fms-extensions" if IS_WINDOWS else ""
    if IS_WINDOWS and platform.machine().lower() in ("amd64", "x86_64"):
        flags = "-march=x86-64-v2 " + flags

    def copy_dlls(folder: Path) -> None:
        if not (IS_WINDOWS and cbin):
            return
        for dll in ("libc++.dll", "libunwind.dll"):
            if (cbin / dll).is_file():
                shutil.copy2(cbin / dll, folder / dll)

    def configure(src: Path, build: Path, extra: list[str], target: str) -> int:
        cmd = [cmake, "-S", src, "-B", build, "-G", "Ninja", "-DCMAKE_BUILD_TYPE=Release",
               f"-DCMAKE_C_COMPILER={cc}", f"-DCMAKE_CXX_COMPILER={cxx}"] + extra
        if flags:
            cmd += [f"-DCMAKE_C_FLAGS={flags}", f"-DCMAKE_CXX_FLAGS={flags}"]
        code = run(cmd)
        if code != 0:
            return code
        return run([cmake, "--build", build, "--target", target, "-j", str(JOBS)])

    # 1. SPIRV-Cross (fetched source, Apache-2.0).
    spirv_src = APP / "thirdparty" / "SPIRV-Cross"
    if not (spirv_src / "CMakeLists.txt").is_file():
        code = git_clone("https://github.com/KhronosGroup/SPIRV-Cross.git", spirv_src)
        if code != 0:
            return code
    code = configure(spirv_src, OUT_TOOLS / "spirv-cross-build",
                     ["-DSPIRV_CROSS_ENABLE_TESTS=OFF", "-DSPIRV_CROSS_SHARED=OFF", "-DSPIRV_CROSS_ENABLE_C_API=OFF"],
                     "spirv-cross")
    if code != 0:
        return code
    copy_dlls(OUT_TOOLS / "spirv-cross-build")

    # 2. uam (vendored source).
    code = configure(APP / "thirdparty" / "uam", OUT_TOOLS / "uam-build", [], "uam_tool")
    if code != 0:
        return code
    copy_dlls(OUT_TOOLS / "uam-build")

    # 3. Host glslangValidator (from the SDK's glslang) for the native renderer's SPIR-V shaders.
    code = configure(SDK / "thirdparty" / "glslang", OUT_GLSLANG,
                     ["-DENABLE_GLSLANG_BINARIES=ON", "-DGLSLANG_TESTS=OFF", "-DSKIP_GLSLANG_INSTALL=ON",
                      "-DCMAKE_POLICY_VERSION_MINIMUM=3.5"],
                     "glslangValidator")
    if code != 0:
        return code
    copy_dlls(OUT_GLSLANG / "StandAlone")

    # 3. DXC binaries for XenosRecomp (from renderbag/dxc-bin, the copy XenosRecomp's upstream uses).
    dxc_dir = APP / "thirdparty" / "reblue-XenosRecomp" / "thirdparty" / "dxc-bin"
    if not (dxc_dir / "bin" / "x64" / "dxc.exe").is_file() and not (dxc_dir / "bin" / "x64" / "dxc-linux").is_file():
        tmp = Path(tempfile.mkdtemp(prefix="cars2-dxc-bin-"))
        try:
            code = git_clone("https://github.com/renderbag/dxc-bin.git", tmp / "dxc-bin")
            if code != 0:
                return code
            for sub in ("bin", "lib"):
                src = tmp / "dxc-bin" / sub
                if src.is_dir():
                    shutil.copytree(src, dxc_dir / sub, dirs_exist_ok=True)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    # 4. XenosRecomp (host shader translator), built into app/out/pc/xenos_recomp.
    xenos_build = APP / "out" / "pc" / "xenos_recomp" / "build"
    code = configure(APP / "thirdparty" / "reblue-XenosRecomp", xenos_build,
                     ["-DXENOS_RECOMP_RENUT=ON", "-DXENOS_RECOMP_DXIL=" + ("ON" if IS_WINDOWS else "OFF")],
                     "XenosRecomp")
    if code != 0:
        return code
    xenos = xenos_build / "XenosRecomp" / f"XenosRecomp{EXE}"
    if IS_WINDOWS:
        copy_dlls(xenos.parent)
        for dll in ("dxcompiler.dll", "dxil.dll"):
            src = dxc_dir / "bin" / "x64" / dll
            if src.is_file():
                shutil.copy2(src, xenos.parent / dll)
    print(f"host shader tools ready: {OUT_TOOLS}, {xenos}")
    return 0


def host(force: bool) -> int:
    code = build_rexglue(force)
    if code != 0:
        return code
    return build_shader_tools()


def extract(iso: Path, out: Path) -> int:
    out.mkdir(parents=True, exist_ok=True)
    rust = ROOT / "tools" / "bin" / f"cars2ctl{EXE}"
    if rust.is_file():
        return run([rust, "extract", iso, out])
    print("cars2ctl not built; using the Python extractor (slower, same result)")
    return run([sys.executable, ROOT / "tools" / "extract_iso.py", iso, "-o", out])


def codegen() -> int:
    rexglue = find_rexglue()
    if not rexglue:
        print("rexglue not found. Run `python tools/cars2_build.py host` or set REXGLUE.", file=sys.stderr)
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


def shaders(jobs: int) -> int:
    dump = ROOT / "out" / "renut_shader_dump"
    code = run([sys.executable, ROOT / "tools" / "cars2_shader_dump.py", "--game", GAME, "--out", dump])
    if code != 0:
        return code
    if not any(dump.glob("*.bin")):
        print(f"no shader containers found in {GAME}", file=sys.stderr)
        return 1
    return run([sys.executable, ROOT / "tools" / "switch_shaders.py", "--jobs", str(jobs)])


def configure_switch(build_dir: Path) -> int:
    cmake = find_cmake()
    ninja = find_ninja()
    if not cmake or not ninja:
        print("cmake and ninja are required for the Switch build.", file=sys.stderr)
        return 1
    devkit = devkitpro_root()
    env = dict(os.environ)
    env["DEVKITPRO"] = devkit
    cmd = [
        cmake, "-S", APP, "-B", build_dir, "-G", "Ninja",
        "-DCMAKE_BUILD_TYPE=Release",
        f"-DCMAKE_TOOLCHAIN_FILE={ROOT / 'tools' / 'switch' / 'cmake' / 'switch-devkitA64.cmake'}",
        f"-DREXSDK_DIR={SDK}",
        "-DREXGLUE_SWITCH_NVK=OFF",
        # Cars 2's sound is the Xbox 360's XMA; it has no Opus media (.opcm/.xmo),
        # so devkitPro's optional switch-libopus is not needed.
        "-DREX_SWITCH_OPUS=OFF",
        f"-DPython3_EXECUTABLE={sys.executable}",
    ]
    return run(cmd, env=env)


def switch(build_dir: Path) -> int:
    if not (APP / "generated" / "rexglue.cmake").is_file():
        print("no generated code yet: run `python tools/cars2_build.py codegen` first", file=sys.stderr)
        return 1
    code = configure_switch(build_dir)
    if code != 0:
        return code
    code = run([find_cmake(), "--build", build_dir, "-j", str(JOBS)])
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
    msvc = IS_WINDOWS and (shutil.which("cl.exe") is not None or shutil.which("cl") is not None)
    if IS_WINDOWS and not msvc:
        # No MSVC build tools: cross-link with LLVM-MinGW using Rust's GNU target.
        b = llvm_mingw_bin()
        if not b:
            print("no MSVC build tools and no LLVM-MinGW under .toolchain/llvm-mingw", file=sys.stderr)
            return 1
        cc = b / "x86_64-w64-mingw32-clang.exe"
        if not cc.is_file():
            cc = b / "clang.exe"
        rustlibs = TOOLCHAIN / "rustlibs"
        rustlibs.mkdir(parents=True, exist_ok=True)
        builtins = list((b.parent).glob("lib/clang/*/lib/windows/libclang_rt.builtins-x86_64.a"))
        unwind = b.parent / "x86_64-w64-mingw32" / "lib" / "libunwind.a"
        if not unwind.is_file():
            unwind = b.parent / "lib" / "libunwind.a"
        if not builtins or not unwind.is_file():
            print("LLVM-MinGW is incomplete (builtins or libunwind missing)", file=sys.stderr)
            return 1
        shutil.copy2(builtins[0], rustlibs / "libgcc.a")
        shutil.copy2(unwind, rustlibs / "libgcc_eh.a")
        rustup = shutil.which("rustup")
        if rustup:
            run([rustup, "target", "add", "x86_64-pc-windows-gnu", "--toolchain", "nightly"])
        env = dict(os.environ)
        env["CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER"] = str(cc)
        env["RUSTFLAGS"] = f"-L {rustlibs}"
        code = run([cargo, "+nightly", "build", "--release", "--target", "x86_64-pc-windows-gnu",
                    "--manifest-path", manifest], env=env)
        binary = ROOT / "tools" / "rust" / "cars2ctl" / "target" / "x86_64-pc-windows-gnu" / "release" / "cars2ctl.exe"
    else:
        code = run([cargo, "build", "--release", "--manifest-path", manifest])
        binary = ROOT / "tools" / "rust" / "cars2ctl" / "target" / "release" / f"cars2ctl{EXE}"
    if code != 0 or not binary.is_file():
        return code or 1
    shutil.copy2(binary, out_dir / binary.name)
    print(f"cars2ctl: {out_dir / binary.name}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("doctor")
    p_host = sub.add_parser("host")
    p_host.add_argument("--force", action="store_true")
    sub.add_parser("rust")
    sub.add_parser("codegen")
    p_shaders = sub.add_parser("shaders")
    p_shaders.add_argument("--jobs", type=int, default=JOBS)
    p_extract = sub.add_parser("extract")
    p_extract.add_argument("--iso", type=Path, default=DEFAULT_ISO)
    p_extract.add_argument("--out", type=Path, default=GAME)
    p_switch = sub.add_parser("switch")
    p_switch.add_argument("--build-dir", type=Path, default=APP / "out" / "switch")
    sub.add_parser("package")
    args = parser.parse_args()

    if args.command == "doctor":
        return doctor()
    if args.command == "host":
        return host(args.force)
    if args.command == "rust":
        return build_rust()
    if args.command == "codegen":
        return codegen()
    if args.command == "shaders":
        return shaders(args.jobs)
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
