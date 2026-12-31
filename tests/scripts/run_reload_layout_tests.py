#!/usr/bin/env python3
"""The layout of structs with reserved room (`@reserve_for_reload(N)`) in the C that
`zc transpile --reload` writes, with and without `--layout FILE`.

Each test compiles versions of a module with every C compiler found (zc's tcc, CC, clang)
and compares the offsets and sizes they give, not the text of the C. Between two versions it
writes the layout file as a reload host would: from the manifest of the version before, where
its room is, and the gaps the version before already had (`next_layout`).

Usage: tests/scripts/run_reload_layout_tests.py [ZC]   (default ./zc)
Env:   CC=...        a C compiler besides tcc and clang (default cc)
       LAYOUT_SEED=N, LAYOUT_ROUNDS=N   the random edits (default 1, 12)
"""

import copy
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile

from reload_common import EXE, ROOT, cc, results, zc_path, zc_tcc_dir

# Prints, for the types of a module, what its manifest says. What a host gives a module
# (std/reload.zc, std/reload_heap.zc) is replaced by the least that runs it.
PRINT_C = r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define ZC_RELOAD_OWN_GLOBALS
#include "%(module)s"
void zr_heap_note(void *base, const char *type, size_t size, size_t count) {}
void zr_heap_move(void *was, void *base, const char *type, size_t size, size_t count) {}
void zr_heap_drop(void *base) {}
void *zr_tls_get(void **handle, const char *key, size_t size, const void *init)
{
    if (!*handle && (*handle = calloc(1, size)) && init) memcpy(*handle, init, size);
    return *handle;
}
int main(void)
{
    const ZcManifest *m = _zc_manifest();
    for (unsigned i = 0; i < m->ntypes; i++)
    {
        const ZcMfType *t = &m->types[i];
        printf("type %%s %%u %%u\n", t->c_name, t->size, t->align);
        for (unsigned j = 0; j < t->nfields; j++)
            printf("field %%u %%u %%s %%s\n", t->fields[j].offset, t->fields[j].size,
                   t->fields[j].name, t->fields[j].type ? t->fields[j].type : "?");
    }
    printf("run\n");
    fflush(stdout);
%(body)s
    return 0;
}
'''


class Failure(Exception):
    pass


def check(ok, what):
    if not ok:
        raise Failure(what)


class Struct:
    def __init__(self, name, size, align):
        self.name, self.size, self.align = name, size, align
        self.fields = {}  # name: (offset, size, type), in the manifest's order

    def offsets(self):
        return {name: f[0] for name, f in self.fields.items()}


class Tester:
    def __init__(self, zc, work):
        self.zc, self.work, self.count = zc, work, 0
        self.compilers = []
        tcc = zc_tcc_dir(zc)
        if tcc and os.path.exists(os.path.join(tcc, 'tcc' + EXE)):
            self.compilers.append(('tcc', [os.path.join(tcc, 'tcc' + EXE), '-B' + tcc]))
        self.compilers.append((' '.join(cc()), cc() + ['-w']))
        self.compilers.append((' '.join(cc()) + ' -O2', cc() + ['-w', '-O2']))
        if shutil.which('clang'):
            self.compilers.append(('clang', ['clang', '-w']))

    def path(self, suffix):
        self.count += 1
        return os.path.join(self.work, f'{self.count}{suffix}')

    def zc_run(self, args):
        return subprocess.run([self.zc] + args, capture_output=True, text=True, timeout=60)

    def transpile(self, source, layout=None, flags=('--reload',), name=None):
        """The C of a module (a path) and what zc printed. `layout`: the file's text, or a path
        that isn't there. `name`: the module's path, for texts of C to be compared."""
        src = name or self.path('.zc')
        out = src + '.c'
        with open(src, 'w') as f:
            f.write(source)
        args = ['transpile', *flags]
        if layout is not None:
            path = layout if layout.startswith('/') else self.path('.layout')
            if path != layout:
                with open(path, 'w', newline='') as f:
                    f.write(layout)
            args += ['--layout', path]
        r = self.zc_run(args + [src, '-o', out])
        check(r.returncode == 0, f'zc failed:\n{r.stdout}{r.stderr}{source}')
        return out, r.stdout + r.stderr

    def layouts(self, module_c, body=''):
        """The module's structs as each compiler lays them out, and what `body` printed: the
        same from all of them."""
        first = None
        for name, command in self.compilers:
            main, exe = self.path('.c'), self.path(EXE)
            with open(main, 'w') as f:
                f.write(PRINT_C % {'module': os.path.basename(module_c), 'body': body})
            r = subprocess.run(command + [main, '-o', exe, '-lm'], capture_output=True, text=True,
                               timeout=120)
            check(r.returncode == 0, f'{name}: {(r.stdout + r.stderr)[:2000]}\nin {module_c}')
            r = subprocess.run([exe], capture_output=True, text=True, timeout=60)
            check(r.returncode == 0, f'{name}: exit {r.returncode}: {r.stdout[-500:]}{r.stderr}')
            os.remove(exe)
            if first is None:
                first = r.stdout
            check(r.stdout == first, f'{name} differs from {self.compilers[0][0]}:\n{r.stdout}\n{first}')
        described, printed = first.split('run\n', 1)
        structs, current = {}, None
        for line in described.splitlines():
            word, rest = line.split(' ', 1)
            if word == 'type':
                name, size, align = rest.rsplit(' ', 2)
                current = structs[name] = Struct(name, int(size), int(align))
            else:
                offset, size, name, ctype = rest.split(' ', 3)
                current.fields[name] = (int(offset), int(size), ctype)
        return structs, printed


class Module:
    """A module loaded by a pretend reload host, which keeps what the layout file needs: each
    struct with room, its fields and gaps, and where the room is."""

    def __init__(self, tester, reserved):
        self.t, self.reserved = tester, reserved  # {C name: bytes of room}
        self.running = {}   # C name: {'size', 'align', 'items': [...], 'room': (offset, size)}
        self.structs, self.printed, self.said = {}, '', ''

    def text(self):
        lines = ['zc-layout 1']
        for name, s in self.running.items():
            lines.append(f"struct {s['size']} {s['align']} {name}")
            at, room, room_size = 0, *s['room']
            placed = False
            for offset, size, field, ctype in s['items']:
                if not placed and offset >= room:
                    lines.append(f'room {room} {room_size}')
                    placed = True
                lines.append(f'field {offset} {size} {field} {ctype}' if field else f'gap {offset} {size}')
            if not placed:
                lines.append(f'room {room} {room_size}')
            lines.append('end')
        return '\n'.join(lines) + '\n'

    def load(self, source, body='', layout=True):
        """Loads a version. With `layout` False, as today's Reloader does: no --layout."""
        use = self.text() if layout and self.running else None
        module, self.said = self.t.transpile(source, use)
        self.module = module
        self.structs, self.printed = self.t.layouts(module, body)
        before, self.running = self.running, {}
        for name, room_size in self.reserved.items():
            s = self.structs.get(name)
            if not s:
                continue
            old = before.get(name) if use else None
            items = sorted((o, size, f, ctype) for f, (o, size, ctype) in s.fields.items())
            grown = not old or (s.size, s.align) != (old['size'], old['align']) or \
                any(f in s.fields and s.fields[f][0] != o for o, _, f, _ in old['items'] if f)
            if grown:  # laid out afresh, or grown: the room is after the last field
                end = max([o + size for o, size, _, _ in items], default=1)
                room = ((end + 7) // 8 * 8, room_size)
            else:
                room = old['room']
                taken = [(o, o + size) for o, size, _, _ in items]
                for o, size, _, _ in old['items']:
                    if size and not any(a < o + size and o < b for a, b in taken):
                        items.append((o, size, None, None))
                items.sort(key=lambda i: i[0])
            self.running[name] = {'size': s.size, 'align': s.align, 'items': items, 'room': room}
        return self.structs


FOE = 'struct Vec2 { x: f32; y: f32; }\n%s\n@reserve_for_reload(32)\nstruct Foe { %s }\n%s\n'


def foe(fields, code='fn touch(_f: Foe*) {}', types=''):
    return FOE % (types, fields, code)


# The size of a struct and the offset of each of its fields.
def expect(structs, size, name='Foe', align=None, **offsets):
    s = structs[name]
    check(s.offsets() == offsets, f'{name}: offsets {s.offsets()}, expected {offsets}')
    check(s.size == size, f'{name}: size {s.size}, expected {size}')
    check(align is None or s.align == align, f'{name}: alignment {s.align}, expected {align}')


def test_room_at_the_end(t):
    m = Module(t, {})
    s = m.load(foe('hp: int; pos: Vec2;'), r'''
    printf("%d %d\n", (int)offsetof(Foe, _z_reserved), (int)sizeof(((Foe *)0)->_z_reserved));''')
    expect(s, 48, hp=0, pos=4, align=8)
    check(m.printed == '16 32\n', f'the room is at {m.printed!r}')


def test_default_and_rounded_size(t):
    s = Module(t, {}).load('@reserve_for_reload\nstruct A { v: i64; }\n@reserve_for_reload(20)\n'
                           'struct B { v: i64; }\n@reserve_for_reload(0x40)\nstruct C { v: i64; }\n'
                           'fn touch(_a: A*, _b: B*, _c: C*) {}\n')
    check([s[n].size for n in 'ABC'] == [40, 32, 72], f'sizes {[s[n].size for n in "ABC"]}')


def test_add_anywhere(t):
    for fields in ('gold: int; hp: int; pos: Vec2;', 'hp: int; gold: int; pos: Vec2;',
                   'hp: int; pos: Vec2; gold: int;'):
        m = Module(t, {'Foe': 32})
        m.load(foe('hp: int; pos: Vec2;'))
        expect(m.load(foe(fields)), 48, hp=0, pos=4, gold=16, align=8)


def test_add_twice_then_more(t):
    m = Module(t, {'Foe': 32})
    m.load(foe('hp: int; pos: Vec2;'))
    m.load(foe('gold: int; hp: int; pos: Vec2;'))
    expect(m.load(foe('label: char*; gold: int; hp: int; b: u8; pos: Vec2;')), 48,
           hp=0, pos=4, gold=16, label=24, b=32)
    expect(m.load(foe('c: u8; label: char*; gold: int; hp: int; b: u8; pos: Vec2;')), 48,
           hp=0, pos=4, gold=16, label=24, b=32, c=33)


def test_source_order_kept(t):
    # Literals, derived methods and the manifest go by the source's order; values stay with
    # their names.
    m = Module(t, {'Foe': 32})
    code = '''
