#!/usr/bin/env python3
"""Dump Cars 2's Xbox 360 shader containers from the user's own game folder.

Cars 2 stores its shader containers inside the compressed zip archives of the
game folder (assets/*.zip, data_xb360, ...), not in default.xex. This walks
every archive, validates each Xbox 360 shader container with the same rules
as tools/renut_shader_dump.py, and writes it as <out>/{vs,ps}_<xxh3_64>.bin,
the name Renut's renderer looks shaders up by.

  python tools/cars2_shader_dump.py --game ../game --out out/renut_shader_dump

Nothing here is committed: the dump is game data and stays in out/.
"""
from __future__ import annotations

import argparse
import collections
import os
import re
import struct
import sys
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import xxhash  # noqa: E402
from renut_shader_dump import SHADER_MAGIC, find_shader_headers  # noqa: E402

# Extensions that never hold shaders (textures, audio, video, UI): skipped
# unless --all is given.
SKIP_EXT = {".tstream", ".dds", ".png", ".fnt", ".swf", ".bik", ".fsb", ".fev", ".lua", ".txt", ".xml"}


def scan_buffer(data: bytes) -> list[tuple[int, int, str]]:
    """Returns (offset, length, kind) for each valid container in data."""
    found = []
    # Cars 2's .tfx effect files pack containers at any byte offset (text.tfx: 1685).
    for o in find_shader_headers(data, aligned=False):
        virt, phys = struct.unpack_from(">II", data, o + 4)
        end = o + virt + phys
        if end > len(data):
            continue
        kind = "vs" if struct.unpack_from(">I", data, o)[0] & 1 else "ps"
        found.append((o, virt + phys, kind))
    return found


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--game", required=True, help="extracted game folder (holds default.xex, assets/, ...)")
    ap.add_argument("--out", default="out/renut_shader_dump", help="output folder for the containers")
    ap.add_argument("--all", action="store_true", help="also scan extensions that normally hold no shaders")
    ap.add_argument("--limit", type=int, default=0, help="stop after this many archives (debugging)")
    args = ap.parse_args()

    os.makedirs(args.out, exist_ok=True)
    archives = []
    for dp, _dn, fn in os.walk(args.game):
        for f in fn:
            if f.lower().endswith((".zip", ".tszip")):
                archives.append(os.path.join(dp, f))
    archives.sort()
    if args.limit:
        archives = archives[: args.limit]

    written = 0
    seen = 0
    containers = collections.Counter()
    holders = collections.Counter()
    errors = 0
    for ai, path in enumerate(archives):
        try:
            z = zipfile.ZipFile(path)
        except Exception as e:  # a damaged archive: report it and go on
            errors += 1
            print(f"skip {path}: {e}", file=sys.stderr)
            continue
        rel_zip = os.path.relpath(path, args.game).replace("\\", "/")
        with z:
            for info in z.infolist():
                if info.is_dir():
                    continue
                ext = os.path.splitext(info.filename)[1].lower()
                if not args.all and ext in SKIP_EXT:
                    continue
                if info.file_size < 0x24:
                    continue
                try:
                    data = z.read(info)
                except Exception as e:
                    errors += 1
                    print(f"skip {rel_zip}!{info.filename}: {e}", file=sys.stderr)
                    continue
                seen += 1
                for o, length, kind in scan_buffer(data):
                    blob = data[o:o + length]
                    name = f"{kind}_{xxhash.xxh3_64_hexdigest(blob)}.bin"
                    dst = os.path.join(args.out, name)
                    if not os.path.exists(dst):
                        with open(dst, "wb") as f:
                            f.write(blob)
                        written += 1
                    containers[kind] += 1
                    holders[rel_zip + "!" + info.filename] += 1
        if (ai + 1) % 100 == 0:
            print(f"scanned {ai + 1}/{len(archives)} archives, {seen} entries, {written} containers written", flush=True)

    print(f"cars2_shader_dump: {seen} entries in {len(archives)} archives; {containers['vs']} vertex and "
          f"{containers['ps']} pixel containers, {written} new in {args.out}; {errors} errors")
    if holders:
        print(f"  containers in {len(holders)} files; first 10:")
        for name, count in holders.most_common(10):
            print(f"    {count:4d}  {name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
