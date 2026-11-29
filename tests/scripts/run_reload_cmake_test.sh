#!/bin/bash
# ZcReload.cmake (cmake/): tests/reload/cmake/ configured and built with it, against this zc,
# and its host run: it loads a module, edits it, and must see the edit. Skipped without cmake
# (or libtcc), unless ZC_RELOAD_REQUIRED is set.

ZC="${1:-./zc}"
ZC="$(cd "$(dirname "$ZC")" && pwd)/$(basename "$ZC")"
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

skip() {
    echo "Reload CMake test skipped: $1"
    [ -n "$ZC_RELOAD_REQUIRED" ] && exit 1
    exit 0
}
command -v cmake > /dev/null || skip "no cmake"
[ -n "$("$ZC" --tcc-dir 2> /dev/null)" ] || skip "zc has no tcc of its own (zc --tcc-dir)"

cp "$ROOT/tests/reload/cmake/module.zc" "$WORK/module.zc"
if ! cmake -S "$ROOT/tests/reload/cmake" -B "$WORK/build" -DZENC_CMAKE_DIR="$ROOT/cmake" \
        -DTEST_ZC="$ZC" -DTEST_MODULE="$WORK/module.zc" > "$WORK/log" 2>&1 ||
    ! cmake --build "$WORK/build" >> "$WORK/log" 2>&1; then
    echo "Reload CMake test: FAIL (the host does not build)"
    sed 's/^/    /' "$WORK/log" | tail -30
    exit 1
fi
HOST="$WORK/build/reload_cmake_host"
[ -x "$HOST.exe" ] && HOST="$HOST.exe"
OUT="$(cd "$WORK" && "$HOST" 2>&1)"
EXPECTED="$(printf 'answer 41\nanswer 42')"
if [ "$OUT" != "$EXPECTED" ]; then
    echo "Reload CMake test: FAIL"
    echo "  expected:"; echo "$EXPECTED" | sed 's/^/    /'
    echo "  got:"; echo "$OUT" | sed 's/^/    /'
    exit 1
fi
echo "Reload CMake test: PASS"
