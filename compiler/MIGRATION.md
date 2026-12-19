# Migration: the compiler rewritten in Lammergeier

Done: `lamc` is written in Lammergeier, with no Python and no `lark`
dependency (the Lark parser is ported too, `compiler/lark`). The Python
compiler was the reference of the differential tests during the port, then
deleted (step 14; it stays in the history). Building `lamc` from source
needs a compiler: a `lamc` binary, or from scratch the pinned bootstrap
release (`compiler/BOOTSTRAP`, `scripts/bootstrap.sh`): since 5.0.0 a
previous native release, downloaded as the Go source it generated for itself
and built with Go (the first native build was bootstrapped by the Python
release 4.16.0), like an existing C compiler builds GCC.

This file is the record of the migration: the plan, the status, the porting
conventions and what the port found (the status table was updated as each
step was completed).

## 1. Analysis of the current implementation

### Size

| Part | Python lines | Notes |
|---|---:|---|
| `compiler/*.py` + `compiler/visitors/*.py` | 66,412 | 59 modules, ~2,500 functions, ~150 classes |
| `lammergeier.lark` | 527 | LALR(1) grammar |
| `lark` (used subset of lark 1.3.1) | ~3,500 of 8,600 | grammar loader, LALR analysis, contextual lexer, LALR runtime, tree builder |
| stdlib `lib/*.lam` | 24,384 (Lam) | unchanged by the migration |
| tests | 18,706 (Python) + ~1,800 `.lam` cases | runners drive `lamc` as a subprocess |

Largest modules: `semantic.py` 14,392, `visitors/expressions.py` 8,042,
`lammergeier.py` 4,938 (driver, CLI, text passes), `lsp.py` 3,408,
`transpiler.py` 3,303, `visitors/statements.py` 3,226, `install_cli.py` 3,206,
`visitors/helpers.py` 2,385.

### Pipeline (`lamc build file.lam`)

1. Text passes (`preprocess_for_parse`, lammergeier.py): dict-destructure
   diagnostics, markup literals, `LAMMERGEIER.*` aliases, doc comments, `go!`
   extraction, f-string quote protection, multi-line strings, dict destructuring,
   single-statement blocks, automatic semicolons, empty blocks.
2. Parse: Lark LALR with `propagate_positions`, parser tables cached on disk.
3. Module graph: `WorkspaceIndex` (stdlib → extlibs → project), import walk,
   namespacing plans (renames on name clashes, trees rewritten in place).
4. Semantic checks of the program and of every imported module
   (`SemanticChecker` = 5 mixins, 14k lines), constant folding.
5. Metadata harvest (class fields, signatures, generics) across modules.
6. Transpilation to Go (`GoTranspiler` = 11 mixins over the Lark tree), per
   library (cached, parallel in worker processes) and for the main module.
7. Link check of the generated Go, `go.mod` synthesis, `go build`, error mapping
   back to Lam lines through `//line` directives.

Tooling around it: `fmt`, LSP server, `install`/`publish`/`tidy`/`verify`/... (package
manager with a hand-written TOML parser), `dev` (watcher), `migrate`, `doctor`,
`apidiff`, `cache`.

### How the compiler uses Lark

Only `Lark(grammar, parser="lalr", start="file_input", propagate_positions=True)`,
`parse`, `save`/`load`, `Tree` (`data`, `children`, `meta`, `iter_subtrees`,
`iter_subtrees_topdown`, `find_data`, `find_pred`, `scan_values`, `pretty`),
`Token` (`type`, value, `line`, `column`, `end_line`, `end_column`) and the
exceptions `UnexpectedToken` / `UnexpectedCharacters` (`line`, `column`, `char`,
`allowed`, `expected`, `token`). No transformers, visitors, Earley, interactive
parser or post-lexer. The diagnostics depend on Lark's exact behaviour: the
anonymous terminal names (`__ANON_0`..`__ANON_27`, hard-coded in
`syntax_errors.py`), the contextual lexer's per-state terminal sets, the
`expected` sets, `None` placeholders of `[x]`, `?rule` inlining, positions.

