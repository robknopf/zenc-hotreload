#!/usr/bin/env python3
"""Debugging reloaded code: gdb on the reload test host (tests/reload/host.zc) running
tests/reload/cases/debug_frames, whose versions the Reloader registers with gdb's JIT
interface. Checks that a breakpoint by .zc file and line binds in each version as it loads,
set before the program starts; that the backtrace from it goes through the module's functions
(one with a frame over 4 KB) into the host's; and that an argument and a local read right.
Then the same from VS Code's debug adapters, where they're installed (vscode_debug.py).

Usage: tests/scripts/run_debugger_tests.py [ZC]   (default ./zc)
Env:   TCC_DIR=dir   the libtcc to link the host with (default zc's own). It must be 0.9.28 or
                     later: 0.9.27 writes stabs, which gdb doesn't bind breakpoints in (then
                     this is skipped).
       CC=...        the compiler for the host (default cc)
Skipped, successfully, without gdb or a libtcc that writes DWARF.
"""

import os
import re
import shutil
import subprocess
import sys
import tempfile

from reload_common import (EXE, ROOT, build, compiles, host_libs, indented, results, run,
                           tcc_flags, zc_path, zc_tcc_dir)

CASE = os.path.join(ROOT, 'tests', 'reload', 'cases', 'debug_frames')


def main(argv):
    zc = zc_path(argv)
    if not shutil.which('gdb'):
        print('Debugger tests skipped: no gdb')
        return 0
    work = tempfile.mkdtemp()
    try:
        return run_all(zc, work)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def run_all(zc, work):
    os.chdir(ROOT)
    flags = tcc_flags(os.environ.get('TCC_DIR') or zc_tcc_dir(zc)) + host_libs()
    # libtcc 0.9.27 defines TCC_RELOCATE_AUTO; 0.9.28, which writes DWARF, doesn't.
    if not compiles('#include <libtcc.h>\n#ifdef TCC_RELOCATE_AUTO\n#error stabs\n#endif\n'
                    'int main(void) { tcc_delete(tcc_new()); return 0; }\n', flags, os.path.join(work, 'probe' + EXE)):
        print('Debugger tests skipped: no libtcc 0.9.28 or later (TCC_DIR)')
        return 0
    host = os.path.join(work, 'host' + EXE)
    log = os.path.join(work, 'build.log')
    if not build(zc, os.path.join(ROOT, 'tests', 'reload', 'host.zc'), host, flags, log, extra=['-g']):
        print('Debugger tests: the host does not build')
        print(indented(log, '  ', 10), end='')
        return 1

    # (the return: tcc's line table also puts a function's first instructions on its second
    # line, so a breakpoint there has two places)
    with open(os.path.join(CASE, 'step1.zc')) as f:
        line = next(n for n, text in enumerate(f, 1) if 'return doubled;' in text)
    run_dir = os.path.join(work, 'run')
    os.makedirs(run_dir)
    cmds = os.path.join(work, 'cmds')
    with open(cmds, 'w') as f:
        f.write('\n'.join(['set breakpoint pending on', 'set pagination off', 'set confirm off',
                           f'break step1.zc:{line}', f'break step2.zc:{line}', 'run', 'bt 4', 'print x',
                           'print doubled', 'continue', 'bt 3', 'print doubled', 'frame 1', 'info locals',
                           'delete', 'continue']) + '\n')
    gdb_out = os.path.join(work, 'gdb.out')
    with open(gdb_out, 'w') as f:
        run(['gdb', '-q', '-batch', '-x', cmds, '--args', host, zc, CASE, run_dir], timeout=120,
            stdout=f, stderr=subprocess.STDOUT)
    with open(gdb_out, errors='replace') as f:
        gdb_text = f.read()

    passed = failed = 0
    checks = [
        ('a breakpoint by line binds in version 1', rf'inner \(x=10\) at [^ ]*step1\.zc:{line}'),
        ('the backtrace goes through a frame over 4 KB', r'#1 .*big \(x=10\) at [^ ]*step1\.zc:'),
        ("and the module's entry point", r'#2 .*reload_step \(_state=[^)]*\) at [^ ]*step1\.zc:'),
        ('and on into the host', r'#3 .*zr_call \('),
        ('an argument reads right', r'^\$1 = 10$'),
        ('a local reads right', r'^\$2 = 20$'),
        ('the breakpoint binds in version 2 as it loads', rf'inner \(x=10\) at [^ ]*step2\.zc:{line}'),
        ('and in version 2', r'^\$3 = 20$'),
        ('a local of a caller in version 2', r'^buf = '),
        ('the program runs to its end', r'exited normally|exited with code 0'),
    ]
    for what, pattern in checks:
        if re.search(pattern, gdb_text, re.M):
            print(f'  [PASS] {what}')
            passed += 1
        else:
            print(f"  [FAIL] {what} (gdb's output doesn't match: {pattern})")
            failed += 1

    # The same from VS Code: its debug adapters (CodeLLDB, the C/C++ extension's gdb), driven
    # as VS Code drives them, where they're installed (tests/scripts/vscode_debug.py).
    r = subprocess.run([sys.executable, os.path.join(ROOT, 'tests', 'scripts', 'vscode_debug.py'), host, zc, CASE,
                        os.path.join(work, 'vsrun')], capture_output=True, text=True)
    vs = r.stdout + r.stderr
    for l in vs.splitlines():
        if re.match(r'^\s+\[(PASS|FAIL|SKIP)\]', l):
            print(l)
    m = re.search(r'^vscode: (\d+) passed, (\d+) failed$', vs, re.M)
    if not m:
        print("  [FAIL] the VS Code checks didn't finish")
        print(indented(vs, '      ', 10, tail=True), end='')
        failed += 1
    else:
        passed += int(m.group(1))
        failed += int(m.group(2))

    code = results('debugger', [('Passed: ', passed, True), ('Failed: ', failed, True)])
    if failed:
        lines = [l for l in gdb_text.splitlines() if 'New Thread' not in l and not re.search('Thread .* exited', l)]
        print(indented('\n'.join(lines[:40]), '      gdb: '), end='')
        return 1
    return code


if __name__ == '__main__':
    sys.stdout.reconfigure(line_buffering=True, errors='replace')
    sys.exit(main(sys.argv))
