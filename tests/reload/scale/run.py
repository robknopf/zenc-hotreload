#!/usr/bin/env python3
"""Measures how Zen C's reload time grows with the size of the module (see README.md).

    python3 run.py                         at 100, 1000 and 3000 modules, 5 edits of each kind
    python3 run.py --sizes 100,1000 --edits 3
    python3 run.py --zc PATH               the zc to use (default: zc on PATH)

For each size: generates the program (gen.py), times a cold transpile and C compile, starts
the host, then edits game.zc (the entry point) and c<N-1>.zc (which everything depends on),
one constant at a time, and times each edit from the save to the first frame that returns
the new value. The Reloader's own line gives the zc, tcc and reload parts. The first edit
is a warm-up, reported apart. Results go to logs/scale.md; the programs are made in a
temporary directory and deleted.
"""
import argparse, os, re, shutil, statistics, subprocess, sys, tempfile, threading, time, queue

HERE = os.path.dirname(os.path.abspath(__file__))
LOGS = os.path.join(HERE, "logs")
sys.path.insert(0, HERE)
import gen

LOADED = re.compile(r"loaded \(zc (\d+) ms, tcc (\d+) ms, reload ([\d.]+) ms\)")


def timed(cmd, **kw):
    t = time.monotonic()
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **kw)
    return (time.monotonic() - t) * 1000.0


def reader(stream, q, tag):
    for line in stream:
        q.put((tag, line.rstrip("\n")))


def set_const(path, name, value):
    with open(path) as f:
        s = f.read()
    s, n = re.subn(rf"let {name}: int = -?\d+;", f"let {name}: int = {value};", s)
    assert n == 1, (path, name)
    t = time.monotonic()
    with open(path, "w") as f:
        f.write(s)
    return t


def wait_for(q, want, timeout):
    """the host's 'value' time for `want`, and the Reloader's (zc, tcc, reload) on the way"""
    parts, end = None, time.monotonic() + timeout
    while True:
        tag, line = q.get(timeout=max(0.1, end - time.monotonic()))
        if tag == "err":
            m = LOADED.search(line)
            if m:
                parts = (float(m[1]), float(m[2]), float(m[3]))
            elif "did not" in line or "not loaded" in line or "error" in line:
                print("   ", line, file=sys.stderr)
        elif line.startswith("value "):
            _, ms, v = line.split()
            if int(v) == want:
                return float(ms) / 1000.0, parts
        elif line.startswith("poll "):
            q.polls.append(float(line.split()[1]))


