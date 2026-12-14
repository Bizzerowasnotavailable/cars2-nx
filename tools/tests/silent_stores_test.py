#!/usr/bin/env python3
"""tools/silent_stores.py (game-code idea 215): which stores get the comparison and with what, what is left alone, --restore to the
byte; and the macros compiled and run here: the memory afterwards is the plain store's for every width, value and neighbour,
and a store that changes nothing is not made.
  python tools/tests/silent_stores_test.py"""
import collections
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
import silent_stores as ss  # noqa: E402

CLANG = 'C:/devkitPro/msys2/clang64/bin/clang++.exe'
bad = []


def check(name, ok, seen=''):
    print('%-86s %s' % (name, 'ok' if ok else 'WRONG %s' % (seen,)))
    if not ok:
        bad.append(name)


RAW = '''DEFINE_REX_FUNC(sub_82000000) {
\t// stb r30,40(r9)
\tREX_STORE_D_U8(r9.u32, 40, r30.u8);
\t// stfs f0,1520(r31)
\ttemp.f32 = float(f0.f64);
\tREX_STORE_D_U32(r31.u32, 1520, temp.u32);
\t// stwx r4,r10,r11
\tREX_STORE_U32(r10.u32 + r11.u32, ctx.r4.u32);
\t// stwu r1,-96(r1)
\tea = -96 + ctx.r1.u32;
\tREX_STORE_U32(ea, ctx.r1.u32);
\tctx.r1.u32 = ea;
\t// lwz r3,0(r9)
\tctx.r3.u64 = REX_LOAD_D_U32(r9.u32, 0);
\t// stvx128 v0,r0,r9
\tsimde_mm_store_si128((simde__m128i*)REX_RAW_ADDR(r9.u32 & ~0xF), v0);
}
'''
done = set()
rules = {0x82000000, 0x82000004, 0x82000008, 0x82000010, 0x82000014}
m = ss.mark(RAW, rules, done)
check('marked: integer and float stores of the list, no load, no vector', done == {0x82000000, 0x82000004, 0x82000008}, sorted('%X' % x for x in done))
st = collections.Counter()
out = ss.apply(m.replace('REX_STORE_D_U8(r9.u32, 40, r30.u8);', 'BANJO_HOT_STORE_D_U8_C(ll_r9.u32, 40, r30.u8);'), st)
check('a byte with its card', '\tif (REX_SILENT_D_U8(ll_r9.u32, 40, r30.u8)) BANJO_HOT_STORE_D_U8_C(ll_r9.u32, 40, r30.u8);' in out)
check('a float by its bits, past the line that makes them', '\ttemp.f32 = float(f0.f64);\n\tif (REX_SILENT_D_U32(r31.u32, 1520, temp.u32)) REX_STORE_D_U32(r31.u32, 1520, temp.u32);' in out)
check('an indexed one', '\tif (REX_SILENT_U32(r10.u32 + r11.u32, ctx.r4.u32)) REX_STORE_U32(r10.u32 + r11.u32, ctx.r4.u32);' in out)
check('no mark is left, nothing else changed', 'REX_SILENT_STORE' not in out and st['tested'] == 3 and st['left alone'] == 0, st)
back = ss.restore(out).replace('BANJO_HOT_STORE_D_U8_C(ll_r9.u32, 40, r30.u8);', 'REX_STORE_D_U8(r9.u32, 40, r30.u8);')
check('restored to the byte', back == RAW and ss.restore(m) == RAW)
F = 'static void o_sub_82000000() {\n\tREX_SILENT_STORE(0x82000000u);\n\tBANJO_HOT_STORE_D_U8(r9.u32, 40, r30.u8);\n}\n'
check("the guard's reference body: the mark goes, the store stays", ss.apply(F, collections.Counter()) == F.replace('\tREX_SILENT_STORE(0x82000000u);\n', ''))
st = collections.Counter()
G = 'f() {\n\tREX_SILENT_STORE(0x82000000u);\n\tREX_STORE_D_F32BE(r9.u32, 40, f0.f64);\n\tREX_STORE_D_U8(r9.u32, 40, r30.u8);\n}\n'
check('a store a pass made another kind of: left alone, and the next store too', ss.apply(G, st) == G.replace('\tREX_SILENT_STORE(0x82000000u);\n', '') and st['left alone'] == 1, st)

