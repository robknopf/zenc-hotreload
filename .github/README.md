# zenc-hotreload

[Zen C](https://github.com/zenc-lang-ce/zenc) (the community edition) with hot reload: a
program keeps running while its Zen C code is edited, and its state follows the code, even
when an edit changes a type's layout.

This repository is the community edition's `main`, the fixes of ours that are waiting there
as pull requests, and the reload work on top. Everything else is Zen C as upstream has it:
its own [README](../README.md) describes the language and the compiler.

- **What it does and how to use it:** [HOT_RELOAD.md](../HOT_RELOAD.md), and "Hot reload" in
  the [README](../README.md#hot-reload).
- **Platforms:** x86-64 Linux and Windows (an msvcrt MinGW-w64). macOS and arm64 partly.
- **Its own tcc:** `vendor/tinycc` is built into `tcc/` beside `zc`; a reloading program is
  compiled by it and linked with it. [vendor/README.md](../vendor/README.md) lists what
  differs from tinycc's.

## Building

```sh
git clone https://github.com/robknopf/zenc-hotreload.git
cd zenc-hotreload
make
make test          # the compiler's tests
make test-reload   # the reload tests
```

If you prefer CMake (3.28 was used; it builds zc's own tcc too, from PowerShell or cmd as
well as from a Unix shell):

```sh
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build -j
python3 tests/scripts/run_reload_tests.py build/zc    # the reload tests
cmake --install build --prefix ~/toolchains/zenc      # optional: bin/zc, share/zenc
```

The compiler's own tests are written for make's layout: run with a CMake build
(`tests/scripts/run_tests.sh` finds `build/zc`), the two plugin tests fail, because they
look for `plugins/` in the source tree and CMake builds the plugins in `build/plugins/`.
A project of your own builds a reloading host with `cmake/ZcReload.cmake`
([HOT_RELOAD.md](../HOT_RELOAD.md), "Building with CMake").

To build a state that was verified on Linux and Windows, check out a `hotreload-v*` tag.
`zc --version` is the community edition's version the build is based on.

## How it relates to upstream

- `main` here never goes upstream as a whole. Upstream's `main` is merged in as it moves.
- A bug found in the compiler or the standard library is fixed upstream first, as a pull
  request from [robknopf/zenc](https://github.com/robknopf/zenc), and carried here until it
  is merged there.

MIT, as Zen C. `vendor/tinycc` is LGPL 2.1 (see [vendor/README.md](../vendor/README.md)).
