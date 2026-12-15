#!/usr/bin/env python3
"""Cross-platform replacement for tools/deko3d_build_tools.sh.

Builds the PC-side tools the deko3d shader chain needs into out/deko3d_tools:
  - SPIRV-Cross (fetched from github.com/KhronosGroup/SPIRV-Cross when missing)
  - uam (app/thirdparty/uam, target uam_tool)

Also builds XenosRecomp and fetches the DXC binaries it needs.
Run `python tools/cars2_build.py host` to build the SDK generator too.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cars2_build  # noqa: E402

if __name__ == "__main__":
    sys.exit(cars2_build.build_shader_tools())
