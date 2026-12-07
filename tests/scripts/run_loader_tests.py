#!/usr/bin/env python3
"""The Reloader's own loader (std/reload.zc's zl_load) over the compiler's test programs.

For each test, zc writes the C for tcc (`zc build --cc tcc --emit-c`); that C is then
 - built into a program by tcc (the reference), and run;
 - compiled the way the Reloader compiles a version and loaded by its loader
   (tests/reload/load_host.zc), its constructors and main run.
Both with thread-locals made ordinary globals, as in a reload build. The exit codes must be
the same, and the output too (unless the reference's own output differs from one run to
another, or it prints timings or what threads do in no set order: then only the exit code). A
test whose reference doesn't build or run here is skipped: what's tested is the loader, not
tcc or the test.

Usage: tests/scripts/run_loader_tests.py [ZC]   (default ./zc)
Env:   TCC=path   the tcc to build the references with (default zc's own, or tcc on PATH).
                  load_host is linked against that tcc's libtcc, so both are the same version.
       CC=...     the compiler for load_host (default cc)
       ZC_LOADER_TESTS="a.zc b.zc"   only these
       ZC_LOADER_VERBOSE=1           say why each skipped test was
Skipped, successfully, when tcc or libtcc is not available (a failure with
ZC_RELOAD_REQUIRED=1, as CI sets).
"""

import difflib
import filecmp
import os
import shutil
import subprocess
import sys
import tempfile

from reload_common import (EXE, REQUIRED, ROOT, build, host_libs, indented, results, run,
                           zc_path, zc_tcc_dir)

MORE_RUNS = 8  # of a reference whose output the loaded program's differs from


def output_repeats(ref, ref1, d):
    """Whether the reference prints what is in `ref1` on each of MORE_RUNS more runs.

    Two runs alike don't show that a program's output repeats: a Map is walked in the order
    of its hashes, whose seed is random for each process, and three keys come out in the same
    order one time in six. Only an output that repeats is compared with the loaded program's.
    """
    again = os.path.join(d, 'ref_again.out')
    for _ in range(MORE_RUNS):
        with open(again, 'w') as out:
            run([ref], timeout=30, cwd=d, stdin=subprocess.DEVNULL, stdout=out,
                stderr=subprocess.DEVNULL)
        if not filecmp.cmp(ref1, again, shallow=False):
            return False
    return True


NOT_FOR_TCC = ('test_intel.zc', 'test_attributes.zc', 'test_simd_native.zc', '_arm64.zc', '_aarch64.zc')
ORDER_FREE = ('thread', 'concurren', 'sync', 'std_expansion')  # timings, threads' order


def main(argv):
    zc = zc_path(argv)
    work = tempfile.mkdtemp()
    try:
        return run_all(zc, work)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def find_tcc(zc):
    tcc = os.environ.get('TCC', '')
    zc_tcc = zc_tcc_dir(zc)
    if not tcc and zc_tcc:  # zc's own (vendor/tinycc)
        for t in (os.path.join(zc_tcc, 'tcc'), os.path.join(zc_tcc, 'tcc.exe')):
            if os.path.isfile(t) and os.access(t, os.X_OK):
                tcc = t
        if tcc:  # (load_host compiles as the Reloader does, without asking zc where tcc's headers are)
            os.environ['ZC_TCC_DIR'] = zc_tcc
    return tcc or shutil.which('tcc') or ''


def test_files():
    if os.environ.get('ZC_LOADER_TESTS'):
        return os.environ['ZC_LOADER_TESTS'].split()
    found = []
    for dirpath, dirnames, filenames in os.walk('tests'):
        rel = dirpath.replace(os.sep, '/')
        inside = '/' + rel + '/'
        if '/backends/' in inside or '/diagnostics_output/' in inside \
                or inside.startswith(('/tests/reload/', '/tests/misra/')):
            continue
        for f in filenames:
            if f.endswith('.zc') and not f.startswith('_'):
                found.append(rel + '/' + f)
    return sorted(found)


