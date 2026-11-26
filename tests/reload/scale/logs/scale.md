# Reload scale, 2026-11-25 21:32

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

## Where the time goes (profiled at 3000 modules)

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

Fixes in our code (std/reload.zc), not made yet: a hash of globals by name, which takes
reload and the extra tcc time to a few ms, and a poll that uses inotify or checks less
often. zc's lookups are upstream's code; hashing them is probably what takes zc back to
linear, about 1.5 s at 3000 modules judging by the 100- and 1000-module points. Below
that, per-file transpile and a cache of tcc objects would be needed.
