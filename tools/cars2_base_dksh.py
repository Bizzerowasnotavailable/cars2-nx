#!/usr/bin/env python3
"""Cars 2 (2026-12-25): every game shader's base variant (its GLSL with no constant defined), compiled on the PC and
packaged for the NRO.

    python tools/cars2_base_dksh.py [--glsl out/deko3d_shaders/glsl_opt] [--work out/deko3d_shaders/base_dksh]
        [--out app/out/renut_switch] [--jobs 3]

A draw whose own variant is not ready draws with the base one meanwhile; when nothing had compiled that one either, the
draw waited for the compiler (JOURNEY.md, "Hangs"). renut_engine/gpu/banjo_renut_deko3d.cpp looks here before its cache
file. The code is made with the flags Deko3DUamFlags() gives under an emulator (1073743294: no PRMT and no folded scale,
both only shorter forms), so a console can run it too.

A few draws cannot take the base variant: the targets the GPU gamma-encodes (constant 924) and the memory exports (940
to 946, the export registers). Their stand-ins carry those constants: VARIANTS and EXPORTS, from the "BLOCKING" lines of
a run with no cache file.

deko3d_base_dksh.bin, little endian:
  header (32 bytes): "C2BD", version 1, count, dictionary size, table offset, data offset, uam flags, 0
  dictionary (zstd)
  table, sorted by key, 24 bytes an entry: u64 key (FNV-1a 64 of the GLSL text with the constants' defines), u32 data
    offset, u32 compressed size, u32 size, u32 0
  data: one zstd frame (dictionary) a shader
deko3d_base_dksh_switch.cpp embeds it. The package is game data: the build tree and the NRO only.
Only shaders whose text or compiler changed are compiled again (--work keeps each with a hash of both).
"""
import argparse
import concurrent.futures
import hashlib
import os
import struct
import subprocess
import sys
from compression import zstd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UAM = os.path.join(ROOT, 'out', 'deko3d_tools', 'uam-build', 'uam' + ('.exe' if os.name == 'nt' else ''))
FLAGS = 1073743294
STAGES = {'vs': 'vert', 'ps': 'frag'}
# base key: the constants its stand-in needs
VARIANTS = {k: [((924, 1),)] for k in (0x5d866a564f980e2c, 0xdb2fe6fdcef4f52e, 0x6b14570f71d40151, 0xc74dd5a8a2982dda,
                                       0x1c767cea0fe05373, 0x7b59be31b7a2f66d)}
# every shader with memory exports: the register sets the game's exports use
EXPORTS = [((940, 12288), (941, 467970), (942, 198402), (946, 1)), ((940, 196608), (941, 467970), (942, 198402), (946, 1)),
           ((940, 65536), (941, 467970), (946, 1))]


def fnv1a64(data):
    h = 0xcbf29ce484222325
    for x in data:
        h = ((h ^ x) * 0x100000001b3) & 0xFFFFFFFFFFFFFFFF
    return h


def with_constants(text, constants):
    """the variant's text as plume_deko3d.cpp loadVariant makes it: the defines after the first line"""
    at = text.index(b'\n') + 1
    return text[:at] + b''.join(b'#define SPIRV_CROSS_CONSTANT_ID_%d %du\n' % c for c in constants) + text[at:]


