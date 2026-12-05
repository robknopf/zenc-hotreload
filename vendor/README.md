# Vendored C

Third-party C that zc is built with, kept as released (only the files zc builds are
here). It is outside `src/`, so the lint, format, complexity and copy-paste checks, which
are for this project's code, leave it alone; it builds with its own build.

| Directory | What | Release | Licence |
|---|---|---|---|
| `tinycc/` | Tiny C Compiler: its sources, `include/`, `lib/` and `win32/` (all but `tests/` and `examples/`) | mob branch at [e9e9e7f](https://repo.or.cz/tinycc.git/commit/e9e9e7f6236895a32c5e905aada486bab6671e95), 2026-11-23 (no release since 0.9.27); four changes, below | LGPL 2.1 (`tinycc/COPYING`; `tinycc/RELICENSING`) |

## tinycc

zc's own tcc. `make`, CMake (`cmake/ZcTcc.cmake`) and `build.bat` build it the same way, from tinycc's
sources without its `configure` and Makefile (they need a Unix shell; CMake builds it from
PowerShell or cmd): a `config.h` (the target, and on Linux the multiarch triplet and the
directory tcc looks in, found as `configure` finds them), `tccdefs.h` made into C (by
`conftest.c` as `c2str`), `libtcc.c` compiled as one source, `tcc.c` linked with it, and
`libtcc1.a` and the runtime's objects compiled by that tcc. Keep the three in step.

They gather libtcc, tcc and tcc's runtime in `tcc/`, beside zc (make's: in the source tree;
CMake's: in its build directory; installed: SHAREDIR/tcc), which `zc --tcc-dir` names. The
REPL's JIT and std/reload.zc's Reloader use it, so neither needs a tcc or a libtcc of the
system's, and the libtcc a reloading program is built with is the one its versions are
compiled by. libtcc is static on every OS (on Windows too, where tinycc's default is a
DLL). x86-64 Linux and Windows; elsewhere zc uses a libtcc of the system's, as before.

`zc_tcc.h` is zc's (the Reloader, finding it beside `libtcc.h`, asks zc for tcc's
directory). Four changes to tinycc. In `tcc.h`, built by gcc for 64-bit Windows, `setjmp`
gives the C runtime no frame to unwind to: libtcc's errors return by longjmp, and MinGW's,
unwinding (RtlUnwind), crashed from a libtcc linked into a program. And
`win32/lib/kernel32.def` lists, at its end, kernel32's SRW locks and condition variables
(Vista's), which std/sync.zc uses on Windows and tinycc's list predates. And two in `tccdbg.c`, to the DWARF a debugger reads
of a module tcc compiled: a const-qualified type gets its `DW_TAG_const_type` (tinycc
dropped every qualifier, so `const char *` read as `char *`), and a static local is
described in its function's scope (tinycc wrote it at the compile unit's level, where two
functions' statics of one name collide). They are the `dwarf-types` commits 5211807 and
41dc19c, not sent to tinycc yet.

LGPL 2.1: zc and the programs that link libtcc (development builds that reload: release
builds don't) are linked with it statically; whoever distributes one must let its users
relink it with another libtcc (the LGPL's section 6), as the object files and `zc build`
do.

To update: check out the commit, copy its tracked files over (without `tests/` and
`examples/`), make the changes again, and check the file lists and `config.h` in the
Makefile and `cmake/ZcTcc.cmake` against tinycc's Makefile, `lib/Makefile` and
`configure`.
