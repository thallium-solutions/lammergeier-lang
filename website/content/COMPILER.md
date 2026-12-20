# The Lammergeier Compiler

`lamc` is written in Lammergeier. Its sources are the Lam project in
`compiler/` (`lamlib.toml`, strict builds), including a port of the Lark
parser (`compiler/lark/`). The project compiles to a native binary,
`build/lamc`, together with the language server, `build/lammergeier-lsp`. Go is
the only dependency, both to build `lamc` and to run it: it builds the programs
`lamc` generates. This document describes how the compiler is organised, how it
is built and bootstrapped, how to test it, and how it came to be written in
Lam.

See also: [TRANSPILATION.md](#/docs/transpilation) for how Lam constructs become
Go, [SAFETY.md](#/docs/safety) for the run-time guarantees, and
[CONTRIBUTING.md](#/docs/contributing) for the test-first workflow.

---

## 1. Source layout

```
compiler/
├── cmd/            entry points: lamc.lam, lammergeier_lsp.lam, larkbench.lam
├── lammergeier.lam the driver: command-line dispatch, front end, semantic stage
├── version.lam     the compiler's version
├── syntax/         the text passes before parsing and around it
├── lark/           the Lark port: grammar loader, LALR tables, lexer, parser,
│                   trees, Python-compatible regular expressions (regex.lam)
├── model/          parse-tree helpers and AST, typed IR, the type system,
│                   builtin name sets (constants.lam)
├── checker/        the semantic checker and its analyses
├── lowering/       the Lam → Go transpiler
├── pipeline/       imports, the build, caches, workers, go build
├── tooling/        fmt, lsp, doctor, dev, migrate, the package manager
├── support/        text, ordered collections, paths, JSON, difflib,
│                   diagnostics, the crash guard
└── tests/unit/     Lam unit tests of the compiler modules
```

The area each folder covers:

| Folder | Modules | Role |
|---|---|---|
| `syntax/` | `preprocess`, `preprocessor`, `lexical_spans`, `fstrings`, `markup`, `parse_input`, `syntax_errors`, `source_map` | Preprocessing (implicit semicolons, block forms), extraction of `go!` blocks and `LAMMERGEIER.*` aliases, the spans of strings and comments, f-string slots, `html` / `xml` literals, syntax-error messages and hints, the mapping of generated lines back to Lam lines |
| `model/` | `ast_nodes`, `ast_builder`, `typed_ir`, `typesys`, `constants` | The data the stages share: type expressions (`parseType`, `renderType`, `isAssignable`, `typeToGo`), typed IR, builtin and exception names |
| `checker/` | `state`, `statements`, `expressions`, `assignments`, `calls`, `operators`, `signatures`, `semantic_checker`, `semantic_consts`, `narrowing`, `safe_nav`, `index_bounds`, `comparable_params` | Every diagnostic produced before Go is generated (§3) |
| `lowering/` | `state`, `program`, `expressions`, `calls`, `values`, `operators`, `statements`, `control_flow`, `helpers`, `definitions`, `generators_generics`, `patterns_subtyping`, `go_transpiler` | Lowering of a checked module to Go (§3) |
| `pipeline/` | `build_imports`, `build_pipeline`, `harvest`, `lib_transpile`, `lib_results`, `namespacing`, `link_symbols`, `modules`, `gobuild`, `stdlib_go_deps`, `cache`, `cache_prune`, `timings` | Turns one entry file into a binary (§2) |
| `tooling/` | `formatter`, `lsp`, `doctor`, `dev_cli`, `migrate_cli`, `install_cli`, `manifest`, `apidiff` | The other `lamc` commands, and the language server |
| `support/` | `text`, `ordered`, `paths`, `json_report`, `difflib`, `diagnostics`, `ice` | Helpers with no compiler knowledge |

## 2. The pipeline of `lamc build`

`lamc file.lam` (`build`, with `--run` to run the result) goes through:

1. **Preprocess** (`syntax/`): `go!` blocks are cut out and replaced by
   markers, aliases are rewritten, and implicit semicolons and blocks become
   explicit for the grammar.
2. **Parse** (`lark/`, grammar `lammergeier.lark`): the LALR parser builds
   a Lark `Tree`. The parser tables are built once, then persisted in the
   cache (`parsers/`). A syntax error is reported with a Lam-specific hint
   (`syntax/syntax_errors.lam`). Nesting deeper than 500 levels is an error,
   not a stack overflow.
3. **Check** (`checker/`): the main module, plus every imported module whose
   clean check is not cached (`pipeline/build_imports.lam` walks the import
   graph). Errors stop the build. Warnings are printed, and fail it in strict
   mode.
4. **Namespace** (`pipeline/namespacing.lam`): Lam names are per module, but
   Go has one package, so top-level names that clash across modules get
   module-qualified Go names. This is deterministic: the same program always
   gets the same names.
5. **Harvest** (`pipeline/harvest.lam`): the metadata of every library
   module, such as classes, signatures, fields and generics, which the
   transpiler of other modules needs. The result is cached per module.
6. **Library transpiles** (`pipeline/lib_transpile.lam`): each library
   module is lowered to Go against the program's metadata. The entry is cached
   under a key made of the compiler identity, the module's content and a
   digest of the program context, and it stores the Go source plus the
   module's metadata deltas (`pipeline/lib_results.lam`). The program's
   metadata is prepared once per build and cloned into each library's
   transpiler, and the delta is computed on the typed tables, so a library's
   transpile costs about its own size rather than the program's.
7. **Main transpile** (`lowering/`): the entry module.
8. **Link check and Go module** (`pipeline/link_symbols.lam`,
   `pipeline/stdlib_go_deps.lam`): unresolved cross-module symbols are
   reported as Lam errors, and `go.mod` / `go.sum` are written with the Go
   dependencies of the stdlib modules used.
9. **`go build`** (`pipeline/gobuild.lam`) runs in a cached work directory.
   The `//line` directives of the generated code map every Go error back to a
   Lam line, and errors in the user's own `go!` blocks are reported as theirs.

### Build workers

For a large build, steps 3 and 6 are shared among worker processes (`lamc`
itself, started with the hidden flag `--build-worker`). Each worker checks or
transpiles its share and writes the results to the cache, which the parent
then reads. The output is byte-identical for any number of workers. Workers
start only when:

- the sources still to check or transpile add up to at least 512 KB
  (`LAMC_WORKERS_MIN_BYTES`), about 3 s of sequential work, since smaller
  builds are faster in one process;
- `--workers N` / `LAMC_WORKERS` is not 1. The default is one worker per CPU
  the process may use (a container's CPU quota included), at most 8, and no
  more than its free memory allows: 1.5 GiB per worker beyond 3 GiB kept for
  the compiler and `go build` (`Workers.defaultCount`).

### Caches

The compiler cache is under `$XDG_CACHE_HOME/lammergeier/libs/`, or
`~/.cache/lammergeier/libs/` (`LAMC_CACHE_DIR` overrides it). It holds:

- library transpiles;
- harvested metadata;
- clean-check markers (`checks/`);
- the import walk's facts of each module (`modules/`): its imports, its
  namespace facts, its exports and the Go types of its values;
- the persisted parser (`parsers/`);
- the Go work directories (`gobuild/`).

Every key includes the compiler identity, a digest of the compiler binary, so
a rebuilt compiler never reads another compiler's entries. The cache holds code
the compiler loads, so it must be private to its user (`CacheGuard`):
- a new cache directory is created `0700`;
- an existing one of the user with group or other bits (`0755`, or `0775`
  under umask 002) is tightened to `0700`;
- one owned by another user, or writable by everyone, is not used: `lamc`
  warns and builds with a temporary cache that it deletes afterwards. Entries are written
atomically (a temporary file, then a rename), and a corrupt entry counts as a
miss. `lamc cache` shows, prunes and clears the cache (`LAMC_CACHE_MAX_SIZE`
caps it). `--no-cache` uses a private cache for one build. A warm build
parses an imported module only when one of its results (clean check,
harvest, library transpile) is not cached: the import walk takes the
module's facts from `modules/` (`pipeline/module_summary.lam`) and its tree
is parsed on first use (`ModuleText`), so a warm build whose results are all
cached parses only the main file, and so do its build workers.

### Timings and profiles

- `--timings` (or `LAMC_TIMINGS=1`) prints the time of each phase as one
  JSON line on stderr: `preprocess`, `parse`, `semantic`, `transpile`,
  `go_build`, `total`, plus the pipeline's own phases.
- `LAMC_CPUPROFILE=<file>` writes a Go CPU profile of the compiler
  (`go tool pprof build/lamc <file>`).
- `sh scripts/profile.sh [--cold] PROGRAM.lam` profiles one warm (or cold)
  build of a program: its phases, peak memory and top functions, kept in
  `benchmarks/results/profile-*` (the raw profile in `build/profiles/`).
- `sh scripts/bench.sh compiler|parser|runtime` runs the benchmarks and keeps
  their results in `benchmarks/results/`.

## 3. The checker and the transpiler

The checker (`SemanticChecker`) and the transpiler (`GoTranspiler`) are each
one class whose methods call each other through `self`: about 700 methods in
the checker and 850 in the transpiler. The class is split across modules as a
chain of subclasses:

- **`state.lam`** declares the shared state: every field, the supporting
  classes (`Scope`, `CallableSig`, ...), the module-level functions, and one
  stub per method with its final signature. A stub's body is
  `throw NotImplementedError("<method>")`.
- **The parts**, each a subclass of the one before it, override the stubs of
  their own area:
  - in the checker, `StatementChecks(CheckerState)` → `ExpressionChecks` →
    `AssignmentChecks` → `CallChecks` → `OperatorChecks` → `SignatureChecks`;
  - in the transpiler, `ProgramLowering(TranspilerState)` →
    `ExpressionLowering` → `CallLowering` → `ValueLowering` →
    `OperatorLowering` → `StatementLowering` → `ControlFlowLowering` →
    `LoweringHelpers` → `DefinitionLowering` → `GeneratorGenericLowering` →
    `PatternSubtypingLowering`.

  Virtual dispatch reaches every method wherever it is implemented.
- **`semantic_checker.lam` / `go_transpiler.lam`** hold the last class of the
  chain. Their `install()` makes `newChecker()` / `newTranspiler()` build it,
  and the driver calls it once.

Adding a method means adding its stub to `state.lam` and its body to the part
of its area. Helpers used by one part only carry a part prefix (`p3...`,
`t4...`), so they cannot clash with another part's.
`tests/tests/test_lowering_contracts.py` checks the transpiler's typed
contexts: values are lowered with the type expected where they are used.

This structure comes from the Python compiler's mixins (§7). ROADMAP.md,
"Compiler architecture", plans to replace it with composition: a context object
handed to focused classes through their constructors, with no stubs and no
global tables.

## 4. Building and bootstrapping

- **`sh scripts/build-compiler.sh`** builds `build/lamc` and
  `build/lammergeier-lsp` from `compiler/`. The compiler that builds them is
  `LAMC_BOOTSTRAP` if set, else the existing `build/lamc` (the compiler
  rebuilds itself), else the pinned bootstrap.
- **The bootstrap** (`compiler/BOOTSTRAP`, `scripts/bootstrap.sh`): every
  release publishes `lamc-<version>-go.tar.gz` as a GitHub release asset
  (`scripts/release-bootstrap.sh`).
  - **Contents:** the Go source the compiler generated for itself, together
    with `lammergeier.lark`, `lib/`, the licence files and a `build.sh` that
    builds `bin/lamc` and `bin/lammergeier-lsp` with Go 1.27+ alone, in about
    a minute.
  - **The pin:** `compiler/BOOTSTRAP` gives the version, URL and SHA-256 of
    the archive to bootstrap from.
  - **Download and checks:** `scripts/bootstrap.sh` downloads the archive to
    `~/.lammergeier/bootstrap/` (`LAMC_BOOTSTRAP_DIR`) and checks its SHA-256
    before extracting it. `LAMC_BOOTSTRAP_ARCHIVE` takes a local copy instead,
    for offline builds. A mismatch is refused.
  - **Raising the pin:** the pin moves to a newer release when the compiler's
    sources start using its features.
- **Fixed point:** a compiler built by `build/lamc` must generate the same Go
  for its own sources as `build/lamc` does:

  ```sh
  cd compiler
  ../build/lamc cmd/lamc.lam -o ../build/lamc-stage2
  ../build/lamc cmd/lamc.lam --emit-go > /tmp/stage1.go
  ../build/lamc-stage2 cmd/lamc.lam --emit-go > /tmp/stage2.go
  cmp /tmp/stage1.go /tmp/stage2.go
  ```

- **`lamc doctor`** reports the compiler, its root, Go, the cache, PATH, the
  editor extension and the bootstrap compiler.

## 5. Testing the compiler

- **`sh scripts/test.sh [suites]`** runs everything, or the named suites:
  - `core` (`tests/tests`);
  - `semantic`, `transpilation`, `syntax`, `import_resolution`, `lsp`;
  - `unit` (the Python unit scripts, plus `compiler/tests/unit/test_*.lam`);
  - `race`, `canaries` (Luxyt, managed-file-transfer and the official packages,
    built with the working tree).

  The suites run against `build/lamc` (`LAMC_BIN` overrides it). Service-backed
  tests run against disposable services only (CONTRIBUTING.md, "End-to-end
  tests").
- **Golden snapshot** (`scripts/golden.sh`): `record` before a refactoring, and
  `compare` after it. It covers the generated Go, the diagnostics and the exit
  status of about 2,250 programs: the test cases, `lib/`, the packages' tests,
  Luxyt and managed-file-transfer. A refactoring must leave every one of them
  identical. The compiler's own sources are left out, because renaming a
  compiler module renames Go identifiers of its output; the fixed point covers
  them.
- **Fuzzer** (`tests/fuzz/lamfuzz.py`, SAFETY.md):
  - `gen` writes random programs together with a Python twin, and their
    outputs must match;
  - `mutate` and `bytes` alter valid programs, and the compiler must answer
    every input with a diagnostic or a working build: never a crash, and never
    a Go build error.
- **Crash guard** (`support/ice.lam`): an internal error prints a report that
  asks for a bug report, never a raw panic
  (`tests/tests/test_compiler_crash_guard.py`).

### Writing compiler code

Some Lam behaviours matter more in the compiler than in most programs:

- **Determinism.** Lam's `dict` and `set` are Go maps, so their iteration
  order is random. Anything that affects the output or the diagnostics
  iterates `OrderedMap` / `OrderedSet` (`support/ordered.lam`) or sorts first.
- **Text positions are code points.** `Text.find` / `rfind` / `startsWithAt`
  take start positions, and `Text.splitlines`, `strip` and `splitWs` have the
  exact semantics the diagnostics rely on (`support/text.lam`). Regular
  expressions come from `lark.regex` (`Re`, `Regex`, `Match`).
- **Slices share the list's storage.** Copy a slice that must survive the
  list growing (docs/SYNTAX.md, "Slices share the list's storage").
- **Evaluation order** is Go's (docs/SYNTAX.md, "Evaluation order").
- **Raw Go helpers** declared in `go!` blocks share one Go package across all
  modules. Give them names specific to their module (`workerCgroupDirs`), never
  the `lam` prefix of the runtime helpers.

## 6. Processes and trust

Building a program means trusting its code, as with `go build` or `make`.
`lamc` itself starts only these processes, each with an argument vector and
no shell, except `lamc lib run`:

| Command | Processes | Notes |
|---|---|---|
| `lamc build` / `--run` | `go mod tidy`, `go build` (`go` from `PATH`), the built program, build workers (`lamc --build-worker`) | The program's `go!` blocks are compiled as written; `go` fetches the pinned Go modules from the module proxy. `--go-ldflags` / `--go-tags` / `--go-gcflags` / `--go-extra` are passed to `go build` as arguments. |
| `lamc lib run NAME [-- ARGS]` | `/bin/sh -c '<script>'` in the project root, in its own session | Runs the project's own `[scripts]` entry: never in a checkout you don't trust. Each extra argument is shell-quoted, so `ARGS` are data, not code. |
| `lamc dev` | the build, then the built program with the arguments after `--` (restarted on changes), in its own session | Same trust as `lamc build --run`. |
| `lamc install` / `update` | `git clone` / `fetch` / `checkout` / `rev-parse` for git dependencies | No shell; the package manager's checks are in docs/package_manager.md. |
| `lamc doctor` | `go version`, `uname`, the bootstrap compiler's `version` | Read-only probes with time limits. |

`exec.LookPath` refuses a `go` found through a relative `PATH` entry such as
`.` (Go's `ErrDot`), so a checkout cannot plant its own `go`.

## 7. History: from Python to Lam

Up to 4.16.0, `lamc` was a Python 3 program built on the `lark` parsing
library. In 5.0.0 it was replaced by the Lam implementation in this directory.
The port was mechanical by design:

- **Structure:** one Lam module per Python module, with the same functions in
  the same order, and Lark ported first.
- **The mixin classes:** the checker's and the transpiler's mixins became the
  chained parts of §3, ported in parallel against the stubs.
- **Verification:**
  - differential tests compared every module's results with the Python
    implementation on a corpus of 3,883 files: all `.lam` files of the
    repository and of the sibling projects;
  - the transpiler had to generate byte-identical Go for every test program,
    the stdlib and the compiler itself;
  - after the switch, the native compiler rebuilt itself to a fixed point.
- **Bugs:** the port reproduced the Python compiler's bugs exactly. They were
  fixed afterwards, each with a regression test (CHANGELOG.md, 5.0.0).

After the switch, the 4.16.0 Python release bootstrapped the first native
build. The Python compiler and the differential tests were then deleted, and
5.0.0's own release archive became the bootstrap. The complete migration plan,
with its phases, porting conventions and results, is `compiler/MIGRATION.md` at
tag 5.0.0 (`git show 5.0.0:compiler/MIGRATION.md`). The Python compiler is at
tag 4.16.0.
