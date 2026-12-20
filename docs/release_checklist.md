# Release checklist

Use this checklist for manual Lammergeier releases while the project does not have automated CI.

## 1. Confirm the release commit

- **Review the tree:** `git status --short`
- **Require a clean tree:** continue only when all intended changes are committed and there are no unexpected untracked files.
- **Review recent history:** `git log --oneline -n 10`

## 2. Install dependencies

- **Go toolchain:** `go version` (1.26+; the only requirement of `lamc`)
- **Build the compiler:** `sh scripts/build-compiler.sh` (`build/lamc`, `build/lammergeier-lsp`); `build/lamc version` must print the version of `compiler/version.lam`.
- **Test tooling:** `python3` (the test runners; Python is a test-tool dependency only) and `pytest` (the fuzz checks of the `unit` suite).
- **Publishing:** an authenticated GitHub CLI (`gh auth status`) and `rsync` for `./mirror-to-github.py` and the archive upload (§8, §9).
- **Node tooling for the editor extension:** from `vs-code-extension/lammergeier-lang`, run `npm install` if `node_modules` is missing or stale.

## 3. Run the regression suite

Confirm the local toolchain first:

```bash
lamc doctor --strict
```

```bash
sh scripts/test.sh
```

The release should not proceed unless every suite passes.

Then the Go vulnerability scan, with the newest Go release (the standard
library's findings are those of the Go that runs it):

```bash
sh scripts/security_scan.sh    # on an older Go: GOTOOLCHAIN=<newest> sh ...
```

It must report no vulnerability the compiler, the language server or the
stdlib's third-party calls reach. The informational module scan lists the
stdlib's pinned Go modules that are behind a fix: bump the pin
(`compiler/pipeline/stdlib_go_deps.lam`), raising lamc's minimum Go if the
fix needs it.

## 4. Run benchmarks

```bash
sh scripts/bench.sh compiler
sh scripts/bench.sh runtime
sh scripts/bench.sh parser
```

Each run writes its output to `benchmarks/results/`: commit those files.

Record any notable regressions in the release notes before continuing.

## 5. Smoke-test the installer

Use a temporary prefix so the smoke test does not replace the user's active installation:

```bash
tmpdir=$(mktemp -d)
./install.sh --prefix "$tmpdir/lammergeier" --no-editor
"$tmpdir/lammergeier/bin/lamc" tests/tests/cases/rosetta/test_hello_world.lam --run
"$tmpdir/lammergeier/bin/lammergeier-lsp" --help >/dev/null || true
rm -rf "$tmpdir"
```

Also run the safe command-level smoke test:

```bash
sh scripts/smoke.sh
```

## 6. Smoke-test the VS Code extension

From `vs-code-extension/lammergeier-lang`:

```bash
npm install
npm run build
```

Then install the extension into one local editor and verify it manually:

```bash
./vs-code-extension/install.sh vscode
```

- **Reload the editor:** run `Developer: Reload Window`.
- **Open a `.lam` file:** verify syntax highlighting activates.
- **Check LSP startup:** verify hover, completion, and diagnostics work on a small Lam file.
- **Check settings:** if `lammergeier-lsp` is not on `PATH`, set `lammergeier.lsp.path` to the built launcher path.

## 7. Update the changelog

- **Edit `CHANGELOG.md`:** add the release date, notable additions, fixes, tests, and breaking changes.
- **Verify docs links:** check that changed documentation paths still exist.
- **Review final diff:** `git diff --stat` and `git diff --check`.

## 8. Publish the release

After the release commit is created, verified and pushed to Bitbucket
(`git push origin master`), publish it to GitHub:

```bash
./mirror-to-github.py lammergeier-lang
```

The mirror script pushes the commit to the GitHub mirror and creates the tag
and the GitHub release of the version declared by `compiler/version.lam`
(`LAMC_VERSION`). Tags are plain versions (`5.0.0`, no `v`) created by the
script: do not tag by hand. A new release also publishes the website
(`website/build.sh`, then `website/publish.sh`: bunny.net upload and CDN
purge); if it was skipped (`--no-website`) or failed, run both scripts by
hand.

## 9. Upload the bootstrap archive

Once the release exists on GitHub, build the bootstrap archive (the Go source
the compiler generated for itself, with `lammergeier.lark`, `lib/` and
`build.sh`) from the release's `build/lamc` and upload it to the release:

```bash
sh scripts/release-bootstrap.sh         # → build/release/lamc-X.Y.Z-go.tar.gz, SHA256SUMS
gh release upload X.Y.Z build/release/lamc-X.Y.Z-go.tar.gz build/release/SHA256SUMS \
    --repo thallium-solutions/lammergeier-lang
```

With the maintainer's minisign key, `MINISIGN_SECRET_KEY=<secret key file>
sh scripts/release-bootstrap.sh` also writes `SHA256SUMS.minisig`: upload it
too. The public key is published in `docs/installation.md` ("Verifying a
release").

The script prints the archive's SHA-256. `scripts/bootstrap.sh` downloads
the archive when it is the pinned bootstrap (`compiler/BOOTSTRAP`: version,
URL and that SHA-256, raised together) and refuses a file with another
digest; Docker/CI images build `lamc` from it with Go alone
(`docs/installation.md`, "Docker and CI"; pin the digest there too, e.g.
`ADD --checksum=sha256:<digest>`). Never replace an uploaded archive: the
pins of the bootstrap and of downstream images would stop matching.

Then verify the Python-free path from scratch: move the built compiler aside
and build with the downloaded bootstrap in an empty directory:

```bash
mv build build.off
LAMC_BOOTSTRAP_DIR=$(mktemp -d) sh scripts/build-compiler.sh
build/lamc version
```

Restore or delete `build.off` afterwards.

## 10. Post-release check

- **Website:** open <https://lammergeier-lang.dev/> and check that the docs
  show the release.
- **Release archive:** in an empty directory with Go only, `tar -xzf
  lamc-X.Y.Z-go.tar.gz && sh lamc-X.Y.Z/build.sh && lamc-X.Y.Z/bin/lamc version`
  prints `X.Y.Z`.
- **Fresh checkout:** clone or update a separate checkout at the pushed tag.
- **Install from tag:** run `./install.sh --user --no-editor` or the intended installation mode.
- **Compile hello world:** `lamc tests/tests/cases/rosetta/test_hello_world.lam --run`.
- **Confirm editor extension:** open a `.lam` file in the target editor and confirm the extension activates.
