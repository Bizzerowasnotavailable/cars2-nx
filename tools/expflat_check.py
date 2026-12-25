#!/usr/bin/env python3
"""Checks pass expflat (tools/deko3d_glsl_opt.py): runs the export code of each vertex shader, the text without the pass
(--old) and with it (--new), on the same random inputs and compares every word the two store.

    set RENUT_GLSL_OFF=expflat   and   deko3d_glsl_opt.py --in GLSL --out OLD
    deko3d_glsl_opt.py --in GLSL --out NEW
    expflat_check.py --old OLD --new NEW [--runs 300] [--jobs 3]

The GLSL itself is run: a small compiler makes Python of the export blocks and of dkExport. The blocks of a shader run in
their order in one environment (a later block reads what an earlier one set); where one variable the blocks read is made
from another one they read, main's own statements for it run too, in their place; all others are random. Inputs: every
format, sign, integer and endian value (also the invalid ones), window hits, misses and edges, spec constants 940-944
and 946. A conversion to an integer saturates as on Maxwell. Exit code 1 on any difference.
"""
import argparse
import math
import os
import random
import re
import struct
import sys
from concurrent.futures import ProcessPoolExecutor

M = 0xFFFFFFFF
TOK = re.compile(r'\s*(?:(\d+\.\d+(?:e[+-]?\d+)?f?|\d+e[+-]?\d+)|(\d+u?|0x[0-9a-fA-F]+u?)|([A-Za-z_]\w*)|'
                 r'(<<=|>>=|\+\+|--|<<|>>|<=|>=|==|!=|&&|\|\||\|=|&=|\+=|-=|\*=|[-+*/%&|^~!<>=?:;,.(){}\[\]]))')
TYPES = {'bool', 'int', 'uint', 'float'} | {p + 'vec' + n for p in ('', 'u', 'i', 'b') for n in '234'}
PREC = {'||': 1, '&&': 2, '|': 3, '^': 4, '&': 5, '==': 6, '!=': 6, '<': 7, '>': 7, '<=': 7, '>=': 7, '<<': 8, '>>': 8,
        '+': 9, '-': 9, '*': 10, '%': 10}
SCALAR = {'vec': 'float', 'uvec': 'uint', 'ivec': 'int', 'bvec': 'bool'}
PREFIX = {v: k for k, v in SCALAR.items()}


def f32(x):
    if x != x or x in (math.inf, -math.inf):
        return x
    try:
        return struct.unpack('<f', struct.pack('<f', x))[0]
    except OverflowError:
        return math.copysign(math.inf, x)


def f2u(x): return struct.unpack('<I', struct.pack('<f', x))[0]
def u2f(x): return struct.unpack('<f', struct.pack('<I', x))[0]


def to_int(x):
    return 0 if x != x else max(-2147483648, min(2147483647, math.trunc(x) if abs(x) < 1e30 else int(math.copysign(1 << 40, x))))


def to_uint(x):
    return 0 if x != x else max(0, min(M, math.trunc(x) if abs(x) < 1e30 else int(math.copysign(1 << 40, x))))


def fmax(a, b): return b if a != a else a if b != b else max(a, b)
def fmin(a, b): return b if a != a else a if b != b else min(a, b)
def fclamp(x, a, b): return fmin(fmax(x, a), b)
def round_even(x): return x if x != x or abs(x) >= 8388608.0 else float(round(x))


def pack_half(v):
    def half(x):
        if x != x:
            return 0x7E00
        try:
            return struct.unpack('<H', struct.pack('<e', x))[0]
        except OverflowError:
            return 0xFC00 if x < 0 else 0x7C00
    return half(v[0]) | (half(v[1]) << 16)


def split(t):
    m = re.fullmatch(r'([uib]?vec)([234])', t)
    return (SCALAR[m.group(1)], int(m.group(2))) if m else (t, 1)


def vec(s, n): return s if n == 1 else PREFIX[s] + str(n)


def wrap(code, s): return f'(({code})&M)' if s == 'uint' else f'f32({code})' if s == 'float' else f'i32({code})'
def i32(x): return ((x + 0x80000000) & M) - 0x80000000


