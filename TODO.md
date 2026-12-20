# TODO: after 5.0.0

Work point by point (AGENTS.md "TODO.md workflow"): each point is one atomic
change, verified and committed on its own before the next one starts.

**Verification for every point** (unless stated otherwise):

- `sh scripts/test.sh` green (all suites);
- the compiler rebuilds itself to a fixed point
  (`build/lamc` and the compiler it builds emit the same Go for `compiler/cmd/lamc.lam`);
- refactors (phase C) and optimisations (phase D): the golden snapshot of C0
  is identical before and after (generated Go and diagnostics);
- optimisations: `sh scripts/bench.sh compiler` before/after, results committed.

---

## A. Test what has not run under 5.0 yet

- [x] **A1. Race suite:** `sh scripts/test.sh race`; fix what fails (test first).
- [x] **A2. Canaries:** `sh scripts/test.sh canaries` (every program of Luxyt,
  managed-file-transfer and the 17 packages, built with the working tree).
  Done: race 104 passed; canaries (now also the projects' tests/unit and
  tests/integration programs) all built. Left: `@lam/keyring`'s interop
  tests import `mft.security.SecretBox`, which managed-file-transfer no
  longer has (`lib/mft/infra/security.lam`); they are skipped with a note
  (fix or drop them in a keyring release).
- [x] **A3. Generative fuzzer:** `python3 tests/fuzz/lamfuzz.py --mode gen
  --count 2000 --jobs 8` (and its other modes); every finding becomes a
  regression test plus a fix. Done: gen 3000, mutate 2000, bytes 1000 all
  pass after 13 compiler fixes (programs the checker accepted that failed in
  `go build`); the twin now follows the documented evaluation order (Go's:
  docs/SYNTAX.md "Evaluation order").
- [x] **A4. Service-backed tests:** the 3 skipped core tests with a disposable
  PostgreSQL (CONTRIBUTING.md "End-to-end tests"); `@lam/memcached`'s
  service tests against a memcached on a free port (not satellus' 11211).
  Done: the 3 core tests pass against a disposable PostgreSQL (the whole core
  suite too); `@lam/memcached` 7/7 against disposable memcached servers
  reached through a network namespace, because its runner and tests hard-code
  `localhost:11211` / `11212` (an address variable in the package would avoid
  that: `LAM_TEST_MEMCACHED_ADDR`, for a later package release).
- [x] **A5. Clean-room install, no Python:** in a `golang` container without
  Python: clone tag 5.0.0, `./install.sh --prefix /opt/lam --no-editor`,
  build and run hello world; the archive-only recipe of docs/installation.md
  "Docker and CI".
- [x] **A6. Registry image:** build `tools/registry` (its Dockerfile changed:
  own `manifest.py`), health check, `lamc publish` / `lamc install` against it.
- [x] **A7. Editor extension:** `npm install && npm run build` in
  `vs-code-extension/lammergeier-lang`; an LSP session through
  `bin/lammergeier-lsp`; the manual editor check of the release checklist
  (by the user).
  Done (A5–A7): the tag and master install without Python in a `golang`
  container (master checks the archive digest), the archive recipe builds in
  ~60 s; the registry image builds, serves, publishes and installs; the
  extension builds and the LSP suite passes. Found: the default build worker
  count ignores a container's CPU and memory limits (OOM in 6 GiB: fixed by
  A8); a `lamc init --lib` library cannot be imported once installed (A9);
  `tools/registry/server.py` uses `cgi`, removed in Python 3.13 (A10).
- [x] **A8. Build workers within the container's limits:** the default count
  follows `GOMAXPROCS` (container CPU quota) and the memory available
  (cgroup `memory.max`, `MemAvailable`), not the host's CPU count.
- [x] **A9. `lamc init --lib`:** the scaffold's module must be importable once
  installed (`__init__.lam`, the layout of the official packages), its "next"
  hint must not suggest running a library; test through install.
