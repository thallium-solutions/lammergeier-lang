# Lammergeier Roadmap

This file collects deferred work that is still referenced across the docs.
It is not a release promise; it is a practical backlog of features whose
syntax, command shape, or operational behavior is already hinted at in the
documentation.

## Compiler Performance

### Parse-tree cache (not implemented in 5.0.0; modules are skipped instead)

The Python compiler (4.x) cached each module's preprocessed source and parse
tree (`compiler/frontend.py`, `frontend/*.lamfe` cache entries), because
parsing with the Python `lark` package was its slowest front-end step (the
10,000-line benchmark program took about 2.5 s to parse).

The compiler written in Lammergeier (5.0.0) did not port that cache. Its Lark
port parses about 80,000 lines/s (the same program in 0.12 s), and the
measurements taken while choosing what to optimise showed the parse was no
longer where the time went:

| Build (Luxyt server, 244 modules, 81k lines) | Total | Preprocess + parse |
|---|---|---|
| cold, before the 5.0.0 optimisations | 25 s | 0.8 s |
| warm, before | 5.2 s | 0.8 s |
| warm, after the per-library metadata fix | 3.2 s | 0.9 s |

The time was in the per-library metadata bookkeeping (each library rebuilt
views of the whole program's tables: quadratic in the number of modules) and
in the sequential checks and library transpiles of cold builds. 5.0.0 fixed
the first (the views are built only for the libraries the main module takes
metadata from) and runs the second in build worker processes (`--workers`,
`LAMC_WORKERS`; `lamc` itself with `--build-worker`, handing results over
through the compiler cache): a cold build of managed-file-transfer went from
19 s to 11.5 s, warm builds from about 5 s to 3 s.

Choice: no parse-tree cache for now. Loading a cached tree (JSON today) costs
about as much as parsing it, so the saving would be a fraction of the 0.9 s.
Worth revisiting when:

- warm builds of large programs become parse-bound (preprocess + parse is now
  about 30% of a warm Luxyt build), or
- build workers multiply the front half (every worker walks the imports and
  parses every module again before its share of the work).

A useful version would skip modules entirely rather than cache trees: when a
module, its imports and every result derived from it (clean check, harvest,
library transpile) are cached, the build needs its namespace facts but not
its tree; or it would store trees in a compact binary form that loads faster
than the parser runs.

Done after 5.0.0 (TODO.md D1): the first. The import walk caches each
module's facts (`compiler/pipeline/module_summary.lam`: imports, namespace
facts, exports, value types) and parses a module only when a pass needs its
tree. A warm Luxyt build parses only its main file (3.3 s to about 2.2 s); a
binary tree format remains an option for builds that miss.

## Compiler Architecture

The checker and the transpiler are the Python compiler's mixin classes ported
one to one (5.0.0): each is a linear inheritance chain of part modules over a
state class declaring every method as a stub (about 700 for the transpiler),
connected by global factory hooks (`CheckerHooks`, `TranspilerHooks`). The
5.0 follow-up gives the modules folders by area and names by responsibility;
the deeper restructuring is planned here:

- **Composition instead of the chain:** a context object holding the state
  (`LoweringContext`, `CheckContext`) passed through constructors to focused
  collaborators (expressions, calls, statements, definitions, generators,
  patterns, type mapping, ...) reached through a facade; the stub methods
  and the factory hooks disappear. Done one collaborator per change, each
  verified byte for byte by the golden snapshot (`scripts/golden.sh`) and the
  self-build fixed point.
- **No global mutable state:** the per-node annotation tables
  (`NodeAnnotations`, static and never cleared: a long-running language server
  keeps growing), `CompilerRoot.cached`, `Timings.current`, the parser cache
  and other statics move into a per-build `CompileSession` passed down
  (dependency injection). It also opens in-process parallelism.
- **One implementation per infrastructure concern:** process execution
  (four today), filesystem helpers (`mkdirs`, `rmtree`, `writeAtomic`,
  `expandUser`, `which`, `executable` exist two or three times), JSON (two
  writers), stderr output (four ways).
