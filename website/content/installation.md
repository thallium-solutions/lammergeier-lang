# Installing Lammergeier

> **Audience:** developers who want to put `lamc` (the compiler),
> `lammergeier-lsp` (the language server), and the editor
> extension on their machine. For installing third-party
> **libraries** (`lamc install lamwebp`), see
> [`docs/package_manager.md`](#/docs/package_manager).

This is the canonical reference for the toolchain installer
shipped at the repo root as `install.sh`. Everything here is
implemented today and exercised by CI on every change.

---

## 1. TL;DR

```bash
git clone https://github.com/thallium-solutions/lammergeier-lang.git
cd lammergeier-lang
./install.sh                            # auto: system-wide if writable, else ~/.local/bin
lamc --help                             # verify
```

Add the editor extension at the same time:

```bash
./install.sh --with-editor all          # VS Code, Cursor, Windsurf, Devin — whichever it can detect
```

Three things land on disk:

1. The native compiler and language server, built into the checkout's
   `build/` directory (`build/lamc`, `build/lammergeier-lsp`) by
   `sh scripts/build-compiler.sh`. The compiler is written in Lammergeier
   (`compiler/`); see §3.4, "Building the compiler".
2. A `lamc` symlink on `PATH` pointing at the in-repo launcher (`lamc`,
   which runs `build/lamc`).
3. A `lammergeier-lsp` symlink on `PATH` pointing at the LSP launcher
   (`bin/lammergeier-lsp`, which runs `build/lammergeier-lsp`).

The compiler keeps reading `lib/` and `lammergeier.lark` straight out of
the checkout. **Upgrade by `git pull` and `sh scripts/build-compiler.sh`**
— there is no re-install step.

---

## 2. Prerequisites

| Tool | Minimum | Why |
|------|---------|-----|
| **Go** | 1.27 | The transpiler emits Go source and shells out to `go build`, and the compiler itself is built with Go. Generated code uses range-over-func loops and `iter.Pull` (generators, Go 1.23) and `runtime.AddCleanup` (generators, async task failures, Go 1.24); the stdlib's `golang.org/x/crypto` (with every published fix) needs 1.26, and lamc is built and tested with 1.27 (whose `encoding/json` is the v2 engine). Use a Go release that still receives security fixes (the two newest): the standard library of the Go that builds a program is part of it. |
| **curl** or **wget** | any | **Only to bootstrap** the compiler from scratch: when no `lamc` binary can build it (no `build/lamc`, no `LAMC_BOOTSTRAP`), the first build downloads the pinned bootstrap release (§3.4). Not needed with a local copy of the archive (`LAMC_BOOTSTRAP_ARCHIVE`), nor to use `lamc`. |

Building and using `lamc` needs Go only: the compiler is a native
binary, with no Python and no `lark`, and the bootstrap release is Go
source. Network access is needed once, for the first build from
scratch. The installer stops with an error when Go is missing (it
builds the compiler with it); the check runs in dry-run mode too.

---

## 3. The `install.sh` flags

Run `./install.sh --help` for the inline cheatsheet. The full
matrix:

### 3.1 Choosing where the symlinks land

| Flag | Behaviour |
|------|-----------|
| *(none)* | **Auto.** Tries `/usr/local/bin` if it's writable, otherwise drops to `$HOME/.local/bin`. |
| `--user` | Force `$HOME/.local/bin`. Never elevates with sudo. |
| `--system` | Force `/usr/local/bin`. May prompt for sudo. |
| `--prefix DIR` | Symlinks land in `DIR/bin`. Useful for Homebrew-style staging or NixOS-on-the-side checkouts. `DIR` need not exist: missing directories are created without sudo when their nearest existing parent is writable. |

If the chosen directory isn't on your `PATH`, the installer
prints the exact line you need to append to `~/.bashrc` /
`~/.zshrc` and exits zero — the symlinks are still placed, you
just need to source them.

### 3.2 Editor extension

| Flag | Behaviour |
|------|-----------|
| *(none)* | Skip the editor extension. |
| `--with-editor` | Install into every detected editor (`vscode`, `cursor`, `windsurf`, `devin`). |
| `--with-editor vscode` | Only the VS Code extensions directory. |
| `--with-editor cursor` | Only Cursor. |
| `--with-editor windsurf` | Only Windsurf. |
| `--with-editor devin` | Only Devin. |
| `--no-editor` | Belt-and-braces: never install the extension, even if a future default flips on. |

Under the hood this delegates to `vs-code-extension/install.sh`,
which symlinks the extension into the right per-editor
directory. Re-running the toolchain installer is idempotent.

### 3.3 Other

| Flag | Behaviour |
|------|-----------|
| `--no-build` | Keep the compiler already in `build/` instead of rebuilding it (fails when `build/lamc` does not exist). |
| `--no-pip` | Accepted for compatibility and ignored: the compiler needs no Python packages. |
| `-n` / `--dry-run` | Print every action that would run; touch nothing. Pair with `--with-editor` to preview the editor wiring before you commit. |
| `-h` / `--help` | Print the inline help (the comment block at the top of the script) and exit. |

### 3.4 Building the compiler

The compiler is a Lam project in `compiler/` (entry points
`compiler/cmd/lamc.lam` and `compiler/cmd/lammergeier_lsp.lam`).
`install.sh` builds it, and so does this command after a `git pull` or a
change to `compiler/`:

```bash
sh scripts/build-compiler.sh            # → build/lamc, build/lammergeier-lsp
```

Building it needs a Lammergeier compiler. The script takes the first
available one:

1. `LAMC_BOOTSTRAP`, when set: the command of a `lamc` to build with (for
   example a released binary, or the `lamc` of another checkout).
2. The existing `build/lamc`: the compiler rebuilds itself.
3. The pinned bootstrap compiler (`compiler/BOOTSTRAP`: a version, the
   URL of its archive and the archive's SHA-256), built by
   `scripts/bootstrap.sh`. Every release
   publishes, as a GitHub release asset, `lamc-<version>-go.tar.gz`: the
   Go source the compiler generated for itself (`go/lamc` and `go/lsp`,
   one Go module each), with `lammergeier.lark`, `lib/` and a `build.sh`.
   The script downloads it (curl or wget) to
   `~/.lammergeier/bootstrap/lamc-<version>-go.tar.gz`, checks its SHA-256
   against the pin (a mismatch stops the build), extracts it to
   `~/.lammergeier/bootstrap/lamc-<version>/` and builds
   `bin/lamc` there with Go (about 30 s), once; later runs reuse it.
   `LAMC_BOOTSTRAP_DIR` overrides `~/.lammergeier/bootstrap`, and
   `LAMC_BOOTSTRAP_ARCHIVE=FILE` builds from a local copy of the archive
   (offline). It needs Go and, unless offline, network access: no Python,
   no `lark`, no git history (a shallow clone or a source tarball works).

To get the bootstrap compiler alone (it prints the path of its `lamc`):

```bash
sh scripts/bootstrap.sh                 # → ~/.lammergeier/bootstrap/lamc-<version>/bin/lamc
LAMC_BOOTSTRAP_ARCHIVE=/path/to/lamc-5.0.0-go.tar.gz sh scripts/bootstrap.sh   # offline
```

The pin is raised when the compiler's sources start using a newer
release's features.

---

## 4. What `lamc` actually does

After install, `lamc` is the single entry point for everything:

| Verb | Purpose |
|------|---------|
| `lamc <file.lam>` | Compile a Lam program to a native binary. Output path defaults to the source path minus `.lam` (so `lamc src/foo.lam` writes `src/foo`). |
| `lamc <file.lam> --run [-- ARGS]` | Compile and immediately execute, passing `ARGS` to the program. |
| `lamc dev <file.lam> [-- ARGS]` | Build and run, then rebuild and restart on changes; see [`docs/package_manager.md`](#/docs/package_manager?h=24-development-loop-lamc-dev). |
| `lamc <file.lam> --emit-go` | Print the generated Go source and stop before `go build`. |
| `lamc <file.lam> --emit-ast` | Print the parse tree (from the Lark port) and stop before transpilation. |
| `lamc version` / `lamc --version` | Print the compiler version used by `compatibility.lamc` manifest ranges. |
| `lamc cache info` / `prune [--max-size SIZE]` / `clear` | Show the compiler cache's size per kind of entry, trim it to a size (least recently used entries first), or delete it. |
| `lamc doctor` / `lamc --doctor` | Report the compiler, Go, the bootstrap compiler, project and manifest, stdlib, caches, language server, PATH, Go environment, and editor-extension diagnostics. Supports `--json` and `--strict`. |
| `lamc init` | Scaffold a fresh project (manifest + entry-point + `.gitignore`). |
| `lamc install <spec>` | Install a third-party library — see [`docs/package_manager.md`](#/docs/package_manager). |
| `lamc uninstall <name>` | Remove an installed library + its lockfile pin. |
| `lamc tidy [--check]` | Sync `lamlib.toml` `[dependencies]` with the project's actual imports + refresh the lockfile. |
| `lamc verify` | Re-hash every installed extlib against `lamlib.lock.toml` (supply-chain integrity). |
| `lamc list` / `tree` / `why <name>` | Lockfile introspection — flat list, indented tree, single-pin chain. |
| `lamc publish [<dir>]` | Pack a library tree and POST it to a registry. |
| `lamc lib run <script>` | Run a command declared in the nearest `lamlib.toml` `[scripts]` table. |
| `lamc migrate make / up / down / status` | Knex-style SQL migrations. |
| `lamc fmt <file-or-dir>` | Parser-validated formatter. Directories are walked recursively for `.lam` files; use `--check` for CI and `--stdout` for one file. |

Run `lamc --help` for the full surface; every verb has its own
`--help` page.

Use `lamc version` when you need the concrete compiler version for a
library's `compatibility.lamc` range. Use `lamc doctor` after installation
or after moving a checkout to confirm what `lamc` sees:

| Entry | Reports |
|-------|---------|
| `lamc` | The compiler version, `native`, and the path of the running binary. |
| `go` | The Go toolchain (1.27+ required). |
| `bootstrap` | The compiler that would rebuild `lamc` from source: `LAMC_BOOTSTRAP`, else the `lamc` on `PATH` — a native binary, or the Python release with its interpreter and `lark`. Information only, never a `--strict` failure. |
| `project root` / `manifest` | The project around the current directory and its `lamlib.toml`. |
| `compiler root` | Where the compiler finds `lammergeier.lark` and `lib/` (`LAMC_ROOT` overrides it). |
| `stdlib path` | The stdlib directory. |
| `cache …` | The compiler cache (library, parser and package entries) and its size cap. |
| `lammergeier-lsp` | The language server launcher. |
| `path entries` / `go env` | `PATH` and the Go environment (`GOMODCACHE`, `GOCACHE`, `GOPATH`, `GOOS`, `GOARCH`). |
| `extension …` | The editor extension installed in VS Code, Cursor, Windsurf and Devin. |

Use `lamc doctor --json` for scripted inspection and `lamc doctor
--strict` when CI should fail on missing required pieces (Go, the language
server, the stdlib, the compiler's files).

### 4.1 Compile-time flags worth knowing

| Flag | Behaviour |
|------|-----------|
| `-o PATH` | Override the output binary path. |
| `--go-ldflags FLAGS` | Forward `FLAGS` straight to `go build` (`-X main.version=...` etc.). |
| `--go-pgo PROFILE` | Profile-guided optimisation: build with a CPU profile of the program (`go build -pgo`; recipe in [`TRANSPILATION.md`](#/docs/transpilation?h=profile-guided-optimisation)). |
| `--extlibs DIR` | Add an extra search root for third-party libraries (repeatable; first wins). |
| `--workers N` | Build worker processes for a large build: the checks of the imported modules and the library transpiles not yet in the compiler cache are shared among `N` `lamc` processes (default: `LAMC_WORKERS`, else the CPUs the process may use (a container's CPU quota included), at most 8, and no more than its free memory allows (1.5 GiB a worker beyond 3 GiB kept for the compiler and `go build`); `1` keeps everything in the `lamc` process). The generated Go, warnings and errors are the same for every `N`. |
| `--timings` | Print one `LAMC_TIMINGS {...}` JSON line with the milliseconds of every compile phase. |
| `--no-cache` / `--clear-cache` | Build without the compiler cache (every module parsed, checked and transpiled again) / delete it. |
| `LAMC_CACHE_DIR=/path` | Override the on-disk compiler cache (defaults to `~/.cache/lammergeier/libs`): parser tables, module metadata, transpiled libraries, clean checks and the Go work directories. |
| `LAMC_WORKERS=N` | Default for `--workers`. |
| `LAMC_CACHE_MAX_SIZE=SIZE` | Size cap of the compiler cache (`500MB`, `5GB`, `2GiB`; `0` = unlimited; default `2GB`). Builds keep it under the cap automatically, removing the entries used least recently, at most once every 10 minutes; `lamc cache prune` does it on demand. Go's own build cache (`GOCACHE`) and `lamc dev`'s cached builds are not part of it. |

The full set is in [`SYNTAX.md`](#/docs/syntax) and the `lamc --help`
output.

---

## 5. Editor support

### 5.1 The LSP server

`bin/lammergeier-lsp` is a self-contained Language Server
Protocol 3.17 implementation that speaks JSON-RPC 2.0 over
stdio. Capabilities:

- **Diagnostics** — parse and semantic errors, including undefined names and
  wrong types, publish as red squiggles on every `didChange`. Diagnostics remain
  visible in `# expect-error` fixtures by default.
- **Hover** — function and class signatures.
- **Completion** — top-level functions / classes plus method
  completion after `Foo.` for static methods.
- **Goto-definition** — jump from a usage to the declaration
  line.
- **Document symbols** — outline tree with classes nesting their
  methods.

The LSP keeps useful answers even mid-edit: when the LALR parser
rejects the current buffer, it falls back to a regex-based
symbol extractor so completion and outline still respond.

**Limits and trust model.** The server compiles the code the editor
opens, like `lamc` does: a document is checked together with the modules
it imports, so open only code you would compile. It never writes files
(formatting and rename return edits for open documents only) and reads
nothing else but the `.lam` modules of the workspace (`rootUri`) and the
standard library: a `workspace/didChangeWatchedFiles` event for a path
outside the workspace, a file that is not `.lam`, or a FIFO or device is
ignored. Non-`file:` documents (`untitled:`) are analyzed from the
editor's text only. Limits:

- **Framing**: by default a header block of at most 64 KiB, a body
  (`Content-Length`) of at most 32 MiB. A larger message answers a
  `-32600` error (null id) and its body is skipped without being stored;
  a missing or invalid `Content-Length` or a malformed header line
  answers `-32700` and the server reads the next header block. A message
  near the limit takes about 1.3 GiB of memory while it is parsed.
- **JSON-RPC**: a body that is not JSON, or nests deeper than 512 levels,
  answers `-32700`; a batch, a value that is not an object, an `id` that
  is not a string or an integer, or a request without a string `method`,
  `-32600`; parameters of the wrong type (a `textDocument` that is not an
  object, a `position` that is not two integers from 0 to 2^31-1),
  `-32602`. A notification with invalid parameters is ignored.
- **Documents**: by default a document over 2 MiB is not analyzed: one warning
  (`LAM9002`) instead of its diagnostics, and no symbols, formatting or
  semantic tokens. Analysis is synchronous (about 2.5 s per MiB, on
  every change) and has no timeout; code that nests deeper than the
  compiler's limit gets the compiler's "nests too deeply" error.
- **Lifecycle**: the end of input, also in the middle of a message, ends
  the server with status 0; `exit` without `shutdown` with status 1.

The limits are options of `lammergeier-lsp` (`lammergeier-lsp --help`),
each also read from an environment variable (the option wins); sizes take
units (`64KiB`, `4MB`, `2GiB`) and `unlimited` lifts a limit. In the editor
extension they are the settings `lammergeier.lsp.maxDocumentSize`,
`maxMessageSize`, `maxHeaderSize` and `maxJsonDepth` (or any options in
`lammergeier.lsp.args`). A value that is not a size stops the server at
startup with status 2 and the reason on stderr.

| Option | Variable | Default |
|---|---|---|
| `--max-message-size SIZE` | `LAMMERGEIER_LSP_MAX_MESSAGE_SIZE` | `32MiB` |
| `--max-header-size SIZE` | `LAMMERGEIER_LSP_MAX_HEADER_SIZE` | `64KiB` |
| `--max-json-depth N` | `LAMMERGEIER_LSP_MAX_JSON_DEPTH` | `512` |
| `--max-document-size SIZE` | `LAMMERGEIER_LSP_MAX_DOCUMENT_SIZE` | `2MiB` |

Set `LAMMERGEIER_LSP_LOG=/tmp/lam-lsp.log` (the extension's
`lammergeier.lsp.logFile`) for a verbose JSON-RPC trace: every message
read and written, cut at 4,000 characters, and handler failures,
appended to that file (created `0600`; messages hold your source
text). The server itself never writes to stderr, so the LSP framing
stays clean.

### 5.2 The VS Code / Cursor / Windsurf extension

Three editors share the same VSIX-shaped tree under
`vs-code-extension/lammergeier-lang/`. Features:

- Syntax highlighting (including embedded Go inside `go! { ... }`).
- LSP client wired to `bin/lammergeier-lsp` out of the box.
- Configurable via:
  * `lammergeier.lsp.path` — path to `bin/lammergeier-lsp`
    (PATH-resolved if relative; supports `~` and
    `${workspaceFolder}`).
  * `lammergeier.lsp.enabled` — master switch.
  * `lammergeier.lsp.logFile` — capture the JSON-RPC trace.
  * `lammergeier.lsp.suppressExpectedDiagnostics` — opt into hiding diagnostics
    matched by `# expect-error` / `# expect-warning` fixture directives.
  * `lammergeier.trace.server` — `off` / `messages` / `verbose`.
- A **Lammergeier: Restart Language Server** command after you
  upgrade the compiler.

The toolchain installer wires this up automatically with
`--with-editor`. You can also run the extension installer
directly:

```bash
./vs-code-extension/install.sh           # all detected editors
./vs-code-extension/install.sh vscode    # just VS Code
./vs-code-extension/install.sh devin     # just Devin
```

---

## 6. Upgrading

`install.sh` symlinks instead of copying. The launchers run the
binaries of the checkout's `build/` directory, and the compiler reads
`lib/` and `lammergeier.lark` out of the checkout on every invocation,
so:

```bash
cd /path/to/lammergeier-lang
git pull
sh scripts/build-compiler.sh            # the existing build/lamc rebuilds itself
# That's it. No re-install needed.
```

If you re-run `./install.sh` it will replace existing symlinks
with fresh ones (idempotent) — the only reason to do that is
when you change `--user` ↔ `--system` or move the checkout.

---

## 7. Uninstalling

Symlink-based, so removing the toolchain is two `rm` calls (the built
compiler lives in the checkout's `build/` directory and goes with it):

```bash
# 1. Drop the launchers.
rm "$(command -v lamc)"
rm "$(command -v lammergeier-lsp)"

# 2. (Optional) drop the user-global extlibs cache and the downloaded
#    bootstrap compiler.
rm -rf ~/.lammergeier

# 3. (Optional) drop the compiler cache.
rm -rf ~/.cache/lammergeier
```

If you used `--with-editor`, the extension lives under each
editor's per-user extensions directory:

| Editor | Path |
|--------|------|
| VS Code | `~/.vscode/extensions/lammergeier-lang/` |
| Cursor | `~/.cursor/extensions/lammergeier-lang/` |
| Windsurf | `~/.windsurf/extensions/lammergeier-lang/` |
| Devin | `~/.devin/extensions/lammergeier-lang/` |

`rm -rf` whichever ones you'd like to remove.

---

## 8. Common situations

### 8.1 "I don't have root"

```bash
./install.sh --user                     # symlinks into ~/.local/bin
```

The compiler is built inside the checkout, so no step needs root.

### 8.2 "I'm packaging Lammergeier for Homebrew / Nix / Debian"

```bash
LAMC_BOOTSTRAP=/path/to/released/lamc ./install.sh --prefix /opt/lammergeier --no-editor
```

The package recipe needs Go at build time and a compiler to build
`compiler/` with (`LAMC_BOOTSTRAP`: a previously packaged `lamc`, else
the bootstrap release of §3.4; a sandboxed build without network access
fetches `lamc-<version>-go.tar.gz` as a source and sets
`LAMC_BOOTSTRAP_ARCHIVE` to it); the installed toolchain needs Go only. The editor extension
goes through whatever channel makes sense for that ecosystem. `--prefix`
makes the installer 100 % path-relocatable.

### 8.3 Docker and CI

A Docker or CI image needs Go (1.27+) and nothing else: no Python, no
`lark`. The simplest recipe needs no checkout of this repository: the
release archive of §3.4 builds `lamc` and `lammergeier-lsp` with Go
alone (about 30 s), and its `bin/lamc` finds `lammergeier.lark` and
`lib/` next to it:

```dockerfile
ARG LAMMERGEIER_VERSION=5.2.0
ARG LAMMERGEIER_SHA256=e1bf63ddf63f3a871530bc03afe560a329f4c54c17632368760d7bf73e5189c7
ADD --checksum=sha256:${LAMMERGEIER_SHA256} https://github.com/thallium-solutions/lammergeier-lang/releases/download/${LAMMERGEIER_VERSION}/lamc-${LAMMERGEIER_VERSION}-go.tar.gz /tmp/
RUN tar -xzf /tmp/lamc-${LAMMERGEIER_VERSION}-go.tar.gz -C /opt \
    && sh /opt/lamc-${LAMMERGEIER_VERSION}/build.sh \
    && ln -s /opt/lamc-${LAMMERGEIER_VERSION}/bin/lamc /usr/local/bin/lamc \
    && rm /tmp/lamc-${LAMMERGEIER_VERSION}-go.tar.gz
```

The digest is the archive's SHA-256, the one `compiler/BOOTSTRAP` pins for
the same release: raise it with the version. `ADD --checksum` needs
BuildKit (Dockerfile syntax 1.6+); elsewhere download the archive and
check it with `echo "<digest>  lamc-<version>-go.tar.gz" | sha256sum -c -`
before extracting it.

Verifying a release: every release since 5.0.0 carries a `SHA256SUMS`
asset listing the archive's digest:

```bash
curl -fLO https://github.com/thallium-solutions/lammergeier-lang/releases/download/5.2.0/lamc-5.2.0-go.tar.gz
curl -fLO https://github.com/thallium-solutions/lammergeier-lang/releases/download/5.2.0/SHA256SUMS
sha256sum -c SHA256SUMS
```

The same digest is pinned in this repository (`compiler/BOOTSTRAP` for the
bootstrap release), so a tampered release asset fails one of the two checks.

From a checkout of a release tag (tags are plain versions, `5.2.0`),
`scripts/build-compiler.sh` downloads the bootstrap release and builds
the compiler of the checkout, or `./install.sh` does it and links the
launchers:

```bash
git clone --depth 1 --branch 5.2.0 https://github.com/thallium-solutions/lammergeier-lang.git
cd lammergeier-lang
sh scripts/build-compiler.sh            # → build/lamc (or: ./install.sh --system --no-editor)
build/lamc version
```

With a released `lamc` binary at hand, `LAMC_BOOTSTRAP=/path/to/lamc`
skips the download. Building the compiler from source is the longest
step of the install; `lamc` itself then needs only Go.

Memory: the release archive's `build.sh` (`go build` alone) peaks at
about 3.5 GiB. Building the compiler from a checkout (`install.sh`,
`scripts/build-compiler.sh`) peaks at about 6 GiB with one or two build
workers (`lamc` keeps about 2.5 GiB while `go build` compiles the
compiler's package with about 3 GiB more) and needs more with more
workers. The default of `--workers` / `LAMC_WORKERS` (§4.1) follows the
container's limits: its CPU quota, and its free memory (1.5 GiB a worker
beyond 3 GiB kept for the compiler and `go build`): a 6 GiB container builds
with one worker. Give the build 6 GiB at least, 8 GiB to build in parallel.

### 8.4 "The shell can't find `lamc` after install"

The installer prints the exact line you need to add to your
shell rc when the chosen prefix isn't on `PATH`. Re-run it with
`-n` to see the line again without re-doing the install:

```bash
./install.sh -n
```

### 8.5 "`build/lamc is missing`"

The `lamc` launcher runs the native compiler in the checkout's `build/`
directory and reports when it is not there (a fresh clone, or `build/`
was deleted). Build it:

```bash
sh scripts/build-compiler.sh
```

With no `lamc` binary at hand, the script falls back to the pinned
bootstrap release (§3.4), which it downloads and builds with Go for that
first build only. If the build fails with:

- `bootstrap: Go is required`: install Go 1.27+ (https://go.dev/dl/)
  and make sure `go` is on `PATH`.
- `bootstrap: curl or wget is required to download URL`: install one of
  them, or download the archive at `URL` elsewhere and build offline with
  `LAMC_BOOTSTRAP_ARCHIVE=/path/to/lamc-<version>-go.tar.gz sh
  scripts/build-compiler.sh`.
- a `curl: (…)` error after `bootstrap: downloading lamc <version>
  (URL)` (no network, a proxy, a 404): check the network access to
  github.com, or build offline from a copy of the archive as above. The
  partial download is left as `~/.lammergeier/bootstrap/lamc-<version>-go.tar.gz.part`
  and replaced by the next attempt.
- `bootstrap: <archive> has SHA-256 …, compiler/BOOTSTRAP pins …: not
  using it`: the downloaded (or `LAMC_BOOTSTRAP_ARCHIVE`) file is not the
  pinned release archive (a corrupted or tampered download, or a wrong
  file); a downloaded copy is deleted, run the build again.
- a `go build` error from the archive's `build.sh`: the Go toolchain is
  older than the archive needs (`go version`: 1.24 for 5.0.0, 1.26 for
  5.1.x, 1.27 since 5.2.0).

Pointing `LAMC_BOOTSTRAP` at a `lamc` binary avoids the bootstrap
altogether.

### 8.6 "I broke the compiler while changing it"

`sh scripts/build-compiler.sh` builds with `build/lamc` itself when it
runs (`build/lamc version` succeeds; otherwise it falls back to the
bootstrap compiler). A `build/lamc` that runs but miscompiles cannot be
trusted to rebuild the fixed sources: build with another compiler
instead, `LAMC_BOOTSTRAP=/path/to/a/working/lamc sh
scripts/build-compiler.sh` (an installed release, or the bootstrap:
`LAMC_BOOTSTRAP=$(sh scripts/bootstrap.sh) sh scripts/build-compiler.sh`).

---

## 9. Verifying the install

```bash
# 1. Compiler responds.
lamc --help | head -1

# 2. LSP launches and exits cleanly with empty stdin.
echo '' | lammergeier-lsp >/dev/null

# 3. End-to-end round-trip.
cat > /tmp/hello.lam <<'LAM'
func main() {
    print("hello, lammergeier")
}
LAM
lamc /tmp/hello.lam --run
# → hello, lammergeier
```

If all three succeed, the toolchain is healthy.

---

## 10. Where to next

- **First Lam program**: [`SYNTAX.md`](#/docs/syntax) — the complete
  language surface in one file.
- **Standard library**: [`stdlib.md`](#/docs/stdlib) — every `lam*`
  module, every class, every method.
- **Adding third-party deps**: [`package_manager.md`](#/docs/package_manager) —
  `lamc install`, the lockfile, conflict detection, transitive
  resolution, the SemVer / API-diff gate.
- **Authoring a third-party library**:
  [`third_party_libraries.md`](#/docs/third_party) — the
  on-disk shape, `lamlib.toml` manifest, scoped names, the
  registry protocol.