The grammar's terminals use regex features Go's RE2 lacks: lookahead
(`NAME`, `COMMENT`, `PRIVATE_FUNC`, `STATIC_FUNC`, `_MATCH_KW`, `DEC_NUMBER`),
negative lookbehind (`STRING`, `LONG_STRING`, `FSTRING`, `FSTRING_LONG`), lazy
quantifiers, Unicode `\w` / `\s`. Lark also needs the min/max width of every
regex (`sre_parse.getwidth`) to order terminals. The port therefore includes a
Python-`re`-compatible backtracking regex engine.

### Python features that do not map directly to Lam

| Python | Lam replacement |
|---|---|
| Dicts iterate in insertion order (relied on everywhere: emission order, merges) | Lam `dict` is a Go map (unordered): `OrderedMap` support class wherever a dict is iterated; plain `dict` only for lookups or sorted iteration |
| Sets iterate in hash order (sorted before output) | `set` for membership, `sorted(...)` or an ordered set before iterating |
| A list passed to a function grows in the caller | Slices: return and reassign, or keep the list in a class field (`warning[list-param]` catches it; the port builds with `strict = true`) |
| `KeyError` on a missing dict key | Missing typed-dict key reads the zero value: test `k in d` first |
| `getattr(self, f"_visit_{node.data}")` dispatch | `match` / `if` chains on `node.data` (one dispatch function per visitor) |
| Mixin classes sharing `self` (11 for `GoTranspiler`, 5 for `SemanticChecker`) | One class per component, split across modules as free functions over an explicit context object |
| Attributes set on Lark nodes (`_lam_markup_kind`, `_lam_inferred_type`, `_lam_index_bounds`) and `id(node)` maps | Explicit fields on the Lam `Node` class, and a stable node id assigned at parse time |
| `self.__dict__[...]` memo caches, `SimpleNamespace` bags | Explicit fields / classes |
| `pickle` caches (trees, harvest snapshots, parser tables) | A compact text serialisation per kind |
| `multiprocessing` worker pools | Sequential first; goroutines (`async`) later — results are merged in module order by design, so output does not depend on the worker count |
| `re` patterns with lookaround/backreferences (~25 sites) | Hand-written scanners, or `lark.regex` (the Python-compatible engine of the port) |
| `ast.literal_eval`, `difflib.get_close_matches`, `xml.dom.minidom`, `urllib`, `tarfile` | Small Lam ports (literal evaluator, SequenceMatcher ratio, minimal XML well-formedness checker); `lamhttp`, `lamcompress` |
| Tracebacks for internal-compiler-error reports (`ice.py`) | Lam exception handler around each phase |

## 2. Layout

The Lam compiler is a Lammergeier project in `compiler/` (its own
`lamlib.toml`, strict builds), each module next to the Python module it
replaces (`compiler/typesys.lam` beside `compiler/typesys.py`; modules are
imported flat: `from typesys import parseType`):

```
compiler/
  lamlib.toml         project manifest (name "lamc", [build] strict = true)
  MIGRATION.md        this plan
  *.lam               the compiler modules (one per Python module; *.py: the reference, deleted at step 14)
  lark/               the Lark port, package `lark` (from lark import Lark, Node, Tree, Token, ...)
    regex.lam         Python-re compatible engine (lookarounds, groups, sub/finditer/split), widths
    tree.lam          Node (base), Tree, Token, Meta
    grammar.lam       Symbol, Rule, RuleOptions, Pattern, TerminalDef
    load_grammar.lam  .lark text -> rules and terminals (EBNF -> BNF, templates, anon terminals)
    analysis.lam      LR(0) item sets, LALR(1) lookaheads (DeRemer-Pennello), tables
    lexer.lam         BasicLexer, ContextualLexer, keyword callbacks
    parser.lam        LALR runtime, parse-tree builder, position propagation
    exceptions.lam    UnexpectedInput, UnexpectedCharacters, UnexpectedToken, GrammarError
    lark.lam          Lark facade: build from grammar, parse, save/load of the tables
  cmd/
    lamc.lam          the compiler's entry point
    larkbench.lam     Lark port driver (differential tests, parser benchmark)
  tests/              Lam side of the differential tests (test_<module>.lam)
tests/port/           Python side of the differential tests, run_all.sh, stub generators
build/                binaries (git-ignored): build/lamc, build/larkbench, build/test_*
```