@link_name("make_foe")
fn make_foe() -> Foe { return Foe{%s}; }
@link_name("same_foe")
fn same_foe(a: Foe*, b: Foe*) -> bool { return a.eq(b); }
'''
    derive = '@derive(Eq, Debug)\n'
    source = lambda fields, values: foe(fields, code % values).replace('@reserve', derive + '@reserve')
    m.load(source('hp: int; mp: int;', 'hp: 1, mp: 2'))
    s = m.load(source('gold: int; hp: int; silver: i64; mp: int;', 'gold: 3, hp: 1, silver: 4, mp: 2'),
               r'''
    Foe a = make_foe(), b = make_foe();
    printf("%d %d %d %d", a.gold, a.hp, (int)a.silver, a.mp);
    printf(" %d", same_foe(&a, &b));
    b.silver = 9;
    printf(" %d\n", same_foe(&a, &b));''')
    check(m.printed == '3 1 4 2 1 0\n', f'printed {m.printed!r}')
    check(list(s['Foe'].fields) == ['gold', 'hp', 'silver', 'mp'], 'the manifest is not in source order')
    expect(s, 40, hp=0, mp=4, gold=8, silver=16)


def test_reorder(t):
    m = Module(t, {'Foe': 32})
    m.load(foe('hp: int; pos: Vec2; mp: i64;'))
    expect(m.load(foe('mp: i64; pos: Vec2; hp: int;')), 56, mp=16, pos=4, hp=0)
    m.load(foe('mp: i64; a: int; pos: Vec2; b: i64; hp: int;'))
    expect(m.load(foe('b: i64; mp: i64; hp: int; pos: Vec2; a: int;')), 56,
           mp=16, pos=4, hp=0, a=24, b=32)


def test_rename(t):
    m = Module(t, {'Foe': 32})
    m.load(foe('hp: int; pos: Vec2; mp: i64;'))
    expect(m.load(foe('health: int; pos: Vec2; mp: i64;')), 56, health=0, pos=4, mp=16)
    # With a field of another type added, and in the room itself.
    expect(m.load(foe('life: int; pos: Vec2; mp: i64; gold: i16;')), 56, life=0, pos=4, mp=16, gold=24)
    expect(m.load(foe('life: int; pos: Vec2; mp: i64; coins: i16;')), 56, life=0, pos=4, mp=16, coins=24)


def test_rename_unclear(t):
    # Two of a type renamed: which is which can't be told, so they are removed and added.
    m = Module(t, {'Foe': 32})
    m.load(foe('a: int; b: int; pos: Vec2;'))
    expect(m.load(foe('c: int; d: int; pos: Vec2;')), 48, pos=8, c=16, d=20)


def test_remove(t):
    m = Module(t, {'Foe': 32})
    m.load(foe('hp: int; pos: Vec2; mp: i64;'))
    expect(m.load(foe('hp: int; mp: i64;')), 56, hp=0, mp=16)
    # The gap isn't used again; the next field goes in the room.
    expect(m.load(foe('hp: int; mp: i64; v: Vec2;')), 56, hp=0, mp=16, v=24)
    # The last of the struct's own fields, then the first.
    expect(m.load(foe('hp: int; v: Vec2;')), 56, hp=0, v=24)
    expect(m.load(foe('v: Vec2;')), 56, v=24)


def test_remove_in_room(t):
    m = Module(t, {'Foe': 32})
    m.load(foe('hp: int; pos: Vec2;'))
    m.load(foe('hp: int; pos: Vec2; a: u8; b: i64; c: i16;'))
    expect(m.load(foe('hp: int; pos: Vec2; b: i64; c: i16;')), 48, hp=0, pos=4, b=24, c=32)
    expect(m.load(foe('hp: int; pos: Vec2; b: i64;')), 48, hp=0, pos=4, b=24)
    expect(m.load(foe('hp: int; pos: Vec2; b: i64; d: u8;')), 48, hp=0, pos=4, b=24, d=34)
    expect(m.load(foe('hp: int; pos: Vec2;')), 48, hp=0, pos=4)
    expect(m.load(foe('hp: int; pos: Vec2; e: u8;')), 48, hp=0, pos=4, e=35)


def test_remove_with_its_type(t):
    m = Module(t, {'Foe': 32})
    gone = 'struct Gone { a: i64; b: i16; }'
    m.load(foe('hp: int; g: Gone; mp: int;', types=gone))
    expect(m.load(foe('hp: int; mp: int;')), 64, hp=0, mp=24)
    m.load(foe('hp: int; mp: int; g: Gone;', types=gone))
    expect(m.load(foe('hp: int; mp: int; x: u8;')), 64, hp=0, mp=24, x=48)


def test_remove_everything(t):
    m = Module(t, {'Foe': 32})
    m.load(foe('hp: int; pos: Vec2;'))
    expect(m.load(foe('')), 48)
    expect(m.load(foe('a: int;')), 48, a=16)


def test_no_fields(t):
    m = Module(t, {'Foe': 32})
    expect(m.load(foe('')), 40)
    expect(m.load(foe('a: int;')), 40, a=8)


def test_overflow_grows(t):
    m = Module(t, {'Foe': 32})
    m.load(foe('hp: int; pos: Vec2;'))
    s = m.load(foe('hp: int; pos: Vec2; big: [i64; 6];'))
    expect(s, 72, hp=0, pos=4, big=16)
    # One byte too much, in a type zc can't size, and past a room already used.
    m = Module(t, {'Foe': 32})
    m.load(foe('hp: int; pos: Vec2;'))
    m.load(foe('hp: int; pos: Vec2; a: [u8; 30];'))
    s = m.load(foe('hp: int; pos: Vec2; a: [u8; 30]; b: T3;', types='struct T3 { v: [u8; 3]; }'))
    check(s['Foe'].size > 48 and s['Foe'].offsets()['b'] == 46, f"size {s['Foe'].size}")


def test_exactly_full(t):
    for fields in (' '.join(f'n{i}: int;' for i in range(8)),
                   ' '.join(f'p{i}: char*;' for i in range(4)),
                   'a: u8; b: i64; c: [i32; 4];', 'a: [u8; 32];', 'b: [bool; 28]; c: f32;'):
        m = Module(t, {'Foe': 32})
        m.load(foe('hp: int; pos: Vec2;'))
        s = m.load(foe('hp: int; pos: Vec2; ' + fields))
        check(s['Foe'].size == 48, f"{fields} size {s['Foe'].size}")
        # And the version after it, the same or with one gone.
        check(m.load(foe('hp: int; pos: Vec2; ' + fields))['Foe'].size == 48, fields + ' again')
        check(m.load(foe('hp: int; pos: Vec2;'))['Foe'].size == 48, fields + ' removed')
        check(m.load(foe('hp: int; pos: Vec2; more: u8;'))['Foe'].size > 48, fields + ' and more')


def test_exactly_full_unknown_size(t):
    # zc can't tell that a struct fills the room: the C must compile, and the struct grows.
    m = Module(t, {'Foe': 32})
    types = 'struct Four { v: [i64; 4]; }'
    m.load(foe('hp: int; pos: Vec2;', types=types))
    s = m.load(foe('hp: int; pos: Vec2; four: Four;', types=types))
    expect(s, 56, hp=0, pos=4, four=16)


def test_over_aligned(t):
    big = '@align(16)\nstruct Big { v: [f32; 4]; }'
    # A struct's own: removing it leaves its place, the size and the alignment.
    m = Module(t, {'Foe': 32})
    expect(m.load(foe('hp: int; b: Big; mp: int;', types=big)), 80, hp=0, b=16, mp=32, align=16)
    expect(m.load(foe('hp: int; mp: int;')), 80, hp=0, mp=32, align=16)
    expect(m.load(foe('mp: int; x: i64; hp: int;')), 80, hp=0, mp=32, x=40, align=16)
    # Added where the struct is aligned enough already, and removed again.
    m = Module(t, {'Foe': 32})
    m.load(foe('b: Big; hp: int;', types=big))
    expect(m.load(foe('b: Big; hp: int; c: Big;', types=big)), 64, b=0, hp=16, c=32, align=16)
    # Added where it is not: the C compiles, and the alignment tells that it changed.
    m = Module(t, {'Foe': 32})
    m.load(foe('hp: int;'))
    s = m.load(foe('hp: int; b: Big;', types=big))
    expect(s, 48, hp=0, b=16, align=16)
    # Added after a field that isn't: it moves the room to its own alignment, where it stays when
    # it is removed.
    m = Module(t, {'Foe': 32})
    m.load(foe('b: Big; hp: int; x: i64; mp: u8;', types=big))
    expect(m.load(foe('b: Big; hp: int; x: i64; mp: u8; c: Big; d: u8;', types=big)), 80,
           b=0, hp=16, x=24, mp=32, c=48, d=64, align=16)
    expect(m.load(foe('b: Big; hp: int; x: i64; mp: u8; d: u8;', types=big)), 80,
           b=0, hp=16, x=24, mp=32, d=64, align=16)
    # More than fits, but in the padding the struct's alignment gives it: nothing moves.
    m = Module(t, {'Foe': 32})
    m.load(foe('b: Big; hp: int; x: i64; mp: u8;', types=big))
    for _ in range(2):
        expect(m.load(foe('b: Big; hp: int; x: i64; mp: u8; y: [u8; 34];', types=big)), 80,
               b=0, hp=16, x=24, mp=32, y=40, align=16)
    # A SIMD type, and an @align struct with room of its own.
    simd = '@vector(4)\nstruct F4 { v: f32; }'
    # (tcc has no vector types: it reads one as its element)
    others = copy.copy(t)
    others.compilers = [c for c in t.compilers if c[0] != 'tcc']
    m = Module(others, {'Foe': 32})
    m.load(foe('f: F4; hp: int;', types=simd))
    s = m.load(foe('hp: int; n: int;'))
    check(s['Foe'].offsets() == {'hp': 16, 'n': 24} and s['Foe'].align == 16, str(s['Foe'].offsets()))
    m = Module(t, {'Foe': 32})
    source = lambda fields: foe(fields).replace('@reserve', '@align(64)\n@reserve')
    expect(m.load(source('hp: int;')), 64, hp=0, align=64)
    expect(m.load(source('hp: int; mp: i64;')), 64, hp=0, mp=8, align=64)


def test_nested(t):
    # The struct in another, in an array, in a Vec, and in another one with room.
    outer = '''import "std/vec.zc"
