# Hot reload

A program can keep running while some of its Zen C code is edited. The part that keeps
running is the *host*: it owns the window, the files and the libraries. The part that is
edited is the *module*: each time a file of it is saved, it is compiled again, in memory,
and the running program switches to it between two calls. State survives the switch,
including the values of the module's globals, and follows the code when an edit changes
its layout.

This is for development. A release build is the same source compiled ahead of time, with
none of this in it.

## Building

Hot reload is part of the compiler in this repository: build it, and there is nothing else
to install. You need `git` and a C compiler (`gcc` or `clang`), and `make` or CMake.

```sh
git clone https://github.com/robknopf/zenc-hotreload.git
cd zenc-hotreload
```

### Building with make

```sh
make
```

make builds in the checkout itself: this gives `zc` (and `zc-lsp`, `zc-repl` and the other
tools) in the repository's root, and `tcc/` beside it, the small C compiler that compiles
reloaded code. You can use `zc` from there, with nothing installed: it finds its standard
library (`std/`) and `tcc/` beside itself.

Installing is optional, and is the Makefile's `install` target. It copies `zc` and the
tools into `bin/` of the folder you name, the standard library, zc's tcc and the CMake
helper into its `share/zenc/`, and the headers and man pages beside them. That folder is
compiled into `zc`, so build for it first:

```sh
make clean
make PREFIX=$HOME/toolchains/zenc
make PREFIX=$HOME/toolchains/zenc install
```

Then `zc` is `$HOME/toolchains/zenc/bin/zc`: put that `bin/` on your PATH.

### Building with CMake

```sh
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build -j
```

CMake builds in `build/`: this gives `build/zc` (and the tools), and `build/tcc/` beside
it. You can use `build/zc` from there, with nothing installed. CMake 3.28 was used; it also
builds from PowerShell or cmd.

Installing is optional. It copies `zc` and the tools into `bin/` of the folder you name,
and the standard library, zc's tcc and the CMake helper into its `share/zenc/`, as make's
does:

```sh
cmake --install build --prefix $HOME/toolchains/zenc
```

Then `zc` is `$HOME/toolchains/zenc/bin/zc`: put that `bin/` on your PATH.

## Getting started

First ensure you have built the Zen C tools: see [Building](#building) above.

Then build and run the example in [`hotreload-examples/hello`](hotreload-examples/hello),
with the `zc` you built. If you built with make:

```sh
cd hotreload-examples/hello
../../zc build host.zc -o host
./host
```

If you built with CMake:

```sh
cd hotreload-examples/hello
../../build/zc build host.zc -o host
./host
```

If you installed zc and its `bin/` is on your PATH, it is `zc build host.zc -o host`.

It prints a line twice a second. Leave it running, open `game.zc` in an editor, change
`hello` to something else, and save:

```
frame 4: hello
reload: game.zc changed, rebuilding
reload: version 2 of game.zc loaded (zc 27 ms, tcc 8 ms, reload 5.8 ms)
reload: version 2 is running
reload: 1 old version kept loaded (863 KB)
frame 5: hello, edited while running
```

The frame count carried on: `frames` is a global of `game.zc`, and kept its value. Break
the code and save: the error is printed, and the last version that compiled keeps running.
Ctrl+C stops it.

[`host.zc`](hotreload-examples/hello/host.zc) is the part that keeps running: fifteen lines
that create a `Reloader` for `game.zc`, ask it each time round the loop whether the file
changed, and call the current `game_frame`. [`game.zc`](hotreload-examples/hello/game.zc) is
the part you edit. zc need not be on your PATH: the running program calls the zc that
compiled it. The rest of this page is the reference: what a host can ask of the Reloader
("Using it"), and what a reload keeps, refuses and doesn't handle.

## About this page

Everything here is checked by a test case in `tests/reload/cases/` (run by
`make test-reload`), named in brackets after the claim. `make test-reload` also runs every
compiler test program through the Reloader's own loader (`run_loader_tests.py`), builds a
host with `cmake/ZcReload.cmake` (`run_reload_cmake_test.py`), checks the C of structs with
reserved room (`run_reload_layout_tests.py`) and bounds the memory a long session keeps
(`run_reload_growth_tests.py`), and
`make test-debugger` checks gdb, and VS Code's debug adapters where they're installed, on
reloaded code (`run_debugger_tests.py`, `vscode_debug.py`), and
`make test-reload-soak` runs a long session of random edits checked against a model of what
must follow and what must stay (`tests/reload/soak.py`).

## Limits at a glance

Each is explained, with what to do about it, in the section named.

- **Platforms:** x86-64 Linux and Windows (MinGW-w64). On Windows the host must be built
  with an msvcrt MinGW-w64 gcc (MSYS2's MINGW64, not UCRT64): `build()` refuses in a host
  built for UCRT, which MSVC and most current MinGW-w64s are ("Platforms"). On macOS and
  arm64 a system libtcc loads each version: old versions stay loaded, and debuggers see
  none of them ("Platforms").
- **Not with** `--misra` or C++ output ("Platforms").
- **Watching:** `poll()` sees `.zc`, `.c` and `.h` files under one directory tree, and the
  C files the module links and the headers they include wherever they are; a header
  outside the tree that only the module's own code includes is not watched. Outside Linux
  it scans, so a save can take up to 200 ms to be seen ("Using it").
- **Refused, the old version keeps running:** the state reaches, through any pointers, a
  value of a type whose layout changed that std/mem.zc didn't allocate (`malloc`, an
  arena, a C library), or holds such a pointer in a union; a function the host looked up
  changed signature; the host's block changed type or outgrew its size; the module
  defines a type the host defines too, differently ("What a reload refuses").
- **The heap** is moved when std/mem.zc allocated it (`alloc<T>`, `alloc_n<T>`, every
  std container): only the blocks the state reaches ("The heap").
- **A renamed field** keeps its value if it's the only one of its type renamed in that edit.
  A field removed and another of the same type added look like a rename, so the new one gets
  the old one's value ("Layout changes").
- **Not carried, left at zero:** fields renamed where which became which can't be told, a
  field changed to a type that isn't a number, an enum value whose variant is gone,
  bit-fields, unions and vector types that changed ("Values that are not carried").
- **Stale once its version is released:** a pointer into a version's own C data (a C
  `static` in a `raw` block, a const table of pointers): a fault, rolled back inside
  `call()`. Linked `.c` files and the host's libraries aren't affected ("What an old version
  costs").
- **Starts again on every reload:** a global whose type only the C compiler knows, and a
  thread-local in raw C ("Kept by the module, not the host").
- **Not run again for you:** `main`, constructors, a level's setup; use `@after_reload`
  ("Things a reload doesn't do again"). An edit there is reported, where it can be told.
- **Crashes** are caught only inside `call()`/`call_with()`, and what the crashed code did
  to the heap and libraries isn't undone ("A crash in the new code"). An endless loop is
  stopped there on x86-64 Linux only, and not one that waits (`time_limit`, in "Using it").
- **Not checked:** that the names the host looks up exist (`symbol()` gives NULL), and the
  signatures the host calls them with ("Other limits").

## Using it

The host uses `std/reload.zc`:

```zc
import "std/reload.zc"

fn main() -> int {
    let code = Reloader::new("src/game/game.zc", "build/game.c");
    if !code.build() { /* the errors are printed; fix and save */ }
    let frame: fn*() = code.symbol("game_frame");
    while running {
        // between frames, when none of the module's code is running:
        if code.poll() { frame = code.symbol("game_frame"); }
        // call(): a crash in the module pauses it until the next save that loads (see below)
        if !code.call(frame) { frame = code.symbol("game_frame"); }
    }
    code.free();
    return 0;
}
```

- `build()` runs `zc transpile --reload` on the source, then compiles the C with libtcc
  and loads it itself (see "How it works"). `poll()` does the same if a file the module is
  built from changed: a `.zc`, `.c` or `.h` file under the source's directory (searched
  recursively; `watch(dir)` sets another directory; the Reloader's own C file doesn't
  count), or a C file the module links, or a header that one includes by `"name"`, wherever
  it is [`poll_host.zc`]. On Linux it
  learns of changes through inotify, so a poll with nothing changed costs microseconds;
  elsewhere it checks every file's modification time, at most every 200 ms (so a save is
  seen up to that much later). `ZC_RELOAD_SCAN=1` in the environment makes it scan on
  Linux too, to test that. A header outside the directory that only the module's Zen C
  includes isn't watched: `watch()` a directory above both.