def run_all(zc, work):
    os.chdir(ROOT)
    tcc = find_tcc(zc)
    if not tcc:
        print('Loader tests skipped: no tcc')
        return 1 if REQUIRED else 0
    tcc = os.path.abspath(tcc)
    tcc_dir = os.path.dirname(tcc)  # its libtcc: beside it (Windows), or in ../include and ../lib
    if os.path.isfile(os.path.join(tcc_dir, 'libtcc.h')):
        dirs = ['-I' + tcc_dir, '-L' + tcc_dir]
    else:
        dirs = ['-I' + os.path.join(tcc_dir, '..', 'include'), '-L' + os.path.join(tcc_dir, '..', 'lib')]
    load_host = os.path.join(work, 'load_host' + EXE)
    log = os.path.join(work, 'build.log')
    if not build(zc, os.path.join(ROOT, 'tests', 'reload', 'load_host.zc'), load_host,
                 dirs + host_libs(), log, extra=['-g']):
        with open(log, errors='replace') as f:
            if 'libtcc' in f.read():
                print('Loader tests skipped: libtcc is not available')
                return 1 if REQUIRED else 0
        print('Loader tests: load_host does not build')
        print(indented(log, '  ', 10), end='')
        return 1

    verbose = bool(os.environ.get('ZC_LOADER_VERBOSE'))
    passed = failed = skipped = 0
    failed_names = []
    for t in test_files():
        def skip(why):
            nonlocal skipped
            skipped += 1
            if verbose:
                print(f'  [SKIP] {t}: {why}')
        if t.endswith(NOT_FOR_TCC):  # what run_tests.sh skips for tcc, and this processor
            skip('not for tcc, or this processor')
            continue
        with open(t, errors='replace') as f:
            text = f.read()
        if '// EXPECT: FAIL' in text or '// REQUIRE:' in text:
            skip('expected to fail, or needs something')
            continue
        d = os.path.join(work, 't')
        shutil.rmtree(d, ignore_errors=True)
        os.makedirs(d)
        # The C, and the command zc would build it with.
        zc_log = os.path.join(d, 'zc.log')
        with open(zc_log, 'w') as f:
            rc = run([zc, 'build', '--cc', 'tcc', '-v', '-w', '--emit-c', t, '-o', os.path.join(d, 'prog')],
                     stdout=f, stderr=subprocess.STDOUT)
        if rc != 0:
            skip('zc build --cc tcc fails')
            continue
        cmd = ''
        with open(zc_log, errors='replace') as f:
            for line in f:
                if 'Command ' in line:
                    cmd = line.split('Command ', 1)[1]
                    break
        flags, sources, words = [], [], cmd.split()
        i = 0
        while i < len(words):
            w = words[i]
            if w == '-o':
                i += 1
            elif w.startswith(('-I', '-D', '-l', '-L', '-W')):
                flags.append(w)
            elif w.endswith('.c') and os.path.basename(w) != 'prog.c':  # C sources it links too
                sources.append(w)
            i += 1
        prog_c = os.path.join(d, 'prog.c')
        # The reference: the same C, thread-locals as in a reload build.
        with open(os.path.join(d, 'ref.log'), 'w') as f:
            rc = run([tcc, '-D_Thread_local=', '-D__thread='] + flags + ['-o', os.path.join(d, 'ref' + EXE), prog_c]
                     + sources, stdout=f, stderr=subprocess.STDOUT)
        if rc != 0:
            skip("the reference doesn't build")
            continue
        ref = os.path.join(d, 'ref' + EXE)
        rcs = []
        for n in (1, 2):
            with open(os.path.join(d, f'ref{n}.out'), 'w') as out:
                rcs.append(run([ref], timeout=30, cwd=d, stdin=subprocess.DEVNULL, stdout=out,
                               stderr=subprocess.DEVNULL))
        rc1, rc2 = rcs
        if rc1 >= 124 or rc1 != rc2:
            skip(f'the reference exits {rc1}, then {rc2}')
            continue
        loader_flags = [f for f in flags if f.startswith(('-I', '-D', '-l'))]  # (-l: what it loads)
        loaded_out, loaded_err = os.path.join(d, 'loaded.out'), os.path.join(d, 'loaded.err')
        with open(loaded_out, 'w') as out, open(loaded_err, 'w') as err:
            rc = run([load_host, prog_c] + sources + loader_flags, timeout=30, cwd=d,
                     stdin=subprocess.DEVNULL, stdout=out, stderr=err)
        ref1 = os.path.join(d, 'ref1.out')
        same_out = True
        if not (t.startswith('tests/bench/') or any(k in t for k in ORDER_FREE)):
            if filecmp.cmp(ref1, os.path.join(d, 'ref2.out'), shallow=False) and \
                    not filecmp.cmp(ref1, loaded_out, shallow=False):
                same_out = not output_repeats(ref, ref1, d)
        if rc == rc1 and same_out:
            passed += 1
        else:
            failed += 1
            failed_names.append(t)
            print(f"  [FAIL] {t} (exit {rc}, the program's {rc1})")
            print(indented(loaded_err, '      stderr: ', 4), end='')
            if not same_out:
                with open(ref1, errors='replace') as a, open(loaded_out, errors='replace') as b:
                    diff = ''.join(difflib.unified_diff(a.readlines(), b.readlines(), 'ref', 'loaded'))
                print(indented(diff, '      ', 6), end='')

    return results('loader', [('Passed: ', passed, True), ('Failed: ', failed, True),
                              ('Skipped:', skipped, True)], failed_names)


if __name__ == '__main__':
    sys.stdout.reconfigure(line_buffering=True, errors='replace')
    sys.exit(main(sys.argv))