- [x] **A10. Registry without `cgi`:** parse uploads without the `cgi` module
  (removed in Python 3.13) so the image's base can move on.

## B. Cleanup and documentation

- [x] **B1. Untracked leftovers:** delete `.agents/`, `.codex/` (empty),
  `__pycache__/`, `.pytest_cache/`, `tools/registry/__pycache__/` and `.venv/`
  (the compiler needs no Python env; the test runners use the system `python3`).
- [x] **B2. Editor/agent config:** remove `.windsurf/` (Devin only:
  `.devin/rules` stays) and update AGENTS.md / CONTRIBUTING.md mentions;
  remove `.vscode/settings.json` (a Python environment setting).
- [x] **B3. Root `lamlib.lock.toml`:** a stray lockfile (pins a `lamlocal`
  path dependency, there is no root `lamlib.toml`): find what wrote it, delete
  it, make the test that writes it use a temporary directory.
- [x] **B4. Stale branches and worktrees:** remove the `lam-next` worktree
  (branch `next-4.3`, 4.3.0) and the branches `next-4.2*`, `next-4.3`,
  `lammergeier-build` (merged).
- [x] **B5. `.gitignore`:** drop the template entries for Java/Maven/etc.,
  keep what the project produces.
- [x] **B6. Conclude the migration plan:** replace `compiler/MIGRATION.md`
  with `docs/COMPILER.md` (the compiler as it is: pipeline, modules, bootstrap,
  caches, build workers, test strategy, compiler-development pitfalls) plus a
  short history section (how 5.0 was ported and verified); the open issues of
  §10 move to ROADMAP.md "Known compiler issues"; update every reference
  (docs, comments `compiler/MIGRATION.md §n`); website mirror if published.
  Done: docs/COMPILER.md, published as #/docs/compiler; no §10 issue was
  still open (all fixed in 5.0), so nothing moved to the roadmap. The plan
  stays readable with `git show 5.0.0:compiler/MIGRATION.md`.
- [x] **B7. Port leftovers in comments:** headers "port of compiler/x.py",
  Python method names, `expressions.py:3716` line references, "(Python: ...)"
  notes → describe the Lam code. One commit per area: lark, syntax, checker,
  transpiler, build/driver, tooling.
- [x] **B8. Docs pass:** TRANSPILATION.md (it still quotes the Python
  compiler's internal names), CONTRIBUTING.md "where to change what" (after
  phase C), ROADMAP.md (drop the finished sections kept as records),
  README layout, benchmarks/README.md; website mirror.

## C. Code structure

The `semantic_partN` / `transpiler_partN` files are the Python compiler's
mixins ported one to one: a linear inheritance chain over a state class with
~700 stub methods, wired by global factory hooks. Target: modules named by
responsibility, grouped by bounded context, composed instead of chained, no
global mutable state, one implementation of each infrastructure concern.

- [x] **C0. Golden snapshot (safety net):** `scripts/golden.sh` records the
  generated Go and the diagnostics of a fixed corpus (tests/tests/cases,
  tests/semantic/cases, lib/, the compiler, Luxyt, managed-file-transfer, the
  packages) and compares a later run against it (the role the differential
  tests had during the port).
- [x] **C1. Packages by bounded context** (pure moves + import rewrites):
  - `compiler/syntax/`: preprocess, preprocessor, lexical_spans, fstrings,
    markup (text pass), parse_input, syntax_errors, source_map
    (`compiler/lark/` stays);
  - `compiler/model/`: ast_nodes, ast_builder, typed_ir, typesys, constants;
  - `compiler/check/`: the checker, narrowing, safe_nav, index_bounds,
    comparable_params, semantic_consts;
  - `compiler/lower/`: the transpiler;
  - `compiler/build/`: driver, build_imports, build_pipeline, harvest,
    lib_transpile, lib_results, namespacing, link_symbols, modules, gobuild,
    stdlib_go_deps, cache, cache_prune, timings, workers;
  - `compiler/tools/`: fmt, lsp, doctor, dev, migrate, pkg (install_cli,
    manifest, apidiff);
  - `compiler/support/`: text helpers (py.lam), paths, json (pyjson), difflib, ice.