- With `background(true)`, `poll()` doesn't wait for zc, most of the time a reload takes: the
  poll that sees a change starts it and returns false, and a later one, once zc has ended,
  compiles the C, loads the version and returns true. The program stops for that last part
  only. It is for a host that polls all the time, as a game does each frame; `building()` is
  true meanwhile. A save while zc runs is built next. `build()` always waits, and so does
  `poll()` on Windows [`poll_host.zc`].
- The zc that `build()` and `poll()` run is the one that compiled the host: the host
  knows it from where its C compiler found zc's tcc directory, so no zc need be on PATH,
  and a host built by one zc isn't rebuilt by another [`default_zc`]. `ZC` in the
  environment names another, and `set_zc(path)` in the host comes before both. A host
  compiled with another libtcc (`TCC_DIR`, `ZC_TCC_DIR`), or moved to a machine where that
  zc isn't, runs the `zc` found on PATH.
- `add_include(dir)` gives tcc a directory to find the module's C headers in, and zc
  too: zc reads them to know the names they declare, so a misspelled C function or
  constant is an error at the `.zc` line, not tcc's "undefined symbol".
- `symbol(name)` gives the address of a function (or anything else) in the version loaded
  now. Look it up again after a `build()` or `poll()` that returned true.
- The host needs libtcc: zc's own, built with zc (by `make` or CMake) from
  `vendor/tinycc` into a `tcc/` beside zc (`zc --tcc-dir` names it; installed, it is in
  `share/zenc/tcc`), so no tcc need be installed. `std/reload.zc` asks for it (`//>
  include:`, `lib:`, `link:`), so `zc build host.zc` links it, and the Reloader gives it
  that directory's headers and runtime (it asks zc). A C compiler given the generated C
  needs `-I` and `-L` for that directory and `-ltcc -ldl -lpthread -lm`. Another libtcc
  works too, linked instead: the Reloader leaves it looking where it was built for (or
  `ZC_TCC_DIR`). It must be 0.9.28 or later where the Reloader loads versions itself
  (x86-64 Linux and Windows); elsewhere, where libtcc loads them, 0.9.27 works.
- The module's code can call the host's functions and any library linked into the host
  if the host exports its symbols (link it with `-rdynamic`).
- A C file the module links (`@link("x.c")`, beside the `.zc` that says so, as
  `std/regex.zc` links TRE) is compiled once, into an image of its own that every version
  uses, kept for the session: its own state (its globals) lasts across reloads
  [`module_c_library_once`], and it's compiled again when it, or a header it includes by
  `"name"`, changes [`poll_host.zc`] (a new image, whose state starts again). One that calls the
  module back can't stand alone; it's compiled with each version [`module_c_calls_module`].
  What else the module is compiled with (include directories, defines, the libraries and C
  files it links) `zc transpile --reload` writes at the end of the C, in a comment
  [`module_c_sources`].
- Call `poll()` only when none of the module's code is running: between frames, between
  requests.
- Call the module through `call(f)` or `call_with(f, arg)`, so a crash in it doesn't end
  the program. False means it crashed (or was skipped): look its functions up again. After a
  crash the module is paused until a save that loads ("A crash in the new code"). On x86-64
  Linux the message says where: `version 2 crashed (SIGSEGV, a bad memory access) at
  /home/me/game/app.zc:15, in update`, or `in a call from` that line for a crash in a C library
  [`crash_says_line`].
- An endless loop in a reloaded version is stopped the same way, once a call has used 10 s of
  processor time; `time_limit(ms)` sets another limit, and 0 none [`endless_loop`]. The time
  starts again at each `poll()`, and waiting (a sleep, the screen) doesn't count, so neither a
  long wait nor a loop that only sleeps is stopped. The first version has no limit. Nor is there
  one while a debugger runs the program, or where it handles `SIGVTALRM` itself; on Windows,
  macOS and arm64 there is none.
- An edit that no reload applies is named: a file under the watched directory that the module
  isn't made from, such as the host's own source (`build the program again and restart it`), a
  function that makes values of its type (`Enemy::new`), which isn't run again for those it
  made, and one the host called once at the start, as `app_init` [`say_host.zc`],
  [`constructor_edit_said`].

**Building your host with CMake.** `cmake/ZcReload.cmake`, installed with zc in `share/zenc/cmake`,
gives a CMake project `zc_reload_host(<target> HOST <host.zc> MODULE <module.zc> [ZC <zc>]
[ZC_FLAGS <flag>...])`: it transpiles the host, links it with zc's libtcc and exports its
symbols, and writes `reload_paths.h` for the host to include, with where the module is and how
zc builds it (`ZC_RELOAD_MODULE`, `ZC_RELOAD_C`, `ZC_RELOAD_ZC`, `ZC_RELOAD_ZC_FLAGS`).
`ZC_FLAGS` are the host's and the module's alike, and their `-I` paths reach tcc too. The host
is transpiled again when it, a file it imports or zc changes, and not otherwise: zc tells the
build which files it read (`--depfile`; CMake 3.20 or later) [`run_reload_cmake_test.py`]. A library the module calls, linked into the host from a static
archive, needs `--whole-archive` (the project adds it), or only what the host uses is there.

```cmake
get_filename_component(zc_bin "${ZC}" DIRECTORY)  # ZC: the zc, from find_program
include("${zc_bin}/../share/zenc/cmake/ZcReload.cmake")
zc_reload_host(game-dev HOST src/main-dev.zc MODULE src/app.zc ZC "${ZC}"
               ZC_FLAGS -I "${MYLIB}/include")
target_link_libraries(game-dev PRIVATE "LINKER:--whole-archive,${MYLIB}/lib/libmylib.a,--no-whole-archive")
```

```zc
import "std/reload.zc"
include "reload_paths.h"

let code = Reloader::new(ZC_RELOAD_MODULE, ZC_RELOAD_C);
code.set_zc(ZC_RELOAD_ZC);
code.set_zc_flags(ZC_RELOAD_ZC_FLAGS);
```

`zc transpile --reload` is what the `Reloader` runs. It writes C for tcc (unless `--cc`
says otherwise), and adds what the `Reloader` needs: a description of the module's types,
globals and functions (the *manifest*), and the functions below in place of C's
constructor and destructor attributes. Without `--reload`, the output is the same as
before.