def compile_one(job):
    """(name, key, error): the shader's DKSH in the work folder, made again when its stamp is not this text's"""
    text, work, name, compiler = job
    stem = os.path.join(work, name)
    want = hashlib.sha1(compiler.encode() + text).hexdigest()
    try:
        stamp, key = open(stem + '.txt', encoding='ascii').read().split()
        if stamp == want and os.path.getsize(stem + '.dksh') > 0:
            return name, int(key, 16), ''
    except (OSError, ValueError):
        pass
    env = {**os.environ, 'UAM_BANJO_FLAGS': str(FLAGS)}
    with open(stem + '.glsl', 'wb') as f:
        f.write(text)
    r = subprocess.run([UAM, '-s', STAGES[name[:2]], '-o', stem + '.dksh', stem + '.glsl'],
                       capture_output=True, text=True, env=env)
    os.remove(stem + '.glsl')
    if r.returncode or not os.path.isfile(stem + '.dksh') or not os.path.getsize(stem + '.dksh'):
        return name, 0, (r.stderr or r.stdout or 'no output')[-300:]
    key = fnv1a64(text)
    with open(stem + '.txt', 'w', encoding='ascii') as f:
        f.write(f'{want} {key:016x}')
    return name, key, ''


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--glsl', default=os.path.join(ROOT, 'out', 'deko3d_shaders', 'glsl_opt'))
    ap.add_argument('--work', default=os.path.join(ROOT, 'out', 'deko3d_shaders', 'base_dksh'))
    ap.add_argument('--out', default=os.path.join(ROOT, 'app', 'out', 'renut_switch'))
    ap.add_argument('--jobs', type=int, default=3)
    a = ap.parse_args()
    os.makedirs(a.work, exist_ok=True)
    os.makedirs(a.out, exist_ok=True)
    compiler = hashlib.sha1(open(UAM, 'rb').read()).hexdigest() + str(FLAGS)
    texts = {}  # text: the first file's name (most files repeat another's text)
    for n in sorted(n for n in os.listdir(a.glsl) if n.endswith('.glsl') and n[:2] in STAGES):
        texts.setdefault(open(os.path.join(a.glsl, n), 'rb').read(), n[:-5])
    jobs = [(text, a.work, n, compiler) for text, n in texts.items()]
    found = set()
    for text, n in texts.items():
        sets = EXPORTS if b'CONSTANT_ID_940' in text else []
        if b'CONSTANT_ID_924' in text and (key := fnv1a64(text)) in VARIANTS:
            sets = VARIANTS[key]
            found.add(key)
        for constants in sets:
            jobs.append((with_constants(text, constants), a.work, n + ''.join(f'.{i}_{v}' for i, v in constants), compiler))
    for key in VARIANTS.keys() - found:
        print(f'no shader {key:016x} any more: its constants were not compiled (VARIANTS)')
    shaders, failed = {}, []
    with concurrent.futures.ProcessPoolExecutor(a.jobs) as ex:
        for i, (name, key, error) in enumerate(ex.map(compile_one, jobs, chunksize=8)):
            if error:
                failed.append((name, error))
            else:
                shaders[key] = name
            if (i + 1) % 500 == 0:
                print(f'{i + 1} of {len(jobs)}, {len(failed)} failed', flush=True)
    for name, error in failed[:8]:
        print(f'{name}: {error}')
    keys = sorted(shaders)
    code = [open(os.path.join(a.work, shaders[k] + '.dksh'), 'rb').read() for k in keys]
    dictionary = zstd.train_dict(code[::3], 131072)
    raw = zstd.ZstdDict(dictionary.dict_content)
    frames = [zstd.compress(c, level=19, zstd_dict=raw) for c in code]
    content = raw.dict_content
    content += b'\0' * (-len(content) % 8)
    table_at = 32 + len(content)
    data_at = table_at + 24 * len(keys)
    table, at = b'', 0
    for k, c, f in zip(keys, code, frames):
        table += struct.pack('<QIIII', k, at, len(f), len(c), 0)
        at += len(f)
    path = os.path.join(a.out, 'deko3d_base_dksh.bin')
    with open(path, 'wb') as f:
        f.write(struct.pack('<4s7I', b'C2BD', 1, len(keys), len(raw.dict_content), table_at, data_at, FLAGS, 0))
        f.write(content + table + b''.join(frames))
    # the package read back as the game reads it
    d = open(path, 'rb').read()
    check = zstd.ZstdDict(d[32:32 + len(raw.dict_content)])
    for i, c in enumerate(code):
        k, o, n, size, _ = struct.unpack_from('<QIIII', d, table_at + 24 * i)
        if k != keys[i] or zstd.decompress(d[data_at + o:data_at + o + n], zstd_dict=check) != c or size != len(c):
            sys.exit(f'{path}: entry {i} does not read back')
    with open(os.path.join(a.out, 'deko3d_base_dksh_switch.cpp'), 'w', encoding='utf-8', newline='\n') as f:
        f.write('// Made by tools/cars2_base_dksh.py: the game shaders\' base variants, compiled (game data).\n'
                '#include <cstddef>\n#include <cstdint>\n'
                f'// package {hashlib.sha1(d).hexdigest()}\n'
                '__asm__(".section .rodata.cars2_base_dksh,\\"a\\"\\n"\n'
                '        ".global g_cars2BaseDksh\\n"\n        ".type g_cars2BaseDksh, %object\\n"\n'
                '        ".balign 16\\n"\n        "g_cars2BaseDksh:\\n"\n'
                f'        ".incbin \\"{path.replace(chr(92), "/")}\\"\\n"\n'
                '        ".size g_cars2BaseDksh, .-g_cars2BaseDksh\\n"\n        ".previous\\n");\n'
                f'extern const size_t g_cars2BaseDkshSize = {len(d)};\n')
    print(f'{path}: {len(keys)} shaders, {sum(map(len, code)) / 1e6:.1f} MB of code in {len(d) / 1e6:.1f} MB; '
          f'{len(failed)} failed')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