- [x] **C2. Name the parts by responsibility** (still chained, renames only;
  their composition is the roadmap item of C4):
  e.g. checker `statements`, `expressions`, `calls`, `classes`, `imports`,
  `literals_json_sql`; transpiler `program`, `expressions`, `calls_fstrings`,
  `comprehensions_slices`, `operators`, `statements`, `control_flow`,
  `signatures`, `definitions`, `generators_generics`, `patterns_subtyping`
  (final names from their actual contents).
- [x] **C3. Neutral names for the former Python-emulation helpers** (renames
  only): `Py` → `Text` (support/text.lam), `OrderedMap` / `OrderedSet` →
  support/ordered.lam, `PyPath` → `FsPath` (`Path` is the stdlib's),
  `PyJson` → `JsonData`, support/pyjson.lam → support/json_report.lam.
- [x] **C4. Roadmap:** the rest of the restructuring (composition instead of
  the chained parts, no global mutable state, one implementation per
  infrastructure concern, Python emulation replaced by Lam string methods) is
  recorded in ROADMAP.md "Compiler architecture".

## D. Performance

Measured on Luxyt's server (244 modules) and managed-file-transfer: cold 11–18
s with build workers, warm 3.2 s, of which preprocess + parse ~0.9 s; hello
world warm 0.10 s (go build 0.03 s).

- [x] **D0. Profiling script:** `scripts/profile.sh PROGRAM` (CPU profile via
  `LAMC_CPUPROFILE`, top functions saved under benchmarks/results/); baselines
  for the compiler, Luxyt, managed-file-transfer, the benchmark corpus.
  Done (benchmarks/results/profile-*, in the 16-CPU / 15 GiB test slice):
  warm Luxyt 3.3 s (parse 0.5 + preprocess 0.3 of the import walk's 1.2 s,
  overload-variant metadata 0.4 s), cold 20 s; managed-file-transfer warm
  3.2 s, cold 18.5 s; the compiler warm 5.9 s, cold 39 s; about half the CPU
  is garbage collection. GOGC 400 saves ~0.5 s warm for +35% memory (not
  taken: build workers multiply it).
- [x] **D1. Skip unchanged modules on warm builds:** cache each module's
  namespace facts (ModuleInfo, import bindings, statics) so a module whose
  results are all cached is neither preprocessed nor parsed (ROADMAP.md
  "Parse-tree cache"); also removes most of the build workers' repeated front
  half.
  Done: pipeline/module_summary.lam caches each module's walk facts
  (imports, namespace facts, exports, value types) and the tree is parsed on
  first use (`ModuleText`): warm Luxyt and managed-file-transfer builds parse
  only their main file, ~3.6 s to ~2.25 s, ~30% less memory.
- [x] **D2. Cold per-library metadata:** `RawTables`, `deltaFromRaw`,
  `InjectProgramMetadata` cost O(program metadata) per library: incremental /
  shared tables.
  Done: the injected tables are prepared once and cloned, deltas computed
  on the typed tables (`alignedDelta`), workers skip the delta they discard:
  TranspileLibrary per worker about halved (cold managed-file-transfer
  13.8 s to 11.7 s with 3 workers); cache entries byte-identical. Left:
  each library still lowers every default value of the program
  (`lowerDefaultSlots`, ~0.15 s per worker).
- [x] **D3. Checker hot spots** (from D0: map lookups keyed by nodes, scope
  chains, allocations): targeted fixes.
  Done: `methodSigsForTarget` looks the class up by the target's dotted
  prefixes (it re-sorted every class name on each method call), imported
  class tables are memoised per build (`ImportedClassTables`): the checks
  of a cold Luxyt build -42% CPU. Left: the pipeline and the checker parse
  the same imported modules separately (share `ModuleText` through
  `CheckerHooks.moduleTree`); warm checks still parse the modules the main
  module imports (a persisted per-module class/function summary would
  avoid it).
- [x] **D4. Fixed per-build cost:** the clean-check digests hash every stdlib
  source on each build (cache them by path, size, mtime); parser table load;
  library-cache JSON decoding.
  Done: the compiler identity (the sha256 of the 32 MB binary salting every
  key) is streamed instead of read into memory and joined, and memoised in
  the cache (namespace `identity`) by the binary's signature: warm hello
  world 0.146 s to ~0.07 s, 149 to 28 MiB. Left: the library-cache JSON
  decoding (`JsonData.parse` works on code points, ~40x the entry size).
- [x] **D5. Remaining code-point conversions** (`[]rune` in support/text.lam's helpers)
  and regex-engine hot paths seen in the transpiler profile.
  Done: byte-level `find`/`rfind`/`splitlines`/`splitWs`/strips with exact
  fallbacks for invalid UTF-8, a reused regex stack and subject buffer, a
  first-character reject, a single-instruction `x*` loop: the compiler's
  warm self-build 5.96 s to 5.49 s, Luxyt CPU -8%. Left: `lineLocations`
  and `collectImportEdges` run regexes on every line (a plain-string check
  first would skip most).
- [x] **D6. Memory/GC:** `GOMEMLIMIT`-style soft limit for workers, peak RSS
  per build in the benchmark output.
  Done: the compiler benchmark reports each build's peak RSS (`peak MiB`,
  the lamc process). No soft limit: on a cold managed-file-transfer build
  with workers the largest process stays at ~1.3 GiB (inside the 1.5 GiB a
  worker is budgeted, `Workers.defaultCount`), and `GOMEMLIMIT=1536MiB`
  made the build ~2 s slower for ~4% less memory.

## E. Security

- [x] **E1. Bootstrap integrity:** pin the archive's SHA-256 in
  `compiler/BOOTSTRAP`; `scripts/bootstrap.sh` verifies it before extracting;
  `release-bootstrap.sh` prints it; release checklist step.
- [ ] **E2. Release artifacts:** `SHA256SUMS` on every GitHub release
  (`scripts/release-bootstrap.sh` writes it, the checklist uploads it) and a
  signature of it (minisign; the secret key stays with the maintainer, the
  public key is committed and documented).
  Done: release-bootstrap.sh writes SHA256SUMS (uploaded to 5.0.0 too) and
  signs it with minisign when `MINISIGN_SECRET_KEY` is set; installation.md
  "Verifying a release". Open: the maintainer's minisign key pair (then the
  public key in installation.md and a `minisign -V` step); 5.1.0 shipped
  with SHA256SUMS only, by the maintainer's choice.
