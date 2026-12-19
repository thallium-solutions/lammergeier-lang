# Lammergeier Agent Conventions

This document captures project conventions for AI assistants working on `lammergeier-lang`.

## TODO.md workflow

- When the user asks to continue work from `TODO.md`, handle tasks **point-by-point** from the current TODO position.
- Follow the instructions written in `TODO.md` for each point.
- **Stage modifications with `git` after each completed point** before starting the next point.

## Package manager state

- `lamlib.toml` is the human-edited manifest.
- `lamlib.lock.toml` is the committed resolution.
- Direct git URL installs are pinned in `lamlib.lock.toml` but are **not** auto-written back into `[dependencies]`.
- Persistent forks/branches should use a normal `[dependencies]` entry plus a project-level `[replace]` entry.
- `library.license` is optional in the manifest parser but strongly recommended for public releases.

## Documentation and website mirroring

- Keep `website/content/` in sync with `docs/` content.
- Avoid unrelated website route-link edits unless the user explicitly requests them.

## Third-party packages

- Official packages live in sibling `lam-*` repositories (`@lam/<name>`, private Bitbucket source mirrored to GitHub with `mirror-to-github.py`, which lists them in `REPOSITORIES`); the compiler repository vendors none (`third_party/` was removed in 3.0.0).
- Keep stdlib boundaries clear: use Lam stdlib APIs (`lamenv`, `lamhttp`, etc.) where possible; limit raw `go!` blocks to SDK/client construction and unavoidable operations.
- Never commit real S3 credentials or echo them into command logs/files. Live tests are guarded and should not run without explicit credentials.

## Testing

- Follow the test-first workflow in `CONTRIBUTING.md` and never weaken a valid test to hide an implementation defect.
- Every feature set requires representative unit/semantic cases plus a cross-feature integration or stress fixture that exercises both the software and the Lam language constructs composing it; external packages must test through the installed-package boundary.
- The compiler is written in Lam (`compiler/*.lam`, the Lark port in `compiler/lark/`; entry points `compiler/cmd/lamc.lam` and `compiler/cmd/lammergeier_lsp.lam`): after changing it, rebuild it with `sh scripts/build-compiler.sh` (`build/lamc`, `build/lammergeier-lsp`; a broken `build/lamc` is rebuilt with `LAMC_BOOTSTRAP=<working lamc>` or the bootstrap of `scripts/bootstrap.sh`). The test suites run against `build/lamc` through the `./lamc` launcher (`LAMC_BIN` overrides the compiler, `LAMMERGEIER_LSP_BIN` the language server).
- Python is a test-tool dependency only: any `python3` runs the test runners, no `lark` needed (`tests/syntax/run_syntax_tests.py --verbose` for the syntax diagnostics). The compiler-module unit tests are Lam programs in `compiler/tests/unit/test_*.lam` (built and run by the `unit` suite).
- Benchmarks: run them through `sh scripts/bench.sh compiler|runtime|parser`, which also writes the output to `benchmarks/results/`; commit that file (never run a benchmark without keeping its output).
- Common verification commands: `git diff --check` and `sh scripts/test.sh <suites>`.
- Never run the test gate under `nohup`: it starts the suite with SIGHUP ignored, which Go keeps after `signal.Stop`, so the `lamcontext` signal tests fail. Detach with `setsid sh -c '...' < /dev/null` instead.
- Service-backed core tests (`# requires-env:`) are skipped unless their variable is set; set
  `LAM_TEST_POSTGRES_DSN` only to a disposable database you started (CONTRIBUTING.md
  "End-to-end tests"), never to the local development database on port 5432.

## Agent files

- When a compiler release fixes a pitfall or a workaround documented in this file, in the rules files (`.devin/rules`, `.windsurf/rules`) or in the AGENTS.md of a project or library using Lam, verify it with a small program against the released compiler and remove the note and the workaround in the same change.
