#!/usr/bin/env python3
"""ZcReload.cmake (cmake/): tests/reload/cmake/ configured and built with it, against this zc,
and its host run: it loads a module, edits it, and must see the edit. Skipped without cmake (or
zc's own tcc), unless ZC_RELOAD_REQUIRED is set.

Usage: tests/scripts/run_reload_cmake_test.py [ZC]   (default ./zc)
"""

import os
import shutil
import subprocess
import sys
import tempfile

from reload_common import EXE, REQUIRED, ROOT, indented, zc_path, zc_tcc_dir


def main(argv):
    zc = zc_path(argv)

    def skip(why):
        print(f'Reload CMake test skipped: {why}')
        return 1 if REQUIRED else 0

    if not shutil.which('cmake'):
        return skip('no cmake')
    if not zc_tcc_dir(zc):
        return skip('zc has no tcc of its own (zc --tcc-dir)')
    work = tempfile.mkdtemp()
    try:
        src = os.path.join(ROOT, 'tests', 'reload', 'cmake')
        module = os.path.join(work, 'module.zc')
        shutil.copy(os.path.join(src, 'module.zc'), module)
        build_dir = os.path.join(work, 'build')
        log = os.path.join(work, 'log')
        with open(log, 'w') as f:
            ok = subprocess.run(['cmake', '-S', src, '-B', build_dir, '-DZENC_CMAKE_DIR=' + os.path.join(ROOT, 'cmake'),
                                 '-DTEST_ZC=' + zc, '-DTEST_MODULE=' + module],
                                stdout=f, stderr=subprocess.STDOUT).returncode == 0 and \
                subprocess.run(['cmake', '--build', build_dir], stdout=f, stderr=subprocess.STDOUT).returncode == 0
        if not ok:
            print('Reload CMake test: FAIL (the host does not build)')
            print(indented(log, '    ', 30, tail=True), end='')
            return 1
        host = os.path.join(build_dir, 'reload_cmake_host' + EXE)
        try:
            r = subprocess.run([host], cwd=work, capture_output=True, text=True, timeout=120)
            out = (r.stdout + r.stderr).strip()
        except subprocess.TimeoutExpired:
            out = '(timed out)'
        expected = 'answer 41\nanswer 42'
        if out.replace('\r\n', '\n') != expected:
            print('Reload CMake test: FAIL')
            print('  expected:')
            print(indented(expected, '    '), end='')
            print('  got:')
            print(indented(out, '    '), end='')
            return 1
        print('Reload CMake test: PASS')
        return 0
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == '__main__':
    sys.stdout.reconfigure(line_buffering=True, errors='replace')
    sys.exit(main(sys.argv))