- [x] **E3. Package manager:** tar extraction (paths escaping the destination,
  symlinks and hard links pointing outside), git arguments (refs or URLs
  starting with `-`, `ext::`/`fd::` transports), lockfile `tree_sha256`
  checked on every install, non-TLS registries other than localhost warned,
  file modes of installed packages. Tests for each attack case.
  Done (tests/tests/test_install_security.py, 30 cases; docs/package_manager.md
  §12a): archives checked whole before writing (no links, devices, `..`,
  duplicates; size limits), safe modes, git sources and refs validated and
  passed after `--` with `GIT_ALLOW_PROTOCOL`, escaping symlinks of a
  checkout refused, lock hashes checked on every install, `LAMC_TOKEN` sent
  to the registry's origin only (it leaked to tarball hosts and through
  redirects) and never over plain HTTP to a non-loopback host.
- [x] **E3b. Package manager follow-ups:** a `path = ...` dependency of a
  git or registry library pointing outside the library (copies any local
  folder with a `lamlib.toml` into `extlibs/`): refused (`pathWithin`). A
  moved git tag is not followed: the lock pins the commit (`ref`, with
  `requested_ref`), which a plain `lamc install` keeps.
- [x] **E4. Cache and temporary files:** directory and file modes, writes that
  follow symlinks, temporary paths (all `MkdirTemp`), concurrent builds.
  Done: the cache directory is private (`CacheGuard`: created 0700, a
  user's own one tightened, one owned by another user or world-writable
  replaced by a temporary cache with a warning); entries are written to a
  temporary file and renamed (a planted symlink is replaced, not followed);
  temporary directories come from `MkdirTemp` (0700); concurrent builds lock
  their Go work directories and the pruning (flock).