class Compiler:
    def __init__(self, text, types, functions):
        self.t = []
        i = 0
        text = text.rstrip()
        while i < len(text):
            m = TOK.match(text, i)
            if not m:
                raise SyntaxError('token at ' + text[i:i + 40])
            self.t.append((m.lastindex, m.group(m.lastindex)))
            i = m.end()
        self.t.append((0, ''))
        self.i, self.types, self.functions, self.reads = 0, dict(types), functions, set()
        self.out = []

    def peek(self, k=0): return self.t[self.i + k][1]

    def take(self, want=None):
        v = self.t[self.i][1]
        if want is not None and v != want:
            raise SyntaxError(f'{want!r} wanted, {" ".join(x[1] for x in self.t[max(0, self.i - 6):self.i + 6])}')
        self.i += 1
        return v

    # ---- expressions: (python code, type)
    def expr(self):
        c = self.binary(1)
        if self.peek() != '?':
            return c
        self.take()
        a = self.expr()
        self.take(':')
        b = self.expr()
        if a[1] != b[1]:
            raise TypeError(f'?: of {a[1]} and {b[1]}')
        return f'({a[0]} if {c[0]} else {b[0]})', a[1]

    def binary(self, least):
        a = self.unary()
        while PREC.get(self.peek(), 0) >= least:
            op = self.take()
            a = self.op(op, a, self.binary(PREC[op] + 1))
        return a

    def op(self, op, a, b):
        (sa, na), (sb, nb) = split(a[1]), split(b[1])
        if op in ('&&', '||'):
            return f'({a[0]} {"and" if op == "&&" else "or"} {b[0]})', 'bool'
        if sa != sb and op not in ('<<', '>>'):
            raise TypeError(f'{a[1]} {op} {b[1]}')
        if op in ('==', '!=', '<', '>', '<=', '>='):
            return f'({a[0]} {op} {b[0]})', 'bool'
        n = max(na, nb)

        def one(x, y):
            if op == '<<':
                return wrap(f'{x}<<({y}&31)', sa)
            if op == '>>':
                return f'({x}>>({y}&31))'
            if op in '&|^':
                return f'({x}{op}{y})'
            return wrap(f'{x}{op}{y}', sa)
        if n == 1:
            return one(a[0], b[0]), sa
        xa, xb = ('x' if na > 1 else a[0]), ('y' if nb > 1 else b[0])
        return f'[{one(xa, xb)} for x,y in zip({a[0] if na > 1 else b[0]},{b[0] if nb > 1 else a[0]})]', vec(sa, n)

    def unary(self):
        op = self.peek()
        if op in ('!', '-', '~'):
            self.take()
            a = self.unary()
            if op == '!':
                return f'(not {a[0]})', 'bool'
            s, n = split(a[1])
            return (f'(-{a[0]})' if op == '-' and s == 'float' else wrap(f'{op}{a[0]}', s)) if n == 1 else \
                f'[-x for x in {a[0]}]', a[1]
        return self.postfix()

    def postfix(self):
        kind, v = self.t[self.i]
        if v == '(':
            self.take()
            a = self.expr()
            self.take(')')
            a = f'({a[0]})', a[1]
        elif kind == 1:
            self.take()
            a = repr(f32(float(v.rstrip('f')))), 'float'
        elif kind == 2:
            self.take()
            a = v.rstrip('u'), 'uint' if v.endswith('u') else 'int'
        elif v in ('true', 'false'):
            self.take()
            a = v.capitalize(), 'bool'
        elif kind == 3:
            self.take()
            if self.peek() == '[' and self.peek(1) == ']':  # uvec4[](a, b, c, d)
                self.take(), self.take()
                a = f'[{",".join(x[0] for x in self.args())}]', v + '[]'
            elif self.peek() == '(':
                a = self.call(v, self.args())
            else:
                if v not in self.types:
                    raise NameError(v)
                self.reads.add(v)
                a = f'E[{v!r}]', self.types[v]
        else:
            raise SyntaxError('expression at ' + v)
        while self.peek() in ('.', '['):
            if self.take() == '[':
                k = self.expr()
                self.take(']')
                a = (f'{a[0]}[{k[0]}]', a[1][:-2]) if a[1].endswith('[]') else (f'{a[0]}[{k[0]}]', split(a[1])[0])
                continue
            m = self.take()
            if m in ('v', '_m0'):
                continue
            ks = ['xyzw'.index(c) for c in m]
            s = split(a[1])[0]
            a = (f'{a[0]}[{ks[0]}]', s) if len(ks) == 1 else (f'swz({a[0]},{tuple(ks)})', vec(s, len(ks)))
        return a

    def args(self):
        self.take('(')
        r = []
        while self.peek() != ')':
            r.append(self.expr())
            if self.peek() == ',':
                self.take()
        self.take(')')
        return r

    def call(self, f, a):
        if f in TYPES:
            s, n = split(f)
            conv = {('uint', 'float'): 'to_uint({})', ('int', 'float'): 'to_int({})', ('uint', 'int'): '(({})&M)',
                    ('int', 'uint'): 'i32({})', ('float', 'uint'): 'f32(float({}))', ('float', 'int'): 'f32(float({}))'}
            if n == 1:
                sa, na = split(a[0][1])
                x = a[0][0] + ('[0]' if na > 1 else '')
                return (x if sa == s else conv[s, sa].format(x)), s
            parts = []
            for c, t in a:
                sa, na = split(t)
                k = (lambda x: x) if sa == s else (lambda x: conv[s, sa].format(x))
                parts.append(f'[{k("x")} for x in {c}]' if na > 1 else f'[{k(c)}]')
            return (f'({parts[0]}*{n})' if len(a) == 1 and split(a[0][1])[1] == 1 else f'({"+".join(parts)})[:{n}]'), f
        if f in self.functions:
            return f'{f}({",".join(x[0] for x in a)})', self.functions[f]
        n = split(a[0][1])[1]
        each = {'floatBitsToUint': ('f2u', 'uint'), 'uintBitsToFloat': ('u2f', 'float'), 'roundEven': ('round_even', 'float'),
                'trunc': ('ftrunc', 'float'), 'abs': ('abs', 'float')}
        if f in each:
            g, s = each[f]
            return (f'{g}({a[0][0]})' if n == 1 else f'[{g}(x) for x in {a[0][0]}]'), vec(s, n)
        if f == 'bitCount':
            return f'({a[0][0]}).bit_count()', 'int'
        if f == 'packHalf2x16':
            return f'pack_half({a[0][0]})', 'uint'
        if f in ('max', 'min', 'clamp') and all(x[1] == 'float' for x in a):
            return f'f{f}({",".join(x[0] for x in a)})', 'float'
        if f == 'dot':
            return f'fdot({a[0][0]},{a[1][0]})', 'float'
        raise NameError('function ' + f)

    # ---- statements
    def emit(self, d, s): self.out.append('    ' * d + s)

    def simple(self, d):
        """a declaration or an assignment, without its end; a comma goes on with the same type"""
        ty = None
        if self.peek() in TYPES and self.t[self.i + 1][0] == 3:
            ty = self.take()
        while True:
            name = self.take()
            if ty:
                t = ty
                if self.peek() == '[':
                    self.take(), self.take(), self.take(']')
                    t += '[]'
                self.types[name] = t
                if self.peek() != '=':
                    self.emit(d, f'E[{name!r}] = {"False" if t == "bool" else "[0]*4" if split(t)[1] > 1 else "0"}')
            self.assign(d, name)
            if self.peek() != ',':
                return
            self.take()

    def assign(self, d, name):
        target, t = f'E[{name!r}]', self.types.get(name)
        if name == 'g_DkMemExport':
            self.take('.'), self.take('_m0'), self.take('[')
            k = self.expr()
            self.take(']'), self.take('=')
            self.emit(d, f'OUT.append(({k[0]}, {self.expr()[0]}))')
            return
        if t is None:
            raise NameError('assignment to ' + name)
        s, n = split(t)
        if self.peek() == '[':
            self.take()
            target, t, n = f'{target}[{self.expr()[0]}]', s, 1
            self.take(']')
        elif self.peek() == '.':
            self.take()
            target, t, n = f'{target}[{"xyzw".index(self.take())}]', s, 1
        op = self.peek()
        if op == '++':
            self.take()
            self.emit(d, f'{target} = ({target}+1)&M')
        elif op in ('=', '|=', '+='):
            self.take()
            v = self.expr()
            if op != '=':
                v = self.op(op[0], (target, t), v)
            if v[1] != t:
                raise TypeError(f'{name}: {t} = {v[1]}')
            self.emit(d, f'{target} = {"list(" + v[0] + ")" if n > 1 else v[0]}')

    def statement(self, d, post=None):
        v = self.peek()
        if v == '{':
            self.take()
            self.emit(d, 'if True:')
            self.emit(d + 1, 'pass')
            while self.peek() != '}':
                self.statement(d + 1, post)
            self.take()
        elif v == 'if':
            self.take(), self.take('(')
            c = self.expr()
            self.take(')')
            self.emit(d, f'if {c[0]}:')
            self.statement(d + 1, post)
            if self.peek() == 'else':
                self.take()
                self.emit(d, 'else:')
                self.statement(d + 1, post)
        elif v == 'do':
            self.take()
            self.emit(d, 'while True:')
            self.statement(d + 1, None)
            for w in ('while', '(', 'false', ')', ';'):
                self.take(w)
            self.emit(d + 1, 'break')
        elif v == 'for':
            self.take(), self.take('(')
            if self.peek() != ';':
                self.simple(d)
            self.take(';')
            c = self.expr() if self.peek() != ';' else ('True', 'bool')
            self.take(';')
            keep, self.out = self.out, []
            while self.peek() != ')':
                self.assign(d + 1, self.take())
                if self.peek() == ',':
                    self.take()
            step, self.out = self.out, keep
            self.take(')')
            self.emit(d, 'while True:')
            self.emit(d + 1, f'if not {c[0]}: break')
            self.statement(d + 1, step)
            self.out += step
        elif v in ('break', 'continue'):
            self.take(), self.take(';')
            if v == 'continue' and post:
                raise SyntaxError('continue in a loop with a step')
            self.emit(d, v)
        elif v == 'dkExport':
            self.take()
            self.emit(d, f'dkExport({",".join(x[0] for x in self.args())})')
            self.take(';')
        elif v == 'return':
            self.take()
            self.emit(d, 'return ' + self.expr()[0])
            self.take(';')
        else:
            self.simple(d)
            self.take(';')

    def program(self, d=1):
        while self.peek():
            self.statement(d)
        return self.out


