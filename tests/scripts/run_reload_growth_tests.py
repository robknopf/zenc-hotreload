#!/usr/bin/env python3
"""What a long session of edits leaves in memory for good.

Each test makes one kind of edit over and over (tests/reload/soak_host.zc loads and runs each
version) and checks how much kept memory (std/reload.zc's zl_keep, never released) grew an
edit, once the first few are past, and that what the Reloader knows of old versions (the layouts
their types had, the tags code has for those, the older functions of stubs) doesn't grow
unless kept code needs it. These are counts of the Reloader's own, the same in every run, not
the memory of the process.

Usage: tests/scripts/run_reload_growth_tests.py [ZC]   (default ./zc)
Env:   TCC_DIR=dir   the libtcc to link the host with, an installed tree (default zc's own)
       CC=...        the compiler for the host (default cc)
       GROWTH_EDITS=N   the edits counted of each kind, a multiple of 4 (default 24)
       ZC_RELOAD_REQUIRED=1   a skip is a failure (CI)
"""

import os
import shutil
import subprocess
import sys
import tempfile

from reload_common import (EXE, OWN_LOADER, REQUIRED, ROOT, build, host_libs, indented, results, tcc_flags,
                           zc_path, zc_tcc_dir)

FIRST = 8  # edits before counting: the first pins what stays, and tables get their size

# Kind of edit: (bytes an edit may leave, whether each leaves a layout known, what it is).
KINDS = {
    'bodies': (0, False, 'only the functions\' bodies change'),
    'layout': (64, False, 'Pt gets another layout each time; old code still passes the first'),
    'layout_back': (128, False, 'Pt has two layouts in turn, each for two edits; old code still passes the first'),
    'lambda': (384, False, 'a closure in the state stays on its old code each time'),
    'lambda_layout': (2048, True, 'the same, and what it captured is laid out another way each time'),
}


def source(kind, i):
    """Version i of the module, with that kind of edit since version i - 1."""
    pad = {'layout': i, 'lambda_layout': i, 'layout_back': i // 2 % 2}.get(kind, 0)
    fields = f'pad{pad}: i64; ' if pad else ''
    if pad and kind != 'layout_back' and i % 2:
        fields += 'more: i64; '
    if kind == 'lambda_layout':
        captured = 'let v: Pt; v.x = 3; v.y = 2;'
        use = 'v.x'
    else:
        captured = f'let v: {("int", "i64")[i % 2] if kind == "lambda" else "int"} = 3;'
        use = '(int)v'
    made = i + 1 if kind.startswith('lambda') else 1  # the closure is made again when it changes
    return f'''import "std/io.zc"
struct Pt {{ x: int; {fields}y: int; }}
struct State {{ first: void*; area: fn*(Pt) -> int; add: fn(int) -> int; made: int; }}
fn area(p: Pt) -> int {{ return p.x + p.y; }}
fn number() -> int {{ return {i}; }}
fn first({'' if i == 0 else 'extra: int'}) -> int {{ let p: Pt; p.x = 1; p.y = 2; return area(p); }}
fn make(state: State*) {{
    {captured}
    state.add = fn(x: int) -> int {{ return x + {use} + {i}; }};
}}
@link_name("soak_step")
fn soak_step(state: State*) {{
    if state.first == NULL {{ state.first = (void*)first; state.area = area; }}
    if state.made != {made} {{ make(state); state.made = {made}; }}
    let p: Pt;
    p.x = 4;
    p.y = 5;
    let a = ((fn*() -> int)state.first)();
    let b = state.area(p);
    let c = state.add(1);
    println(f"{{a}} {{b}} {{c}} {{number()}}");
}}
'''


def run_kind(kind, zc, host, work, edits):
    """None, or what is wrong; and the figures."""
    limit, layouts_grow, _ = KINDS[kind]
    module = os.path.join(work, kind + '.zc')
    with open(os.path.join(work, kind + '.err'), 'w') as err:
        p = subprocess.Popen([host, zc, module, os.path.join(work, kind + '.c')], stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, stderr=err, text=True, bufsize=1)

        def ask(command):
            p.stdin.write(command + '\n')
            p.stdin.flush()
            return p.stdout.readline().strip()

        figures = []
        try:
            for i in range(FIRST + edits + 1):
                with open(module, 'w') as f:
                    f.write(source(kind, i))
                got = ask('build')
                if got != f'loaded {i + 1}':
                    return f'edit {i}: {got or "the host ended"}', ''
                want = f'3 9 {4 + i} {i}'
                got = ask('run')
                if got != want or p.stdout.readline().strip() != 'ran':
                    return f'edit {i}: the module printed "{got}", not "{want}"', ''
                words = ask('mem').split()
                figures.append({words[n]: int(words[n + 1]) for n in range(0, len(words), 2)})
            ask('quit')
        finally:
            p.kill()
            p.wait()
    was, now = figures[FIRST], figures[-1]
    kept = (now['kept'] - was['kept']) / edits
    known = ('epochs', 'tags', 'bodies')
    said = f'{kept:.0f} bytes an edit, ' + ', '.join(f'{k} {was[k]} to {now[k]}' for k in known)
    if kept > limit:
        return f'kept memory grew too much (at most {limit} bytes an edit)', said
    for k in known:
        if now[k] - was[k] > (edits if layouts_grow else 0):
            return f'{k} grew', said
    return None, said


def main(argv):
    zc = zc_path(argv)
    if not OWN_LOADER:
        print("Skipped: the Reloader doesn't load versions itself here, so it keeps no memory of its own")
        return 0
    edits = int(os.environ.get('GROWTH_EDITS', '24'))
    work = tempfile.mkdtemp()
    failed = []
    try:
        host, log = os.path.join(work, 'host' + EXE), os.path.join(work, 'host.log')
        flags = tcc_flags(os.environ.get('TCC_DIR') or zc_tcc_dir(zc)) + host_libs()
        if not build(zc, os.path.join(ROOT, 'tests', 'reload', 'soak_host.zc'), host, flags, log):
            print('The host does not build (is libtcc there?):\n' + indented(log, '    ', 20, tail=True), end='')
            return 1 if REQUIRED else 0
        for kind, (_, _, what) in KINDS.items():
            wrong, said = run_kind(kind, zc, host, work, edits)
            print(f'  [{"FAIL" if wrong else "PASS"}] {kind}: {what}' + (f' ({said})' if said else ''))
            if wrong:
                failed.append(kind)
                print(f'    {wrong}\n' + indented(os.path.join(work, kind + '.err'), '    ', 10, tail=True), end='')
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return results('reload growth', [('Passed: ', len(KINDS) - len(failed), True),
                                     ('Failed: ', len(failed), True)], failed)


if __name__ == '__main__':
    sys.exit(main(sys.argv))