- [x] **E5. Process execution audit:** every exec site (shell use, argument
  injection); document the trust model of `lamc lib run` (runs the project's
  own scripts) and `lamc dev`.
  Done: every exec site takes an argument vector (pipeline/build_pipeline.lam
  `Command`, tooling/dev_cli.lam, tooling/install_cli.lam `Proc`, doctor);
  the one shell, `lamc lib run`, quotes its extra arguments (`shlexQuote`);
  `go` is never found through a relative PATH entry. docs/COMPILER.md §6
  "Processes and trust" (git arguments: E3).
- [x] **E6. Go vulnerability scan:** `scripts/security_scan.sh` running
  `govulncheck` on the compiler's generated module, on a program importing
  every stdlib module (their Go pins: gonum, yaml.v3, sqlite, x/crypto, ...)
  and on the tools; bump vulnerable pins; release checklist step.
  Done: scripts/security_scan.sh (govulncheck, now 1.11.0, which analyses
  Go 1.27: the compiler, the
  language server and a program calling the stdlib's bcrypt, SQLite and YAML:
  none reachable with Go 1.26.12; the stdlib's pins as information). Then
  lamc's minimum Go became 1.26 and golang.org/x/crypto v0.61.0 (x/net
  v0.64.0, x/sys v0.51.0 with it): the module scan is clean too.
- [x] **E7. Secrets:** scan the history for credentials (token patterns),
  check `.gitignore` (bunny token) and the mirror's private paths.
  Done (gitleaks 8.24, every ref): this repository and 13 packages are clean;
  the findings of lam-jwt, lam-keyring, lam-ssh, lam-totp and
  managed-file-transfer are test fixtures and documentation examples. Luxyt's
  history (not this repository's) holds a Stripe test-mode secret key, the
  private key of the expired `*.luxyt.it` certificate (2024) and development
  secrets of old compose files and docs: for the maintainer to rotate.
- [x] **E8. Language server robustness:** message size limits, malformed
  JSON-RPC, paths outside the workspace.
  Done (tests/lsp/test_lsp.py; docs/installation.md §5.1 "Limits and trust
  model"): 32 MiB bodies, 64 KiB headers, 512 JSON levels, 2 MiB analyzed
  documents; bad framing, invalid JSON, batches, bad methods and parameter
  types answered instead of crashing or exiting; `exit` without `shutdown`;
  watched-file events limited to the workspace's regular `.lam` files; the
  nesting guard reported as the compiler does. Left: analysis runs on every
  change without debounce or cancellation; a `rootUri` of `/` walks
  everything (cap the workspace scan); the JSON parser takes ~40x the
  message size (a byte-based parser would allow larger limits).
- [x] **E9. `LAMMERGEIER_LSP_LOG`:** the editor extension's
  `lammergeier.lsp.logFile` sets it, the docs describe a verbose log, the
  native server wrote nothing. Done: `LspLog` traces every message and
  handler failure to it.

## F. CI

- [x] **F1. Roadmap:** continuous integration with Woodpecker (Go only;
  `sh scripts/build-compiler.sh` exercising the bootstrap download, the
  suites, the fixed point, the security scan) is recorded in ROADMAP.md
  "Continuous integration"; its execution is left for later.

---

Order: A → B1–B5 → E1 → C0 → C1–C3 → B6–B8 → C4 → D → E2–E8 → F1.
