#!/usr/bin/env python3
"""Hot reload tests: each case in tests/reload/cases/ is a sequence of module versions
(step1.zc, step2.zc, ...) loaded one after another by tests/reload/host.zc (on
std/reload.zc), with the output compared to the case's `expected`.

A case with an `xfail` file is known not to work yet; the file names the task that should fix
it (see the hot reload task list). It reports XFAIL, and XPASS when it starts to pass, which
means its xfail file can go. The host keeps every previous module loaded; a case with a
`delete-old` file is run with it deleting them instead.

A case with a `says` file runs with the Reloader's messages on: each of its lines must be in
them (the host's stderr), in that order, and none of those that start with `!` (after the `!`)
may be. They name lines of the source, so it's for the Reloader's own loader, as `loader-only`.

A case with an `env` file runs its host with those NAME=VALUE settings.

A step that does not build fails the case, even an xfail one, unless `expected` says it does
not build.

Where the Reloader doesn't load versions itself (not x86-64 Linux or Windows: libtcc loads
them, so there are no stubs, and every old function that can't follow is reported), a case's
`expected-memory`, if it has one, is compared instead, and a case with a `loader-only` file
(it needs what only the Reloader's own loading does: stubs, versions released whole) is
skipped.

Usage: tests/scripts/run_reload_tests.py [ZC]   (default ./zc)
Env:   TCC_DIR=dir   the libtcc to link the host with, an installed tree (default zc's own)
       CC=...        the compiler for the hosts (default cc)
       ZC_RELOAD_REQUIRED=1   a skip is a failure (CI)
"""

import difflib
import os
import shutil
import subprocess
import sys
import tempfile

from reload_common import (OWN_LOADER, REQUIRED, ROOT, WINDOWS, EXE, build, cc, compiles,
                           host_libs, indented, results, run, zc_path, zc_tcc_dir)

CASES = os.path.join(ROOT, 'tests', 'reload', 'cases')


def main(argv):
    zc = zc_path(argv)
    work = tempfile.mkdtemp()
    try:
        return run_all(zc, work)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def tcc_dirs(zc):
    zc_tcc = zc_tcc_dir(zc)
    if os.environ.get('TCC_DIR'):
        d = os.environ['TCC_DIR']
        return [f'-I{d}/include', f'-L{d}/lib'], zc_tcc
    if zc_tcc:  # zc's own (vendor/tinycc)
        return ['-I' + zc_tcc, '-L' + zc_tcc], zc_tcc
    if os.path.isfile('/usr/local/lib/libtcc.a'):
        return ['-I/usr/local/include', '-L/usr/local/lib'], zc_tcc
    return [], zc_tcc


def unsaid(wanted, text):
    """Which of a `says` file's lines aren't in `text` as it says, each as a line to print."""
    wrong, at = [], 0
    for line in wanted:
        if line.startswith('!'):
            if line[1:] in text:
                wrong.append(f'said, and should not be: {line[1:]}\n')
        elif line:
            found = text.find(line, at)
            if found < 0:
                wrong.append(f'not said: {line}\n')
            else:
                at = found + len(line)
    return wrong


