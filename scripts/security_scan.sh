#!/bin/sh
# Go vulnerability scan (govulncheck, pinned below) of the Go that lamc
# generates:
#
# - the compiler and the language server (compiler/cmd/lamc.lam,
#   compiler/cmd/lammergeier_lsp.lam): the symbols they call;
# - a program calling the stdlib's third-party Go code (lamcrypto's bcrypt,
#   lamdb's SQLite, lamyaml): the symbols it calls;
# - a program importing every stdlib module of lib/: the versions of the Go
#   modules the stdlib pins (stdlib_go_deps), called or not (`-scan module`).
#   Reported, not fatal (the symbol scans decide), but keep the pins current:
#   bump a pin behind a fix even when the stdlib never calls the fixed code.
#
#   sh scripts/security_scan.sh           # exit 1 when something is vulnerable
#   KEEP=1 sh scripts/security_scan.sh    # keep the generated modules
#
# Network access: proxy.golang.org (the modules and govulncheck) and
# vuln.go.dev (the database). Run it
# before every release (docs/release_checklist.md); bump a vulnerable pin in
# compiler/pipeline/stdlib_go_deps.lam.
set -eu

ROOT=$(CDPATH= cd "$(dirname "$0")/.." && pwd)
LAMC="$ROOT/build/lamc"
GOVULNCHECK_VERSION=v1.11.0
[ -x "$LAMC" ] || { echo "security_scan: build the compiler first (sh scripts/build-compiler.sh)" >&2; exit 1; }

WORK=$(mktemp -d)
if [ "${KEEP:-}" = 1 ]; then
    echo "security_scan: the generated modules stay in $WORK"
else
    trap 'rm -rf "$WORK"' EXIT
fi

# Built by the active Go (a govulncheck built by an older Go cannot load newer
# code; a new Go release may need a newer govulncheck, as 1.27 did); the
# standard library findings are those of that Go: scan with the newest
# toolchain (`GOTOOLCHAIN=go1.27.5 sh ...` on an older one).
set -- go run "golang.org/x/vuln/cmd/govulncheck@$GOVULNCHECK_VERSION"

# The Go module lamc keeps for SOURCE (built from DIR) in $WORK/NAME.
generate() {
    name=$1 dir=$2 source=$3
    tmp="$WORK/tmp-$name"
    mkdir -p "$tmp"
    (cd "$dir" && TMPDIR="$tmp" "$LAMC" build "$source" --keep-go --no-cache --workers 1 -o "$tmp/out" > "$tmp/build.log" 2>&1) || {
        cat "$tmp/build.log" >&2
        echo "security_scan: building $source failed" >&2
        exit 1
    }
    rm -f "$dir/${source%.lam}.go"
    mv "$tmp"/lammergeier_* "$WORK/$name"
    rm -rf "$tmp"
}

generate lamc "$ROOT/compiler" cmd/lamc.lam
generate lsp "$ROOT/compiler" cmd/lammergeier_lsp.lam

# One public class of every stdlib module, imported.
STDLIB="$WORK/stdlib-src"
mkdir -p "$STDLIB"
for module in "$ROOT"/lib/lam*.lam; do
    cls=$(sed -n 's/^class \([A-Z][A-Za-z0-9_]*\).*/\1/p' "$module" | head -1)
    [ -n "$cls" ] && echo "from $(basename "$module" .lam) import $cls"
done > "$STDLIB/main.lam"
printf '\nfunc main() {\n    print("stdlib")\n}\n' >> "$STDLIB/main.lam"
generate stdlib "$STDLIB" main.lam

CALLS="$WORK/calls-src"
mkdir -p "$CALLS"
cat > "$CALLS/main.lam" << 'EOF_LAM'
from lamcrypto import Crypto
from lamdb import Db
from lamyaml import Yaml

func main() {
    hash: str = Crypto.bcryptHash("password").unwrapOr("")
    print(Crypto.bcryptVerify("password", hash).unwrapOr(false))
    db: Db = Db.connect("sqlite", ":memory:").unwrap()
    _ = db.exec("CREATE TABLE t (x INTEGER)")
    print(Yaml.encode(Yaml.decode("a: 1").unwrapOr(None)).unwrapOr(""))
}
EOF_LAM
generate calls "$CALLS" main.lam

status=0
for name in lamc lsp calls; do
    echo "== govulncheck: $name"
    (cd "$WORK/$name" && "$@" ./...) || status=1
done
echo "== govulncheck -scan module: the stdlib's pins (informational)"
(cd "$WORK/stdlib" && "$@" -scan module) || true
if [ "$status" -ne 0 ]; then
    echo "security_scan: vulnerabilities found (see above)" >&2
    exit 1
fi
echo "security_scan: no known vulnerabilities"