struct Vec2 { x: f32; y: f32; }
@reserve_for_reload(32)
struct Foe { %s }
@reserve_for_reload(16)
struct Pack { lead: Foe; n: int; %s }
struct Level { id: u8; boss: Foe; foes: [Foe; 3]; after: u8; pack: Pack; last: u8; }
@link_name("sum_vec")
fn sum_vec() -> int {
    let v = Vec<Foe>::new();
    for i in 0..5 { v.push(Foe{hp: i, pos: Vec2{x: 1.0, y: 2.0}%s}); }
    let sum = 0;
    for i in 0..5 { sum += v[i].hp * 10%s; }
    return sum;
}
fn touch(_l: Level*) {}
'''
    body = '''    printf("%d %d %d\\n", sum_vec(), (int)sizeof(Foe),
           (int)(offsetof(Level, foes) + 2 * sizeof(Foe) + offsetof(Foe, hp)));'''
    m = Module(t, {'Foe': 32, 'Pack': 16})
    level = m.load(outer % ('hp: int; pos: Vec2;', '', '', ''), body)['Level']
    check(m.printed == '100 48 152\n', f'printed {m.printed!r}')
    now = m.load(outer % ('gold: int; hp: int; pos: Vec2;', 'extra: i64;', ', gold: 1', ' + v[i].gold'),
                 body)
    check(m.printed == '105 48 152\n', f'printed {m.printed!r}')
    check((now['Level'].fields, now['Level'].size) == (level.fields, level.size),
          'the struct that holds them changed')
    check(now['Pack'].offsets() == {'lead': 0, 'n': 48, 'extra': 56}, str(now['Pack'].offsets()))


def test_generic(t):
    # Each instance has the room, and a layout of its own.
    box = '@reserve_for_reload(16)\nstruct Box<T> { %s }\nfn touch(a: Box<i64>*, b: Box<u8>*) {}\n'
    m = Module(t, {'Box__int64_t': 16, 'Box__uint8_t': 16})
    expect(m.load(box % 'v: T;'), 24, 'Box__int64_t', v=0)
    s = m.load(box % 'w: T; v: T;')
    expect(s, 24, 'Box__int64_t', v=0, w=8)
    expect(s, 24, 'Box__uint8_t', v=0, w=8)
    # Named before the template is declared.
    s = Module(t, {}).load('fn touch(a: Box<i64>*) {}\n@reserve_for_reload(16)\nstruct Box<T> { v: T; }\n')
    expect(s, 24, 'Box__int64_t', v=0)


def test_names(t):
    # A C name of its own, a field mixed in with `use`, and types of more than one word.
    m = Module(t, {'c_foe': 32})
    source = '''struct Base { id: int; }