def ftrunc(x): return x if x != x or abs(x) >= 8388608.0 else float(math.trunc(x))
def swz(v, ks): return [v[k] for k in ks]


def fdot(a, b):
    r = 0.0
    for x, y in zip(a, b):
        r = f32(r + f32(x * y))
    return r


def preprocess(text, ubo):
    """the #if of constant 944 and its DKW macros"""
    out, on, macros = [], True, {}
    for line in text.split('\n'):
        s = line.strip()
        if s.startswith('#if '):
            if s != '#if SPIRV_CROSS_CONSTANT_ID_944 != 0u':
                raise SyntaxError(s)
            on = ubo
        elif s == '#else':
            on = not on
        elif s == '#endif':
            on = True
        elif on and s.startswith('#define '):
            m = re.fullmatch(r'#define (\w+)\(i\) (.*)', s)
            macros[m.group(1)] = m.group(2)
        elif on and not s.startswith('#'):
            out.append(line)
    text = '\n'.join(out)
    return re.sub(r'(DKW\w+)\((\w+)\)', lambda m: re.sub(r'\bmin\(\((\w+)\), 3u\)', r'umin(\1, 3u)',
                  re.sub(r'(?<!\w)\(?\bi\b\)?', lambda k: k.group(0).replace('i', m.group(2)), macros[m.group(1)])), text)