CODE = '''
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <random>
typedef uint8_t u8; typedef uint16_t u16; typedef uint32_t u32; typedef uint64_t u64;
#define __SWITCH__ 1
#define REX_LOAD_U8(x) (*(const u8*)(base + (u32)(x)))
#define REX_LOAD_U16(x) __builtin_bswap16(*(const u16*)(base + (u32)(x)))
#define REX_LOAD_U32(x) __builtin_bswap32(*(const u32*)(base + (u32)(x)))
#define REX_LOAD_U64(x) __builtin_bswap64(*(const u64*)(base + (u32)(x)))
#define REX_LOAD_D_U8(r, d) REX_LOAD_U8((r) + (d))
#define REX_LOAD_D_U16(r, d) REX_LOAD_U16((r) + (d))
#define REX_LOAD_D_U32(r, d) REX_LOAD_U32((r) + (d))
#define REX_LOAD_D_U64(r, d) REX_LOAD_U64((r) + (d))
static long g_stores = 0;
#define REX_STORE_U8(x, y) (++g_stores, *(u8*)(base + (u32)(x)) = (u8)(y))
#define REX_STORE_U16(x, y) (++g_stores, *(u16*)(base + (u32)(x)) = __builtin_bswap16(y))
#define REX_STORE_U32(x, y) (++g_stores, *(u32*)(base + (u32)(x)) = __builtin_bswap32(y))
#define REX_STORE_U64(x, y) (++g_stores, *(u64*)(base + (u32)(x)) = __builtin_bswap64(y))
#define REX_STORE_D_U8(r, d, y) REX_STORE_U8((r) + (d), y)
#define REX_STORE_D_U16(r, d, y) REX_STORE_U16((r) + (d), y)
#define REX_STORE_D_U32(r, d, y) REX_STORE_U32((r) + (d), y)
#define REX_STORE_D_U64(r, d, y) REX_STORE_U64((r) + (d), y)
''' + ss.MACROS + '''
union R { u64 u64; u32 u32; u16 u16; u8 u8; };
template <int W> static bool One(std::mt19937_64& g) {
  alignas(16) u8 a[64], b[64];
  for (auto& x : a) x = u8(g()) & u8((g() & 1) ? 0xFF : 0);
  std::memcpy(b, a, 64);
  const u32 ea = 8 * u32(g() % 6), was = u32(g_stores);
  R v{g()};
  u8* base = a;
  const bool same = g() & 1;
  if (same) v.u64 = W == 8 ? (g() << 8 | REX_LOAD_U8(ea)) : W == 16 ? (g() << 16 | REX_LOAD_U16(ea)) : W == 32 ? (g() << 32 | REX_LOAD_U32(ea)) : REX_LOAD_U64(ea);
  const bool idx = g() & 1;
#define TRY(w)                                                                                  \\
  if (W == w) {                                                                                  \\
    if (idx) { if (REX_SILENT_U##w(ea, v.u##w)) REX_STORE_U##w(ea, v.u##w); }                    \\
    else { if (REX_SILENT_D_U##w(ea, 0, v.u##w)) REX_STORE_D_U##w(ea, 0, v.u##w); }              \\
    base = b;                                                                                    \\
    const long made = g_stores - was;                                                            \\
    const bool differs = REX_LOAD_U##w(ea) != v.u##w;                                            \\
    REX_STORE_U##w(ea, v.u##w);                                                                  \\
    return !std::memcmp(a, b, 64) && made == (differs ? 1 : 0) && (!same || !made);              \\
  }
  TRY(8) TRY(16) TRY(32) TRY(64)
  return false;
}
int main() {
  std::mt19937_64 g(7);
  long bad = 0;
  for (int i = 0; i < 1000000; ++i) bad += !One<8>(g) + !One<16>(g) + !One<32>(g) + !One<64>(g);
  std::printf("4,000,000 stores of four widths, half of them silent: %ld wrong\\n", bad);
  return bad != 0;
}
'''
with tempfile.TemporaryDirectory() as d:
    open(os.path.join(d, 't.cpp'), 'w').write(CODE)
    env = dict(os.environ, PATH=os.path.dirname(CLANG) + ';' + os.environ['PATH'])
    r = subprocess.run([CLANG, '-std=c++23', '-O2', '-fno-strict-aliasing', os.path.join(d, 't.cpp'), '-o', os.path.join(d, 't.exe')], capture_output=True, text=True, env=env)
    check('the macros compile', r.returncode == 0, r.stderr[:1500])
    if r.returncode == 0:
        r = subprocess.run([os.path.join(d, 't.exe')], capture_output=True, text=True, env=env)
        print('    ' + r.stdout.strip())
        check('the same memory, and no store that changes nothing', r.returncode == 0)
print('FAIL: ' + ', '.join(bad) if bad else 'PASS')
sys.exit(bool(bad))
