"""What the hot reload test scripts share (run_reload_tests.py, run_loader_tests.py,
run_debugger_tests.py, run_reload_cmake_test.py): where zc, tcc and libtcc are, how a host
is compiled and linked, and running a program with a time limit. Python, so the same scripts
run on Linux, Windows and macOS.
"""

import os
import platform
import shlex
import subprocess
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
WINDOWS = os.name == 'nt' or sys.platform in ('cygwin', 'msys')
EXE = '.exe' if WINDOWS else ''
# The Reloader loads versions itself on x86-64 Linux and Windows (std/reload.zc's ZR_LOADER).
OWN_LOADER = platform.machine().lower() in ('x86_64', 'amd64') and (WINDOWS or sys.platform.startswith('linux'))
REQUIRED = bool(os.environ.get('ZC_RELOAD_REQUIRED'))  # (CI: a skip there is a failure)


def zc_path(argv):
    """The zc to test: the first argument, or ./zc (./zc.exe on Windows)."""
    zc = argv[1] if len(argv) > 1 else os.path.join(ROOT, 'zc' + EXE)
    if WINDOWS and not os.path.exists(zc) and os.path.exists(zc + '.exe'):
        zc += '.exe'
    return os.path.abspath(zc)


def cc():
    """The C compiler for a host, as a command: CC, which may carry flags (default cc)."""
    return shlex.split(os.environ.get('CC') or 'cc')


def zc_tcc_dir(zc):
    """zc's own tcc (vendor/tinycc), from `zc --tcc-dir`, or ''."""
    try:
        r = subprocess.run([zc, '--tcc-dir'], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return ''
    return r.stdout.strip() if r.returncode == 0 else ''


def tcc_flags(tcc_dir):
    """-I and -L for a libtcc in tcc_dir: beside libtcc.h (zc's own, Windows'), or in
    include/ and lib/ (an installed tree)."""
    if not tcc_dir:
        return []
    if os.path.isfile(os.path.join(tcc_dir, 'libtcc.h')):
        return ['-I' + tcc_dir, '-L' + tcc_dir]
    return ['-I' + os.path.join(tcc_dir, 'include'), '-L' + os.path.join(tcc_dir, 'lib')]


def host_libs(rdynamic=True):
    """What a host links: libtcc, and its functions exported to the module."""
    if WINDOWS:  # no libdl
        return ['-ltcc', '-lpthread', '-lm', '-Wl,--export-all-symbols']
    return ['-ltcc', '-ldl', '-lpthread', '-lm'] + (['-rdynamic'] if rdynamic else [])


def run(cmd, timeout=None, **kw):
    """Run cmd; its exit code as a shell gives it: 124 when it ran out of time, 128 + the
    signal when one killed it."""
    try:
        r = subprocess.run(cmd, timeout=timeout, **kw)
    except subprocess.TimeoutExpired:
        return 124
    except OSError:
        return 127
    return 128 - r.returncode if r.returncode < 0 else r.returncode


def build(zc, source, out, flags, log, extra=()):
    """Transpile source with zc and compile it into out with CC; the output in log.
    True when it built."""
    c = os.path.splitext(out)[0] + '.c'
    with open(log, 'w') as f:
        if run([zc, 'transpile', '-q', source, '-o', c], stdout=f, stderr=subprocess.STDOUT) != 0:
            return False
        return run(cc() + list(extra) + [c] + flags + ['-o', out], stdout=f, stderr=subprocess.STDOUT) == 0


def compiles(code, flags, out, log=None):
    """True when the C `code` compiles and links with CC and flags into out."""
    src = out + '.c'
    with open(src, 'w') as f:
        f.write(code)
    dest = open(log, 'w') if log else subprocess.DEVNULL
    try:
        return run(cc() + [src] + flags + ['-o', out], stdout=dest, stderr=subprocess.STDOUT) == 0
    finally:
        if log:
            dest.close()


def indented(path_or_text, prefix, limit=None, tail=False):
    """Lines of a file (or a text), each with prefix, at most limit of them (the last ones
    with tail)."""
    if os.path.isfile(path_or_text):
        with open(path_or_text, errors='replace') as f:
            lines = f.read().splitlines()
    else:
        lines = path_or_text.splitlines()
    if limit is not None:
        lines = lines[-limit:] if tail else lines[:limit]
    return ''.join(prefix + line + '\n' for line in lines)


def results(name, rows, failed_names=()):
    """The summary every script ends with; its exit code."""
    print('----------------------------------------')
    print(f'Results ({name}):')
    for label, n, always in rows:
        if always or n:
            print(f'-> {label} {n}')
    print('----------------------------------------')
    if failed_names:
        print('Failed: ' + ' '.join(failed_names))
        return 1
    return 0