SPEC = {'g_sasrtExpSet': 'uint', 'g_sasrtExpZ0': 'uint', 'g_sasrtExpZ1': 'uint', 'g_sasrtExpZ2': 'uint', 'g_cars2ExpWord': 'uint',
        'g_sasrtExpParts': 'uint', 'g_UboShared': 'uvec4[]', 'g_UboVertex': 'vec4[]'}
RUNTIME = {k: v for k, v in globals().items() if callable(v)}
RUNTIME.update(M=M, umin=min, math=math, nan=math.nan, inf=math.inf)


def make(lines, name, args, runtime):
    code = f'def {name}({args}):\n' + '\n'.join(lines or ['    pass']) + '\n'
    exec(compile(code, name, 'exec'), runtime)
    return runtime[name]


def blocks_of(body):
    r, at = [], 0
    while True:
        a = body.find('\n    do\n    {', at)
        if a < 0:
            return r
        b = body.index('\n    } while(false);', a) + len('\n    } while(false);')
        if 'g_DkMemExport._m0[' in body[a:b]:
            r.append(body[a:b])
        at = b


def check(job):
    name, old, new, runs, seed = job
    old_main, new_at = old[old.index('\nvoid main()'):], new.index('\nvoid main()')
    new_main = new[new_at:]
    blocks = blocks_of(old_main)
    calls = re.findall(r'\n    dkExport\([^;\n]*\);', new_main)
    if len(blocks) != len(calls) or not blocks or 'g_DkMemExport._m0[' in new_main:
        return name, 0, 0, f'{len(blocks)} blocks, {len(calls)} calls'
    strip = lambda t: re.sub(r'\s+', '', t)
    a, b = old_main, new_main
    for k in blocks:
        a = a.replace(k, '\n@', 1)
    for k in calls:
        b = b.replace(k, '\n@', 1)
    if strip(a) != strip(b):
        return name, 0, 0, 'the code outside the export blocks differs'
    windows = '#ifndef SPIRV_CROSS_CONSTANT_ID_944\n#define SPIRV_CROSS_CONSTANT_ID_944 0u\n#endif\n'  # pass expwin's
    if old[:old.index('\nvoid main()')].replace(windows, '').strip() != new[:new.index('\nfloat dkExpNorm(')].strip():
        return name, 0, 0, 'the declarations differ'
    # main's variables, and the definitions made by one plain statement
    types, defs = dict(SPEC), {}
    for t, n in re.findall(r'\b([uib]?vec[234]|float|uint|int|bool) (_\d+|(?:dkx_)?in_var_\w+)(?= =|;)', old):  # with the undefined globals
        types[n] = t
    plain = re.compile(r'\n    ((?:[a-z]+[234]? )?(_\d+)(?:\.[xyzw])? = ([^;\n]+);)')
    count = {}
    for m in plain.finditer(old_main):
        count[m.group(2)] = count.get(m.group(2), 0) + 1
        defs[m.group(2)] = defs.get(m.group(2), '') + ' ' + m.group(3)
    written = {n: len(re.findall(r'(?<![\w.])' + n + r'(?:\.\w+|\[[^\]\n]*\])? (?:[|+]?=) ', old_main)) for n in defs}
    defs = {n: e for n, e in defs.items() if written[n] == count[n]}  # set by plain statements of main only
    ea = [re.match(r'\n    dkExport\((_\d+), ', c).group(1) for c in calls]
    if any(count.get(e) != 1 or written[e] != 1 for e in ea):
        return name, 0, 0, 'an address register is written more than once'

    names = lambda t: set(re.findall(r'(?<![\w.])(?:_\d+|(?:dkx_)?in_var_\w+)\b', t))
    env_vars, order = set(), []
    for k, c in zip(blocks, calls):
        env_vars |= {n for n in names(k) | names(c) if n in types}

    def depends(n, seen):
        for d in names(defs.get(n, '')) & types.keys():
            if d not in seen:
                seen.add(d)
                depends(d, seen)
        return seen

    def compute(n):
        if n in order or n not in defs:
            return
        for d in names(defs[n]) & types.keys():
            if d not in ea and depends(d, {d}) & env_vars:
                compute(d)
        order.append(n)
        leaves.update(names(defs[n]) & types.keys())
    leaves = set()
    for n in sorted(env_vars):
        if n not in ea and n in defs and depends(n, set()) & (env_vars - {n}):
            compute(n)
    env_vars |= leaves

    lib = new[new.index('\nfloat dkExpNorm('):new_at]
    runtime, functions = dict(RUNTIME), {}
    for ret, fn, params, line, code in re.findall(r'\n(\w+) (dkExp\w*)\(([^)]*)\)\s*\{(?:( [^\n]*) \}|\n(.*?)\n\})(?=\n|$)', lib, re.S):
        code = line or code
        ps = [p.split() for p in params.split(', ')]
        c = Compiler(code, {**SPEC, **{p: t for t, p in ps}}, dict(functions))
        body = c.program()
        make([f'    E = dict(G); E.update({", ".join(f"{p}={p}" for _, p in ps)})'] + body, fn, ', '.join(p for _, p in ps), runtime)
        functions[fn] = ret

    def program(main, pieces):
        """the statements that set the computed variables and the export blocks, in main's order"""
        items = [(m.start(), m.group(1)) for m in plain.finditer(main) if m.group(2) in order]
        at = 0
        for p in pieces:
            at = main.index(p, at)
            items.append((at, p.strip()))
            at += len(p)
        return '\n'.join(t for _, t in sorted(items))
    olds = [make(Compiler(preprocess(program(old_main, blocks), u), types, {'umin': 'uint', **functions}).program(), f'old{u:d}', 'E',
                 runtime) for u in (0, 1)]
    news = make(Compiler(program(new_main, calls), types, functions).program(), 'new', 'E', runtime)

    rnd = random.Random(seed)
    formats = [36, 37, 38, 31, 32, 6, 7, 25, 26, 33, 34, 35]
    stored = 0
    for run in range(runs):
        # one format and number type of the run (every one in turn), the other fields free
        fmt = formats[run % 12] if run % 13 else rnd.randrange(64)

        def info():
            endian = rnd.choice([0, 1, 2, 2, 3, 3, rnd.randrange(8)])
            return 0x4B000000 | (rnd.randrange(8) << 16) | (fmt << 8) | (rnd.randrange(32) << 3) | endian
        base = [rnd.randrange(0, 1 << 27) * 4 for _ in range(4)]
        ubo = [[rnd.getrandbits(32) for _ in range(4)] for _ in range(80)]
        w = int(re.search(r's0 = g_UboShared\.v\[(\d+)u\]', lib).group(1))
        at = 0
        for k in range(4):
            size = rnd.choice([0, 16, 64, 256, 4096, 65536])
            ubo[w + k] = [base[k], size, at, rnd.getrandbits(32)]
            at += size
        env = {'g_UboShared': ubo, 'g_UboVertex': [[rnd.uniform(-9, 9) for _ in range(4)] for _ in range(256)],
               'g_sasrtExpSet': rnd.getrandbits(23) if run % 2 else 0, 'g_cars2ExpWord': rnd.randrange(2), 'g_sasrtExpParts': 0,
               'g_sasrtExpZ0': info(), 'g_sasrtExpZ1': info(), 'g_sasrtExpZ2': info()}
        for n in sorted(env_vars):
            s, c = split(types[n])
            scale = rnd.choice([0.4, 1.0, 1.5, 600.0, 70000.0, 5e9])
            one = {'float': lambda: f32(rnd.choice([rnd.uniform(-scale, scale)] * 12 + [0.0, 1.0, -1.0, math.nan, math.inf, -math.inf])),
                   'uint': lambda: rnd.getrandbits(32), 'int': lambda: i32(rnd.getrandbits(32)), 'bool': lambda: rnd.random() < .5}[s]
            env[n] = one() if c == 1 else [one() for _ in range(c)]
        for n in dict.fromkeys(ea):
            k = rnd.randrange(4)
            first = rnd.choice([0, 0, 1, rnd.randrange(64), -1, 0.5])
            count = rnd.choice([1000, 1000, 1000, 1000, first + rnd.randrange(7), 0, -1])
            start = base[k] + rnd.choice([0, 0, 0, 4, 8, ubo[w + k][1] - 16, ubo[w + k][1] - 4, ubo[w + k][1], -4, -16])
            x = 0x40000000 | ((max(start, 0) >> 2) & 0x3FFFFFFF)
            env[n] = [u2f(x), f32(8388608.0 + first), u2f(info()), f32(8388608.0 + count)]
            if rnd.random() < .02:
                env[n][rnd.choice([1, 3])] = math.nan
        got = []
        for f in (olds[run // 2 % 2], news):
            e = {k: (list(v) if isinstance(v, list) and k not in ('g_UboShared', 'g_UboVertex') else v) for k, v in env.items()}
            runtime['OUT'], runtime['G'] = [], env
            f(e)
            got.append(runtime['OUT'])
        stored += len(got[0])
        if got[0] != got[1]:
            return name, run, stored, f'format {fmt}: old {got[0][:6]} new {got[1][:6]}'
    return name, runs, stored, ''


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--old', required=True)
    ap.add_argument('--new', required=True)
    ap.add_argument('--runs', type=int, default=300)
    ap.add_argument('--jobs', type=int, default=3)
    ap.add_argument('--only', default='')
    a = ap.parse_args()
    jobs = []
    for f in sorted(os.listdir(a.new)):
        new = open(os.path.join(a.new, f), encoding='utf-8').read()
        if 'dkExport(' in new and a.only in f:
            jobs.append((f, open(os.path.join(a.old, f), encoding='utf-8').read(), new, a.runs, len(jobs) + 1))
    bad = words = runs = 0
    with ProcessPoolExecutor(a.jobs) as ex:
        for name, n, stored, error in ex.map(check, jobs):
            words += stored
            runs += n
            if error:
                bad += 1
                print(f'{name}: DIFFERENT in run {n}: {error}')
    print(f'{len(jobs)} shaders, {runs} runs, {words} words stored by the old code: {bad} shaders differ')
    return 1 if bad or not jobs else 0


if __name__ == '__main__':
    sys.exit(main())