def measure(n, zc, edits, work):
    d = os.path.join(work, f"g{n}")
    gen.main_args(n, d)
    lines = sum(1 for f in os.listdir(d) for _ in open(os.path.join(d, f)))
    r = {"n": n, "lines": lines}

    # cold: transpile (reload and plain) and compile the C, each 3 times
    c_reload, c_plain = os.path.join(work, "cold_reload.c"), os.path.join(work, "cold.c")
    game = os.path.join(d, "game.zc")
    r["transpile_reload"] = statistics.median(
        timed([zc, "transpile", "--reload", "-q", game, "-o", c_reload]) for _ in range(3))
    r["transpile"] = statistics.median(
        timed([zc, "transpile", "-q", game, "-o", c_plain]) for _ in range(3))
    r["c_kb"] = os.path.getsize(c_reload) // 1024
    r["tcc_c"] = statistics.median(
        timed(["tcc", "-c", c_reload, "-o", os.path.join(work, "x.o")]) for _ in range(3))
    r["gcc_O0"] = timed(["gcc", "-O0", "-w", "-c", c_plain, "-o", os.path.join(work, "x.o")])
    r["gcc_O2"] = timed(["gcc", "-O2", "-w", "-c", c_plain, "-o", os.path.join(work, "x.o")])

    host = subprocess.Popen([os.path.join(work, "host"), zc, d, os.path.join(work, "mod.c")],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=work)
    q = queue.Queue()
    q.polls = []
    for s, tag in ((host.stdout, "out"), (host.stderr, "err")):
        threading.Thread(target=reader, args=(s, q, tag), daemon=True).start()
    try:
        last = n - 1
        game_k, last_k = 1000, last % 97
        start = time.monotonic()
        wait_for(q, game_k + last_k, 600)
        r["first_load"] = (time.monotonic() - start) * 1000.0

        for kind, path, name in (("entry", game, "GAME_K"),
                                 ("last", os.path.join(d, f"c{last}.zc"), f"C{last}_K")):
            runs = []
            for e in range(edits + 1):
                if kind == "entry":
                    game_k += 1
                    value = game_k
                else:
                    last_k += 1
                    value = last_k
                t = set_const(path, name, value)
                seen, parts = wait_for(q, game_k + last_k, 600)
                runs.append(((seen - t) * 1000.0,) + (parts or (None, None, None)))
                time.sleep(0.3)
            r[kind + "_warmup"] = runs[0]
            r[kind] = [statistics.median(x[i] for x in runs[1:]) for i in range(4)]
            r[kind + "_range"] = (min(x[0] for x in runs[1:]), max(x[0] for x in runs[1:]))
        r["poll_idle_us"] = statistics.median(q.polls) if q.polls else None
    finally:
        host.kill()
        host.wait()
    shutil.rmtree(d)
    return r


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sizes", default="100,1000,3000")
    ap.add_argument("--edits", type=int, default=5)
    ap.add_argument("--zc", default=shutil.which("zc"))
    ap.add_argument("--work", default=None, help="where to make the programs (default: $TMPDIR)")
    a = ap.parse_args()
    zc = os.path.abspath(a.zc)
    os.makedirs(LOGS, exist_ok=True)
    work = tempfile.mkdtemp(prefix="reload_scale_", dir=a.work)
    try:
        subprocess.run([zc, "build", "-q", os.path.join(HERE, "host.zc"), "-o",
                        os.path.join(work, "host"), "-rdynamic"], check=True)
        load0 = os.getloadavg()
        results = []
        for n in map(int, a.sizes.split(",")):
            print(f"-- {n} modules", flush=True)
            r = measure(n, zc, a.edits, work)
            r["load"] = os.getloadavg()[0]
            print("  ", r, flush=True)
            results.append(r)
        report(results, zc, load0, a.edits)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def ms(x):
    return "-" if x is None else (f"{x:.0f} ms" if x >= 10 else f"{x:.1f} ms")


def report(rs, zc, load0, edits):
    ver = subprocess.run([zc, "--version"], capture_output=True, text=True).stdout.strip()
    out = [f"# Reload scale, {time.strftime('%Y-%m-%d %H:%M')}", "",
           f"{ver}; {os.cpu_count()} CPUs; load average {load0[0]:.2f} at the start; "
           f"median of {edits} edits each, after one warm-up.", ""]
    head = "| | " + " | ".join(f"{r['n']} modules" for r in rs) + " |"
    out += [head, "|---" * (len(rs) + 1) + "|"]
    row = lambda name, f: out.append(f"| {name} | " + " | ".join(f(r) for r in rs) + " |")
    row("lines of Zen C", lambda r: f"{r['lines']:,}")
    row("generated C (reload)", lambda r: f"{r['c_kb']:,} KB")
    for kind, label in (("entry", "edit to game.zc"), ("last", f"edit to c(N-1).zc")):
        row(f"**{label}: save → new code running**", lambda r: f"**{ms(r[kind][0])}**")
        row("  (range)", lambda r: f"{ms(r[kind + '_range'][0])}–{ms(r[kind + '_range'][1])}")
        row("  zc transpile --reload", lambda r: ms(r[kind][1]))
        row("  tcc compile + relocate", lambda r: ms(r[kind][2]))
        row("  reload (checks, state move)", lambda r: ms(r[kind][3]))
        row("  warm-up edit", lambda r: ms(r[kind + "_warmup"][0]))
    row("poll() with nothing changed", lambda r: "-" if r["poll_idle_us"] is None else f"{r['poll_idle_us']:.0f} µs")
    row("cold: host start to first frame", lambda r: ms(r["first_load"]))
    row("cold: zc transpile --reload", lambda r: ms(r["transpile_reload"]))
    row("cold: zc transpile (release)", lambda r: ms(r["transpile"]))
    row("cold: tcc -c", lambda r: ms(r["tcc_c"]))
    row("cold: gcc -O0 -c", lambda r: ms(r["gcc_O0"]))
    row("cold: gcc -O2 -c", lambda r: ms(r["gcc_O2"]))
    row("load average after", lambda r: f"{r['load']:.2f}")
    text = "\n".join(out) + "\n"
    with open(os.path.join(LOGS, "scale.md"), "w") as f:
        f.write(text)
    print(text)


if __name__ == "__main__":
    main()
