# zenc-hotreload

[Zen C](https://github.com/zenc-lang-ce/zenc) (the community edition) with hot reload: a
program keeps running while you edit its Zen C code. On every save the changed code is
compiled and swapped in, in a few tens of milliseconds, and the program's state stays,
even when the edit changes a struct's layout.

## Get started

These steps are for x86-64 Linux. You need `git`, `gcc` (or `clang`) and `make`.

**1. Build the compiler.**

```sh
git clone https://github.com/robknopf/zenc-hotreload.git
cd zenc-hotreload
make
```

This gives `./zc`, and `./tcc/`, the small C compiler `zc` uses to compile reloaded code.
Nothing else has to be installed.

**2. Build and run the example.**

```sh
cd hotreload-examples/hello
../../zc build host.zc -o host
./host
```

It prints a line twice a second:

```
reload: version 1 of game.zc loaded (zc 36 ms, tcc 10 ms, reload 0.1 ms)
frame 1: hello
frame 2: hello
```

**3. Edit it while it runs.** Leave it running. In an editor, open
`hotreload-examples/hello/game.zc`, change `hello` to something else, and save.

```
frame 4: hello
reload: game.zc changed, rebuilding
reload: version 2 of game.zc loaded (zc 27 ms, tcc 8 ms, reload 5.8 ms)
reload: 1 old version kept loaded (863 KB)
frame 5: hello, edited while running
```

The frame count carried on from 4 to 5: `frames` is a global in `game.zc`, and it kept its
value across the reload. Try adding a global, or breaking the code: an error is printed and
the last version that compiled keeps running. Stop the program with Ctrl+C.

`zc` does not have to be on your PATH for this: each time you save, the running program
calls the `zc` that compiled it. To use `zc` from anywhere, add its folder to your PATH
(`export PATH="$PWD:$PATH"` from the repository's root).

**What the two files are.** [`host.zc`](../hotreload-examples/hello/host.zc) is the part that
keeps running: it creates a `Reloader` for `game.zc`, and each time round its loop asks it
whether the file changed (`poll()`) and calls the current `game_frame`.
[`game.zc`](../hotreload-examples/hello/game.zc) is the part you edit. A real program has the
same shape: the host owns the window and the libraries, the module is the game.

## Where to go next

- **[HOT_RELOAD.md](../HOT_RELOAD.md)**: everything a reload keeps, refuses and doesn't
  handle, debugging reloaded code, and the limits.
- **A project of your own with CMake:** `cmake/ZcReload.cmake` builds a reloading host
  ([HOT_RELOAD.md](../HOT_RELOAD.md), "Building with CMake").
- **A full example:** [libwgf-zenc](https://github.com/whirlinggizmo/libwgf-zenc) has an
  Asteroids game and a project template that reload this way.
- **Windows:** it works with an msvcrt MinGW-w64 gcc (MSYS2's MINGW64, not UCRT64); see
  "Platforms" in [HOT_RELOAD.md](../HOT_RELOAD.md). macOS and arm64 are partly supported.
- **The language itself:** Zen C's own [README](../README.md).

## Other ways to build

**CMake** instead of make (3.28 was used; it also works from PowerShell or cmd). The
compiler is then `build/zc`, so the example is built with `../../build/zc`:

```sh
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build -j
```

**Installing** into a folder of your choice, from a CMake build:

```sh
cmake --install build --prefix $HOME/toolchains/zenc
export PATH="$HOME/toolchains/zenc/bin:$PATH"
```

**A verified state.** `main` moves. To build a state that was tested on Linux and Windows,
check out a `hotreload-v*` tag after cloning: `git checkout hotreload-v0.5.2-rc3-2`.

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
