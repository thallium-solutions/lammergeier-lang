<p align="center">
  <img src="assets/images/logo.png" alt="Lammergeier Lang" width="240">
</p>

<h1 align="center">Lammergeier Lang</h1>

<p align="center">
  <em>A typed, Python-flavoured programming language that compiles to Go.</em>
</p>

<p align="center">
  <a href="#/docs/syntax">Syntax</a> ·
  <a href="#/docs/stdlib">Stdlib</a> ·
  <a href="#/docs/libraries">Libraries</a> ·
  <a href="#/docs/installation">Install</a> ·
  <a href="#/docs/package_manager">Package manager</a> ·
  <a href="#/docs/transpilation">Transpilation</a> ·
  <a href="#/docs/safety">Safety</a> ·
  <a href="#/docs/contributing">Contributing</a>
</p>

---

## Why Lammergeier

Lammergeier aims for the readability of Python with the performance and
tooling of Go. You write `.lam` source files using type annotations,
classes, comprehensions, pattern matching, generators, async/await,
f-strings, and more; the compiler turns them into idiomatic Go code and
then hands that Go off to `go build`.

```lammergeier
from lammath import Math

class Circle {
    func init(self, radius: float) {
        self.radius: float = radius
    }

    func area(self) -> float {
        return Math.pi() * self.radius * self.radius
    }
}

func main() {
    shapes: list[Circle] = [Circle(1.0), Circle(2.5), Circle(5.0)]
    for c in shapes {
        print(f"area: {c.area()}")
    }
}
```

```
$ ./lamc circle.lam --run
area: 3.141592653589793
area: 19.634954084936208
area: 78.53981633974483
```

## Features at a glance

- **Typed & inferred** — mandatory type annotations for fields and
  parameters, inference for locals.
- **OOP done right** — classes, constructors, `self`, inheritance, static
  and private members, interfaces, operator overloading, and overload dispatch
  by parameter or contextual return type.
- **Python-style niceties** — f-strings, list/dict/set comprehensions,
  tuple-target unpacking, `for … else` / `while … else`, `match`/`case`,
  generators with `yield`, nested helpers with validated `nonlocal` writes,
  and generic functions.
