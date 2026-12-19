#!/bin/sh
# Builds the Lammergeier compiler (compiler/, written in Lammergeier) into
# build/lamc, and its language server into build/lammergeier-lsp.
#
#   sh scripts/build-compiler.sh
#
# The compiler that builds it (compiler/MIGRATION.md §3): LAMC_BOOTSTRAP,
# else build/lamc (the compiler rebuilds itself), else the pinned bootstrap
# release of compiler/BOOTSTRAP, which scripts/bootstrap.sh downloads (the Go
# source it generated for itself) and builds with Go.
set -eu

ROOT=$(CDPATH= cd "$(dirname "$0")/.." && pwd)
BOOTSTRAP=${LAMC_BOOTSTRAP:-}
if [ -z "$BOOTSTRAP" ] && [ -x "$ROOT/build/lamc" ] && "$ROOT/build/lamc" version > /dev/null 2>&1; then
    # A copy: the build replaces build/lamc.
    cp "$ROOT/build/lamc" "$ROOT/build/.lamc-bootstrap"
    BOOTSTRAP="$ROOT/build/.lamc-bootstrap"
fi
if [ -z "$BOOTSTRAP" ]; then
    BOOTSTRAP=$(sh "$ROOT/scripts/bootstrap.sh")
fi

mkdir -p "$ROOT/build"
cd "$ROOT/compiler"
$BOOTSTRAP build cmd/lamc.lam -o "$ROOT/build/lamc"
$BOOTSTRAP build cmd/lammergeier_lsp.lam -o "$ROOT/build/lammergeier-lsp"
rm -f "$ROOT/build/.lamc-bootstrap"
echo "built $ROOT/build/lamc and $ROOT/build/lammergeier-lsp (lamc $("$ROOT/build/lamc" version))"
