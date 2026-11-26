# Reload scale

## Now: zc with indexed name lookups, built at -O2 (2026-11-25 22:05)

zc v0.4.4-750-gfc0db53d; 32 CPUs; load average 0.44 at the start; median of 5 edits each, after one warm-up.

| | 100 modules | 1000 modules | 3000 modules |
|---|---|---|---|
| lines of Zen C | 7,381 | 73,987 | 222,005 |
| generated C (reload) | 1,083 KB | 10,994 KB | 33,412 KB |
| **edit to game.zc: save → new code running** | **52 ms** | **415 ms** | **1367 ms** |
|   (range) | 50 ms–56 ms | 403 ms–419 ms | 1340 ms–1430 ms |
|   zc transpile --reload | 38 ms | 290 ms | 959 ms |
|   tcc compile + relocate | 12 ms | 105 ms | 341 ms |
|   reload (checks, state move) | 0.6 ms | 6.6 ms | 23 ms |
|   warm-up edit | 45 ms | 422 ms | 1407 ms |
| **edit to c(N-1).zc: save → new code running** | **50 ms** | **416 ms** | **1376 ms** |
|   (range) | 46 ms–55 ms | 413 ms–435 ms | 1349 ms–1437 ms |
|   zc transpile --reload | 36 ms | 290 ms | 974 ms |
|   tcc compile + relocate | 11 ms | 109 ms | 340 ms |
|   reload (checks, state move) | 0.6 ms | 7.2 ms | 22 ms |
|   warm-up edit | 53 ms | 411 ms | 1341 ms |
| poll() with nothing changed | 5 µs | 8 µs | 7 µs |
| cold: host start to first frame | 53 ms | 422 ms | 1389 ms |
| cold: zc transpile --reload | 28 ms | 286 ms | 994 ms |
| cold: zc transpile (release) | 24 ms | 239 ms | 815 ms |
| cold: tcc -c | 18 ms | 99 ms | 300 ms |
| cold: gcc -O0 -c | 277 ms | 2743 ms | 7931 ms |
| cold: gcc -O2 -c | 870 ms | 8386 ms | 26000 ms |
| load average after | 0.49 | 0.64 | 0.87 |

## How it got here

Save → new code running, an edit to game.zc (median of 5):