Build: `sh scripts/build-compiler.sh` (or `cd compiler && ../lamc build
cmd/lamc.lam -o ../build/lamc`).

Tree representation: `Tree` and `Token` are subclasses of `Node`, which holds
every field (`data`, `children`, token `value`, positions). `children` is
`list[Node]` (a `None` element is a `[x]` placeholder). Field access through
`Node` is a direct struct access in the generated Go; `isinstance(c, Token)` /
`isinstance(c, Tree)` keep Lark's tests. Token values are plain `str`; Python's
`token == "x"` becomes `tok.value == "x"`.

## 3. Bootstrap

* **Now** (porting): the Python compiler of this checkout (`./lamc`) builds the
  Lam compiler into `build/lamc` (`scripts/build-compiler.sh`). The differential
  tests compare each Lam module with the `.py` module beside it.
* **Fixed point** (step 12): `build/lamc` builds the same sources into
  `build/lamc-stage2`; both generate byte-identical Go for the compiler itself
  and for every test program.
* **After the switch-over** (step 14): the repository has no Python.
  `scripts/build-compiler.sh` builds with `LAMC_BOOTSTRAP` (an installed `lamc`
  binary), else the existing `build/lamc` (the compiler rebuilds itself), else
  the pinned bootstrap compiler of `compiler/BOOTSTRAP` (`scripts/bootstrap.sh`).
  `./lamc` and `install.sh` run the native binary.
* **The pinned bootstrap, until 5.0.0**: the last Python release, 4.16.0,
  which `scripts/bootstrap.sh` extracted from this repository's git history
  (it needed Python 3.10+ and `lark` for that build only). It bootstrapped the
  first native build.
* **Since 5.0.0**: every release publishes, as a GitHub release asset,
  `lamc-<version>-go.tar.gz` (`scripts/release-bootstrap.sh`, from
  `build/lamc`): the Go source the compiler generated for itself
  (`compiler/cmd/lamc.lam` and `compiler/cmd/lammergeier_lsp.lam`, one Go
  module each under `go/lamc` and `go/lsp`), with `lammergeier.lark`, `lib/`,
  `LICENSE`, `NOTICE`, `README.md` and a `build.sh` that builds `bin/lamc` and
  `bin/lammergeier-lsp` with Go 1.24+ alone (about 30 s). `compiler/BOOTSTRAP`
  pins the version and the URL of that archive, the previous native release
  (5.0.0 itself at first); `scripts/bootstrap.sh` downloads it to
  `~/.lammergeier/bootstrap/` (`LAMC_BOOTSTRAP_DIR`; `LAMC_BOOTSTRAP_ARCHIVE`:
  a local copy, offline) and builds it. No Python, no `lark`, no git history.
  The pin is raised when the compiler's sources start using a newer release's
  features. The same archive lets Docker/CI images build `lamc` without a
  checkout (`docs/installation.md`, "Docker and CI").
* **`lamc doctor`** (native, `compiler/doctor.lam`, tested by
  `tests/tests/test_doctor_native.py`): reports the compiler binary and its version, the
  compiler root (`lammergeier.lark`, `lib/`), Go, the cache, PATH, the
  extension, the project; no Python or `lark` check. It also reports the
  bootstrap compiler used to rebuild `lamc` from source (`LAMC_BOOTSTRAP` or
  the `lamc` on PATH, and whether it is a native binary or the Python 4.16.0
  release, whose interpreter and `lark` it then checks), as information, not
  a requirement.

## 4. Verification strategy

Every layer is verified differentially against the Python implementation on the
same inputs, then the existing black-box suites run against the Lam binary:

| Layer | Oracle | Corpus |
|---|---|---|
| regex engine | Python `re` (`match`, `fullmatch`, widths) | grammar terminals + generated patterns/strings |
| Lark port | Python `lark`: canonical tree dumps with positions, error class/line/column/expected sets, terminal and anon-name tables | every `.lam` file of this repo and of the sibling repositories (preprocessed), plus mutated (broken) sources |
| text passes | `preprocess_for_parse` output, go-block maps, diagnostics | same corpus |
| semantic checker | stderr diagnostics | `tests/semantic`, `tests/syntax` (via `LAMC_BIN`) |
| transpiler | `--emit-go` output, byte for byte | every test program, the stdlib, the compiler itself |
| driver | the core, import and unit (black-box) suites | `LAMC_BIN=build/lamc sh scripts/test.sh ...` |

White-box Python unit tests (`test_typesys.py`, `test_typed_ir.py`, ...) get Lam
counterparts with `lamtest` when their module is ported.

## 5. Phases and status

| # | Step | Status |
|---|---|---|
| 0 | Analysis, plan (this file) | done |
| 1 | Baseline benchmarks: compiler front-end and full build, runtime, parser (`benchmarks/results/*-4.16.0-48d6612.txt`, `parser-*-5fa2100.txt`) | done |
| 2 | Lark port: regex engine | done |
| 3 | Lark port: grammar loader, LALR tables, contextual lexer, LALR runtime, tree builder, save/load of the tables, the `re` module API | done |
| 4 | Lark port: differential tests vs Python lark, parser benchmark of the port | done |
| 5 | Compiler layer 0: version, diagnostics, constants (+ difflib), typesys, ast nodes (source map: with step 6) | done |
| 6 | Compiler layer 1: text passes (`preprocess_for_parse` and its passes, fstrings, markup but `xml_template_error`, preprocessor, source map) | done |
| 7 | Compiler layer 2: modules (+ `paths`: pathlib semantics), ast_builder, typed_ir, narrowing, safe_nav, index_bounds, comparable_params, link_symbols, namespacing | done |
| 8 | Compiler layer 3: syntax errors, constant folding, the semantic checker + 5 mixins (`semantic_state.lam`, `semantic_part1..6.lam`, `semantic.lam`): every diagnostic and type annotation identical on the 3,883 corpus files (`tests/port/test_semantic.py`) | done |
| 9 | Compiler layer 4: the transpiler + visitors (`transpiler_state.lam`, `transpiler_part1..11.lam`, `transpiler.lam`): identical Go and transpile diagnostics for the 3,883 corpus files (`tests/port/test_transpile.py`); harvest, lib_transpile and the build pipeline: see step 10 | done |
| 10 | Compiler layer 5: the driver (`lammergeier.lam`: CLI, front end, semantic stage; `build_imports.lam`; `build_pipeline.lam` + `lib_transpile.lam` + `harvest.lam`: library resolution, harvest, namespacing, transpiles, go.mod, `go build`, `--run`, caches, timings) | done |
| 11 | Every suite green against `build/lamc`: core 919 passed (3 service-backed skipped), semantic 822, transpile 80, syntax 36, import 70, lsp 68, unit (Python black-box tests + `compiler/tests/unit/test_*.lam`) | done |
| 12 | Fixed point: `build/lamc` generated the same Go for its own sources as the Python compiler (207k lines), and rebuilds itself identically (checked after every change since); benchmarks vs the baselines: `benchmarks/results/*-70f2bff.txt`, `compiler-*-9001d87.txt` (the 10k-line program: 3.5 s cold vs 12.4 s, the parser 20x faster, runtime unchanged) | done |
| 13 | Tooling: doctor (native checks and the bootstrap report, §3), fmt, migrate, package manager, dev, timings, apidiff, the language server (`lsp.lam`, `cmd/lammergeier_lsp.lam`: tests/lsp 68/68, identical answers on the corpus) | done |
| 14 | Switch-over: `./lamc` / `bin/lammergeier-lsp` run the native binaries, `install.sh` builds them, bootstrap from the pinned Python release (`compiler/BOOTSTRAP`, `scripts/bootstrap.sh`); `compiler/*.py` and the differential tests (`tests/port/`) deleted; the unit tests that imported the Python compiler became Lam unit tests or black-box tests; docs and website mirror; the bugs the port had reproduced fixed (§10) | done |