- **Python emulation:** the helpers that reproduce Python's `str` API on code
  points (`compiler/support`'s text helpers) give way to Lam's string methods
  where the semantics match; user-visible output stays the same.

## Continuous Integration

The source repositories have no CI yet. The plan is Woodpecker pipelines,
needing Go only:

- build the compiler from scratch with `sh scripts/build-compiler.sh` (it
  exercises the bootstrap download of `compiler/BOOTSTRAP`);
- `sh scripts/test.sh` (service-backed tests with disposable PostgreSQL /
  Redis / memcached services of the pipeline);
- the self-build fixed point (the compiler it builds emits the same Go);
- the security scan (`govulncheck`, see `docs/release_checklist.md`);
- for the `lam-*` packages: their `test` script against the released
  compiler.

## Package and Library Workflows

### Workspaces

`[workspace]` is reserved today and rejected by the manifest parser. The future
feature would support multi-package repositories without forcing each package
to duplicate dependency and tooling configuration.

Possible manifest shape:

```toml
[workspace]
members = ["apps/api", "apps/worker", "libs/shared"]

[workspace.dependencies]
lamhttp = "^1.4"
lamjson = "^0.8"
```

Implementation notes:

- Define package-root discovery when multiple `lamlib.toml` files are present.
- Decide whether each member keeps its own lockfile or the workspace has one
  shared lockfile.
- Teach `lamc install`, `tidy`, `verify`, `list`, `tree`, and `why` to operate
  on either one package or the workspace.
- Ensure member-local dependencies can override workspace-level defaults
  without surprising conflict resolution.

## Release Hygiene

### `scripts/release_check.sh`

The release checklist is currently manual. A script should run the documented
non-publishing checks in the right order.

Expected command:

```bash
sh scripts/release_check.sh
```

Implementation notes:

- Run `git status --short`, `git diff --check`, tests, benchmarks, installer
  smoke tests, and extension build checks.
- Print each command before running it.
- Exit on the first failing command unless a `--keep-going` flag is provided.

### Changelog validator

Before tagging a release, tooling should verify that `CHANGELOG.md` contains an
entry for the intended version or release date.

Expected command:

```bash
python3 scripts/check_changelog.py v0.5.0
```

Implementation notes:

- Accept either version headings or date headings while the project is not fully
  version-tagged.
- Fail with a clear message when no matching entry is found.

### Tag guard

Release tooling should verify that the intended Git tag does not already exist
locally or remotely.

Expected command:

```bash
python3 scripts/check_tag.py v0.5.0
```

Implementation notes:

- Check `git rev-parse --verify refs/tags/<tag>` locally.
- Check `git ls-remote --tags origin <tag>` remotely.
- Print the existing commit when a collision is found.

### Fresh checkout smoke test

Post-release verification should clone the tagged repository into a temporary
directory, install from that checkout, and compile a hello-world program.

Implementation notes:

- Use a temporary install prefix so the user's active `lamc` is not replaced.
- Run `./install.sh --prefix "$tmpdir/prefix" --no-editor`.
- Run the installed `lamc` against `tests/rosetta_tests/hello_world.lam`.
- Clean up the temporary clone and install prefix on success.

## Possible new libraries

`@lam/stripe`, `@lam/otel`, `@lam/keyring`, `@lam/totp` and `@lam/jobs` came
out of `third_party/` and the managed-file-transfer (MFT) application (3.0.0).
The candidates still open, mostly generic code that grew inside MFT
(`lib/mft/`):

| Proposed package | Source in MFT | Scope |
|---|---|---|
| `@lam/netguard` | `infra/security.lam` (public-IP checks, `IpAllowlist`, `NetGuard`), the SSRF-safe dialers of `domain/identity/sso.lam`, `domain/automation/webhooks.lam` and `domain/transfers/importer.lam` | SSRF-safe HTTP clients and IP allowlists |
| `@lam/webhooks` | `infra/security.lam` (`Signatures.webhookHeader`), `domain/automation/webhooks.lam` (delivery, retries with backoff) | Signing and safe delivery of webhooks |
| `@lam/oidc` | `domain/identity/sso.lam` (discovery, PKCE, JWKS refresh, authorization URLs) | An OpenID Connect relying party |
| `@lam/prometheus` | `app/metrics.lam` (`Metrics`: counters, gauges, rendering, serving) | A registry aligned with the std-plugin's `metrics` |
| `@lam/s3` additions | `infra/upload_buffer.lam` (`UploadBuffer`: out-of-order chunks into multipart parts, resumable SHA-256), the S3 streaming of `sftp/gateway.lam` | A streaming writer and read-ahead |
| `@lam/jwt` additions | `domain/identity/workload.lam` (issuer key generation) | `Jwt.generateEcKey(kid)`, `JwtKeySet.toJwks()` |
| `@lam/lockout` | `domain/accounts/team.lam` (`Throttle`: failure throttling shared by replicas) | Needs migrations shipped by libraries |
| `@lam/outbox` | `domain/audit/events.lam` (`Outbox`), `infra/mailer.lam` (queued delivery with backoff) | Needs migrations shipped by libraries |

Stdlib gaps, small and broadly needed:

- `lamjson`: dotted, null-safe lookups like MFT's `infra/jsonpath.lam`.
- `lamdb`: typed row getters (MFT's `Rows` in `infra/util.lam`), a `Sql`
  interface that both `Db` and `Tx` satisfy, a unique-violation error kind.
- `lampath`: a configurable glob `Path.match(pattern, path)` (`*`, `?`, `**`)
  and a traversal-safe virtual-path normalizer like MFT's
  `domain/files/paths.lam`, with its limits as parameters.
- `lammigrate`: migrations shipped by libraries (today `Migrator(db, dir)`
  takes one directory); `@lam/lockout` and `@lam/outbox` wait for it.

New packages follow the existing conventions: scoped `@lam/<name>` import,
repository `lam-<name>` (private Bitbucket source, GitHub mirror through
`mirror-to-github.py`), plain version tags, pinned `[go-deps]`, their own
`CHANGELOG.md` / `LICENSE`, tests through the installed-package boundary, and
a package prefix on raw Go helpers. Each release updates `CHANGELOG.md`,
`docs/libraries.md` (mirrored to the website) and `REPOSITORIES` in
`mirror-to-github.py`. Product logic stays in MFT (billing, pricing,
metering, policies, resumable uploads, the SFTP gateway's wiring).