@link_name("c_foe")
@reserve_for_reload(32)
struct Foe { use Base; hp: int; %s }
fn touch(f: Foe*) { f.hp = 1; }
'''
    m.load(source % '')
    expect(m.load(source % 'f: fn*(int, char*) -> int; s: c_ulong;'), 40, 'c_foe',
           id=0, hp=4, f=8, s=16)
    expect(m.load(source % 's: c_ulong; f: fn*(int, char*) -> int;'), 40, 'c_foe',
           id=0, hp=4, f=8, s=16)


def test_retype_is_fresh(t):
    # The objects have to be moved for it, so the struct gets its source order and a new room.
    m = Module(t, {'Foe': 32})
    m.load(foe('hp: int; mp: int;'))
    m.load(foe('gold: int; hp: int; mp: int;'))
    expect(m.load(foe('gold: int; hp: i64; mp: int;')), 56, gold=0, hp=8, mp=16)


def test_other_size_is_fresh(t):
    m = Module(t, {'Foe': 32})
    m.load(foe('hp: int; mp: int;'))
    s = m.load(foe('gold: int; hp: int; mp: int;').replace('(32)', '(64)'))
    expect(s, 80, gold=0, hp=4, mp=8)


def test_attribute_removed(t):
    m = Module(t, {'Foe': 32})
    m.load(foe('hp: int; mp: int;'))
    expect(m.load(foe('gold: int; hp: int; mp: int;').replace('@reserve_for_reload(32)', '')), 12,
           gold=0, hp=4, mp=8)
    check('warning' not in m.said, m.said)


def test_room_is_zeroed(t):
    # A literal assigned over junk zeroes the room, unused or in part.
    m = Module(t, {'Foe': 32})
    source = 'fn put(f: Foe*) { *f = Foe{%s}; }'
    body = r'''
    static union { Foe f; unsigned char b[sizeof(Foe)]; } u;
    int junk = 0;
    memset(&u, 0xff, sizeof u);
    %s(&u.f);
    for (size_t i = %d; i < sizeof(Foe); i++) junk += u.b[i] != 0;
    printf("%%d\n", junk);'''
    name = lambda c: re.search(r'void (\w*put)\(Foe\s*\*', open(c).read()).group(1)
    module, _ = t.transpile(foe('hp: int; pos: Vec2;', source % 'hp: -1, pos: Vec2{x: 1.0, y: 1.0}'))
    check(t.layouts(module, body % (name(module), 16))[1] == '0\n', 'the unused room keeps junk')
    m.load(foe('hp: int; pos: Vec2;'))
    module, _ = t.transpile(foe('hp: int; pos: Vec2; gold: int;',
                                source % 'hp: -1, pos: Vec2{x: 1.0, y: 1.0}, gold: -1'), m.text())
    check(t.layouts(module, body % (name(module), 20))[1] == '0\n', 'the rest of the room keeps junk')


def test_wrong_files(t):
    # A file that is missing or wrong is ignored, with a warning: the C is what it is without.
    source = foe('gold: int; hp: int; pos: Vec2;')
    name = t.path('.zc')
    text = lambda layout=None: (lambda out: (open(out[0]).read(), out[1]))(
        t.transpile(source, layout, name=name))
    plain, _ = text()
    good = 'zc-layout 1\nstruct 48 8 Foe\nfield 0 4 hp int32_t\nfield 4 8 pos Vec2\nroom 16 32\nend\n'
    c, said = text(good)
    check(c != plain and 'warning' not in said, 'a good file is not used:\n' + said)
    check(text(good.replace('\n', '\r\n'))[0] == c, 'line ends of Windows')
    check(text(good.replace('room', '# a comment\n\nroom'))[0] == c, 'comments and blank lines')
    wrong = [
        '', 'junk\n', '\0\1\2', good.replace('layout 1', 'layout 2'), good[:-4], good[:60],
        good.replace('struct 48', 'struct 40'), good.replace('48 8 Foe', '48 3 Foe'),
        good.replace('48 8 Foe', '48 8'), good.replace('48 8 Foe', '48 8 Foe x'),
        good.replace('0 4 hp', '0 -4 hp'), good.replace('0 4 hp', '0 4'),
        good.replace('0 4 hp', '0 99999999999999999999 hp'), good.replace('0 4 hp', '0x0 4 hp'),
        good.replace('4 8 pos', '2 8 pos'), good.replace('pos Vec2', 'hp int32_t'),
        good.replace('room 16 32\n', ''), good.replace('room 16 32', 'room 12 32'),
        good.replace('room 16 32', 'room 8 32'), good.replace('room 16 32', 'room 16 0'),
        good.replace('room 16 32', 'room 16 32\nroom 16 32'),
        good.replace('room 16 32', 'room 16 32\nfield 8 4 x int32_t'),
        good.replace('room 16 32', 'room 16 32\ngap 40 16'),
        good.replace('room 16 32', 'room 16 32\ngap 17 1'),
        good.replace('room 16 32', 'gap 12 0\nroom 16 32'), good.replace('room', 'rooms'),
        good + good.split('\n', 1)[1], good.replace('end\n', 'struct 48 8 Bar\nend\n'),
        '/nonexistent/file.layout',
    ]
    for layout in wrong:
        c, said = text(layout)
        check(c == plain, f'a wrong file changed the C:\n{layout}')
        check('warning: --layout' in said, f'no warning for:\n{layout}\n{said}')
    # A file about another version of the struct, or other structs: no warning, and C that
    # compiles, whatever it says.
    for layout in (good.replace('Foe', 'Bar'), good.replace('int32_t', 'float'),
                   good.replace('0 4 hp int32_t', '0 2 hp int32_t'),
                   good.replace('room 16 32', 'gap 13 1\nroom 16 32\ngap 16 2\nfield 24 4 gold int32_t'),
                   good.replace('48 8 Foe', '80 16 Foe').replace('4 8 pos Vec2', '16 16 gone F4')
                   .replace('room 16', 'room 48')):
        module, said = t.transpile(source, layout, name=name)
        check('warning' not in said, said)
        s = t.layouts(module)[0]['Foe']
        check(sorted(s.fields) == ['gold', 'hp', 'pos'], 'fields lost')
        spans = sorted((o, o + size) for o, size, _ in s.fields.values())
        check(all(a[1] <= b[0] for a, b in zip(spans, spans[1:])), f'fields overlap: {spans}')


def test_errors(t):
    room = '@reserve_for_reload'
    cases = [
        (f'{room}(0)\nstruct A {{ v: int; }}', 'takes a number of bytes from 1 to 65536'),
        (f'{room}(-8)\nstruct A {{ v: int; }}', 'takes a number of bytes'),
        (f'{room}()\nstruct A {{ v: int; }}', 'takes a number of bytes'),
        (f'{room}("32")\nstruct A {{ v: int; }}', 'takes a number of bytes'),
        (f'{room}(3.5)\nstruct A {{ v: int; }}', 'takes a number of bytes'),
        (f'{room}(65537)\nstruct A {{ v: int; }}', 'takes a number of bytes'),
        (f'{room}(99999999999999999999)\nstruct A {{ v: int; }}', 'takes a number of bytes'),
        (f'{room}(8, 8)\nstruct A {{ v: int; }}', 'Expected ) after the size'),
        (f'{room}\n@packed\nstruct A {{ v: int; }}', 'cannot be used on a @packed struct'),
        (f'@packed\n{room}\nstruct A {{ v: int; }}', 'cannot be used on a @packed struct'),
        (f'{room}\n@crepr("struct a")\nstruct A {{ v: int; }}', 'cannot be used on a @crepr struct'),
        (f'{room}\n@vector(4)\nstruct A {{ v: f32; }}', 'cannot be used on a @vector struct'),
        (f'{room}\nstruct A {{ v: u32 : 3; w: int; }}', 'cannot be used on a struct with bit-fields'),
        (f'{room}\nstruct A;', 'write it where the struct is defined'),
        (f'{room}\nextern struct A;', 'write it where the struct is defined'),
        (f'{room}\nunion A {{ v: int; w: f32; }}', 'can only be used on a struct, not on a union'),
        (f'{room}\nextern union A;', 'can only be used on a struct, not on'),
        (f'{room}\nenum A {{ B, C }}', 'can only be used on a struct, not on'),
        (f'{room}\nfn f() {{}}', 'can only be used on a struct, not on'),
        (f'{room}\nlet g: int = 1;', 'can only be used on a struct, not on'),
        (f'{room}\nalias A = int;', 'can only be used on a struct, not on'),
        (f'{room}\nraw {{ }}', 'can only be used on a struct, not on'),
        (f'struct A {{ v: int; }}\nimpl A {{ {room}\nfn f(self) {{}} }}', 'can only be used on a struct, not on a method'),
        (f'trait A {{ {room}\nfn f(self); }}', 'can only be used on a struct, not on a method'),
    ]
    for source, want in cases:
        src = t.path('.zc')
        with open(src, 'w') as f:
            f.write(source + '\nfn main() {}\n')
        for args in (['check', src], ['transpile', src, '-o', src + '.c'],
                     ['transpile', '--reload', src, '-o', src + '.c']):
            r = t.zc_run(args)
            said = r.stdout + r.stderr
            check(r.returncode != 0 and want in said, f'{" ".join(args[:2])}: expected an error with '
                  f'{want!r}, exit {r.returncode}:\n{source}\n{said}')


def test_raw_block_warning(t):
    source = lambda raw: foe('hp: int; pos: Vec2;', f'raw {{ {raw} }}\nfn touch(f: Foe*) {{}}')
    warning = "This raw block names 'Foe'"
    for raw, warned in (('static Foe first = {10, {1, 2}};', True), ('struct Foe;', True),
                        ('// Foe\nstatic const char *s = "Foe";', False), ('static int Foes;', False),
                        ('struct Q { int Foe; }; static int q(struct Q *p) { return p->Foe; }', None)):
        if warned is None:
            continue
        said = t.transpile(source(raw))[1]
        check((warning in said) == warned, f'{raw}: {said}')
        check(warning not in t.transpile(source(raw), flags=())[1], 'warned without --reload')
    said = t.transpile(foe('hp: int; pos: Vec2;', 'fn touch(f: Foe*) { raw { Foe g; (void)g; } }'))[1]
    check(said.count(warning) == 1, f'in a function: {said}')


def test_nothing_without_reload(t):
    # The attribute changes no C unless the module is for a reload host.
    name = t.path('.zc')
    source = foe('hp: int; pos: Vec2;', 'fn main() { let f = Foe{hp: 1, pos: Vec2{x: 1.0, y: 1.0}}; }')
    read = lambda s, flags: open(t.transpile(s, flags=flags, name=name)[0]).read()
    plain = source.replace('@reserve_for_reload(32)', '')
    for flags in ((), ('--cpp',), ('--reload', '--cpp')):
        check(read(source, flags) == read(plain, flags), f'the C differs with {flags}')
    check(read(source, ('--reload',)) != read(plain, ('--reload',)), '--reload adds no room')


def test_layout_without_reload(t):
    src = t.path('.zc')
    with open(src, 'w') as f:
        f.write('fn main() {}\n')
    r = t.zc_run(['transpile', '--layout', 'x', src, '-o', src + '.c'])
    check(r.returncode != 0 and '--layout is only for --reload' in r.stdout + r.stderr, r.stderr)


def test_random_edits(t):
    """Random edits, one after the other: while the struct doesn't grow, every field kept stays
    where it was, and no two overlap."""
    seed = int(os.environ.get('LAYOUT_SEED', '1'))
    rng = random.Random(seed)
    types = ('struct Pair { a: u8; b: i16; }\nstruct Wide { a: i64; b: u8; }\n'
             '@align(16)\nstruct Big { v: [f32; 4]; }')
    kinds = ['u8', 'i16', 'int', 'i64', 'f32', 'f64', 'char*', '[u8; 5]', '[i16; 3]', 'Pair', 'Wide',
             'Vec2', 'bool', 'Big']
    kept_total = moved = 0
    for round_ in range(int(os.environ.get('LAYOUT_ROUNDS', '12'))):
        fields, n = [], 0
        for _ in range(rng.randrange(0, 5)):
            fields.append((f'f{n}', rng.choice(kinds)))
            n += 1
        source = lambda: foe(' '.join(f'{a}: {b};' for a, b in fields), types=types)
        m = Module(t, {'Foe': 32})
        old = m.load(source())['Foe']
        for _ in range(8):
            before, renamed = list(fields), {}
            edit = rng.choice(['add', 'add', 'add', 'remove', 'rename', 'shuffle'])
            if edit == 'add':
                fields.insert(rng.randrange(len(fields) + 1), (f'f{n}', rng.choice(kinds)))
                n += 1
            elif fields and edit == 'remove':
                fields.pop(rng.randrange(len(fields)))
            elif fields and edit == 'rename':
                i = rng.randrange(len(fields))
                renamed[f'f{n}'] = fields[i][0]
                fields[i] = (f'f{n}', fields[i][1])
                n += 1
            else:
                rng.shuffle(fields)
            now = m.load(source())['Foe']
            what = f'LAYOUT_SEED={seed}, round {round_}: {before} -> {fields} ({m.module})'
            spans = sorted((o, o + size) for o, size, _ in now.fields.values())
            check(all(a[1] <= b[0] for a, b in zip(spans, spans[1:])), f'fields overlap: {what}')
            check(edit == 'add' or (now.size, now.align) == (old.size, old.align), f'resized: {what}')
            if (now.size, now.align) == (old.size, old.align):
                for name, (offset, _, _) in now.fields.items():
                    was = old.fields.get(renamed.get(name, name))
                    check(was is None or was[0] == offset, f'{name} moved: {what}')
                    kept_total += was is not None
            else:
                moved += 1
                m = Module(t, {'Foe': 32})  # (the Reloader's second run: laid out afresh)
                now = m.load(source())['Foe']
            old = now
    check(kept_total > 50 and moved > 0, f'the edits covered too little: {kept_total} {moved}')


def main(argv):
    work = tempfile.mkdtemp()
    os.chdir(ROOT)
    passed, failed_names = 0, []
    try:
        t = Tester(zc_path(argv), work)
        print('  compilers: ' + ', '.join(name for name, _ in t.compilers))
        for name, test in sorted(globals().items()):
            if not name.startswith('test_') or (len(argv) > 2 and argv[2] not in name):
                continue
            try:
                test(t)
                print(f'  [PASS] {name[5:]}')
                passed += 1
            except Failure as e:
                print(f'  [FAIL] {name[5:]}')
                print(''.join(f'      {line}\n' for line in str(e).splitlines()[:30]), end='')
                failed_names.append(name[5:])
    finally:
        if not os.environ.get('LAYOUT_KEEP'):
            shutil.rmtree(work, ignore_errors=True)
    return results('reload layout', [('Passed: ', passed, True), ('Failed: ', len(failed_names), True)],
                   failed_names)


if __name__ == '__main__':
    sys.stdout.reconfigure(line_buffering=True, errors='replace')
    sys.exit(main(sys.argv))