Not ported: the front end's parse-tree cache (`frontend.py`; the native
compiler parses every module of a build, ~1 ms per 1,000 lines: ROADMAP.md
"Parse-tree cache" records the measurements and the choice). The worker
processes (`workers.py`, `imported_checks.py`) were redone for 5.0.0 as build
workers (`lamc --build-worker`, results handed over through the cache:
docs/TRANSPILATION.md).

Estimated size of the Lam implementation: Lark port ~4-5k lines, compiler core
(steps 5-10) ~55-65k lines, tooling (step 13) ~10k lines.

## 6. Porting conventions

One Lam module per Python module, same names (`compiler/typesys.py` →
`compiler/typesys.lam`, imported as `from compiler.typesys import ...`),
same function and class structure and order, so the two can be read side by
side. Python names become camelCase (`render_type` → `renderType`); module-level
functions become static methods of a class named after the module's role when
that reads better (Lam has free functions too). Keep the Python comments and
docstrings (as `#` comments) where they explain behaviour.

Build and test from `compiler/` (the project root, `lamlib.toml`, strict mode):
`../lamc build tests/test_<x>.lam -o ../build/test_<x>`. Every module is
checked by a differential test: `compiler/tests/test_<x>.lam` prints
canonical results, `tests/port/test_<x>.py` prints the same from the
Python implementation, and the outputs must be identical on the corpus (all
`.lam` files of the repository and the sibling projects).

