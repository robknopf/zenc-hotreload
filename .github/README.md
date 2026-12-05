# zenc-hotreload

[Zen C](https://github.com/zenc-lang-ce/zenc) (the community edition) with hot reload: a
program keeps running while you edit its Zen C code. On every save the changed code is
compiled and swapped in, in a few tens of milliseconds, and the program's state stays,
even when the edit changes a struct's layout.

## Get started

Everything is in [HOT_RELOAD.md](../HOT_RELOAD.md):

1. **[Building](../HOT_RELOAD.md#building)** the compiler, with make or with CMake. Nothing
   else has to be installed.
2. **[Getting started](../HOT_RELOAD.md#getting-started)**: an example to run and to edit
   while it runs, in three commands
   ([`hotreload-examples/hello`](../hotreload-examples/hello)).
3. The rest of that page is the reference: what a host can ask of the Reloader, what a
   reload keeps, refuses and doesn't handle, debugging reloaded code, and the limits.

It works on x86-64 Linux, and on Windows with an msvcrt MinGW-w64 gcc (MSYS2's MINGW64, not
UCRT64). macOS and arm64 are partly supported ("Platforms" in HOT_RELOAD.md).

## Where to go next

- **A project of your own with CMake:** `cmake/ZcReload.cmake` builds a reloading host
  ([HOT_RELOAD.md](../HOT_RELOAD.md), "Building your host with CMake").
- **A full example:** [libwgf-zenc](https://github.com/whirlinggizmo/libwgf-zenc) has an
  Asteroids game and a project template that reload this way.
- **The language itself:** Zen C's own [README](../README.md).

## Tests

```sh
make test          # the compiler's tests
make test-reload   # the reload tests (needs python3)
```

With a CMake build, run the reload tests with
`python3 tests/scripts/run_reload_tests.py build/zc`. The compiler's own tests expect
make's layout: with a CMake build two plugin tests fail, because they look for `plugins/`
in the source tree and CMake builds the plugins in `build/plugins/`.

## How it relates to upstream

This repository is the community edition's `main`, the fixes of ours that are waiting there
as pull requests, and the reload work on top.

- `main` here never goes upstream as a whole. Upstream's `main` is merged in as it moves.
- A bug found in the compiler or the standard library is fixed upstream first, as a pull
  request from [robknopf/zenc](https://github.com/robknopf/zenc), and carried here until it
  is merged there.
- `zc --version` is the community edition's version the build is based on.
- `vendor/tinycc` is zc's own tcc; [vendor/README.md](../vendor/README.md) lists what
  differs from tinycc's.

MIT, as Zen C. `vendor/tinycc` is LGPL 2.1 (see [vendor/README.md](../vendor/README.md)).
