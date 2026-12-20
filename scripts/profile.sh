#!/bin/sh
# CPU profile of one `lamc build` (LAMC_CPUPROFILE): the phase timings, the
# peak memory and the functions taking the most time.
#
#   sh scripts/profile.sh [--cold] [--name NAME] PROGRAM.lam [-- LAMC_ARGS...]
#
# The build runs from the program's directory (its lamlib.toml applies).
# Warm (default): a first build fills the cache, the second is profiled;
# --cold: the profiled build starts from an empty cache. The report is also
# written to benchmarks/results/profile-<name>-<cold|warm>-<UTC time>-
# <version>-<commit>.txt (commit it with the change it measures; PROFILE_SAVE=0
# only prints); the raw profile stays in build/profiles/.
#
#   go tool pprof -http=: build/lamc build/profiles/<name>-<mode>.prof
set -eu

ROOT=$(CDPATH= cd "$(dirname "$0")/.." && pwd)
LAMC="${LAMC_BIN:-$ROOT/build/lamc}"
mode=warm
name=
while [ $# -gt 0 ]; do
    case "$1" in
        --cold) mode=cold; shift ;;
        --name) name=$2; shift 2 ;;
        *) break ;;
    esac
done
[ $# -ge 1 ] || { echo "usage: sh scripts/profile.sh [--cold] [--name NAME] PROGRAM.lam [-- LAMC_ARGS...]" >&2; exit 2; }
program=$(CDPATH= cd "$(dirname "$1")" && pwd)/$(basename "$1")
shift
[ "${1:-}" = "--" ] && shift
[ -n "$name" ] || name=$(basename "$program" .lam)
[ -x "$LAMC" ] || { echo "profile: build the compiler first (sh scripts/build-compiler.sh)" >&2; exit 1; }

WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT
mkdir -p "$ROOT/build/profiles"
prof="$ROOT/build/profiles/$name-$mode.prof"
if [ "$mode" = cold ]; then
    export LAMC_CACHE_DIR="$WORK/cache"
else
    (cd "$(dirname "$program")" && "$LAMC" build "$program" -o "$WORK/out" "$@" > /dev/null 2>&1) || true
fi
(cd "$(dirname "$program")" && LAMC_CPUPROFILE="$prof" /usr/bin/time -f "%e %M" -o "$WORK/time" \
    "$LAMC" build "$program" -o "$WORK/out" --timings "$@" > "$WORK/stdout" 2> "$WORK/stderr") || {
    cat "$WORK/stderr" >&2
    echo "profile: the build failed" >&2
    exit 1
}

version=$("$LAMC" version)
commit=$(git -C "$ROOT" rev-parse --short HEAD 2>/dev/null || echo unknown)
dirty=$(git -C "$ROOT" status --porcelain --untracked-files=no -- compiler lib 2>/dev/null | grep -q . && echo "+dirty" || true)
report() {
    echo "# lamc $version ($commit$dirty), $(date -u +%Y-%m-%dT%H:%M:%SZ)"
    echo "# profile: $name, $mode build of $program $*"
    echo "# host: $(uname -srm); cpu: $(sed -n 's/^model name[[:space:]]*: //p' /proc/cpuinfo 2>/dev/null | head -1); load: $(cut -d' ' -f1-3 /proc/loadavg 2>/dev/null)"
    echo "# go: $(go version 2>/dev/null | cut -d' ' -f3)"
    echo
    read -r seconds kib < "$WORK/time"
    echo "wall: ${seconds}s, peak RSS: $((kib / 1024)) MiB (the lamc process; workers and go build are separate)"
    echo "timings: $(sed -n 's/^LAMC_TIMINGS //p' "$WORK/stderr" | tail -1)"
    echo
    go tool pprof -top -nodecount=40 "$LAMC" "$prof" 2>/dev/null | sed -n '/^Showing\|^      flat\|^ *[0-9]/p'
}
if [ "${PROFILE_SAVE:-1}" = 0 ]; then
    report "$@"
    exit 0
fi
mkdir -p "$ROOT/benchmarks/results"
out="$ROOT/benchmarks/results/profile-$name-$mode-$(date -u +%Y%m%d-%H%M%S)-$version-$commit$dirty.txt"
report "$@" | tee "$out"
echo "results: $out" >&2
