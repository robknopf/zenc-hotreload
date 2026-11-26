# Reload time by the size of the module

How the time from a save to the new code running grows with the size of a Zen C module,
reloaded by the fork's `std/reload.zc` (branch `feat/reload-harness`). It's shaped like
hotreload-hx's `tests/scale` (results in hotreload-nim's `docs/comparison.md`, "Reload time
by program size"), so the numbers can be set side by side.

```bash
python3 run.py                                   # 100, 1000 and 3000 modules, 5 edits each
python3 run.py --sizes 100,1000 --edits 3 --zc ~/projects/github/robknopf/zenc/zc
```

- `gen.py` writes N modules of about 74 lines each: a struct, a generic struct with a
  method, an enum with payloads, a match, a loop, a lambda, a generic function, globals
  (which the reloader keeps), and calls into two modules of the next layer. Each module
  steps once a frame, so a frame's calls are a graph, not a tree. `game.zc` is the hot
  entry point, `game_frame()`, and returns a constant of its own plus one of `c<N-1>`.
- **The modules are in 20 layers, not a chain.** hotreload-hx's test is a chain c0 → c1 →
  … → c(N-1), but zc allows imports nested 256 deep. Each level of nesting puts the parser
  on the stack again, and before that limit a chain crashed zc at about 800 on Linux. The
  last layer is `c<N-1>` alone, so it's still something every module depends on.
- `host.zc` builds the module with a `Reloader`, then polls and calls `game_frame()` about
  every millisecond. It prints when the value changes, and the mean time of a `poll()`
  that found nothing.
- `run.py` times a cold transpile and C compile. It then starts the host and changes one
  constant at a time, first in `game.zc` and then in `c<N-1>.zc`, timing each edit from
  the write to the first frame with the new value. The Reloader's line splits that into
  zc, tcc and the reload's own work. The first edit of each kind is a warm-up. The median
  of the rest is reported. Results go to `logs/scale.md`.

The Reloader has no settle delay: a `poll()` sees a save at once. So "save → running" is
about zc + tcc + reload, plus up to one frame.