**Platforms.** x86-64 Linux and Windows. On Windows zc and the host are built with a
MinGW-w64 gcc for msvcrt, the C runtime tcc's code uses: MSYS2's MINGW64, for example, not
its UCRT64. Most current MinGW-w64s (and MSVC) are for UCRT instead, and a host built with
one would have two C runtimes in one process, each with its own `stdout` buffer, heap and
`errno` (output out of order, a crash when one frees what the other allocated): there
`build()` loads nothing, and says why. (`gcc -dumpmachine` doesn't tell them apart;
`echo '#include <stdio.h>' | gcc -dM -E -x c - | grep -E '_UCRT|MSVCRT_VERSION'` does:
`_UCRT`, or a version above 0x700, is UCRT.) Modules that use the host's runtime, whichever
it is, are planned. The host is linked with
`-ltcc -lpthread -lm` and, where Linux has `-rdynamic`, `-Wl,--export-all-symbols`. zc's
libtcc is static there too, so a host has no `libtcc.dll` to find. MinGW's gdb debugs it
(below). A module is compiled for msvcrt alone (tcc's C library there), without MinGW's
POSIX functions, so std's time, threads, locks and directory listing are Windows' own there
[`module_uses_std`] (`Thread::cancel` fails: Windows can't stop another thread safely). The
libraries a module links (`-lws2_32`, which every build there has) are loaded for it, so a
module can use the network in a host that doesn't. `poll()` scans
the files there (no inotify yet: up to 200 ms to see a save). Elsewhere (macOS, arm64)
libtcc loads each version, without the Reloader's own loading: old versions stay loaded,
and a debugger sees none of them. Where the Reloader loads versions itself, a version it
can't load (a relocation it doesn't know, no room left in its address space or kept
memory) is not loaded: the reload says why, and the version running stays.

Not yet: `--misra` (an error with `--reload`), and C++ output.

## What a reload keeps

### Code

- **The new code runs** from the next call through a symbol looked up again
  [`code_change`].
- **A version that doesn't build is not loaded.** The errors (from `zc` or tcc) are
  printed, and the running version stays in use; the next save tries again
  [`build_failure`].

### Globals

- **A global keeps its value** [`global_keeps_value`], also with old versions deleted
  [`global_kept_old_deleted`], **and its address**: a pointer to a global, kept anywhere,
  still points at it [`global_pointer_stable`]. Every version uses the storage of the
  version that defined the globals.
- **Globals added, retyped or removed.** Each global keeps its storage, and a pointer to
  it stays good, kept anywhere [`global_storage_kept`]. Only a global that itself changes
  (retyped, or holding a type whose layout changed) gets new storage, with its value
  moved there; one retyped to another numeric type is converted [`globals_change`]. A
  pointer to its old storage still reads the old value.
- **A global whose initial value you edit takes the new value**: that is taken to be
  what you meant. The others keep theirs [`initial_value_edited`]. A field renamed in the
  initial value as in its type isn't an edit of it [`field_renamed`]. An array or a struct is
  one value: editing, adding or removing one element puts all of it back to its initial value
  [`array_initial_value`], [`array_type_changed`].
- **`@reset_on_reload`** on a global puts it back to its initial value on every reload,
  for anything derived from code, like a cache [`reset_on_reload`].
- **A function's `static` locals** keep their values like globals [`static_locals_kept`].
- **The standard library's state** is ordinary globals, so it is kept too: a hash seed,
  and a map filled before a reload [`hash_seed_kept`].
- A global whose name is a variable the process already has (libc's `opterr`) gets its
  own storage, not that variable [`global_name_taken`].

### State the host keeps

A host can keep the module's state itself, in a block it passes to the module's functions:

```zc
let state = calloc(1, STATE_BYTES);
code.keep_state(state, STATE_BYTES);
...
step(state);
```

The block keeps its contents across reloads [`state_survives`]. Its type is the one the
functions the host looked up with `symbol()` take a pointer to; the host never names it.

### Layout changes

When an edit changes the layout of a type the state is made of (a global's type, a
static's, the host's block's, or a type any of them holds by value), the state is moved
to the new layout:

- **Fields by name**, into nested structs too. A new field is zero (in a global, its
  initial value); one that is gone is dropped [`struct_field_inserted`],
  [`global_type_changed`], [`global_struct_grows`].
- **A renamed field keeps its value**: when exactly one field of a type is gone from a
  struct and exactly one of that type is new, they are taken to be the same field, wherever
  it is in the struct and whatever fields of other types come or go in the same edit
  [`field_renamed`]. That holds in nested structs, arrays, enum payloads and containers, and
  when the field's own type changed layout too: its value is moved to that
  [`field_renamed_nested`]. A pointer to a field on the heap follows it to its new name
  [`field_renamed_heap`].
  - **Not when which became which can't be told**: with two of a type gone, or two added, none
    is matched. They are dropped and added, and the reload says why
    [`field_renamed_ambiguous`]. Rename one at a time, saving after each, to keep them.
  - **Removing `hp: int` and adding `gold: int` in one edit looks the same as a rename**, so
    `gold` starts with `hp`'s value. The reload prints `hp renamed to gold`. If that isn't
    what you meant, remove the one, save, then add the other.
  - The type must be the same: a field renamed and retyped in one edit is dropped and added
    (so is one whose own type was renamed). Bit-fields and a union's members are never
    matched [`field_renamed_ambiguous`].
- **Arrays element by element**: a shorter array drops the last elements; in a longer
  one the new elements are zero (in a global, its initial value) [`state_converted`],
  [`array_type_changed`].
- **Enums by variant name**, so inserting or reordering variants keeps a stored value's
  meaning [`enum_variant_inserted`]; with payloads, the payload is moved too.
- **Numbers converted** when a field's type changes from one numeric type to another
  (`int32_t` to `int64_t`, `float` to `double`, an integer to a float) [`state_converted`].

- **The heap** the state reaches, as below: a std container's buffer [`vec_elements_moved`],
  [`containers_moved`] is one of its blocks.

A struct marked `@reserve_for_reload` has room for fields added later, and isn't moved for one
that fits: see "Reserved room" below.

All of that at once [`state_moved_deep`]. The host's block is moved in place, so the
host's pointer to it stays valid.

### The heap

A module built with `--reload` tells the host of every block `std/mem.zc` allocates
for it (`alloc<T>`, `zalloc<T>`, `alloc_n<T>`, `realloc_n<T>`, and so every std
container's buffer), with its type, and of every one `dealloc<T>` frees
(`std/reload_heap.zc`). When a type's layout changes, the reload moves the blocks the
state reaches:

- From the globals and the host's block, through every pointer (in fields, array
  elements, enum payloads, containers' live elements), each block a pointer lands in is
  reached, however far from the state it is [`state_pointer_through_unchanged`].
- A block of a type whose layout changed is **rebuilt** in a new block, its elements
  moved as in "Layout changes". Every pointer into it, wherever it is, is pointed at the
  same element and the same field in the new block: to an element, into its middle, to
  a field (by name, or its new name [`field_renamed_heap`]), one past the end, or a `void*`
  [`heap_moved`]. A ring of pointers, or a Node that points to itself, is moved once.
- A block whose layout didn't change stays where it is; pointers in it are changed in
  place.
- Memory `std/mem.zc` didn't allocate is read, never written, as one value of the type
  that points to it. A version is refused when a value of a type that changed is in such
  memory [`state_pointer_through_untracked`], or such memory points into a block that
  moves [`heap_untracked_holder`]. Where it can't be read (outside Linux and Windows, or
  where the system forbids it), its type is followed instead, through pointers, and any
  type that changed it can lead to refuses the version.
- A union is followed the same way, by its members' types (which member it holds isn't
  known) [`union_pointer_to_changed`]. A NULL pointer is never a problem.

The reload says what it did:

```
reload: moved the heap: 4 blocks to the new layout, 14 pointers to them: state.head->tag added
```

A crash in the new code puts the pointers and the table back, so the version before runs
on the old blocks as they were [`crash_heap_moved`].

**Pointers the Reloader can't see aren't moved:** a pointer the host keeps in its own
variables (other than `keep_state`'s block), a `@thread_local` static, what a closure
captured, a pointer handed to a C library (as a callback's user data, say). Each still
points at the old block, in the old layout. Register such pointers again in an
`@after_reload` function, from the state, which has been moved.

So that such a pointer reads old data rather than freed memory, the old blocks are kept
after the reload can't be undone any more: each reload's, up to `keep_old_heap(bytes)`
in all (256 MB by default, or `ZC_RELOAD_KEEP_OLD_HEAP` in the environment: a number of
bytes, or one with `K`, `M` or `G`, as `64M`; anything else is reported and the default
kept). Past that,
the oldest reload's are freed first, and the first time that happens the reload says so:

```
reload: freed 4 bytes of old heap blocks (over the keep_old_heap limit of 1 byte): a pointer to them that the Reloader couldn't see (the host's, a C library's, a thread-local's) is now invalid
```

The latest reload's are never freed early: they are what a crash goes back to
[`heap_old_capped`]. With `keep_old_heap(0)` each reload's old blocks are freed as soon as
it can't be undone, and nothing is said [`heap_old_freed`]. "moved the heap" says how much
is kept: `keeping 16 bytes of old blocks (16 bytes in all)`.

Blocks the state doesn't reach aren't moved: a block reached later only through memory
the Reloader doesn't scan (a pointer kept in a C library) keeps the layout it was
allocated with. A block freed with `free()` rather than `dealloc<T>` is still in the
table: a pointer the state keeps to it reaches it as a block. Where it can be told that
the allocator gave the memory back to the system, a changed block refuses the version
rather than being read [`heap_block_gone`].

### Reserved room

Moving an object breaks the pointers the Reloader can't see. A struct that C code, a library or
a thread keeps pointers to can have room for the fields you add while the program runs:

```zc
@reserve_for_reload(32)
struct Foe { hp: int; mp: i64; }
```

A field added to `Foe` then goes in those 32 bytes. Every `Foe` keeps its size and stays where it
is, and so do its other fields: on the heap, in a global, in the host's block, and in a struct,
an array, an enum's payload, a `Vec`, a `Map` or a closure that holds one
[`reserved_room_added`]. A pointer kept in the host's C code stays good, and reads what the
module writes now [`room_host.zc`].

```
reload:   Foe: gold added in reserved room (28 of 32 bytes left)
```

- **A new field is zero**; in a global, its initial value [`reserved_room_globals`].
- **Callbacks that take the struct follow** their functions, as nothing they are given changed.
  One that takes or returns a small one by value (up to 16 bytes, room included) is called by
  the new code only, as its registers depend on the fields: old code calls the old one
  [`reserved_room_by_value`].
- **A field renamed** keeps its value and place, one **removed** leaves a gap that isn't used
  again, and the order in the source doesn't matter [`reserved_room_edits`].
- **What doesn't fit moves the objects**, as for any struct, to a layout with all the room free
  again. So does changing a field's type or the N [`reserved_room_full`]. With less than 8
  bytes left, the reload says so.
- **After a crash** the version before runs on the same objects, so what the crashed version did
  to them stays, and the bytes it used in the room aren't used again [`reserved_room_crash`]. A
  version that doesn't build or isn't loaded uses none [`reserved_room_not_loaded`].
- **The bytes of a new field have to be zero already.** They are in memory from `std/mem.zc`,
  and in any `Foe` Zen C code writes. If C code wrote there in an object the state reaches, the
  objects are moved instead. If the state reaches a `Foe` in memory `std/mem.zc` didn't
  allocate (`malloc`, `std/arena.zc`), which may hold anything, a version that adds a field isn't
  loaded; one that removes or renames one is [`reserved_room_untracked`]. In an object that only
  C code points to, neither is checked: fill one from `malloc` with zeros first.

"Reference" has what the attribute can be put on.

### Around a reload

- **A reload doesn't start the program again.** `@constructor` functions run when the
  first version loads [`constructor_runs`], and the current version's `@destructor`
  functions at `free()` [`destructor_runs`], in the order a normal build runs them
  [`constructor_order`]. (A normal build today runs a file's constructors in the reverse of
  the order they're written, and an imported module's after the importing file's; that
  looks accidental, and `--reload` will follow it if it changes.)
- **`@before_reload`** functions run on the old version just before a reload, and
  **`@after_reload`** ones on the new version once the state has moved; neither at the
  first load [`reload_hooks`]. Use them for work to redo after an edit: rebuilding a
  table, telling a library about new callbacks.

### Code kept from an old version

A function's address, wherever the module takes it, is the function's *stub*: a jump the
Reloader keeps, which no version owns. Each reload points every stub at the new version's
function of the same name. So:

- **A function pointer kept anywhere calls the newest code**: in the host's block or a
  global [`function_pointer_kept`], in a heap object, handed to a library as a callback, a
  method kept the same way [`function_forwarded`], [`method_forwarded`], even with every
  old version deleted [`function_forwarded_old_deleted`]. What `symbol()` gives the host is
  a stub too.
- **A trait object calls the newest code**: its vtable's storage is kept like a global's,
  and its entries are stubs [`trait_object_kept`].
- **Only while the signature is the same.** Once it isn't, the stub stays on the function it
  had, and the reload says so: `old code still runs for: greet (its signature changed)`
  [`function_forwarded`]. That old function keeps running, and what it calls by name runs the
  newest version's code where the call still means the same [`old_function_calls_new`].
- **When the layout of a type it takes or returns changes, each caller gets the function that
  fits it.** The new code passes the new layout, and calls the new function
  [`caller_pointer_moved`], [`function_forward_type_changed`]. Old code that still runs passes
  the old one, and calls the newest function whose types are laid out as its own version's,
  with any number of versions alive [`caller_versions`], [`caller_crash`], [`caller_thread`].
  That goes for a value, one returned, a small struct that got a field in its reserved room
  (which may move it to other registers), a trait object's methods [`caller_other_ways`], and
  a pointer to such a type, which is taken to lead to the caller's own layout. The Reloader
  tells callers apart by the address they return to. So:
  - **A call from a C library or the host counts as the new code's**, also when old code
    asked for it: `qsort` started by an old function, on an array of the old layout, calls
    the new comparison, which reads it wrong [`caller_other_ways`].
  - **Old code that passes on a pointer it read from the state** passes the new layout (the
    state was moved) to the old function, which reads it wrong, as the old code itself would
    [`caller_other_ways`].
  - A pointer to the host's block is fine for the new function whoever calls: the block is
    moved in place.
- **A closure kept from before runs the same lambda of the new version**: the one with the
  same body (found wherever it moved in the file), or else, if its body was edited, the one
  going to the same place, taking and capturing the same. zc names a lambda by where it
  goes: a variable (`let on_hit = fn...`), a place assigned (`state.cb = fn...`), a call's
  argument (`on(0)`, the first of `on(...)`), a struct field (`Rock{on_hit}`), a return.
  One going nowhere nameable is found as the only lambda in its function that takes and
  captures the same. An edited callback runs its new body. One whose captures or parameters
  changed, or that can't be told apart, keeps its old body, and the reload names it: `a
  lambda in setup, to state.cb (the lambda going there takes or captures something else
  now)` [`lambda_follows`].
  - **What a closure captured isn't moved**: it stays as the version that made the closure laid
    it out. When a type it captured by value changes its layout, on its own or in a struct, an
    array, an enum's payload or a `Vec`, the closure keeps its old body, which reads it right: `a
    lambda in setup, to state.cb (it captured a Foe, which changed)`
    [`lambda_captured_layout`]. So does one that captured a pointer to such a type, or a struct
    with one in it: the pointer still points to the old block. A pointer to the host's block is
    fine (the block is moved in place), and so is a struct that only got fields in its reserved
    room [`reserved_room_added`]. One a crashed version made is compared with that version
    [`crash_lambda_layout`].
  - One that captured both such a value and a pointer to the host's block, whose type changed
    too, has no code that reads both right: the reload says `make the closure again`
    [`lambda_captured_state`]. Do it when the module's version changes, or keep what closures
    need in the state and capture only the pointer to that.
  - **A closure whose captures are the same runs the new body also when a type it takes or
    returns changed** [`lambda_param_layout`], and for old code the old one, as a function
    does.
  - **One that stays on its old body and takes or returns a type that changed can't be called
    by the new code**: no body reads both what it captured and what it's given. The reload says
    `can't be called by the new code, make them again: ...`, and a call stops the version, as a
    crash does, instead of running wrong [`caller_none_right`]. A pointer to a type that only
    got fields after those it had is fine [`caller_pointer_none_right`] (unless the old body
    walks an array of them). Make such closures again in `@after_reload`.
- **A string literal** kept from an old version (or any constant) still reads the same: the
  module's literals are in a pool the Reloader keeps, one copy of each
  [`string_literal_kept`], [`string_literal_old_deleted`].

### A crash in the new code

A crash in code called through `call()` or `call_with()` (SIGSEGV, SIGBUS, SIGFPE,
SIGILL: a bad pointer, a division by zero) comes back there instead of ending the
program, and the reload that brought that version is undone [`crash_rolled_back`]:

```
reload: version 2 crashed (SIGSEGV, a bad memory access) at /home/me/game/app.zc:15, in update; back to version 1, PAUSED: calls are skipped until a new version loads. What the crashed code did to the heap, globals and libraries isn't undone. Fix and save to go on
```

**The module is then paused**, so that the program doesn't look as if the edit worked: `call()`
and `call_with()` skip, and return false, until a save that loads, which goes on from the state
of the version before [`crash_paused`]. A save that doesn't build leaves it paused. The host's
own loop runs on, and has to: it keeps handling its window's events and calling `poll()`, or the
save that fixes it isn't seen and the desktop may say the program doesn't respond. `paused()` is
true meanwhile, for the host to show it:

```zc
if code.poll() { frame = code.symbol("game_frame"); }
if code.paused() { draw_paused(); } // the host's own: its events, and a message on the screen
else if !code.call(frame) { frame = code.symbol("game_frame"); }
```

With `pause_on_crash(false)` the version before runs on instead. Called while paused, it does so
from there, as for a key that says "go on without the edit" [`say_host.zc`].

What going back to the version before does, paused or not:

- The version before is current again: its functions, its vtables, the function pointers in
  the state pointed back at it, and old functions that had followed into the crashed
  version follow the one before again [`crash_forward_undone`].
- The host's block is kept as it is if the reload didn't change its type (what the
  frames that did run did to it stays); if it did, it goes back to what it was before
  that reload [`crash_state_changed`].
- A global the reload gave new storage (it, or a type it holds, changed) is the version
  before's own again, with the value it had there before that reload; what the crashed version
  did to the new one is gone [`crash_global_changed`], [`crash_global_heap_moved`]. The next
  reload starts from the version that runs now, after two crashes in a row too, or with the
  source put back [`crash_global_changed_twice`]. A global the crashed version added is added
  again, with its initial value [`crash_globals_changed`], [`crash_first_global`].
- A global the reload put back to its initial value (you edited that value, or it is marked
  `@reset_on_reload`) has the value it had just before that reload again
  [`crash_initial_value_edited`], [`crash_reset_on_reload`], [`crash_value_and_layout`]. The
  edit wasn't applied, so the next version that has it applies it; with the source put back,
  the value stays.
- The other globals keep what the crashed version did to them, and so do objects that didn't
  move because a field went in their reserved room [`reserved_room_crash`].
- What a `@before_reload` function did isn't undone: it is the version before's own code, run
  before the switch. It runs again on the next reload, so one that adds to a global, or frees
  something, does it twice: write it so that running it again does no harm.
- The heap the reload moved goes back: the pointers it changed hold what they held, and
  the old blocks are the table's again; what the crashed version did to the new blocks
  is gone with them [`crash_heap_moved`]. A field the reload renamed has its old name and
  value again [`field_renamed_crash`].
- The crashed version stays loaded (something may point into it); its functions run the
  version before's, where the call means the same.
- The next save that loads replaces it, as usual, with a number of its own: version 2 crashed, the
  fix is version 3 [`status_host.zc`].
- With nothing to go back to (the first version, or one already gone back from), calls
  are skipped until a version that loads replaces it [`crash_first_version`].
- A stack overflow is caught too [`stack_overflow_caught`], and a crash in a function
  copied out of an old version [`crash_in_copied_code`].

This is best effort: what the crashed code did to the heap, to globals and to libraries
(a library's state, a half-drawn frame) isn't undone, and a crash inside a library called by
the module leaves that library as the crash left it. A crash outside `call()` (in the
host, or in module code it calls directly) is a crash, as without the Reloader.

### The status, for a screen or a tool

What the Reloader prints to the terminal a host can also ask for, to show it over the game or hand
it to a tool that waits for its edit to take effect. `status()` says what became of the last save,
and `message()` why it isn't running [`status_host.zc`]:

| `ReloadStatus` | |
|---|---|
| `NONE` | nothing has been built yet |
| `BUILDING` | zc is running for it (only with `background(true)`) |
| `FAILED` | it didn't compile: `message()` is the compiler's errors |
| `REFUSED` | it compiled, but can't replace the version running: `message()` says why; restart the program to use it |
| `LOADED` | it is loaded, and no `call()` or `call_with()` has returned yet, so it isn't known to work |
| `RUNNING` | a `call()` or `call_with()` of it ran to the end |
| `CRASHED` | it crashed: `message()` says where |

The message is the text printed, without colors: lines, each ending with a newline, good until the
next `poll()`, `build()` or `call()`. It is empty once a version has loaded; while the next save
builds, it is still that of the one before. Whether the module is paused is separate (`paused()`):
after a crash, a save that doesn't compile is `FAILED`, and the module still paused.

```zc
if code.message()[0] != 0 { draw_text(code.message()); } // the host's own
```

### What it tells you

Each reload prints what changed, unless `verbose(false)`; `print_changes()` prints it on
request [`layout_changes_reported`]. Errors and refusals are always printed.

```
reload: version 2 of src/game/game.zc loaded (zc 7 ms, tcc 6 ms, reload 1.1 ms)
reload: changes in version 2:
reload:   GameState: size 256 -> 260 bytes, lives_bonus added at byte 8, 14 fields shifted down 4 bytes (rock_prefabs to ship)
reload:   globals: game's type GameState changed
reload: moved the globals: game.lives_bonus added
reload: version 2 is running
```

`loaded` says the new code is in place, not that it works. `version N is running` comes once a
`call()` or `call_with()` of it has run to the end; if it crashes first, the crash is printed
instead [`say_host.zc`]. A host that calls the module only directly never gets that line.

The lines:

| Line | What it says |
|---|---|
| `changes in version N:` | the types and globals that changed, one type a line |
| `added at byte N`, `moved from byte A to B`, `shifted down/up N bytes` | a field's offset in the new layout ("down" is toward higher offsets) |
| `resized`, `retyped` | a field's size or type changed |
| `mana renamed to health` | the one field of its type gone, and the one added: taken to be the same field, whose value is kept [`field_renamed`] |
| `gold added in reserved room (28 of 32 bytes left)` | nothing moves: see "Reserved room" |
| `gold removed (nothing moves)` | the same, for a field of a struct with reserved room |
| `what was added doesn't fit in its reserved room` | so the objects move, to a new layout |
| `the reserved room of one isn't zero (C code wrote it?)` | so a new field can't go there, and the objects move |
| `renumbered from A to B` | an enum variant's value changed |
| `also changed: X (holds Y)` | X is the same, but holds a Y, which changed, by value |
| `globals: ...` | globals added, removed, retyped, or whose type changed |
| `moved the globals: ...`, `moved the state (T) to the new layout: ...` | what moving did that wasn't simply keeping a value: added, renamed, dropped, converted, not carried |
| `hp dropped (if it was renamed, to what isn't known: 2 of type int32_t gone, 1 added)` | fields of `hp`'s type were added too, but which of them it became, if any, can't be told, so its value isn't moved [`field_renamed_ambiguous`] |
| `back to their initial values: ...` | globals reset: `@reset_on_reload`, or an edited initial value |
| `thread-locals back to their initial values, in every thread: ...` | `@thread_local` statics whose type's layout changed |
| `function pointers in the state: ...` | which now call the new code (`from old code, the old one`: a type it takes or returns changed, so old code that still runs gets the old function), and which still call the old, and why |
| `old code still runs for: ...` | old functions that don't run the new code, and why: signature changed, gone, or a closure captured a type that changed |
| `can't be called by the new code, make them again: ...` | those of them that take or return a type that changed too: a call from the new code stops the version |

`type_changed("T")` says whether the type `T` changed, itself or through what it holds (not when
fields were only added, removed or renamed in place, in a struct with reserved room).

## What a reload refuses

Some edits leave state that can't be moved safely. A version that would need one is
**not loaded**: the running version stays in use, unchanged, nothing has been touched
(every check is made before anything is), and the reload says why. Restart the program
to use the edit, or undo it; the next save tries again. `refused()` counts these.

| Refused when | The message | Why | What to do |
|---|---|---|---|
| The state reaches a value of a type whose layout changed that std/mem.zc didn't allocate [`state_pointer_to_changed`], [`state_pointer_through_untracked`] | `this version is not loaded: state.node points to a Node, whose layout changed, that std/mem.zc didn't allocate (alloc<T>), so it can't be moved` | how much of it there is isn't known, and nothing else may point to it | allocate it with `alloc<T>`; or hold it by value, or by index or handle |
| The state reaches a struct with reserved room, which got a new field, that std/mem.zc didn't allocate [`reserved_room_untracked`] | `state.foe points to a Foe that std/mem.zc didn't allocate (alloc<T>), so whether its reserved room is zero, for the new field, isn't known` | the new field could start with anything | allocate it with `alloc<T>` |
| The state points to a value of a type whose layout changed in a block allocated as another type: a program's own arena of bytes [`heap_block_of_bytes`] | `state.foe points to a Foe, whose layout changed, in memory allocated as uint8_t, so it can't be moved` | what else is in the block isn't known | allocate it with `alloc<T>` |
| Memory std/mem.zc didn't allocate points into a block that moves [`heap_untracked_holder`] | `state.holder->extra points into a Extra on the heap, whose layout changed, from memory std/mem.zc didn't allocate (alloc<T>), which the Reloader doesn't change` | the Reloader doesn't write memory it doesn't know | allocate the holder with `alloc<T>` too |
| A union holds a pointer that can lead to a type whose layout changed [`union_pointer_to_changed`] | `state.r.node points to a Node, whose layout changed, where the Reloader can't follow it` | which member the union holds isn't known | restart |
| A function the host looked up now takes or returns other types [`state_signature_changed`] | `reload_step now takes or returns other types, and the host calls it the old way` | the host would call it with the old arguments | restart (the host must change too) |
| The host's block is now a different type | `the state is now a Game (it was a GameState)` | there's no field-by-field match between two types | restart |
| The host's block's type grew past the block | `the state (GameState) no longer fits: N bytes, and the host's block is M` | moving it would write past the end | give `keep_state` a bigger block; restart |
| The functions the host looked up take pointers to several types, and one changed | `the state can't be moved: ... which is the state isn't known` | the host's block can't be identified | take one state type; restart |
| The module defines a type the host defines too, and they differ [`host_types_host.zc`] | `Shared is defined differently in the program and in src/game.zc, so this version is not loaded`, and how | the host reads and writes it as its own layout | rebuild the host with the module's type, or keep the type to the module (`void*` in the host); `check_host_types(false)` if the names only happen to be the same |
| A type the host gave `require_same()` changed [`state_type_required`] | `T changed, so this version is not loaded: ...` | the host asked for it (`require_same` is a lower-level call; the checks above make it rarely needed) | restart |
| The module doesn't build | `src/x.zc did not build` / `did not compile`, after the errors | | fix and save |

A pointer to a type that *didn't* change is kept as it is, unless it points into a block
that moves. A block of the heap `std/mem.zc` allocated isn't refused: it is moved (see
"The heap").

## What a reload doesn't handle

These don't stop a reload. They are what to keep in mind.

**What an old version costs: nothing, after the next reload.** Only two versions stay
loaded: the one running and the one a crash goes back to. Every older one is released
whole, its memory and its registration with debuggers [`old_versions_released`]. Nothing
can still reach it: function pointers are stubs, literals are the pool's, globals the
store's. The one exception is a function a stub stays on (above): it is copied out of its
version when the stub stops following, a few hundred bytes, and kept, with the functions such
kept code calls through stubs. So a long session's memory grows only with those copies, the
pool's new literals and the stubs (16 bytes for each function whose address was taken), not
with the size of the module [`run_reload_growth_tests.py`]. Over 1200 edits, the Reloader
keeps nothing more if only function bodies change, and 1.1 MB if every one leaves a closure
on its old code. It's 2.5 MB if every one changes a struct the closure captured too: code
copied out of versions with different layouts is kept apart, 1 KB at least for each, with what
the layouts were. At 1000 generated modules, over 40 reloads, the host stays between 92 and
132 MB (with shared libraries it grew 28 MB a reload; shrunk, 2.3 MB). Nothing is written to
disk but the C file.
`keep_old(false)` releases the version replaced too, so a crash in the new code has nothing
to go back to.

Not caught this way, and so stale once the version that made them is released: a pointer
kept into an old version's own data other than the above (a C `static` in a `raw` block, a
const table that holds pointers), and the address of something by section and offset
rather than by name (C the Reloader didn't see, assembly). A released version's addresses
stay reserved for a long while (the space goes round once before reusing them), so using
one faults, and in code called through `call()` that is a crash rolled back like any other
[`stale_pointer_faults`].

This is about C compiled into each version, not C in general. A linked C file (`//> link:`,
`@link`) is compiled once and kept for the session, so its statics and pointers into them
stay valid [`module_c_library_once`]; a library the host links (a game engine, say) is never
reloaded at all. What is recompiled with every version, and so has a copy of its data per
version, is a `raw` block's C and a linked C file that calls back into the module (it is
compiled with the module [`module_c_calls_module`]). Each new version's copy also starts
from its initial value: only Zen C globals and statics are carried. To keep such data, or a
pointer into it, across reloads, move the C into a linked `.c` file that doesn't call the
module, or make the variable a Zen C global.

**Values that are not carried** when a type's layout changes, and are left at zero (or a
global's initial value); each is in the "moved" line [`state_converted`]. Zero is a real
value: for an enum, the variant numbered 0.

- a field whose type changed to something that isn't a number, or from one struct type
  to another;
- an enum value whose variant is gone;
- a bit-field of a struct that changed;
- a union or a vector type that changed (which member is in use isn't known);
- a renamed field, when more than one field of its type is gone or added in the same edit
  [`field_renamed_ambiguous`]: each is a field dropped and a field added.

**Things a reload doesn't do again.** It changes what the next call runs; it doesn't make
that call. Code that has done its job, like `main`, a constructor, or the setup of the
current level, picks up an edit only when the program runs it again. Use `@after_reload`
for that.

**Kept by the module, not the host** (so they start again on every reload):

- a global or `static` local whose type only the C compiler works out (`let x = f();`
  with `f`'s type unknown to Zen C): write its type;
- a thread-local in a raw C block (`_Thread_local`, `__thread`): a reload build makes it
  an ordinary global, shared by the module's threads (libtcc can't give a module
  thread-local storage), and `zc transpile --reload` says so. A `@thread_local static` is
  per thread, and the host keeps it: zc gives it storage per thread from the host
  (`zr_tls_get`), by its function and name, so a thread's value lasts across reloads, and a
  new thread starts from the initial value of the version running then
  [`thread_local_per_thread`]. When its type's layout changes, it starts again in every thread,
  and the reload says so [`thread_local_layout`].

**Other limits.**

- A crash is caught only in code called through `call()` or `call_with()`, and only what
  is listed above is undone.
- Heap data is moved only when `std/mem.zc` allocated it and the state reaches it (see
  "The heap").
- Types are matched by their C name. Two structs of the same name under different `@cfg`
  are one entry (only one is compiled).
- The host's types are compared with the module's by C name, at every build, the first
  too: zc describes the types of every program that imports `std/reload.zc` (as `--reload`
  does a module's), and a version that describes one of them differently isn't loaded.
  That covers a host that declares (or imports) its own copy of a module type to read the
  state. Its functions aren't compared: the host never declares the module's, so a
  function's signature is checked only against the module's earlier versions. A name the
  module doesn't define gives `symbol()` NULL: check it after each `build()` or `poll()`
  that returned true.
- `poll()` watches one directory tree (the source's, or `watch(dir)`), plus the module's
  linked C files and their headers; a header the module's Zen C includes from outside that
  tree isn't watched.

## Debugging

Each version is registered with debuggers as it loads, through the JIT interface gdb reads
(the one JIT compilers use: the version's object file, its sections at the addresses they
were loaded at), so gdb and lldb see the module's code as they see a library's, with no
file of it on disk. So does VS Code, through either of its debuggers that drive them:
CodeLLDB (`"type": "lldb"`), or the C/C++ extension with gdb (`"type": "cppdbg"`,
`"MIMode": "gdb"`). The C/C++ extension's Visual Studio debugger (`cppvsdbg`) and WinDbg
read only PDBs, and see none of it. A breakpoint in a `.zc` file needs VS Code to take
breakpoints there: the Zen C extension does (or `"debug.allowBreakpointsEverywhere"`).

- **Breakpoints by `.zc` file and line** bind when a version loads, in every version that
  has that line: set one in `src/game/rock.zc` before the program starts, or while it runs,
  and it stops there in the version running now and in the next one after a save.
- **Backtraces** go from the module's functions, at their `.zc` lines, into the host's,
  with their arguments.
- **Variables** (arguments, locals, globals), **stepping** by `.zc` line, and `list` (the
  C's `#line` directives give the `.zc` files by their absolute path).

It needs libtcc 0.9.28 (zc's is), which writes DWARF (`-gdwarf`).

A released version (see "What an old version costs") is unregistered: a breakpoint in it
goes with it, and stays set for the versions that have that line. A function copied out of
an old version (a stub that stays on it) has no debug information: a backtrace through it
shows its address. Compiling with debug
information costs a little per reload: about 50 ms at 1000 generated modules, 230 ms at
3000.

A module's global or function of the same name as one in the host or libc is the module's
own: its names bind to its own definitions first [`global_name_taken`].

On Windows, MinGW-w64's gdb (10.2 tried) reads it the same way: tcc's object files for
Windows have no frame information for gdb, so the Reloader writes it (every tcc function
starts the same way), and gives the system the version's unwind table (`.pdata`).

In VS Code, a `cppdbg` launch configuration for the host is enough; breakpoints in `.zc`
files show as unbound until the module loads. For gdb on the command line, `set breakpoint
pending on` lets a breakpoint wait for the module. lldb reads the same interface once
`settings set plugin.jit-loader.gdb.enable on` is set; that hasn't been tried yet.

## Writing code that reloads well

- **Keep state in globals, or in one struct the host keeps.** Both survive, and follow
  layout changes.
- **Allocate with `alloc<T>` (or hold things by value, in std containers, or by index or
  handle).** A `Rock*` from `alloc<Rock>()` moves when `Rock` changes, and so does a
  `Vec<Rock>`; a `Rock*` from `malloc` stops the reload.
- **Write the types of globals and statics** (`let speed: f32 = 3.0;`), so the host can
  keep them.
- **Keep lambdas thin**: `fn(x: int) { on_hit(x); }` calls `on_hit` by name, which runs
  the newest `on_hit`; edit that.
- **Put derived data behind `@reset_on_reload`, and rebuilding in `@after_reload`.**
- **Don't change the signature of a function the host looks up** without changing the
  host; that needs a restart anyway.
- **Pass one state type** to the host's entry points, if the host keeps the state.

## How it works

- **The manifest.** `zc transpile --reload` emits `_zc_manifest()`: every struct, union
  and enum the module defines (sizes, alignment and offsets as the C compiler laid them
  out: they are `sizeof`, `__alignof__` and `offsetof` expressions)
  [`manifest_describes_types`], every global with its type, address and initial value,
  every function with its address and C signature, and every lambda (`_zc_manifest_lambdas`:
  where it is, what it takes and captures, a hash of its C; and `_zc_manifest_captures`, the
  types of what it captures, takes and returns). A module with structs with
  reserved room also has `_zc_manifest_rooms`: where each room is and how much of it is used.
- **Loading.** Each version is compiled by libtcc to an object file (`-gdwarf`), which the
  `Reloader` reads, removes and loads itself, as a linker would: its sections into memory
  of its own, its names resolved (the store's globals first, then the host's and its
  libraries', then libtcc's runtime helpers, such as `__va_arg`), its relocations applied.
  tcc's object files are ELF on every system tcc runs on, so this part is the same
  everywhere; the relocations are the processor's (x86-64 for now). The object file, its
  sections given their addresses and its debug sections' relocations applied (tcc writes
  them the way gdb doesn't read), is what gets registered with debuggers.
- **One address space.** Every version, and everything that outlives one, is in one
  reservation of 1.5 GB of address space, so a 32-bit PC-relative reference between any
  two reaches. Its first 256 MB are kept memory, never released: the stubs, the pool, the
  functions copied out of old versions. The versions go in the rest, each where the last
  one ended, around and around, so a released version's addresses aren't reused until the
  space has gone round once [`space_wraps`]. When kept memory has no room for a version's
  stubs or literals, that version isn't loaded and the reload says so
  [`kept_memory_full`]. (`ZC_RELOAD_SPACE_KB` makes the space smaller, for those tests.)
- **Storage.** Each mutable global, `static` local and vtable is emitted twice, behind
  `ZC_RELOAD_OWN_GLOBALS`: defined, and `extern`. The `Reloader` compiles the first
  version to define them, and every later version with them `extern`, pointed at the
  storage kept (`tcc_add_symbol`), and checks by address that each one is. When the
  globals change, the new version is first compiled to define them, which shows what they
  are now; each one that changed gets storage of its own (allocated by the `Reloader`,
  holding its initial value), and the version is compiled against the kept storage again,
  so a reload that changes the globals compiles three times. A version that defines
  globals has its writable data apart from the rest; when it is released, that data stays
  (it is the store's storage) until `free()`.
- **Moving.** The `Reloader` keeps a copy of each version's manifest. On a reload it
  compares the two, checks everything that would have to move (a dry run), and only then
  moves it: globals into their new storage, the host's block in place through a copy.
- **Reserved room.** With the version running, the `Reloader` remembers where its fields are and
  which bytes of each room no version has used. Before each build it writes that to a file
  beside the C file (`<c_file>.<process id>.layout`, removed once zc has read it) and gives it
  to zc (`--layout`, below). What comes out is judged by the manifest's offsets alone: a struct
  whose fields all stayed, and whose new ones are in bytes never used, is taken as unchanged.
  If one isn't so, because it didn't fit, zc runs again without that struct in the file.
- **Stubs.** Loading notes every place a version takes the address of one of its own
  functions rather than calling it: a pointer in its data (the manifest's aside), a GOT
  entry, a `lea`. Once the version is in use, each of them is pointed at the function's
  stub, 16 bytes of kept memory: `jmp *8(%rip)` and the address it jumps to. A reload
  decides, for each stub, whether its name follows (the manifest's signatures and types;
  for a lambda, the manifest's lambdas), and writes the new address there, or pins it.
  Direct calls stay direct. What `symbol()` returns is a stub as well.
- **Dispatchers.** A stub whose function takes or returns a type that changed, while code of
  a version with the old layout may still run, jumps to a dispatcher instead: 67 bytes of
  code that read the return address off the stack, look up in a table which layouts the code
  there was compiled with, and jump to the function for those (by a second table, one for
  each such stub). The first table has an entry for each 1 KB, so code copied out of versions
  with different layouts is never in the same one. Versions whose types are all the same count
  as one, so an edit that changes no type adds nothing to either table. It uses `%r11` only,
  which passes nothing in either x86-64 convention, and costs about 1.2 ns a call (Core
  i7-4790K), however many old layouts there are. tcc never turns a call into a jump, so in a
  module the return address is always the caller's. Once no old code can call it, the stub
  jumps straight to the function again; an old layout is forgotten when no code or stub needs
  it.
- **The pool.** A read-only object with no relocation in it (a string literal, a number, a
  table of them) is loaded from a pool in kept memory: one copy of each, by its bytes and,
  if it has one, its name.
- **Releasing.** After a reload, every old version but the one a crash goes back to is
  released: unregistered, its memory given back and left reserved. A function a stub was
  pinned to was copied out of it first, when the stub was pinned: its bytes into kept
  memory, its relocations applied again there, a call to a function of the same version
  going through that function's stub if the call still means the same (the same
  signature, no type changed since), the rest copied with it. The older functions a dispatcher
  has are copied out too, if code kept of an old version calls them, and dropped if not.
- **Vtables** are refilled from a constant copy of the new version's (stubs too).
- **Crashes.** `call()` sets a `sigsetjmp` point and runs the function; handlers for
  SIGSEGV, SIGBUS, SIGFPE and SIGILL (on an alternate stack, so a stack overflow is caught
  too) jump back to it while module code runs, and otherwise do what the handler there
  before would have. Each reload keeps what undoing it needs: the version replaced (kept
  loaded), a copy of the host's block before the move, the storage the globals had, the bytes
  of each global it reset, and where each stub it moved or pinned pointed before. The crashed
  version's functions stay in the dispatchers for code of its own that is kept (a closure it
  made).
- **Order of a reload:** build and compile the new version; check its state can move (or
  refuse); the old version's `@before_reload`; switch; move the state; reset what is
  `@reset_on_reload` or has an edited initial value; refill vtables; move the stubs, and
  point the new version's references at them; copy out what a stub was pinned to; the new
  version's `@after_reload`; release the versions older than the one replaced.

## Reference

**Attributes** (they change nothing without `--reload`): `@reset_on_reload` on a global;
`@before_reload` and `@after_reload` on a function with no parameters;
`@reserve_for_reload(N)` on a struct (below).

**`@reserve_for_reload(N)`** gives each object of a struct N unused bytes at its end, its
*reserved room*, for fields added while the program runs. N is from 1 to 65536 and is rounded
up to a multiple of 8; `@reserve_for_reload` alone reserves 32. "Reserved room" above says what a
reload does with it. The compiler's side of it [`run_reload_layout_tests.py`]:

- The struct is N bytes bigger (and aligned to 8 or more), only with `--reload` and not in C++
  output. Don't put it on a struct whose size matters outside the module: vertices sent to the
  GPU, a file's records, or a type the host defines too, whose copy hasn't the room (a version
  with one isn't loaded, and the reload says so [`room_host.zc`]).
- It is an error on anything but a struct, and on a `@packed`, `@crepr` or `@vector` struct or
  one with bit-fields. Each instance of a generic struct has the room.
- With `--reload`, zc warns when a `raw` block names such a struct: C that fills one by position
  (`Foe f = {10, 20};`) is wrong once its fields are in another order in memory. Zen C's
  literals name each field.
- `zc transpile --reload --layout <file>` places the fields as the running version has them.
  Those it has stay where they are, one renamed too (by the rule in "Layout changes"), whatever
  their order in the source; those it doesn't go in the room, in the source's order; one removed
  leaves its bytes unused. If they don't fit, the struct grows. A struct the file doesn't have,
  or whose N or a field's type changed, is laid out afresh, in the source's order. A file that
  can't be read or is wrong is ignored, with a warning; one that is out of date can put a field
  in another place than the running version has it, which the manifest shows.

The `Reloader` does this by itself. A program given to `set_zc()` that runs zc in its own way gets
`--layout "<file>"` among the arguments once the version running has such a struct, and has to pass
it on. A host that runs zc and loads the result without the `Reloader` writes the file from the
manifest of the version it runs (`_zc_manifest()` and `_zc_manifest_rooms()`), or leaves
`--layout` out: each version is then laid out afresh.

The layout file is text, one item per line (blank lines and lines that start with `#` are
skipped):

```
zc-layout 1
struct 48 8 Foe
field 0 4 hp int32_t
gap 4 8
room 16 32
field 16 4 gold int32_t
end
```

| Line | |
|---|---|
| `zc-layout 1` | the first line: the format |
| `struct <size> <align> <C name>` | a struct with reserved room, up to its `end` |
| `field <offset> <size> <name> <C type>` | a field, as in the manifest (`?` for a type it doesn't give); the type is the rest of the line |
| `gap <offset> <size>` | bytes not to use: where a field was removed |
| `room <offset> <size>` | where the reserved room starts, and how big it is, used or not |

A struct's lines are in memory order: its own fields and gaps, `room`, then the fields and gaps
in the room. The next field added goes after the last of them. Numbers are decimal bytes,
offsets from the start of the struct.

**`Reloader`** (`std/reload.zc`):

| Call | |
|---|---|
| `Reloader::new(source, c_file)` | a reloader for the module whose root file is `source`; its C goes to `c_file` |
| `set_zc(path)`, `set_zc_flags(flags)`, `set_source(source)`, `watch(dir)`, `add_include(dir)` | where things are |
| `set_tcc_dir(dir)` | tcc's directory (its headers and runtime), for a libtcc other than zc's that doesn't find it; or `ZC_TCC_DIR` in the environment |
| `keep_old(bool)` | keep the version replaced loaded, for a crash to go back to (the default); or release it too |
| `keep_old_heap(bytes)` | the bytes of old heap blocks kept after a reload moves them (default 256 MB, or `ZC_RELOAD_KEEP_OLD_HEAP`); 0 frees them as soon as the reload can't be undone ("The heap") |
| `verbose(bool)` | print a line for each reload and what it changed (the default) |
| `keep_state(ptr, size)` | the block the host passes to the module's functions |
| `require_same(type)` | refuse a version that changes `type` |
| `check_host_types(bool)` | compare each version's types with the host's of the same name (the default), or not |
| `build()`, `poll()` | build now; build if a watched file changed. True if a new version loaded |
| `background(bool)`, `building()` | `poll()` leaves zc to run in the background (not the default); whether it does now |
| `symbol(name)` | an address in the version loaded now (for a function, its stub, which follows its name) |
| `print_changes()`, `type_changed(type)` | what the last reload changed |
| `manifest()` | the current version's `const ZcManifest*` |
| `version()`, `kept()`, `refused()` | the number of the version running (a crashed one's isn't used again), old ones still loaded (at most one), builds not loaded |
| `call(f)`, `call_with(f, arg)` | call a function of the module, catching a crash in it (see "A crash in the new code"); false if it crashed or was skipped |
| `crashes()` | crashes caught |
| `status()`, `message()` | what became of the last save (a `ReloadStatus`), and why it isn't running (see "The status") |
| `pause_on_crash(bool)`, `paused()` | whether calls are skipped after a crash until a new version loads (the default); whether they are now |
| `free()` | the destructors, then every version released |