| | 100 modules | 1000 modules | 3000 modules |
|---|---|---|---|
| first run (zc at -O0, reload's linear globals search, stat-every-file poll) | 69 ms | 857 ms | 5691 ms |
| std/reload.zc: globals hashed, inotify poll | 60 ms | 703 ms | 3920 ms |
| zc: name lookups indexed (src/utils/list_index.c) | – | – | – |
| and zc built at -O2 (what the installed toolchain is now) | 52 ms | 415 ms | 1367 ms |

(zc's index alone, at -O0: zc transpile 3.4 → 1.16 s at 3000 modules, 0.57 → 0.35 s at
1000; it wasn't run through the whole benchmark.) From 1000 to 3000 modules everything now
grows about 3.3×: linear. What's left at 3000: zc 0.96 s (lexing and allocation, mostly),
tcc 0.34 s, the reload 23 ms.

## After the std/reload.zc fixes (2026-11-25 21:41)

With std/reload.zc finding globals through a hash and polling through inotify. The
same run before those fixes is below, then where the time went.

zc v0.4.4-746-g337a5e53-dirty; 32 CPUs; load average 0.08 at the start; median of 5 edits each, after one warm-up.

| | 100 modules | 1000 modules | 3000 modules |
|---|---|---|---|
| lines of Zen C | 7,381 | 73,987 | 222,005 |
| generated C (reload) | 1,083 KB | 10,994 KB | 33,412 KB |
| **edit to game.zc: save → new code running** | **60 ms** | **703 ms** | **3920 ms** |
|   (range) | 59 ms–67 ms | 695 ms–735 ms | 3851 ms–4196 ms |
|   zc transpile --reload | 47 ms | 574 ms | 3522 ms |
|   tcc compile + relocate | 11 ms | 108 ms | 337 ms |
|   reload (checks, state move) | 0.6 ms | 6.6 ms | 22 ms |
|   warm-up edit | 65 ms | 706 ms | 3914 ms |
| **edit to c(N-1).zc: save → new code running** | **64 ms** | **689 ms** | **3950 ms** |
|   (range) | 62 ms–67 ms | 683 ms–718 ms | 3918 ms–4034 ms |
|   zc transpile --reload | 50 ms | 562 ms | 3550 ms |
|   tcc compile + relocate | 11 ms | 105 ms | 338 ms |
|   reload (checks, state move) | 0.6 ms | 6.5 ms | 22 ms |
|   warm-up edit | 65 ms | 727 ms | 3858 ms |
| poll() with nothing changed | 6 µs | 7 µs | 7 µs |
| cold: host start to first frame | 58 ms | 674 ms | 3970 ms |
| cold: zc transpile --reload | 38 ms | 581 ms | 3482 ms |
| cold: zc transpile (release) | 32 ms | 536 ms | 3386 ms |
| cold: tcc -c | 12 ms | 100 ms | 321 ms |
| cold: gcc -O0 -c | 282 ms | 2625 ms | 8113 ms |
| cold: gcc -O2 -c | 824 ms | 8310 ms | 25163 ms |
| load average after | 0.22 | 0.41 | 0.96 |

## Before the fixes to std/reload.zc (2026-11-25 21:32)

zc v0.4.4-745-gf03cfcbe; 32 CPUs; load average 0.35 at the start; median of 5 edits each, after one warm-up.

| | 100 modules | 1000 modules | 3000 modules |
|---|---|---|---|
| lines of Zen C | 7,381 | 73,987 | 222,005 |
| generated C (reload) | 1,083 KB | 10,994 KB | 33,412 KB |
| **edit to game.zc: save → new code running** | **69 ms** | **857 ms** | **5691 ms** |
|   (range) | 64 ms–71 ms | 855 ms–905 ms | 5545 ms–5896 ms |
|   zc transpile --reload | 54 ms | 553 ms | 3577 ms |
|   tcc compile + relocate | 12 ms | 149 ms | 771 ms |
|   reload (checks, state move) | 1.1 ms | 52 ms | 443 ms |
|   warm-up edit | 56 ms | 911 ms | 5687 ms |
| **edit to c(N-1).zc: save → new code running** | **69 ms** | **877 ms** | **5760 ms** |
|   (range) | 65 ms–74 ms | 857 ms–897 ms | 5733 ms–5854 ms |
|   zc transpile --reload | 53 ms | 556 ms | 3490 ms |
|   tcc compile + relocate | 12 ms | 149 ms | 826 ms |
|   reload (checks, state move) | 1.1 ms | 53 ms | 481 ms |
|   warm-up edit | 69 ms | 900 ms | 5548 ms |
| poll() with nothing changed | 308 µs | 660 µs | 1662 µs |
| cold: host start to first frame | 57 ms | 686 ms | 3938 ms |
| cold: zc transpile --reload | 37 ms | 579 ms | 3456 ms |
| cold: zc transpile (release) | 32 ms | 509 ms | 3325 ms |
| cold: tcc -c | 12 ms | 100 ms | 292 ms |
| cold: gcc -O0 -c | 277 ms | 2572 ms | 8181 ms |
| cold: gcc -O2 -c | 823 ms | 8660 ms | 25764 ms |
| load average after | 0.41 | 0.57 | 1.17 |

## Where the time went (profiled at 3000 modules)

From 1,000 to 3,000 modules (3×), zc takes 6.3×, tcc as the Reloader reports it 5.2–5.5×,
and the reload's own work 8.5–9×. From 100 to 1,000 (10×), zc takes 10.3×. So the
superlinear part shows above about 1,000 modules.

- **zc (3.5 s).** It is about 37% `strcmp`, in name lookups that walk a list of every
  definition: `handle_expr_struct_init` (13%, finding the struct of a struct literal),
  `instantiate_generic` and `copy_fields_replacing`, `find_func_template`,
  `is_module_visited` and `parse_struct`. Each is O(definitions) per use, so O(n²)
  overall. Most of the rest is lexing (`lexer_next`, in part re-lexed by `lexer_peek`) and
  allocation, which grow linearly. zc is built without `-O` (the Makefile sets none); at
  `-O2` it takes 2.9 s instead of 3.4 s.
- **tcc (770 ms).** tcc itself takes about 320 ms, the same as a cold `tcc -c` (292 ms).
  The rest is `zr_globals_shared` in std/reload.zc, which is timed inside that figure. It
  checks each of the about 15,000 globals with `zr_global_find`, a linear search by name:
  O(n²).
- **reload (440–480 ms).** The same `zr_global_find`, in `zr_mf_report` (the change
  report) and `zr_reset_globals`. The state move itself is under 1%.
- **poll() (1.7 ms a frame at 3000 files).** `zr_newest` stats every `.zc` file under the
  module's directory on every call. That's linear, but it's paid every frame.

Fixes in our code (std/reload.zc), since made (see "After the fixes"): a hash of globals by name, which takes
reload and the extra tcc time to a few ms, and a poll that uses inotify or checks less
often. zc's lookups are upstream's code; hashing them is probably what takes zc back to
linear, about 1.5 s at 3000 modules judging by the 100- and 1000-module points. Below
that, per-file transpile and a cache of tcc objects would be needed.

## After the fixes

At 3000 modules, the reload's own work went from 443 to 22 ms, "tcc" from 771 to 337 ms
(now tcc alone, matching a cold `tcc -c`), an idle poll() from 1.7 ms to 7 µs, and save →
running from 5.7 to 3.9 s. At 1000, save → running went from 0.86 to 0.70 s. What's left
is zc: 3.5 s of the 3.9.