- **Pre-emission safety** — branch-sensitive definite assignment, call-shape
  and type checks, `Result[T]` propagation checks, operator
  validation, and Go-name collision diagnostics run before Go generation, on
  every module of the program (project modules, installed packages and the
  stdlib), so mistakes in an imported module are reported at its own line.
  A program the checker accepts builds; run-time faults become Lam
  exceptions ([`docs/SAFETY.md`](#/docs/safety)).
- **Strict mode and lint checks** — `lamc --strict` (or `[build] strict =
  true`) turns warnings into errors for CI: unused values, self-comparisons,
  repeated `elif` conditions, unawaited tasks, async writes to shared
  collections, and security warnings for SQL or commands built from values
  and dynamic URLs, scripts and styles in markup (with the `Html.safeUrl` /
  `jsValue` / `safeCss` sanitizers).
- **Text as characters** — `str` indexes, slices and measures Unicode
  characters like Python; `bytes` keeps byte semantics (`len(bytes(s))` is
  the byte size).
- **Native JSON** — `json` recursively enforces real JSON values and string
  object keys, supports JavaScript-style property/index access, converts classes
  through `json(value)` / `__json__()`, converts cleanly to/from dict/list, and
  flows directly through HTTP, Redis, and SQL JSON/JSONB parameters.
- **Native HTML and XML** — `html` and `xml` values are written as markup
  between `<>` and `</>` with `${expr}` slots, escaped by context, composed
  with `+` and components (`__html__` / `__xml__`), queried and edited with
  CSS selectors, and returned directly from `@lam/vulture` handlers.
- **Your module casing** — library, package, and `.lam` module names preserve
  snake_case, camelCase, PascalCase, or SCREAMING_SNAKE_CASE; imports use the
  exact spelling selected by the author.
- **Go-powered runtime** — compiles to portable native binaries via the
  Go toolchain; no VM, no GC surprises.
- **Raw Go escape hatch** — drop into plain Go with `go! { ... }` or
  `go!(expr)` when you need stdlib access the language does not wrap.
- **OOP standard library** — static classes like `Math`, `Strings`, `Json`,
  `Path`, `Random`, `Http`, `Db`, `Crypto`, `Compress`, `Net`, and more. Fallible
  primary methods use unsuffixed typed `Result[T]` contracts; overloaded
  `Env.get`, `Cli.getFlag`, and DataFrame APIs replace type-suffixed names,
  while `Conv` owns parsing and `Fmt` owns presentation.
- **Official external libraries** — independently versioned scoped packages for
  JWT, Protobuf, Redis, Memcached, S3, SFTP, SSH, and the Vulture HTTP server
  with its standard, tus, and WebSocket plugins, plus Stripe, OpenTelemetry,
  key rings, TOTP and PostgreSQL jobs. They target `lamc` 5.0. Browse the
  [Libraries catalog](#/docs/libraries) and install them with `lamc install`.
- **Numerics & web stack** — `Array` / `Matrix` backed by **gonum**
  (BLAS-accelerated matmul, LU solve, inverse, det, trace, SVD-flavoured
  helpers), pandas-style `DataFrame` / `Series` / `DataFrameGroups`
  backed by **go-gota** (native JSON I/O, generic typed columns,
  `selectCols` / `filter*` / `innerJoin` / `groupBy` / `aggregate`, full
  Series statistics), generic `Stats` and numeric `Array` inputs, generic
  natural/comparator `Sort` algorithms and sorted generators, a Fastify-style
  `Server`, a lazy `Iter` suite, canonical `lamdatastructures` collections with
  compatibility imports, and RFC 4122 v4/v7 `Uuid` generation.
- **Editor support** — built-in **LSP server** (`bin/lammergeier-lsp`)
  with live red diagnostics for syntax, missing names, wrong types, captures,
  `nonlocal`, and `LAMMERGEIER.*`, plus hover, signature help, completion,
  references, rename, goto-definition, formatting, and document/workspace
  symbols through the VS Code / Cursor / Windsurf extension.
- **Batteries for real scripts** — Base16/Base32/Base64 codecs, streaming CSV
  and file generators, timezone-aware `DateTime` (zone database compiled in)
  plus unit-safe `Time`, nested SQL predicate groups and typed row values
  (`Row.int` / `Row.time` / `Row.strList`), native `bytes`, cancellable process
  commands, signal-driven shutdown (`Context.onSignals`), TCP/TLS/UDP
  networking, variadic paths, native-JSON HTTP with multipart uploads, typed
  JSON member reads, query-string builders, an allowlist HTML sanitizer
  (`Html.sanitize`), SQLSTATE-based constraint checks, crypto with PBKDF2 and
  bcrypt passwords, a CLI flag parser, and testing.

See [`docs/SYNTAX.md`](#/docs/syntax) for the complete language reference,
[`docs/SAFETY.md`](#/docs/safety) for what the compiler guarantees about the programs it
accepts (run-time faults as Lam exceptions, the limits), and
[`docs/TRANSPILATION.md`](#/docs/transpilation) for the authoritative Lam → Go
mapping used by the compiler.

## Requirements

- **Go 1.26+**: the only requirement to build the compiler and to build and
  run Lam programs. The compiler is written in Lammergeier and builds into a
  native binary (`build/lamc`); it needs no Python and no `lark`.
- **Network access, only for the first build from scratch** (a fresh
  checkout and no `lamc` binary at hand): `scripts/bootstrap.sh` downloads
  the pinned bootstrap release (`compiler/BOOTSTRAP`), the Go source a
  released `lamc` generated for itself (`lamc-<version>-go.tar.gz`, a
  GitHub release asset), and builds it with Go (about 30 s); every later
  build uses the native compiler. `LAMC_BOOTSTRAP_ARCHIVE=FILE` builds from
  a local copy of the archive (offline).

## Quick start

```bash
git clone https://github.com/thallium-solutions/lammergeier-lang.git
cd lammergeier-lang

# One-shot install: builds the compiler (the first time from the downloaded
# bootstrap release, with Go), links lamc + LSP + (optionally) the editor extension.
./install.sh                            # auto: system-wide if writable, else ~/.local/bin
./install.sh --with-editor all          # also wire up VS Code / Cursor / Windsurf / Devin

lamc tests/tests/cases/rosetta/test_hello_world.lam --run

# Check local toolchain health:
lamc doctor

# Print the compiler version:
lamc version

# Emit the generated Go for inspection:
lamc tests/tests/cases/rosetta/test_hello_world.lam --emit-go

# Produce a binary at a custom path:
lamc tests/tests/cases/rosetta/test_hello_world.lam -o hello
./hello
```

`install.sh` builds the compiler (`sh scripts/build-compiler.sh`:
`build/lamc` and `build/lammergeier-lsp`) and symlinks the `lamc` and
`bin/lammergeier-lsp` launchers, which run those binaries. The compiler
keeps reading `lib/` and `lammergeier.lark` out of the checkout — after a
`git pull`, rebuild it with `sh scripts/build-compiler.sh` (no
re-install needed). Pass `--user`, `--system`, `--prefix DIR`, or
`--dry-run` to control where the symlinks land, and `--no-build` to keep
the compiler already in `build/`.

Without a checkout (Docker, CI), the release archive
`lamc-<version>-go.tar.gz` builds `lamc` with Go alone:
`tar -xzf lamc-5.1.0-go.tar.gz && sh lamc-5.1.0/build.sh` gives
`lamc-5.1.0/bin/lamc` (recipes in [`docs/installation.md`](#/docs/installation),
"Docker and CI").

**Full installer reference** (every flag, editor extension wiring,
verifying the install, uninstalling): [`docs/installation.md`](#/docs/installation).

### Compile-time flags worth knowing

| Flag                 | Description                                                  |
|----------------------|--------------------------------------------------------------|
| `--run`              | Compile and immediately execute the program; arguments after `--` are passed to it (`lamc app.lam --run -- serve`). |
| `-o PATH`            | Output path for the compiled binary. Defaults to the source file's path minus `.lam`, so `lamc src/foo.lam` writes `src/foo` (no CWD pollution). |
| `--emit-go`          | Print the generated Go source and exit.                      |
| `--emit-ast`         | Print the parsed Lark AST and exit.                          |
| `--go-ldflags FLAGS` | Forward `FLAGS` to `go build`.                               |
| `--strict`           | Treat the warnings of the program and its project modules as errors (also `LAMC_STRICT=1` or `[build] strict = true` in `lamlib.toml`). |
| `--go-pgo PROFILE`   | Build with Go's profile-guided optimisation from a CPU profile of the program. |
| `--go-race`          | Build with Go's race detector.                               |

Useful subcommands:

- **`lamc version` / `lamc --version`:** print the compiler version used
  by `compatibility.lamc` manifest ranges.
- **`lamc doctor` / `lamc --doctor`:** report the compiler (native binary
  and path), Go, the bootstrap compiler (information only), project and
  manifest, stdlib, caches, language server, PATH, Go environment, and
  editor-extension diagnostics. Use `--json` for scripts and `--strict` for
  CI-style failure on missing required pieces.
- **`lamc fmt`:** format a `.lam` file or every `.lam` file under a
  directory with the same parser-validated formatter used by the editor
  integration.
- **`lamc dev <file.lam>`:** build and run a program, then rebuild and
  restart it when its sources change (the nodemon workflow); a failed
  build keeps the previous one running. `--watch PATH` and `--ext json,sql`
  restart on other files without rebuilding; an unchanged program starts
  its cached last good build without building (`--rebuild` to build).
- **`lamc lib run <script> [-- ARGS]`:** run a command declared in the
  nearest `lamlib.toml` `[scripts]` table, with extra arguments.

### Package manager

```bash
lamc install                             # read lamlib.toml, install everything
lamc install lamwebp@1.2.0              # add to ./extlibs + lamlib.toml + lockfile
lamc install ./local-checkout           # local path (great for in-dev libs)
lamc install --frozen --offline          # CI / Docker: lockfile is law, no network
lamc install --global lamwebp           # one-off install into ~/.lammergeier/extlibs
lamc uninstall lamwebp
lamc publish ./mylib                     # POST to a registry; auth via $LAMC_TOKEN
lamc lib run test                        # run [scripts].test from lamlib.toml
```

The installer resolves transitive `[dependencies]`, merges
`[go-deps]` Go-module pins via MVS, and refuses cross-library
version conflicts before touching disk. A SemVer / API-diff
gate (`compiler/tooling/apidiff.lam`) rejects upgrades whose bump lies
about the actual change (override with `--allow-breaking`).

The reference registry ships under
[`tools/registry/`](https://github.com/thallium-solutions/lammergeier-lang/blob/main/tools/registry/) as a Docker image:

```bash
docker compose -f tools/registry/docker-compose.yml up
lamc install --registry http://localhost:8765 lamgreet
```

**Full package-manager reference** (CLI flags, lockfile schema,
conflict detection, environment variables, cookbook):
[`docs/package_manager.md`](#/docs/package_manager).
**Authoring a library** (manifest format, scoped names, registry
protocol): [`docs/third_party_libraries.md`](#/docs/third_party).

## Project layout

```
lammergeier-lang/
├── lamc                          # CLI launcher (runs build/lamc)
├── bin/lammergeier-lsp           # language-server launcher (runs build/lammergeier-lsp)
├── lammergeier.lark              # Lark grammar (read by the compiler at run time)
├── docs/                          # language + stdlib docs (SYNTAX.md,
│                                 #   TRANSPILATION.md, stdlib.md, …)
├── CONTRIBUTING.md               # contribution process
├── compiler/                     # the compiler, a Lam project (lamlib.toml, strict builds)
│   ├── cmd/                      # entry points: lamc.lam, lammergeier_lsp.lam
│   ├── lammergeier.lam           # driver: CLI dispatch, front end, semantic stage
│   ├── preprocessor.lam          # text passes before parsing (go! blocks, aliases, …)
│   ├── semantic*.lam             # semantic checker (semantic_state + parts 1–6)
│   ├── transpiler*.lam           # Lam → Go transpiler (transpiler_state + parts 1–11)
│   ├── build_pipeline.lam        # build half: library transpile, go.mod, go build
│   ├── lsp.lam                   # language server
│   ├── lark/                     # port of the Lark LALR parser and its regex engine
│   └── tests/unit/               # Lam unit tests of the compiler modules
├── build/                        # the built compiler: lamc, lammergeier-lsp (not committed)
├── scripts/                      # build-compiler.sh, bootstrap.sh, test.sh, bench.sh, …
├── lib/                          # Lammergeier standard library (.lam files)
├── tests/                        # language and transpilation suites;
│                                 #   the canonical examples live here too
│   ├── tests/                    # language tests (cases/rosetta: larger programs)
│   └── transpilation/            # Lam → Go output regression tests
├── benchmarks/                   # compiler speed and generated-code speed
├── examples/                     # legacy tiny smoke examples
├── vs-code-extension/            # VS Code / Windsurf / Cursor extension
├── website/                      # static documentation site (SPA with
│                                 #   client-side search, deploys straight
│                                 #   to GitHub Pages / Netlify / any CDN)
└── images/                       # logo and assets
```

The static site under [`website/`](https://github.com/thallium-solutions/lammergeier-lang/blob/main/website) renders the same docs
with client-side search and lammergeier-themed visuals. Build the
content folder from the authoritative Markdown with
`./website/build.sh` and preview with
`python3 -m http.server --directory website 8765`. See
[`website/README.md`](https://github.com/thallium-solutions/lammergeier-lang/blob/main/website/README.md) for deployment notes.

## Standard library

The stdlib lives in [`lib/`](https://github.com/thallium-solutions/lammergeier-lang/blob/main/lib) and is imported exactly like any user
module:

```lammergeier
from lamstrings import Strings
from lamfmt import Fmt
from lamdatastructures import Stack

func main() {
    s: Stack = Stack()
    s.push(10)
    s.push(20)
    print(Fmt.sprintf("top = %d (size=%d)", s.peek().unwrap(), s.size()))
    print(Strings.toUpper("lammergeier"))
}
# Output:
# top = 20 (size=2)
# LAMMERGEIER
```

- A **comprehensive reference** for every stdlib module — classes,
  methods, examples — lives in [`docs/stdlib.md`](#/docs/stdlib).
- A **plugin-authoring guide** for the external `@lam/vulture` HTTP toolkit
  (lifecycle hooks, state via `req.ctx`, route prefixes,
  testing with `Server.inject`, recipes) is in
  [`docs/server_plugins.md`](#/docs/server_plugins).
- A one-line-per-module inventory is in the
  [Standard Library section of `docs/SYNTAX.md`](#/docs/syntax?h=standard-library).

## Running the tests

The test runners are Python scripts (Python 3 is a test-tool dependency
only; the fuzz checks of the `unit` suite also use `pytest`). They drive
the native compiler through `./lamc` (`build/lamc`: build it first with
`sh scripts/build-compiler.sh`); `LAMC_BIN` overrides the compiler command
and `LAMMERGEIER_LSP_BIN` the language server.

The local workflow is driven by POSIX shell scripts, so no `make`
dependency is required:

```bash
# Fast smoke test
sh scripts/smoke.sh

# Full local quality gate
sh scripts/test.sh

# Individual suites
sh scripts/test.sh semantic
sh scripts/test.sh syntax
sh scripts/test.sh transpile
sh scripts/test.sh lsp
sh scripts/test.sh import
sh scripts/test.sh unit
sh scripts/test.sh core

# Filter suites that support filename filters
sh scripts/test.sh core fstring
sh scripts/test.sh core rosetta        # filters match the path below cases/
sh scripts/test.sh semantic undef
sh scripts/test.sh transpile generics

# Benchmarks (benchmarks/README.md)
sh scripts/bench.sh compiler --front-end
sh scripts/bench.sh runtime
sh scripts/bench.sh parser             # the Lark port (--python: compare with the lark package)
```

The full core suite includes stdlib integration tests that expect local
services:

```bash
sh scripts/test-services.sh
```

The script starts the disposable PostgreSQL container used by the remaining
stdlib integration tests. Redis and Memcached fixtures moved to the
`@lam/redis` and `@lam/memcached` package repositories with their tests.

The full gate runs semantic, syntax, transpilation, LSP, import
resolution, unit checks (Python black-box tests and the Lam unit tests of
the compiler modules in `compiler/tests/unit/`), fuzz checks and core
compile-and-run tests (the
Rosetta Code programs are part of the core cases) in that order. Hand-written stress fixtures combine nested control flow,
`Result`, `nonlocal`, destructuring, comprehensions, generics, overloads,
name mangling, and raw-Go boundaries in deliberately adversarial programs.
The core runner compiles each `.lam` file
with the in-tree `lamc`, execute the resulting binary, and compare
stdout against `# expect:` lines embedded in the test source. The
transpilation runner compares `lamc --emit-go` output against
`# expect-go:` substrings — the canary for Lam → Go mapping regressions
described in
[`docs/TRANSPILATION.md`](#/docs/transpilation). The semantic runner
verifies that `lamc`'s pre-emission checker catches undefined names,
duplicate class members, and misplaced flow statements via
`# expect-error:` / `# expect-pass` headers.

## Editor support

### VS Code / Windsurf / Cursor extension

A ready-to-install extension with syntax highlighting **and a built-in
LSP client** lives in
[`vs-code-extension/`](https://github.com/thallium-solutions/lammergeier-lang/blob/main/vs-code-extension/lammergeier-lang/README.md).
The shortest path is:

```bash
# 1. Build the LSP-client TS bundle (once).
(cd vs-code-extension/lammergeier-lang && npm install && npm run build)

# 2. Symlink into every editor we can find.
./vs-code-extension/install.sh
```

The extension contributes embedded Go highlighting inside `go! { ... }`
blocks, dedicated scopes for stdlib modules and built-in classes,
proper `#- ... -#` block-comment toggling, and these settings:

- `lammergeier.lsp.path` — path to `bin/lammergeier-lsp` (PATH-resolved
  if relative; supports `~` and `${workspaceFolder}`).
- `lammergeier.lsp.enabled` — master switch.
- `lammergeier.lsp.logFile` — set to capture a verbose JSON-RPC trace.
- `lammergeier.lsp.suppressExpectedDiagnostics` — opt into hiding diagnostics
  matched by `# expect-error` / `# expect-warning` fixture directives.
- `lammergeier.trace.server` — `off` / `messages` / `verbose`.

Use the **Lammergeier: Restart Language Server** command after
upgrading the compiler.

### Language Server (LSP)

`compiler/tooling/lsp.lam` (entry point `compiler/cmd/lammergeier_lsp.lam`, built
into `build/lammergeier-lsp`) is a self-contained Language Server that speaks
JSON-RPC 2.0 over stdio per LSP v3.17. Capabilities:

- **Diagnostics** — parse and semantic errors, including undefined names and
  wrong types, publish as red squiggles on every `didChange`.
- **Hover** — function and class signatures (`func helper(x: int) -> int`).
- **Completion** — top-level functions / classes plus method completion
  after `Foo.` for static methods.
- **Goto-definition** — jump from a usage to the declaration line.
- **Document symbols** — outline tree with classes nesting their methods.

Launch the server through the wrapper script (which runs the native
`build/lammergeier-lsp` and forwards stdio):

```bash
./bin/lammergeier-lsp
```

Configure your editor's LSP client to spawn that path with language
id `lammergeier`. Set `LAMMERGEIER_LSP_LOG=/tmp/lam-lsp.log` if you
need a verbose trace — the server itself never writes to stderr so
the LSP framing stays clean.

The LSP keeps useful answers even while the user is mid-edit: when the
LALR parser rejects the current buffer it falls back to a regex-based
symbol extractor so completion and outline still respond.

## Contributing

Contributions — features, bug fixes, stdlib improvements, tests, docs —
are very welcome. Please read [`CONTRIBUTING.md`](#/docs/contributing) first;
it covers the expected workflow, the quality bar we try to hold
every change to, and guidance specific to this language's
parser → transpiler → Go pipeline.

## License

Lammergeier Lang, including the compiler, VS Code extension, language server,
and website code in this repository, is licensed under the Apache License 2.0.

Copyright 2026 Thallium Solutions di Busconi Alessandro.

## Thallium Solutions

Check our website at <a href="https://thallium-solutions.com/en/">https://thallium-solutions.com/en/</a>
