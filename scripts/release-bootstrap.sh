#!/bin/sh
# Builds the bootstrap archive of a release: the Go source the compiler
# generates for itself (compiler/cmd/lamc.lam, compiler/cmd/lammergeier_lsp.lam)
# and its run-time files (lammergeier.lark, lib/), which build lamc with Go
# alone:
#
#   sh scripts/release-bootstrap.sh       -> build/release/lamc-<version>-go.tar.gz
#                                            and build/release/SHA256SUMS
#
# Upload it to the GitHub release of the version (`gh release upload`):
# scripts/bootstrap.sh downloads it to build lamc on a machine without one
# (compiler/BOOTSTRAP), and so can a Dockerfile:
#
#   tar -xzf lamc-<version>-go.tar.gz && sh lamc-<version>/build.sh
#   lamc-<version>/bin/lamc version
set -eu

ROOT=$(CDPATH= cd "$(dirname "$0")/.." && pwd)
LAMC="$ROOT/build/lamc"
[ -x "$LAMC" ] || { echo "release-bootstrap: build the compiler first (sh scripts/build-compiler.sh)" >&2; exit 1; }
VERSION=$("$LAMC" version)
NAME="lamc-$VERSION"
OUT="$ROOT/build/release"
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

DEST="$WORK/$NAME"
mkdir -p "$DEST/go"
cp "$ROOT/lammergeier.lark" "$ROOT/LICENSE" "$ROOT/NOTICE" "$DEST/"
cp -R "$ROOT/lib" "$DEST/lib"

# One Go module per program: the work directory `lamc --keep-go` keeps.
for program in lamc:cmd/lamc.lam lsp:cmd/lammergeier_lsp.lam; do
    name=${program%%:*}
    source=${program#*:}
    tmp="$WORK/tmp-$name"
    mkdir -p "$tmp"
    (cd "$ROOT/compiler" && TMPDIR="$tmp" "$LAMC" build "$source" --keep-go --no-cache --workers 1 -o "$tmp/out" > /dev/null)
    rm -f "$ROOT/compiler/${source%.lam}.go"
    mv "$tmp"/lammergeier_* "$DEST/go/$name"
    # The oldest Go the compiler supports, not the release machine's.
    sed -i.bak 's/^go [0-9.]*$/go 1.26/' "$DEST/go/$name/go.mod" && rm -f "$DEST/go/$name/go.mod.bak"
done

cat > "$DEST/build.sh" <<'BUILD'
#!/bin/sh
# Builds bin/lamc and bin/lammergeier-lsp with Go (1.26+).
set -eu
HERE=$(CDPATH= cd "$(dirname "$0")" && pwd)
mkdir -p "$HERE/bin"
(cd "$HERE/go/lamc" && go build -trimpath -o "$HERE/bin/lamc" .)
(cd "$HERE/go/lsp" && go build -trimpath -o "$HERE/bin/lammergeier-lsp" .)
echo "built $HERE/bin/lamc (lamc $("$HERE/bin/lamc" version))"
BUILD
chmod +x "$DEST/build.sh"

cat > "$DEST/README.md" <<README
# lamc $VERSION (bootstrap archive)

The Go source the Lammergeier compiler $VERSION generates for itself, with
its run-time files (\`lammergeier.lark\`, \`lib/\`). It builds the compiler
with Go alone:

    sh build.sh
    bin/lamc version

\`bin/lamc\` finds \`lammergeier.lark\` and \`lib/\` in this directory. The
compiler's own sources are in https://github.com/thallium-solutions/lammergeier-lang
(tag $VERSION); its \`scripts/bootstrap.sh\` uses this archive.
README

mkdir -p "$OUT"
tar -C "$WORK" -czf "$OUT/$NAME-go.tar.gz" "$NAME"
# The digest compiler/BOOTSTRAP pins when this release becomes the bootstrap.
if command -v sha256sum > /dev/null 2>&1; then
    DIGEST=$(sha256sum "$OUT/$NAME-go.tar.gz" | cut -d' ' -f1)
else
    DIGEST=$(shasum -a 256 "$OUT/$NAME-go.tar.gz" | cut -d' ' -f1)
fi
# SHA256SUMS, uploaded with the archive (`sha256sum -c SHA256SUMS`); signed
# with minisign when MINISIGN_SECRET_KEY names the maintainer's secret key
# (SHA256SUMS.minisig, checked against the public key of docs/installation.md).
printf '%s  %s\n' "$DIGEST" "$NAME-go.tar.gz" > "$OUT/SHA256SUMS"
if [ -n "${MINISIGN_SECRET_KEY:-}" ]; then
    minisign -S -s "$MINISIGN_SECRET_KEY" -m "$OUT/SHA256SUMS" -t "lamc $VERSION"
    echo "$OUT/SHA256SUMS.minisig"
fi
echo "$OUT/$NAME-go.tar.gz"
echo "$OUT/SHA256SUMS"
echo "sha256 $DIGEST"