| Python | Lam |
|---|---|
| `isinstance(x, Tree)`, `x.data`, `x.children` | the same (`from lark import Node, Tree, Token`); children are `list[Node]`, `None` is a placeholder |
| `str(tok)`, `tok == "x"`, `tok in (...)` | `tok.value`, `tok.value == "x"` (a `Tree` compared to a string is just `false`) |
| `tree.meta.line`, `tok.line` | the same (`meta.hasStart` for Python's `hasattr(meta, "line")`) |
| `dict` that is iterated (`for k in d`, `.items()`, `.keys()`, `list(d)`) | `OrderedMap[K, V]` (`from compiler.py import OrderedMap`); a plain `dict` only for lookups |
| `set` that is iterated | `sorted(...)` when Python sorts it, else `OrderedSet[T]` |
| `d[k]` raising `KeyError` | `k in d` first: a missing key of a Lam dict reads the zero value |
| a list passed to a function that grows it | return the list and reassign, or a field of an object: Lam lists are slices (`warning[list-param]`) |
| `xs[a:b]` kept while the list grows | copy it (`[x for x in xs[a:b]]`): a Lam slice shares storage |
| `s.find(x, i)`, `s.rfind`, `s.startswith(x, i)` | `Py.find`, `Py.rfind`, `Py.startsWithAt` |
| `s.strip()`, `s.split()`, `s.splitlines()`, `str.isspace/isalnum/isidentifier` | `Py.strip`, `Py.splitWs`, `Py.splitlines`, `Py.isspace` ... (Lam's `trim`, `split`, `splitLines` differ) |
| `repr(s)` of a str | `Py.repr(s)` |
| `re.compile(p).search(s)`, `m.group(1)`, `re.sub`, `finditer`, `split` | `from lark.regex import Re, Regex, Match` (Python `re` semantics, positions in code points; an unmatched group is `""`, test `m.matched(1)`) |
| tuples returned and unpacked | a small class: unpacking a tuple returned by a function does not build (§10); `t[0]` on a `tuple[...]` local works |
| `None` for "no value" of `str` / `int` | `""` / `-1` (or a flag) — value types cannot be `None` |
| exceptions | classes thrown with `throw`, caught by type; never name a class like a builtin exception (§10) |
| `getattr(self, "_visit_" + node.data)` | `if` / `elif` chains on `node.data` |
| mixins sharing `self` | one class, its methods split across modules as static functions taking the object |

Lam reminders: fields are declared on their first assignment in `init`
(`self.x: int = 0`), never first inside an `if`; `cls` is not a parameter
name; conditions must be `bool`; no truthiness, no `sum`/`any`/`all` builtins
(`xs.any(lambda x: ...)`), list methods are `append pop extend insert sort map
filter reduce any all foreach`; drop a value with `_ = f()` (strict mode).

### The semantic checker and the transpiler (steps 8-9)

Each is one Python class assembled from mixins whose methods call each other
through `self`: `SemanticChecker` (605 methods, ~13,900 lines with its 5
mixins) and `GoTranspiler` (11 mixins, ~18,000 lines). Lam has no partial
classes, and one worker cannot port 14,000 lines in one go, so:

1. **Skeleton** (one worker): `semantic_state.lam` holds the shared types
   (`SemanticError`, `_Scope`, `_CallableSig`, ...), the module-level
   functions, and `class CheckerState` with every field (the 56 `self.x`
   attributes plus the `__dict__` memos) and one stub per method with its final
   Lam signature (82% of the parameters and 95% of the returns are annotated
   in Python: generate the stubs from the AST, then review), body
   `throw NotImplementedError("<method>")` (stub parameters prefixed with `_`
   for strict mode; overrides keep the real names).
2. **Parts** (parallel workers): each ports a contiguous range of methods into
   its own file, `class CheckerPartN(CheckerState)`, overriding the stubs.
   Every call goes through the stubs, so each part builds alone.
3. **Assembly**: the parts are chained (`CheckerPart2(CheckerPart1)`, ...) and
   `SemanticChecker` is the last; virtual dispatch reaches each method wherever
   it is implemented (checked with a three-level probe: a part-1 method calls
   a stub implemented in part 2). Merging parts into fewer classes is a later
   cleanup.
4. **Verification**: a differential dump of every diagnostic of every corpus
   module (Python `check_source` vs the port), then `tests/semantic` through
   `LAMC_BIN` once the driver calls the checker.

The transpiler follows the same plan (`transpiler_state.lam`, `GoTranspiler`
parts), verified by byte-identical `--emit-go` output on every test program,
the stdlib and the compiler itself, then the core suite through `LAMC_BIN`.

## 7. Benchmarks to compare

* `sh scripts/bench.sh parser --lam-bin build/larkbench`: Lark port vs
  Python lark on the same preprocessed corpus (grammar build, load, parse).
* `sh scripts/bench.sh compiler --front-end --lamc build/lamc` (and
  without `--front-end`): the Lam compiler vs the Python one, phase by phase.
* `sh scripts/bench.sh runtime`: must not change — the generated Go is identical.

## 8. Risks

* Output parity depends on Python ordering semantics (dict insertion order,
  sorted sets, `repr()` in cache keys): every iterated dict must be ordered.
* `difflib` suggestion heuristics and `ast.literal_eval` edge cases must match
  for diagnostics to stay identical.
* Compile time of a ~60k-line Lam program with the Python compiler (~1,200
  lines/s cold, ~1 minute per stage-1 build): keep modules small so the library
  cache helps.
* Lam limitations met while porting are fixed in the Python compiler first
  (test-first, as for any compiler change) so both implementations agree.

## 9. Results so far

### Lark port (`compiler/lark`, ~4,000 lines of Lam)

Verified with `python3 tests/port/lark_diff.py` (build `build/larkbench`
with `cd compiler && ../lamc build cmd/larkbench.lam -o build/larkbench`):

* compiled grammar (every terminal with its pattern and width, every rule
  with alias, options and placeholders), LALR table (1,123 states) and the 236
  contextual lexers: identical to Python lark's;
* trees with every position: identical on 4,658 preprocessed `.lam` files of
  this repository and the sibling projects, and on 3,000 mutated (broken)
  sources: same error class, line, column, token and expected terminals;
* regex engine: same results as Python `re` on 215 patterns at every position
  (`larkbench regex tests/port/data/regex_cases.json`), and the `re` module
  API (`Re.search` / `sub` / `finditer` / `split` / groups / templates) on the 193
  patterns of the Python compiler over 134 source lines (`larkbench reapi
  tests/port/data/reapi_cases.json`): what the compiler port uses for its
  `re` calls.

Parser benchmark (`sh scripts/bench.sh parser --lam-bin build/larkbench`):

| | Python lark 1.3.1 | Lam port | speed-up |
|---|---:|---:|---:|
| grammar build (LALR + lexers) | 506 ms | 139 ms | 3.6x |
| parse generated-large (10,207 lines) | 1,585 ms | 116 ms | 13.7x |
| parse the stdlib (56 files, 20,674 lines) | 724 ms | 99 ms | 7.3x |

### The Lam `lamc` (front end)

`sh scripts/build-compiler.sh` builds it into `build/lamc`;
`LAMC_BIN=build/lamc /usr/bin/python3 tests/syntax/run_syntax_tests.py`
passes all 36 syntax cases, and `--emit-ast` prints the same trees as the
Python compiler (checked on 300 test programs). Front end (read, preprocess,
parse, print the tree) of an 11,210-line program: 0.23 s against 2.70 s for
the Python compiler (11.7x). Other commands stop with a clear message until
the semantic checker and the transpiler are ported.

### Compiler modules ported so far

| Module | Lam lines | Differential test (identical output) |
|---|---:|---|
| `py.lam` (Python semantics support) | 640 | `tests/port/test_py.py` |
| `version`, `constants`, `difflib` | 1,306 | `tests/port/test_constants.py` (460,746 lines: every table, the message builders on 969 names, 453,646 expressions), `tests/port/test_difflib.py` (31,704 lines) |
| `typesys`, `ast_nodes` | 1,012 | `tests/port/test_typesys.py` (578,322 lines: 458,880 type subtrees of the corpus, `is_assignable` matrices, with and without a subclass hook) |
| `diagnostics`, `syntax_errors` | 1,058 | `tests/port/test_syntax_errors.py` (23,829 inputs, 12,997 with a syntax error; every reachable hint) |
| `narrowing`, `safe_nav`, `index_bounds` (exact integers like Python's), `comparable_params` | 2,577 | `tests/port/test_narrowing.py` (510,114 lines over the corpus: every condition, branch, binding, bound, type-parameter set and `?.` rewrite) |
| `semantic_consts` (constant folding, exact integers) | 1,205 | `tests/port/test_semantic_consts.py` (every corpus file plus generated arithmetic around and past the 64-bit limits: 8,153 diagnostics) |
| `modules`, `ast_builder`, `typed_ir`, `paths` | 2,749 | `tests/port/test_modules.py` (667,619 lines: AST, facts and typed IR of the corpus; 12 workspace indexes over this repository and the sibling projects, 2,820 modules, 12,030 lookups with and without the filesystem memo) |
| `link_symbols`, `namespacing` | 2,592 | `tests/port/test_link_symbols.py` (the `--emit-go` output of the 889 test programs, 44 MB), `tests/port/test_namespacing.py` (4,852 programs with their module graphs, 3,341 of them generated with deliberate name clashes: plans, rewritten trees, renamed `go!` blocks) |
| `preprocess`, `preprocessor`, `fstrings`, `markup`, `source_map`, `parse_input` | 3,804 | `tests/port/test_preprocess.py` (4,658 corpus files, 23,500 mutants, 1,839 strings from the Python tests; `--extras` covers the f-string and markup functions the pipeline does not call); 5-10x faster than Python |

`sh tests/port/run_all.sh` builds every test program, prepares the corpus
(every `.lam` file next to the repository, preprocessed) in `/tmp/lam-port`
and runs every differential test above plus the syntax suite against
`build/lamc` (about 10 minutes; `run_all.sh lark pre` runs only some
groups). Each test's docstring shows how to run it alone.

## 10. Lam issues found during the migration

### Fixed in the Lam compiler (each with a regression test)

The port reproduced the Python compiler exactly, bugs included; after the
switch-over these were fixed in the Lam sources:

* **Silent miscompiles**: `for x in self.m()` (or a comprehension) over an
  inherited method returning a `set` / `dict` iterated the values
  (`classes/test_inherited_container_iteration.lam`); a local named `r`
  assigned in a `catch` kept its old value (`errors/test_catch_keeps_local_r.lam`);
  a method value of a base-typed reference bound the base method
  (`classes/test_method_value_virtual.lam`); `[x for j in range(f())]` called
  `f()` once per element (`control_flow/test_comprehension_range_bound_once.lam`).
* Inherited members were resolved only two modules deep (the parts imported
  every ancestor): `classes/test_inherited_chain_modules.lam`.
* Go that did not build: `for n in a - b` over a set expression; `for x in
  (e as C).field` then `x as Sub`; a comprehension over an imported class's
  static dict; `["a"] + self.tail()`; `d[sub]` on a `dict[Base, V]`; `b[0] == c`
  (byte vs int); a lambda assigned to an imported static function field; a
  local named `go` in a `try`; a class and a function differing by the case of
  their first letter, renamed for a cross-module clash; a raw string `r"ab"`;
  `"\'"`; three quotes inside a double-quoted string; a user function named
  like a builtin (`json`, `len`, ...), which now shadows it.
* The checker now rejects `r.ok` (a method used as a value in a condition:
  call it) and `e.message` on a caught builtin exception (its value is its
  text), counts `x as Tree` as a use of the import, accepts `x == None` on
  `A | B | None`, and catches a program class named like a builtin kind
  (`catch ParseError as e`).
* Grammar: an identifier starting with `func` at a statement start parses
  (`FUNC.2: /func\b/`).
* `list.sort(compare=...)` is stable (`sort.SliceStable`).
* Nesting deeper than 500 levels ends with "the program nests too deeply for
  lamc" instead of a stack overflow (the parser counts tree depth).

### Open (language behaviour, or not fixed yet)

* A slice shares the list's storage (Go semantics, unlike Python): see
  docs/SYNTAX.md "Slices share the list's storage" (`xs[:]` copies).
* Unpacking a tuple returned by a function (`a, b = pair()`, `for a, b in xs`
  over `list[tuple[...]]`) may generate Go that does not build: the compiler
  sources return small classes instead.
* A field first assigned inside an `if` branch of `init` is not a field
  (`unknown member`): declare it unconditionally first.
* A parameter named `cls` is taken for the receiver; a parameter named `base`
  hides the parent-class alias in `init`; `static` and `private` cannot name
  locals.
* `if obj.method(x) {` where the method returns a class instance passes the
  checker and generates Go that does not build.
* `for b in bytes(text)` types `b` as `bytes` (works through a `bytes` local).
* `catch Oops {` (no `as`) binds a variable named `Oops`: write `catch Oops as _e`.

### Python compiler issues found by the differential tests

* `SemanticChecker._fstring_slot_tree` returned `copy.deepcopy` of a cached
  slot tree, which shares Lark's `Meta` objects: placing the copy moved the
  cached tree too, so a slot text seen before in the process (another module
  of the build, the same slot twice) was reported at a shifted column. Fixed
  in Python (the metas are copied); the port never shared them.
* `index_bounds._Analysis.known_bounds` walks a set in hash order and `inf * 0`
  gives `nan`, so a local's bound can depend on `PYTHONHASHSEED`
  (`tests/tests/cases/control_flow/test_loops2.lam`, local `prod`). Latent: the
  generated Go is the same under 8 seeds. The port walks names in first-binding
  order; `tests/port/test_narrowing.py` pins that order in the Python reference.
  Fix in Python: `known = {n: _INF for n in by_name if n not in excluded and n not in bad}`.
