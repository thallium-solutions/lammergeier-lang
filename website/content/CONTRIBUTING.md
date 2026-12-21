Contribution on Github is "disabled" for now. Since the project has just been released in beta, I still have to sort some things out.
I would love to hear any kind of suggestion anyway.

The following will be the way to go once we'll accept contributions:

# Contributing to Lammergeier

Welcome. Lammergeier is a typed, Python-flavoured language that
compiles to Go by transpiling each `.lam` file into a `.go` file
and handing the result to the Go toolchain. The project evolves
fast and accepts contributions from both humans and AI pair-
programmers, but the quality bar is the same for both.

This guide is the single source of truth for **how to work on the
codebase**. It covers the architecture, the development loop,
testing discipline, naming conventions, the stdlib authoring
playbook, and the pull-request checklist.

If you only read one thing, read the [**Development Workflow
Cheat-Sheet**](#development-workflow-cheat-sheet).

---

## Table of Contents

- [The Golden Rules](#the-golden-rules)
- [Repository Layout](#repository-layout)
- [Compiler Pipeline](#compiler-pipeline)
- [Development Workflow Cheat-Sheet](#development-workflow-cheat-sheet)
- [Full Development Workflow](#full-development-workflow)
- [Testing Discipline](#testing-discipline)
- [Running Tests](#running-tests)
- [Benchmarking](#benchmarking)
- [Writing Stdlib Modules](#writing-stdlib-modules)
- [Naming Conventions](#naming-conventions)
- [Grammar & Transpiler Changes](#grammar--transpiler-changes)
- [Error Messages](#error-messages)
- [Documentation Obligations](#documentation-obligations)
- [AI-Assisted Contributions](#ai-assisted-contributions)
- [Anti-Drift Rules](#anti-drift-rules)
- [Pull Request Checklist](#pull-request-checklist)

---

## The Golden Rules

1. **Correctness before cleverness.** A clear implementation that
   passes its tests beats a clever one that mostly works.
2. **If it's user-visible, it's documented.** `docs/SYNTAX.md` /
   `docs/stdlib.md` / `README.md` are part of the implementation.
3. **Every feature ships with tests.** New features: at least ten
   tests from trivial to composition. Bug fixes: a regression test
   that used to fail.
4. **Do not weaken tests to make a change compile.** Tests are
   contracts. If a test needs updating, say so explicitly in the
   PR description with a one-line justification.
5. **Keep the language and stdlib consistent.** Match existing
   patterns before inventing new ones. A stdlib method named
   `sortBy` forces another `sortOn` to look wrong.
6. **Real-world example or it doesn't exist.** Feature work ships
   with at least one realistic example program (even a short one)
   that would ring a user's "I'd actually write that" bell.
7. **Prefer the minimal diff.** Single-line upstream fixes beat
   cascading downstream workarounds.

---

## Repository Layout

```
lammergeier-lang/
├── compiler/                 ← the compiler, written in Lam (a Lam project:
│   │                           lamlib.toml, strict builds)
│   ├── cmd/                  ← entry points: lamc.lam, lammergeier_lsp.lam
│   ├── lammergeier.lam       ← driver: CLI dispatch, front end, semantic stage
│   ├── syntax/               ← text passes before parsing (preprocess,
│   │                           go! blocks and aliases, f-strings, markup),
│   │                           syntax errors, the source map
│   ├── lark/                 ← port of the Lark parser (LALR only;
│   │                           regex.lam: Python-re-compatible regexes)
│   ├── model/                ← AST nodes and builder, typed IR, type system,
│   │                           builtin sets (constants.lam)
│   ├── checker/              ← semantic checker: state.lam (shared state,
│   │                           method stubs), statements, expressions,
│   │                           assignments, calls, operators, signatures
│   │                           (chained parts), semantic_checker.lam (the
│   │                           last part), narrowing, index bounds, ...
│   ├── lowering/             ← Lam → Go transpiler: state.lam, program,
│   │                           expressions, calls, values, operators,
│   │                           statements, control_flow, helpers,
│   │                           definitions, generators_generics,
│   │                           patterns_subtyping, go_transpiler.lam
│   ├── pipeline/             ← import graph and imported checks, the build
│   │                           half (transpiles, go.mod, go build, build
│   │                           workers), harvest, namespacing, library
│   │                           results, the compiler cache, timings
│   ├── tooling/              ← fmt, lsp, doctor, dev, migrate, the package
│   │                           manager (install_cli, manifest, apidiff)
│   ├── support/              ← text and path helpers, JSON, difflib,
│   │                           diagnostics, the crash guard (ice.lam)
│   └── tests/unit/           ← Lam unit tests of the compiler modules
│
├── build/                    ← the built compiler: lamc, lammergeier-lsp
│                               (sh scripts/build-compiler.sh; not committed)
├── lamc, bin/lammergeier-lsp ← launchers running build/lamc and
│                               build/lammergeier-lsp
├── scripts/                  ← build-compiler.sh, bootstrap.sh, test.sh, …
│
├── lib/                      ← stdlib source (.lam files)
│   ├── lamjson.lam   lamxml.lam   lamyaml.lam  …
│   └── lamhttp.lam   lamschema.lam   lamcontext.lam …
│
├── lammergeier.lark          ← Lark grammar (LALR; read at run time)
│
├── tests/
│   ├── tests/                ← end-to-end cases plus unit/fuzz checks
│   │   ├── run_tests.py
│   │   └── cases/            ← .lam cases with `# expect:` lines
│   ├── semantic/             ← semantic-checker diagnostics
│   ├── syntax/               ← parser and syntax-diagnostic contracts
│   ├── transpilation/        ← Go-output snapshot comparisons
│   ├── lsp/                  ← language-server protocol checks
│   ├── import_resolution/    ← module layout and resolver checks
│   └── (tests/tests/cases/rosetta: Rosetta Code programs)
│
├── benchmarks/               ← compiler/ (lamc speed per phase), runtime/ (generated code vs Go)
│
├── docs/                     ← language + stdlib docs
│   ├── SYNTAX.md             ←   language surface reference
│   ├── TRANSPILATION.md      ←   Lam → Go lowering notes
│   ├── COMPILER.md           ←   how the compiler is organised and built
│   ├── stdlib.md             ←   stdlib reference
│   └── (more topic docs)
│
├── vs-code-extension/        ← VS Code / Windsurf / Cursor extension
│
├── README.md                 ← user-facing intro
├── CONTRIBUTING.md           ← this file
└── TODO.md                   ← planning / roadmap
```

---

## Compiler Pipeline

Every build goes through the same sequence. Knowing where your
change belongs is usually the hardest part of a PR.

```
                ┌─────────────────────────────────────────┐
 .lam source →  │ 1. Preprocessor                         │
                │    • LAMMERGEIER.* alias rewrite        │
                │    • go!-block extraction               │
                │    • doc-comment strip                  │
                │    • multiline-string collapse          │
                │    • auto-semicolons, empty-block fill  │
                └──────────────┬──────────────────────────┘
                               ▼
                ┌─────────────────────────────────────────┐
                │ 2. Lark parse (LALR)                    │
                │    • Parser tables cached on disk       │
                └──────────────┬──────────────────────────┘
                               ▼
                ┌─────────────────────────────────────────┐
                │ 3. Semantic check (AST walk)            │
                │    • undefined names + did-you-mean     │
                │    • duplicate decls / shadowing        │
                │    • misplaced flow / unreachable code  │
                │    • Go-reserved identifier collision   │
                │    • const reassignment                 │
                └──────────────┬──────────────────────────┘
                               ▼
                ┌─────────────────────────────────────────┐
                │ 4. Transpile (tree → Go source)         │
                │    • definitions → statements → exprs   │
                │    • go! blocks spliced back verbatim   │
                │    • imports from lib/ sorted & deduped │
                │    • per-library cache keyed on sha256  │
                └──────────────┬──────────────────────────┘
                               ▼
                ┌─────────────────────────────────────────┐
                │ 5. `go build` inside tmpdir             │
                │    • `go.mod` synthesized on the fly    │
                │    • `go mod tidy` never pollutes repo  │
                └─────────────────────────────────────────┘
                               ▼
                          Binary output
```

| Stage | File(s) | Add a feature here when… |
|-------|---------|--------------------------|
| Preprocessor | `compiler/syntax/preprocessor.lam`, `compiler/syntax/preprocess.lam` | You want a purely-textual transform (new shorthand, namespace alias, embedded block). |
| Grammar | `lammergeier.lark` (parsed by the Lark port, `compiler/lark/`) | You're adding **new syntax** — any novel keyword, operator, or statement shape. |
| Semantic check | `compiler/checker/`: the part of the area (`statements`, `expressions`, `assignments`, `calls`, `operators`, `signatures`; shared state and stubs: `state.lam`), `tests/semantic/cases/` | You're catching a mistake that today would fail at `go build` with a confusing line number. |
| Transpilation | `compiler/lowering/`: the part of the area (`program`, `expressions`, `calls`, `values`, `operators`, `statements`, `control_flow`, `helpers`, `definitions`, `generators_generics`, `patterns_subtyping`; shared state and stubs: `state.lam`) | You're changing how a Lam construct lowers to Go, or adding a new node. |
| Driver / build | `compiler/lammergeier.lam`, `compiler/pipeline/build_imports.lam`, `compiler/pipeline/build_pipeline.lam`, `compiler/pipeline/lib_transpile.lam`, `compiler/pipeline/cache.lam` | You're changing the CLI, the import walk, the caches, `go.mod` or the `go build` step. |
| Runtime / stdlib | `lib/*.lam` | You're exposing a new API to users; no compiler change needed. |
| Language server | `compiler/tooling/lsp.lam` | You're changing diagnostics, hover, completion, or symbol extraction. |

The semantic checker and the transpiler are each one class split into
chained parts (docs/COMPILER.md §3): every part overrides, with the same
signature, the stubs of its folder's `state.lam` for its area and reaches
every other method through `self`. The header comment of each part says
what it holds; a new method gets a stub in `state.lam` and its body in the
part it belongs to. Before and after a refactoring of the compiler, `sh
scripts/golden.sh record` / `compare` checks that the generated Go and the
diagnostics of about 2,250 programs stay identical.

### Rebuilding the compiler

The tests and the `./lamc` launcher run the built compiler, `build/lamc`.
After changing anything under `compiler/`, rebuild it:

```bash
sh scripts/build-compiler.sh            # → build/lamc, build/lammergeier-lsp
```

The script builds with `LAMC_BOOTSTRAP` when set, else with the existing
`build/lamc` (the compiler rebuilds itself), else with the pinned bootstrap
release (`compiler/BOOTSTRAP`), which `scripts/bootstrap.sh` downloads
(the release's `lamc-<version>-go.tar.gz`: the Go source that compiler
generated for itself) and builds with Go into
`~/.lammergeier/bootstrap/lamc-<version>/bin/lamc`, once
(`LAMC_BOOTSTRAP_ARCHIVE=FILE`: from a local copy, offline), after checking
the archive against the SHA-256 pinned with it. No Python and
no `lark` are involved. Raise the pin when the compiler's sources start
using a newer release's features; the release checklist
(`docs/release_checklist.md`) builds and uploads each release's archive.
The compiler project builds
in strict mode (`compiler/lamlib.toml`): every warning is an error. When a
change breaks `build/lamc` itself (it runs but miscompiles), rebuild the
fixed sources with a working compiler: `LAMC_BOOTSTRAP=/path/to/lamc sh
scripts/build-compiler.sh`, or `LAMC_BOOTSTRAP=$(sh scripts/bootstrap.sh)
sh scripts/build-compiler.sh` for the bootstrap release. Changes to
`lib/` or `lammergeier.lark` need no rebuild (they are read at run time;
clear the cache with `lamc cache clear` after a grammar change).

---

## Development Workflow Cheat-Sheet

```bash
# 1. Make your change (grammar / semantic / transpiler / stdlib).

# 2. After a change under compiler/, rebuild the compiler (the tests use build/lamc):
sh scripts/build-compiler.sh

# 3. Iterate on the affected layer, running just those tests:
sh scripts/test.sh semantic <keyword>
sh scripts/test.sh core <keyword>

# 4. Run the full local gate before opening a PR:
sh scripts/test.sh

# 5. If the change might affect performance:
sh scripts/bench.sh runtime --runs 5

# 6. Update docs touched by the change:
#    - docs/SYNTAX.md (language surface)
#    - docs/stdlib.md (new / changed stdlib API)
#    - README.md      (only for headline features)
#    - lib/<module>.lam top-of-file docstring

# 7. Open the PR using the Pull Request Checklist at the bottom.
```

---

## Full Development Workflow

### 1. Frame the change

Before writing code, write a one-paragraph description of **what**
and **why**. A typical description answers:

- What user-visible behaviour am I adding / changing / removing?
- What is the expected syntax / API?
- What are the non-goals?
- What existing tests or docs need updating?

A bug fix description additionally states:

- What is the current incorrect behaviour?
- What is the expected behaviour?
- A minimal reproducer (ideally already failing as a test).

### 2. Implement in the right layer

Use the table in [Compiler Pipeline](#compiler-pipeline) to pick
the correct file. **Resist the urge to add workarounds in a later
layer** — a malformed preprocessor output should be fixed in the
preprocessor, not papered over in the transpiler.

Keep diffs tight. If a change grows past ~300 lines of diff in a
single commit, split it.

### 3. Write or update tests

See [Testing Discipline](#testing-discipline). Every new feature
must ship with at least ten test cases. Every bug fix ships with
a regression test that would have caught the bug.

### 4. Run the affected suite while iterating

Short feedback loops save hours (rebuild the compiler first with
`sh scripts/build-compiler.sh` when you changed `compiler/`):

```bash
sh scripts/test.sh semantic my_change
sh scripts/test.sh core my_change
```

### 5. Run the full suites before PR

Nothing ships without the complete local gate:

```bash
sh scripts/test.sh
```

If the change is performance-sensitive, also run benchmarks and
attach the before/after numbers to the PR description.

### 6. Update documentation

Documentation is part of the change, not an afterthought:

- `docs/SYNTAX.md` — any new/changed Lam surface.
- `docs/stdlib.md` — any new/changed stdlib module or method.
- Module docstring at the top of `lib/<module>.lam` — always.
- `README.md` — only when adding a headline feature users should
  know about.
- `docs/TRANSPILATION.md` — when you change how a construct lowers.
- `docs/COMPILER.md` — when you change the compiler's structure, pipeline,
  caches, bootstrap or test tooling.

### 7. Final consistency pass

Walk the diff one more time and ask:

- Is my naming consistent with the existing stdlib (camelCase)?
- Does the diff accidentally touch unrelated files?
- Did I leave `print()` calls, commented-out code, or TODOs?
- Does the PR description match what the diff actually does?

---

## Testing Discipline

Lammergeier's local quality gate has **eight** test families, plus a separate
benchmark harness. Know them; use the right one.

| Suite | Location | Purpose |
|-------|----------|---------|
| Core end-to-end | `tests/tests/cases/` | Compile + run with `# expect:` stdout assertions. The primary regression shield. |
| Semantic | `tests/semantic/` | Compile-time diagnostics (`# expect-error:`, `# expect-pass`). |
| Syntax | `tests/syntax/` | Parser and syntax-diagnostic contracts. |
| Transpilation | `tests/transpilation/` | Snapshot-compare the emitted Go (for lowering changes). |
| LSP | `tests/lsp/` | Language-server protocol behavior and editor-facing diagnostics. |
| Import resolution | `tests/import_resolution/` | Module layouts, precedence, and import diagnostics. |
| Unit / fuzz | `tests/tests/test_*.py`, `compiler/tests/unit/test_*.lam` | Python black-box tests of the compiler and its tooling, generated-Go contracts, and fuzz checks; Lam unit tests of the compiler modules (the `unit` suite builds and runs each). |
| Rosetta | `tests/tests/cases/rosetta/` | Rosetta Code programs, run by the core runner (`core rosetta`). |
| Benchmarks | `benchmarks/` | Compiler speed per phase and generated-code speed against Go baselines. Not part of the pass/fail gate. |

### End-to-end tests

Tests that need an external service declare it with
`# requires-env: NAME` and read the address from that variable only: the
runner reports them as skipped when it is unset, and they never fall back
to a default address (that could be someone's development database). Today:
`LAM_TEST_POSTGRES_DSN`, a **disposable** PostgreSQL
(`docker run -d --rm --name lam-test-pg -e POSTGRES_PASSWORD=test -p 127.0.0.1:55470:5432 postgres:16-alpine`,
then `postgres://postgres:test@127.0.0.1:55470/postgres?sslmode=disable`).

Shape:

```lammergeier
# expect: hello alice
# expect: count=3

func main() {
    greet("alice")
    print("count=3")
}
```

Every `# expect:` line must appear in the program's stdout in
**order**. Use this suite for anything that exercises the whole
pipeline (the overwhelming majority of features).

### Semantic tests

Shape:

```lammergeier
# expect-error: undefined name `mystery`
# expect-error: did you mean `mystery_val`?

func main() {
    print(mystery)
}
```

Or:

```lammergeier
# expect-pass
# This construct is legal; make sure the semantic check doesn't
# reject it.
```

Use this suite to lock in:

- Error-message wording (we assert substrings, so small refactors
  to the message don't need to touch every test).
- Rejection of mistakes that today fail at `go build`.
- Acceptance of legal constructs that look similar to rejected ones.

### Writing a good test set for a new feature

At least **ten** cases, ordered from simplest to most composed:

1. Minimal valid usage.
2. Expected usage in a realistic shape.
3. Syntax variations (whitespace, braces, trailing commas, single-line).
4. Composition with existing features (`if`, loops, classes, generics).
5. Boundary cases (empty, zero, single-element).
6. Realistic example (a small snippet a user would actually write).
7. Invalid syntax → expected parser error.
8. Invalid semantics → expected semantic diagnostic.
9. Regression case for any bug discovered during implementation.
10. Nested / composed stress case.

Because the product under test is both the library and the language that
expresses it, every feature set must include at least one **cross-feature**
integration or stress fixture. Compose the new API with relevant language
features such as overloads, generics, interfaces, lambdas, generators,
`Result`, `do/catch`, inheritance, comprehensions, and concurrency instead of
only repeating isolated calls. External packages follow the same rule and must
exercise their installed-package boundary, not only their source file directly.

A test discovered after implementation is still treated as a contract: if it
exposes a defect, reproduce and fix the implementation. Never rewrite the
expectation to preserve incorrect behavior.

### What NOT to do

- **Don't delete or weaken an existing test** to make your change
  pass. If a test needs updating, explain why in the PR.
- **Don't rely on wall-clock time** except in the benchmark suite.
- **Don't assume a specific stderr format** beyond the substrings
  the semantic runner checks.
- **Don't leave `print(...)` debug output** in test cases unless
  it's an `# expect:` line.

---

## Running Tests

```bash
# Full local quality gate
sh scripts/test.sh

# Individual families (core, semantic, syntax, and transpile accept filters)
sh scripts/test.sh core xml
sh scripts/test.sh semantic shadow
sh scripts/test.sh syntax
sh scripts/test.sh transpile generics
sh scripts/test.sh lsp
sh scripts/test.sh import
sh scripts/test.sh unit                 # Python unit/fuzz checks + compiler/tests/unit/test_*.lam
sh scripts/test.sh core rosetta

# Opt-in (docs/SAFETY.md "How the contract is checked")
sh scripts/test.sh race       # core runtime cases under the Go race detector
sh scripts/test.sh canaries   # build Luxyt, managed-file-transfer, the lam-* packages
sh scripts/test.sh editor     # the editor extension's tests (Node/npm), with build/lammergeier-lsp

# The suites against another compiler command or language server
LAMC_BIN=/path/to/lamc sh scripts/test.sh syntax
LAMMERGEIER_LSP_BIN=/path/to/lammergeier-lsp sh scripts/test.sh lsp

# Benchmarks (benchmarks/README.md)
sh scripts/bench.sh compiler --front-end
sh scripts/bench.sh runtime
sh scripts/bench.sh parser    # the Lark port (--python: compare with the lark package)
```

The test scripts run from the repository root and drive the native
compiler through the `./lamc` launcher (`build/lamc`; `LAMC_BIN` overrides
the command, `LAMMERGEIER_LSP_BIN` the language server): rebuild it with
`sh scripts/build-compiler.sh` after changing `compiler/`. The runners are
Python scripts — Python is a test-tool dependency only, and any `python3`
runs them (`PYTHON` picks another interpreter); the fuzz checks of the
`unit` suite also use `pytest`.

---

## Benchmarking

Benchmarks live in `benchmarks/` (details in `benchmarks/README.md`):

- `benchmarks/compiler/` — how fast `lamc` compiles, per phase
  (`lamc build --timings`), on generated programs of three sizes, a small
  corpus and optionally a real project. `sh scripts/bench.sh compiler`.
- `benchmarks/runtime/` — how fast the generated code runs: each program
  times its own workload (`BENCH <name> <ops> <ns>`), with hand-written Go
  baselines (`lam/go` ratio). `sh scripts/bench.sh runtime`.

### When to run benchmarks

- Compiler suite: before and after changes to the preprocessor, parser,
  semantic checker or transpiler internals.
- Parser suite: before and after changes to the Lark port
  (`compiler/lark/`, its regex engine `compiler/lark/regex.lam`).
- Runtime suite: before and after lowering changes
  (`compiler/transpiler*.lam`) or a hot-path
  stdlib module (`lamjson`, `lamre`, `lamstrings`, …).

### Reading the numbers

Compare medians on an idle machine. A runtime `spread` above ~10% means
the workload is too short or the machine is busy; a `lam/go` ratio above
1.0 is overhead of the generated code.

---

## Writing Stdlib Modules

Stdlib modules live in `lib/` as `lam*.lam` files. They're just
regular Lam files that happen to be auto-importable via
`from lam<name> import ...`.

### Mandatory layout

Every stdlib file starts with:

```lammergeier
# Lammergeier standard library: <one-line description>.
#
# <2–4 paragraphs explaining:
#   - what the module does
#   - which Go packages it wraps
#   - the shape of the public API
#   - any non-obvious design choice>
#
# Import with: ``from lam<name> import <ClassA>, <ClassB>``.

from lamerrors import Result, Error   # if you return Result

go! {
    import (
        "encoding/<stdlib>"
        // third-party deps go here
    )
}

class <ClassName> {
    #- <doc comment for the class> -#
    …
}
```

### API conventions

- **Classes are nouns.** `Xml`, `HttpClient`, `TokenBucket`.
- **Methods are verbs.** `encode`, `decode`, `setHeader`, `wait`.
- **Expected failures use unsuffixed `Result` APIs.** Atomic operations such as
  parsing, I/O, transport calls, and validation return `Result[T]` from their
  primary verb (`decode`, `readFile`, `connect`). Do not add a `try*` twin or
  hide failure behind `None`, `""`, `false`, `-1`, or an empty collection.
- **Exceptions bubble unexpected failures.** Use `throw` / `try` / `catch` when
  the error is not part of normal application flow or must cross unrelated
  stack frames. Callers may explicitly `unwrap()` a `Result` to opt into that
  behavior.
- **Static-only helpers go on a class named after the capability**
  (`Json.encode(...)`, `Xml.parse(...)`). Instance classes expose
  both state and behaviour (`HttpClient`, `JwtKeySet`).
- **`Result.Ok` / `Result.Err` / `Error` are spelt
  `LAMMERGEIER.Result.Ok`, `.Err`, `.Error`** inside stdlib `go!`
  blocks. The preprocessor lowers the alias to the Go-side symbol;
  see `docs/SYNTAX.md`. **Don't reach for the raw `Result_Ok` /
  `NewError` names.**

### Writing the Go-side

A method usually looks like this:

```lammergeier
class Xml {
    static func encode(value: any, root: str = "root") -> str {
        #- Marshal a Lam-shaped value to XML wrapped in ``<root>``. -#
        out: str = ""
        rootName: str = root
        go! {
            var sb strings.Builder
            lamXmlEncodeValue(rootName, value, &sb)
            out = sb.String()
        }
        return out
    }
}
```

Rules that save you debugging time:

- **Capture Lam locals into Go-visible names.** Assign to a local
  at Lam level (`out: str = ""`) and mutate it inside the `go!`
  block. Returning directly from a `go!` block works but loses
  Lam-level typechecking of the return value.
- **Don't use `break` / `continue` inside a `go!` block.** They
  don't cross the block boundary the way you'd expect; structure
  the Go loop with a sentinel variable instead.
- **Never emit `go!` text that depends on Lam-side braces.** The
  extraction uses naïve brace matching. Strings with `{` or `}`
  need to avoid appearing in source at the top of a line or the
  extractor gets confused.
- **Void inner closures: use `if/else`, not bare `return`.** The
  auto-padding pass adds a default-value return based on the
  *enclosing Lam method*, which is wrong inside a void-returning
  Go closure. Structure branches instead.

### Tests for a new module

Add `tests/tests/cases/stdlib/test_stdlib_<module>.lam`. Cover:

1. Happy-path encode / decode / round-trip.
2. Every public class's primary methods.
3. Error paths via the primary Result-returning APIs.
4. Composition with another stdlib module (often `Result`).
5. At least one "user-shaped" example (parse a realistic payload,
   not just `{"a": 1}`).

### Documentation

- Top-of-file comment with description + example (already covered
  by the mandatory layout).
- Entry in `docs/stdlib.md` under **Quick reference** and a short
  code block in the **New modules** section for headline additions.
- No `README.md` entry unless the addition is headline-worthy.

---

## Naming Conventions

| Target | Convention | Example |
|--------|------------|---------|
| Stdlib classes | `PascalCase` | `HttpClient`, `XmlNode`, `TokenBucket` |
| Stdlib methods / fields | `camelCase` | `setHeader`, `decode`, `retryAfter` |
| User-code Lam identifiers | `camelCase` (recommended) | `userName`, `computeScore` |
| Lam parameters | `camelCase`, no underscore prefix | `func f(pageSize: int, pageToken: str)` |
| Go-side helper funcs inside `go!` blocks | `lowerCamelCase` with `lam` prefix for internals | `lamXmlEncodeValue`, `lamHttpDoVerb` |
| Grammar rules | `snake_case` | `funcdef`, `typed_parameters` |
| Compiler internals (`compiler/*.lam`) | `camelCase` methods and functions, `PascalCase` classes, `UPPER_CASE` constants | `checkGoReserved`, `Preprocessor.applyLammergeierAliases` |
| Test files | `snake_case` + `test_` prefix | `test_stdlib_xml.lam`, `bench_fib.lam` |
| `LAMMERGEIER.*` aliases | Matches the keys of `Preprocessor.aliases` (`compiler/syntax/preprocessor.lam`) exactly | `LAMMERGEIER.Result.Ok` |

**Do not introduce new casing conventions.** If in doubt, open a
draft PR and ask — rolling back a rename is expensive.

---

## Grammar & Transpiler Changes

Grammar changes are the highest-risk edits. Before touching
`lammergeier.lark`:

1. Write the **target Lam syntax** you want, ideally as a test case
   (it'll fail to parse first — that's OK).
2. Add the minimum new rule. Prefer extending an existing rule
   over inventing a parallel one.
3. The grammar is read at run time and its parser tables are cached by
   the grammar's digest, so no compiler rebuild is needed for the parser
   itself; clear the compiler cache once (`lamc cache clear`) so no
   library transpiled with the old grammar is reused.
4. Run parser-only smoke checks against a few existing files:

   ```bash
   for f in lib/lamjson.lam lib/lamhttp.lam; do
       ./lamc "$f" --emit-ast > /dev/null && echo "ok $f"
   done
   ```

5. Add the visitor of the new tree node (its `data` string) in the right
   transpiler module (`compiler/lowering/*.lam`) and its semantic
   checks in the right checker part, then rebuild the compiler
   (`sh scripts/build-compiler.sh`).
6. Run `sh scripts/test.sh syntax` and `sh scripts/test.sh core` — LALR
   ambiguities usually surface as a test that *used to* parse now failing.

### Transpiler changes

- Emission uses string concatenation into a `StringIO`-like
  buffer. Keep lines short and prefer small helpers over big
  switch statements.
- When your emission could produce wrong Go, emit `//line
  <path>:<n>` directives so the Go compiler's errors still point
  at `.lam` lines.
- Anything you emit that isn't trivially a Go expression should be
  checked in `tests/transpilation/` with a snapshot comparison.

---

## Error Messages

Good error messages are what turn a transpiler into a language
people enjoy using. The existing error families set the bar:

- **Three-line source snippet** around the offending line, with a
  `>>>` marker on the reported line.
- **Backticked symbols** in the message body so editors can
  underline them.
- **Did-you-mean suggestion** when there's a close match in scope.
- **No internal compiler error** unless the compiler genuinely crashed —
  user mistakes must not surface as uncaught exceptions (`compiler/support/ice.lam`
  turns a crash into an `internal compiler error` report).

See `SemanticError.format` in `compiler/checker/state.lam` and
`Preprocessor.findUnknownLammergeierAliases` in `compiler/syntax/preprocessor.lam`
for reference formatters to copy.

### When adding a diagnostic

1. Decide whether it belongs in the semantic checker
   (`compiler/checker/*.lam`) or the preprocessor
   (`compiler/syntax/preprocessor.lam`). Semantic = AST-shape problem;
   preprocessor = purely textual problem.
2. Add a new `kind` string (e.g. `"shadow"`, `"unreachable"`) so
   future filters / IDE categorisations can group diagnostics.
3. Write the positive case **and** the negative case in
   `tests/semantic/cases/`.
4. Check that the LSP surfaces it — `compiler/tooling/lsp.lam` already
   forwards semantic-checker errors, so usually no code change is
   needed, but confirm with a hand-run of the LSP.

---

## Documentation Obligations

A change is incomplete if one of these is out of sync. Reviewers
will bounce PRs that don't match.

| You changed… | Then you update… |
|--------------|------------------|
| Lam syntax | `docs/SYNTAX.md` |
| Compiler pipeline layer | `docs/TRANSPILATION.md` (when lowering changed) |
| Stdlib module | Top-of-file docstring + `docs/stdlib.md` |
| User-facing feature | `README.md` (only for headline changes) |
| Benchmark suites | `benchmarks/README.md` |
| Test format | The README of the suite you touched |
| VS Code grammar | `vs-code-extension/.../package.json` bump + README note |

### Documentation examples are tests

`tests/tests/test_doc_examples.py` (in the `unit` suite) builds every Lam
code block of `docs/*.md` and `README.md` — a fence whose info string starts
with `lammergeier` or `lam` — with the working-tree compiler:

- A block with a top-level `func main` is built as is. Any other block is
  completed into a program: its top-level declarations (`from` / `import`,
  `func`, `class`, `interface`, decorators, `const`, `go!`) stay at the top
  level and its other top-level lines become the body of `func main()`.
- **Expected output.** A `# Output:` comment line followed by comment lines
  (`# ` stripped; a bare `#` is an empty line) is the exact standard output:
  the program is run and compared. A ```` ```text ```` block right after the
  Lam block whose first line runs it (`$ lamc main.lam --run`) is read the
  same way. Keep the output deterministic (no time, randomness, network or
  files the block does not create).
- **Markers** after the language name:
  - ```` ```lammergeier fragment ```` — not checked: an excerpt that needs
    code from elsewhere (`srv`, `db`, a class defined in another block), a
    placeholder (`{ ... }`), an external package (`@lam/vulture`) or a
    signature listing. Prefer a complete example when it stays short.
  - ```` ```lammergeier error ```` — must be rejected by `lamc` with a Lam
    diagnostic (not an internal compiler error). Each `# error: <message>`
    (or `// error: ...` in a `go!` block) comment must appear in the
    diagnostics; a trailing `...` elides the rest of the message.

```bash
python3 tests/tests/test_doc_examples.py                        # every block (about 20 s)
python3 tests/tests/test_doc_examples.py --filter SYNTAX.md:127 -v
python3 tests/tests/test_doc_examples.py --list                 # how each block is checked
python3 tests/tests/test_doc_examples.py --show stdlib.md:443   # the program built for a block
```

A failing block is a documentation bug (fix the example) or a compiler bug
(report it with the block as the reproducer); mark a block `fragment` only
when it cannot be made complete.

---

## AI-Assisted Contributions

AI pair-programmers are welcome. They must follow the same
workflow as a human contributor — with two extra rules:

1. **Every AI-drafted diff must be read, reasoned about, and
   tested before commit.** Treat AI output as a senior-engineer
   colleague's *draft*, not as the final artefact.
2. **No "looks right" merges.** If you can't explain every line
   of the diff, you're not ready to land it. Roll it back, ask the
   assistant for a narrower edit, or switch to a manual
   implementation.

Good AI prompts for this codebase tend to:

- Quote the exact file + line range being modified.
- Quote the expected shape of a test.
- Specify "minimal-diff" explicitly.
- Ask for reasoning about edge cases (empty input, unicode,
  error paths) before the edit.

---

## Anti-Drift Rules

These are the mistakes that make a language feel patchy. Don't:

- Invent syntax without documenting it the same PR.
- Add behaviour without at least one positive + one negative test.
- Introduce stdlib names that break the camelCase / PascalCase
  rules above.
- Leave documentation behind the implementation.
- Make architectural changes (new pipeline stage, new cache,
  parallel variant of an existing file) without a one-paragraph
  justification in the PR.
- Ship "it works but the error message is bad" — the error
  message IS part of the feature.

When uncertain, prefer:

- Simpler syntax over cleverer syntax.
- A smaller change that's correct over a bigger one that's fast.
- Clearer documentation over more documentation.
- Stronger tests over more tests.

---

## Pull Request Checklist

Before opening the PR:

- [ ] The change has a one-paragraph framing (what / why / non-goals).
- [ ] The implementation is in the correct pipeline stage.
- [ ] Grammar changes (if any) come with parser smoke-tests.
- [ ] Semantic / transpiler / runtime changes each come with tests.
- [ ] New features ship with ≥10 tests from simple to composed.
- [ ] Bug fixes ship with a regression test that previously failed.
- [ ] Stdlib additions follow the camelCase + `LAMMERGEIER.*` rules.
- [ ] The compiler is rebuilt (`sh scripts/build-compiler.sh`) if
      `compiler/` changed, and `sh scripts/test.sh` is green.
- [ ] For performance-sensitive changes, benchmarks run clean and
      before/after numbers are in the PR description.
- [ ] `docs/SYNTAX.md` / `docs/stdlib.md` / module docstrings updated.
- [ ] `README.md` updated only if the change is headline-worthy.
- [ ] No unrelated files touched.
- [ ] No commented-out code or stray `print(...)` debugging.
- [ ] Error messages have a three-line source snippet + backticked
      symbols + (when applicable) a did-you-mean suggestion.

---

## Suggested PR description template

```
## Summary
<one-paragraph what + why>

## Implementation notes
<which pipeline stage(s) changed and why>

## Tests
<which suites were updated, which cases were added>

## Docs
<docs/SYNTAX.md / docs/stdlib.md / README.md sections touched>

## Performance
<benchmark before/after, only for perf-sensitive changes>

## Non-goals
<what this PR deliberately does NOT do>
```

---

## Final Note

Lammergeier grows intentionally. Every contribution should improve
not just the codebase but the clarity, reliability, and usability
of the language itself. That's the only rule you really need to
remember.

Thanks for helping build it well.
