#!/bin/sh
# Golden snapshot of the compiler's output: the generated Go (`--emit-go`),
# the diagnostics and the exit status of every program of a fixed corpus,
# to check that a refactoring of the compiler changes nothing.
#
#   sh scripts/golden.sh record [DIR]     # default build/golden
#   sh scripts/golden.sh compare [DIR]    # exit 1 and list the differences
#
# The corpus: tests/tests/cases, tests/semantic/cases, tests/transpilation/
# cases, tests/syntax/cases, lib/, the test programs of the official
# packages (../lam-*/tests) and the programs of Luxyt and
# managed-file-transfer when their checkouts are next to this one
# (LAM_GOLDEN_CODE overrides the directory holding them). The compiler's own
# sources are not part of it: renaming the compiler's modules renames the
# Go identifiers of its own output; `sh scripts/build-compiler.sh` and the
# self-build fixed point cover them. LAMC_BIN overrides the compiler.
set -eu

ROOT=$(CDPATH= cd "$(dirname "$0")/.." && pwd)
MODE=${1:-}
DIR=${2:-$ROOT/build/golden}
LAMC=${LAMC_BIN:-$ROOT/lamc}
CODE=${LAM_GOLDEN_CODE:-$(CDPATH= cd "$ROOT/../.." && pwd)}
case "$MODE" in
    record|compare) ;;
    *) echo "usage: sh scripts/golden.sh record|compare [DIR]" >&2; exit 2 ;;
esac

LIST=$(mktemp)
OUT=$(mktemp -d)
CACHE=$(mktemp -d)
trap 'rm -rf "$LIST" "$OUT" "$CACHE"' EXIT

{
    find "$ROOT/tests/tests/cases" "$ROOT/tests/semantic/cases" "$ROOT/tests/transpilation/cases" \
        "$ROOT/tests/syntax/cases" "$ROOT/lib" -name '*.lam' -type f
    for pkg in "$ROOT"/../lam-*/tests; do
        [ -d "$pkg" ] && find "$pkg" -name '*.lam' -type f
    done
    [ -d "$CODE/luxyt/server/cmd" ] && find "$CODE/luxyt/server/cmd" -name '*.lam' -type f
    [ -f "$CODE/managed-file-transfer/main.lam" ] && echo "$CODE/managed-file-transfer/main.lam"
    [ -d "$CODE/managed-file-transfer/tests" ] && find "$CODE/managed-file-transfer/tests" -name '*.lam' -type f
} | sort > "$LIST"

# One output file per program (its path with / as %), from its directory.
export LAMC OUT LAMC_CACHE_DIR="$CACHE" LAMC_WORKERS=1
xargs -P "${GOLDEN_JOBS:-16}" -I{} sh -c '
    file="$1"
    name=$(printf "%s" "$file" | sed "s|/|%|g")
    cd "$(dirname "$file")"
    status=0
    "$LAMC" "$file" --emit-go > "$OUT/$name" 2>&1 || status=$?
    echo "exit $status" >> "$OUT/$name"
' _ {} < "$LIST"

if [ "$MODE" = record ]; then
    rm -rf "$DIR"
    mkdir -p "$(dirname "$DIR")"
    cp -R "$OUT" "$DIR"
    echo "recorded $(wc -l < "$LIST" | tr -d ' ') programs in $DIR"
    exit 0
fi
if diff -rq "$DIR" "$OUT" > "$CACHE/diff.txt"; then
    echo "identical: $(wc -l < "$LIST" | tr -d ' ') programs"
    exit 0
fi
sed "s|$OUT|<now>|; s|$DIR|<golden>|" "$CACHE/diff.txt" | head -50
echo "$(wc -l < "$CACHE/diff.txt" | tr -d ' ') program(s) differ"
exit 1