def run_all(zc, work):
    os.chdir(ROOT)
    dirs, zc_tcc = tcc_dirs(zc)
    flags = dirs + host_libs(rdynamic=False)
    probe_log = os.path.join(work, 'probe.log')
    if not compiles('#include <libtcc.h>\nint main(void) { tcc_delete(tcc_new()); return 0; }\n',
                    flags, os.path.join(work, 'probe' + EXE), probe_log):
        print('Reload tests skipped: libtcc is not available')
        if REQUIRED:
            print(f"  zc --tcc-dir: {zc_tcc or '(none)'}; compiled with: {' '.join(cc() + flags)}")
            if zc_tcc and os.path.isdir(zc_tcc):
                print(''.join(f'    {n}\n' for n in sorted(os.listdir(zc_tcc))[:20]), end='')
            print(indented(probe_log, '    ', 20), end='')
            return 1
        return 0
    host = os.path.join(work, 'host' + EXE)
    host_log = os.path.join(work, 'host_build.log')
    if not build(zc, os.path.join(ROOT, 'tests', 'reload', 'host.zc'), host, flags, host_log):
        print('Reload tests: the host does not build')
        print(indented(host_log, '  ', 10), end='')
        return 1

    # Windows, a host compiler for a C runtime other than msvcrt (UCRT: MSVC, MSYS2's UCRT64,
    # most current MinGW-w64s): std/reload.zc refuses to load a module there (whose code uses
    # msvcrt, tcc's). The one check then is that it does, and says why.
    if WINDOWS:
        probe = '#include <stdio.h>\n#if defined(_UCRT) || __MSVCRT_VERSION__ > 0x700\n#error\n#endif\n'
        if run(cc() + ['-fsyntax-only', '-x', 'c', '-'], input=probe, text=True,
               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) != 0:
            d = os.path.join(work, 'ucrt')
            os.makedirs(d)
            err = os.path.join(d, 'err')
            with open(err, 'w') as e:
                run([host, zc, os.path.join(CASES, 'code_change') + os.sep, d], timeout=60,
                    stdout=subprocess.DEVNULL, stderr=e)
            with open(err, errors='replace') as e:
                refused = 'built for a C runtime other than msvcrt' in e.read()
            name = ' '.join(cc())
            if refused:
                print(f'  [PASS] refused: {name} is not for msvcrt, which modules use '
                      '(run the cases with an msvcrt gcc)')
                return 0
            print(f'  [FAIL] {name} is not for msvcrt, and the Reloader did not refuse')
            print(indented(err, '      stderr: ', 10), end='')
            return 1

    passed = failed = xfail = xpass = skipped = 0
    failed_names = []
    # Those with reserved room a second time with zc in the background (it can take two runs of
    # zc to load them); all of them with RELOAD_TEST_BACKGROUND set. On a copy: the host saves it.
    names = sorted(n for n in os.listdir(CASES) if os.path.isdir(os.path.join(CASES, n)))
    everything = bool(os.environ.get('RELOAD_TEST_BACKGROUND'))
    runs = [(n, everything) for n in names]
    if not WINDOWS and not everything:
        runs += [(n, True) for n in names if n.startswith('reserved_room')]
    for name, background in runs:
        case = os.path.join(CASES, name)
        if background:
            case = shutil.copytree(case, os.path.join(work, 'background', name))
            name += ' (background)'
        has = lambda f: os.path.exists(os.path.join(case, f))
        if not OWN_LOADER and has('loader-only'):
            skipped += 1
            continue
        d = os.path.join(work, name.replace(' (background)', '.background'))
        os.makedirs(d)
        env = dict(os.environ)
        if background:
            env['RELOAD_TEST_BACKGROUND'] = '1'
        if has('env'):  # NAME=VALUE lines for its host (ZC_RELOAD_SPACE_KB, ...)
            with open(os.path.join(case, 'env')) as f:
                for line in f:
                    line = line.strip()
                    if line and not line.startswith('#') and '=' in line:
                        k, v = line.split('=', 1)
                        env[k] = v
        cmd = [host, zc, case + os.sep, d] + (['--delete-old'] if has('delete-old') else [])
        out_path, err_path = os.path.join(d, 'out'), os.path.join(d, 'err')
        # A crash is the expected result of some xfail cases; the host's stderr goes to err.
        with open(out_path, 'w') as out, open(err_path, 'w') as err:
            rc = run(cmd, timeout=60, env=env, stdout=out, stderr=err)
        want = os.path.join(case, 'expected')
        if not OWN_LOADER and has('expected-memory'):
            want = os.path.join(case, 'expected-memory')
        with open(want, errors='replace') as f:
            want_lines = f.read().splitlines(keepends=True)
        with open(out_path, errors='replace') as f:
            got_lines = f.read().splitlines(keepends=True)
        build_failed = lambda lines: sum(1 for l in lines if l.startswith('(build failed'))
        diff = list(difflib.unified_diff(want_lines, got_lines, want, out_path))
        if has('says'):
            with open(os.path.join(case, 'says')) as f, open(err_path, errors='replace') as e:
                diff += unsaid(f.read().splitlines(), e.read())
        if build_failed(got_lines) > build_failed(want_lines):
            print(f'  [FAIL] {name} (a step did not build)')
            print(indented(err_path, '      stderr: ', 10), end='')
            failed += 1
            failed_names.append(name)
        elif rc == 0 and not diff:
            if has('xfail'):
                print(f'  [XPASS] {name} (now passes: remove its xfail file; with libtcc 0.9.28 a '
                      'dangling pointer can also pass by luck, see std/reload.zc)')
                xpass += 1
            else:
                print(f'  [PASS] {name}')
                passed += 1
        elif has('xfail'):
            with open(os.path.join(case, 'xfail')) as f:
                print(f'  [XFAIL] {name}: {f.readline().rstrip()}')
            xfail += 1
        else:
            print(f'  [FAIL] {name} (host exit {rc})')
            print(indented(''.join(diff), '      ', 20), end='')
            print(indented(err_path, '      stderr: ', 10), end='')
            failed += 1
            failed_names.append(name)

    # poll(): tests/reload/poll_host.zc changes files itself and checks each answer, with
    # inotify (or the platform's own) and then by scanning.
    d = os.path.join(work, 'poll')
    os.makedirs(d)
    poll_host = os.path.join(work, 'poll_host' + EXE)
    log, out_path = os.path.join(d, 'build.log'), os.path.join(d, 'out')
    ok = build(zc, os.path.join(ROOT, 'tests', 'reload', 'poll_host.zc'), poll_host, flags, log)
    if ok:
        with open(out_path, 'w') as out:
            ways = [{}, {'ZC_RELOAD_SCAN': '1'}]
            if not WINDOWS:
                ways += [{'POLL_BACKGROUND': '1'}, {'POLL_BACKGROUND': '1', 'ZC_RELOAD_SCAN': '1'}]
            for way in ways:
                shutil.rmtree(os.path.join(d, 'mod'), ignore_errors=True)
                out.flush()
                ok = ok and run([poll_host, zc, d], timeout=60, env=dict(os.environ, **way),
                                stdout=out, stderr=subprocess.STDOUT) == 0
    if ok:
        print('  [PASS] poll (inotify, and scanning; zc waited for, and in the background)')
        passed += 1
    else:
        print('  [FAIL] poll')
        text = ''.join(open(p, errors='replace').read() for p in (log, out_path) if os.path.exists(p))
        print(indented(text, '      ', 20), end='')
        failed += 1
        failed_names.append('poll')

    # What an edit changed that no reload applies: tests/reload/say_host.zc.
    if OWN_LOADER:
        d = os.path.join(work, 'say')
        os.makedirs(d)
        say_host = os.path.join(work, 'say_host' + EXE)
        log, out_path, err_path = (os.path.join(d, n) for n in ('build.log', 'out', 'err'))
        ok = build(zc, os.path.join(ROOT, 'tests', 'reload', 'say_host.zc'), say_host, flags, log)
        wrong = []
        if ok:
            with open(out_path, 'w') as out, open(err_path, 'w') as err:
                ok = run([say_host, zc, d], timeout=60, stdout=out, stderr=err) == 0
            with open(err_path, errors='replace') as e:
                parts = e.read().split('--- ')[1:]
            want = [
                ('the module', ['reload: version 2 is running\n', '!made from it', '!not run again']),
                ('a file it imports', ['!made from it', '!not run again']),
                ('the program', ["/program.zc changed, and ", "isn't made from it", '!/app.zc changed, and']),
                ('the set-up', ['changed, but not run again: app_init, which the program called once',
                                '!made from it']),
                ('the frame', ['!made from it', '!not run again']),
                ('a crash', ['reload: version 7 of ', '!is running', '/part.zc:1, in part; back to version 6, PAUSED: calls are skipped', '!made from it']),
            ]
            ok = ok and len(parts) == len(want)
            for (name, lines), part in zip(want, parts):
                wrong += [f'{name}: {w}' for w in unsaid(lines, part)]
        if ok and not wrong:
            print('  [PASS] say (an edit no reload applies is named)')
            passed += 1
        else:
            print('  [FAIL] say')
            print(indented(''.join(wrong), '      ', 20), end='')
            for p in (log, out_path, err_path):
                if os.path.exists(p):
                    print(indented(p, '      ', 20), end='')
            failed += 1
            failed_names.append('say')

    # Reloader.status() and message(): tests/reload/status_host.zc, zc in the background too.
    if OWN_LOADER:
        d = os.path.join(work, 'status')
        os.makedirs(d)
        st_host = os.path.join(work, 'status_host' + EXE)
        log, out_path = os.path.join(d, 'build.log'), os.path.join(d, 'out')
        ok = build(zc, os.path.join(ROOT, 'tests', 'reload', 'status_host.zc'), st_host, flags, log)
        if ok:
            with open(out_path, 'w') as out:
                for how in [[], ['background']] if not WINDOWS else [[]]:
                    ok = run([st_host, zc, d] + how, timeout=60, stdout=out, stderr=subprocess.STDOUT) == 0 and ok
            left = [n for n in os.listdir(d) if n.endswith('.errors')]
            ok = ok and not left
        if ok:
            print('  [PASS] status (what became of each save, and why)')
            passed += 1
        else:
            print('  [FAIL] status')
            text = ''.join(open(p, errors='replace').read() for p in (log, out_path) if os.path.exists(p))
            print(indented(text, '      ', 40), end='')
            failed += 1
            failed_names.append('status')

    # The host's own types against the module's: tests/reload/host_types_host.zc.
    d = os.path.join(work, 'host_types')
    os.makedirs(d)
    ht_host = os.path.join(work, 'host_types_host' + EXE)
    log, out_path = os.path.join(d, 'build.log'), os.path.join(d, 'out')
    ok = build(zc, os.path.join(ROOT, 'tests', 'reload', 'host_types_host.zc'), ht_host, flags, log)
    if ok:
        with open(out_path, 'w') as out:
            ok = run([ht_host, zc, d], timeout=60, stdout=out, stderr=subprocess.STDOUT) == 0
    if ok:
        print("  [PASS] host_types (a module type the host defines differently isn't loaded)")
        passed += 1
    else:
        print('  [FAIL] host_types')
        text = ''.join(open(p, errors='replace').read() for p in (log, out_path) if os.path.exists(p))
        print(indented(text, '      ', 20), end='')
        failed += 1
        failed_names.append('host_types')

    # Reserved room, with a pointer the host's C code keeps: tests/reload/room_host.zc.
    d = os.path.join(work, 'reserved room')
    os.makedirs(d)
    room_host = os.path.join(work, 'room_host' + EXE)
    log, out_path = os.path.join(d, 'build.log'), os.path.join(d, 'out')
    ok = build(zc, os.path.join(ROOT, 'tests', 'reload', 'room_host.zc'), room_host,
               flags + ([] if WINDOWS else ['-rdynamic']), log)  # (its room_keep, for the module)
    if ok:
        with open(out_path, 'w') as out:
            ok = run([room_host, zc, d], timeout=60, stdout=out, stderr=subprocess.STDOUT) == 0
        with open(out_path, errors='replace') as f:
            ok = ok and 'Shared has @reserve_for_reload in ' in f.read()
    if ok:
        print("  [PASS] reserved_room_host (a pointer C keeps stays good when a field is added)")
        passed += 1
    else:
        print('  [FAIL] reserved_room_host')
        text = ''.join(open(p, errors='replace').read() for p in (log, out_path) if os.path.exists(p))
        print(indented(text, '      ', 40), end='')
        failed += 1
        failed_names.append('reserved_room_host')

    # The zc a host runs when it names none: tests/reload/default_zc_host.zc. Not with
    # TCC_DIR, whose libtcc is not zc's own: such a host knows no zc and uses PATH's.
    if not os.environ.get('TCC_DIR'):
        d = os.path.join(work, 'default_zc')
        fake = os.path.join(d, 'fake')
        os.makedirs(fake)
        dz_host = os.path.join(work, 'default_zc_host' + EXE)
        log, out_path = os.path.join(d, 'build.log'), os.path.join(d, 'out')
        module, module_c = os.path.join(d, 'main.zc'), os.path.join(d, 'module.c')
        with open(module, 'w') as f:
            f.write('@link_name("default_zc_value")\nfn default_zc_value() -> int {\n    return 1;\n}\n')
        # A zc that fails, first on PATH.
        fake_zc = os.path.join(fake, 'zc.cmd' if os.name == 'nt' else 'zc')
        with open(fake_zc, 'w') as f:
            f.write('@echo off\necho the wrong zc 1>&2\nexit /b 1\n' if os.name == 'nt'
                    else '#!/bin/sh\necho the wrong zc 1>&2\nexit 1\n')
        os.chmod(fake_zc, 0o755)
        env = dict(os.environ, PATH=fake + os.pathsep + os.environ.get('PATH', ''))
        env.pop('ZC', None)
        ok = build(zc, os.path.join(ROOT, 'tests', 'reload', 'default_zc_host.zc'), dz_host, flags, log)
        why = 'the host does not build'
        if ok:
            with open(out_path, 'w') as out:
                ok = run([dz_host, module, module_c], timeout=60, env=env, stdout=out,
                         stderr=subprocess.STDOUT) == 0
                why = "the zc that compiled the host was not used (PATH's was)"
                if ok:
                    out.flush()
                    ok = run([dz_host, module, module_c], timeout=60, env=dict(env, ZC=fake_zc),
                             stdout=out, stderr=subprocess.STDOUT) == 1
                    why = 'ZC in the environment was not used'
        if ok:
            print("  [PASS] default_zc (the zc that compiled the host, not PATH's; ZC in the environment first)")
            passed += 1
        else:
            print(f'  [FAIL] default_zc: {why}')
            text = ''.join(open(p, errors='replace').read() for p in (log, out_path) if os.path.exists(p))
            print(indented(text, '      ', 20), end='')
            failed += 1
            failed_names.append('default_zc')

    return results('reload', [('Passed: ', passed, True), ('Failed: ', failed, True),
                              ('Known not to work yet (XFAIL):', xfail, True),
                              ("Skipped (they need the Reloader's own loading):", skipped, False),
                              ('Unexpectedly passing (XPASS):', xpass, False)], failed_names)


if __name__ == '__main__':
    sys.stdout.reconfigure(line_buffering=True, errors='replace')
    sys.exit(main(sys.argv))
