#!/usr/bin/env python3
"""ZcReload.cmake (cmake/): tests/reload/cmake/ configured and built with it, against this zc,
and its host run: it loads a module, edits it, and must see the edit. Then a file the host
imports is edited: the next build must give a host with the edit, and a build after no change
must leave the host as it is. Skipped without cmake (or zc's own tcc), unless
ZC_RELOAD_REQUIRED is set.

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
        dep = os.path.join(work, 'host_dep.zc')
        shutil.copy(os.path.join(src, 'dep', 'host_dep.zc'), dep)
        build_dir = os.path.join(work, 'build')
        log = os.path.join(work, 'log')
        host = os.path.join(build_dir, 'reload_cmake_host' + EXE)

        def build(configure=False):
            steps = [['cmake', '--build', build_dir]]
            if configure:
                steps.insert(0, ['cmake', '-S', src, '-B', build_dir, '-DZENC_CMAKE_DIR=' + os.path.join(ROOT, 'cmake'),
                                 '-DTEST_ZC=' + zc, '-DTEST_MODULE=' + module, '-DTEST_IMPORT_DIR=' + work])
            with open(log, 'w') as f:
                if all(subprocess.run(step, stdout=f, stderr=subprocess.STDOUT).returncode == 0 for step in steps):
                    return True
            print('Reload CMake test: FAIL (the host does not build)')
            print(indented(log, '    ', 30, tail=True), end='')
            return False

        def run_gives(expected):
            # the host rewrites the module: each run starts from the first version
            shutil.copy(os.path.join(src, 'module.zc'), module)
            try:
                r = subprocess.run([host], cwd=work, capture_output=True, text=True, timeout=120)
                out = (r.stdout + r.stderr).strip()
            except subprocess.TimeoutExpired:
                out = '(timed out)'
            if out.replace('\r\n', '\n') == expected:
                return True
            print('Reload CMake test: FAIL')
            print('  expected:')
            print(indented(expected, '    '), end='')
            print('  got:')
            print(indented(out, '    '), end='')
            return False

        if not build(configure=True) or not run_gives('host 1\nanswer 41\nanswer 42'):
            return 1
        # nothing changed: the host is neither transpiled, compiled nor linked
        built = os.stat(host).st_mtime_ns
        if not build():
            return 1
        with open(log) as f:
            if 'hot reload host' in f.read():
                print('Reload CMake test: FAIL (a build after no change ran zc)')
                return 1
        if os.stat(host).st_mtime_ns != built:
            print('Reload CMake test: FAIL (a build after no change wrote the host again)')
            return 1
        # a file the host imports changes, host.zc does not: the host is built again
        with open(dep, 'w') as f:
            f.write('fn host_tag() -> int {\n    return 2;\n}\n')
        if not build() or not run_gives('host 2\nanswer 41\nanswer 42'):
            return 1
        print('Reload CMake test: PASS')
        return 0
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == '__main__':
    sys.stdout.reconfigure(line_buffering=True, errors='replace')
    sys.exit(main(sys.argv))
