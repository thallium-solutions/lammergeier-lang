#!/bin/sh
# Provides the bootstrap compiler (compiler/BOOTSTRAP: a released lamc) and
# prints the path of its `lamc`:
#
#   sh scripts/bootstrap.sh        -> ~/.lammergeier/bootstrap/<version>/bin/lamc
#
# It downloads the release's bootstrap archive (the Go source the compiler
# generated for itself, scripts/release-bootstrap.sh) and builds it with Go;
# nothing else is needed. LAMC_BOOTSTRAP_ARCHIVE=FILE uses a local copy of the
# archive (offline), LAMC_BOOTSTRAP_DIR overrides the directory.
set -eu

ROOT=$(CDPATH= cd "$(dirname "$0")/.." && pwd)
LINE=$(grep -v '^#' "$ROOT/compiler/BOOTSTRAP" | grep . | head -n 1)
VERSION=${LINE%% *}
URL=${LINE##* }
BASE=${LAMC_BOOTSTRAP_DIR:-$HOME/.lammergeier/bootstrap}
DEST="$BASE/lamc-$VERSION"

if [ ! -x "$DEST/bin/lamc" ]; then
    command -v go > /dev/null 2>&1 || { echo "bootstrap: Go is required (https://go.dev/dl/)" >&2; exit 1; }
    mkdir -p "$BASE"
    archive=${LAMC_BOOTSTRAP_ARCHIVE:-}
    if [ -z "$archive" ]; then
        archive="$BASE/lamc-$VERSION-go.tar.gz"
        echo "bootstrap: downloading lamc $VERSION ($URL)" >&2
        if command -v curl > /dev/null 2>&1; then
            curl -fsSL -o "$archive.part" "$URL"
        elif command -v wget > /dev/null 2>&1; then
            wget -q -O "$archive.part" "$URL"
        else
            echo "bootstrap: curl or wget is required to download $URL" >&2
            exit 1
        fi
        mv "$archive.part" "$archive"
    fi
    rm -rf "$DEST"
    tar -xzf "$archive" -C "$BASE"
    sh "$DEST/build.sh" >&2
fi
echo "$DEST/bin/lamc"
