#!/usr/bin/env python3
"""Tests for the ``@scope/name`` import syntax + resolver path.

Three layers get exercised:

1. **Grammar.** The parser must recognise
   ``from @alice/lamwebp import Foo`` as a valid import statement
   and yield a ``scoped_name`` AST node so downstream tools can
   tell scoped from plain imports: the Lam unit test
   ``compiler/tests/unit/test_scoped_imports.lam``.
2. **Resolver** (here). The compiler must locate the library at
   ``<extlibs>/@scope/name/__init__.lam`` (or
   ``<extlibs>/@scope/name.lam``) and bundle its Go source into
   the same binary.
3. **Static analysis** (here). The semantic checker must NOT crash
   when it walks an ``import_from`` whose left-hand side is a
   ``scoped_name`` rather than a ``dotted_name``.

Every build goes through the native compiler, ``LAMC_BIN`` (a command,
split like a shell; default ``build/lamc``, built by
``sh scripts/build-compiler.sh``). Run with::

    python3 tests/tests/test_scoped_imports.py
"""

from __future__ import annotations

import os
import shlex
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent

LAMC = shlex.split(os.environ["LAMC_BIN"]) if os.environ.get("LAMC_BIN") else [str(ROOT / "build" / "lamc")]


# ── Resolution + compile end-to-end ─────────────────────────

def _write_lib(extlibs: Path, scoped_name: str, body: str) -> Path:
    """Materialise a ``@scope/name`` library on disk under
    ``extlibs/<scoped_name>/__init__.lam``."""
    lib_dir = extlibs / scoped_name
    lib_dir.mkdir(parents=True, exist_ok=True)
    init = lib_dir / "__init__.lam"
    init.write_text(body, encoding="utf-8")
    return init


def _write_main(d: Path, body: str) -> Path:
    p = d / "main.lam"
    p.write_text(body, encoding="utf-8")
    return p


def _compile(main: Path, extlibs: Path, *, run: bool = True) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env.pop("LAMC_EXTLIBS", None)
    args = LAMC + ["build", "--extlibs", str(extlibs)]
    if run:
        args.append("--run")
    args.append(str(main))
    return subprocess.run(args, capture_output=True, text=True, env=env)


def test_imported_function_result_field_keeps_type() -> None:
    """Regression: a field of an imported function's class-typed result
    (``apiState().db``, also through an alias and when the function name
    clashes with a class name) passed to a typed parameter was type-asserted
    as ``interface{}``, which does not compile."""
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        ext = d / "extlibs"
        pkg = ext / "@alice" / "lamstate"
        pkg.mkdir(parents=True)
        (pkg / "__init__.lam").write_text("from .users import run\n", encoding="utf-8")
        (pkg / "core.lam").write_text(textwrap.dedent("""
            class Db {
                func init(self) {
                    self.n: int = 7
                }
            }

            class ApiState {
                func init(self) {
                    self.db: Db = Db()
                }
            }

            current: ApiState = ApiState()

            func apiState() -> ApiState {
                return current
            }
        """).lstrip(), encoding="utf-8")
        (pkg / "users.lam").write_text(textwrap.dedent("""
            from .core import Db, ApiState, apiState
            from .core import apiState as st

            class Repo {
                static func count(db: Db, label: str) -> str {
                    return f"{label}={db.n}"
                }
            }

            func describe(db: Db) -> int {
                return db.n * 2
            }

            func run() -> str {
                return Repo.count(apiState().db, "static") + " " + str(describe(st().db))
            }
        """).lstrip(), encoding="utf-8")
        main = _write_main(d, (
            "from @alice/lamstate import run\n"
            "func main() { print(run()) }\n"
        ))
        proc = _compile(main, ext)
        assert proc.returncode == 0, f"compile failed: {proc.stdout}\n{proc.stderr}"
        assert proc.stdout.strip() == "static=7 14", f"got: {proc.stdout!r}"
    print("PASS: imported function result field keeps its type")


def test_scoped_lib_resolves_and_runs() -> None:
    """End-to-end: a ``@scope/name`` library is found under
    ``extlibs/@scope/name/__init__.lam`` and its function is
    callable from the main program."""
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        ext = d / "extlibs"
        _write_lib(ext, "@alice/lamhello",
                   "func greet() -> str { return 'hi-from-scoped' }\n")
        main = _write_main(d, (
            "from @alice/lamhello import greet\n"
            "func main() { print(greet()) }\n"
        ))
        proc = _compile(main, ext)
        assert proc.returncode == 0, \
            f"compile failed: {proc.stdout}\n{proc.stderr}"
        assert proc.stdout.strip() == "hi-from-scoped", \
            f"got: {proc.stdout!r}"
    print("PASS: scoped library resolves + runs")


def test_nested_scoped_lib_resolves_and_runs() -> None:
    """Nested package paths resolve beneath the scoped package root."""
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        ext = d / "extlibs"
        _write_lib(ext, "@lam/vulture/std-plugin",
                   "func pluginTag() -> str { return 'std-plugin' }\n")
        main = _write_main(d, (
            "from @lam/vulture/std-plugin import pluginTag\n"
            "func main() { print(pluginTag()) }\n"
        ))
        proc = _compile(main, ext)
        assert proc.returncode == 0, \
            f"compile failed: {proc.stdout}\n{proc.stderr}"
        assert proc.stdout.strip() == "std-plugin", proc.stdout
    print("PASS: nested scoped library resolves + runs")


def test_nested_scoped_reexport_keeps_leaf_context() -> None:
    """A package re-export must transpile its relative leaf as that leaf.

    This covers defaulted parameters referenced by raw Go, an underscore-private
    helper class in the same leaf, and compact grouped Go imports.
    """
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        ext = d / "extlibs"
        init = _write_lib(ext, "@lam/vulture/std-plugin",
                          "from .impl import configure\n")
        (ext / "dependency.lam").write_text(
            "class Dependency {\n"
            "    func init(self, value: int, increment: int = 5) {\n"
            "        self.value: int = value\n"
            "        self.increment: int = increment\n"
            "    }\n"
            "}\n",
            encoding="utf-8",
        )
        (init.parent / "impl.lam").write_text(
            "from dependency import Dependency\n"
            "go! { import ( \"fmt\" ) }\n"
            "class _Hooks {\n"
            "    func init(self, offset: int) { self.offset: int = offset }\n"
            "}\n"
            "func configure(value: int = 7) {\n"
            "    #- A canonical doc terminator must not consume this function body.\n"
            "    -#\n"
            "    hooks: _Hooks = _Hooks(value)\n"
            "    dependency: Dependency = Dependency(value)\n"
            "    go! { fmt.Println(value + hooks.Offset + dependency.Increment) }\n"
            "}\n",
            encoding="utf-8",
        )
        main = _write_main(d, (
            "from @lam/vulture/std-plugin import configure\n"
            "func main() { configure() }\n"
        ))
        proc = _compile(main, ext)
        assert proc.returncode == 0, f"compile failed: {proc.stdout}\n{proc.stderr}"
        assert proc.stdout.strip() == "19", proc.stdout
    print("PASS: nested scoped re-export preserves leaf transpilation context")


def test_distinct_packages_can_reexport_same_relative_leaf_name() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        ext = d / "extlibs"
        alpha = _write_lib(ext, "@alice/alpha", "from .impl import alphaValue\n")
        beta = _write_lib(ext, "@bob/beta", "from .impl import betaValue\n")
        (alpha.parent / "impl.lam").write_text(
            "func alphaValue() -> str { return \"alpha\" }\n", encoding="utf-8")
        (beta.parent / "impl.lam").write_text(
            "func betaValue() -> str { return \"beta\" }\n", encoding="utf-8")
        main = _write_main(d, (
            "from @alice/alpha import alphaValue\n"
            "from @bob/beta import betaValue\n"
            "func main() { print(alphaValue() + \"-\" + betaValue()) }\n"
        ))
        proc = _compile(main, ext)
        assert proc.returncode == 0, f"compile failed: {proc.stdout}\n{proc.stderr}"
        assert proc.stdout.strip() == "alpha-beta", proc.stdout
    print("PASS: package-relative leaf names are resolved by physical module")


def test_imported_library_calls_external_instance_overload() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        ext = d / "extlibs"
        ext.mkdir()
        (ext / "client.lam").write_text(
            "class Client {\n"
            "    func send(self, value: str) -> str { return \"str:\" + value }\n"
            "    func send(self, value: int) -> str { return \"int:\" + str(value) }\n"
            "}\n",
            encoding="utf-8",
        )
        _write_lib(ext, "@alice/wrapper", (
            "from client import Client\n"
            "class Wrapper {\n"
            "    func init(self) { self.client: Client = Client() }\n"
            "    func emit(self) -> str { return self.client.send(7) }\n"
            "}\n"
        ))
        main = _write_main(d, (
            "from @alice/wrapper import Wrapper\n"
            "func main() { print(Wrapper().emit()) }\n"
        ))
        proc = _compile(main, ext)
        assert proc.returncode == 0, f"compile failed: {proc.stdout}\n{proc.stderr}"
        assert proc.stdout.strip() == "int:7", proc.stdout
    print("PASS: imported libraries resolve external instance overloads")


def test_two_scoped_libs_in_same_program() -> None:
    """Two libraries from different scopes must coexist; their
    Go-side files are written under unambiguous flattened names so
    a build with both succeeds."""
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        ext = d / "extlibs"
        _write_lib(ext, "@alice/colors",
                   "func red(s: str) -> str { return '[r]' + s }\n")
        _write_lib(ext, "@bob/colors",
                   "func blue(s: str) -> str { return '[b]' + s }\n")
        main = _write_main(d, (
            "from @alice/colors import red\n"
            "from @bob/colors   import blue\n"
            "func main() {\n"
            "    print(red(\"x\"))\n"
            "    print(blue(\"y\"))\n"
            "}\n"
        ))
        proc = _compile(main, ext)
        assert proc.returncode == 0, \
            f"compile failed: {proc.stdout}\n{proc.stderr}"
        out = proc.stdout.strip().splitlines()
        assert out == ["[r]x", "[b]y"], out
    print("PASS: two scoped libs coexist")


def test_scoped_lib_alongside_plain_lib() -> None:
    """A scoped import and a plain import in the same source must
    both resolve; the resolver should not get confused by the
    leading ``@`` on the scoped path."""
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        ext = d / "extlibs"
        _write_lib(ext, "@alice/lamhi",
                   "func say_hi() -> str { return 'hi' }\n")
        # Plain library: extlibs/lamplain.lam (single-file form)
        plain = ext / "lamplain.lam"
        plain.parent.mkdir(parents=True, exist_ok=True)
        plain.write_text(
            "func say_plain() -> str { return 'plain' }\n",
            encoding="utf-8")
        main = _write_main(d, (
            "from @alice/lamhi import say_hi\n"
            "from lamplain     import say_plain\n"
            "func main() {\n"
            "    print(say_hi())\n"
            "    print(say_plain())\n"
            "}\n"
        ))
        proc = _compile(main, ext)
        assert proc.returncode == 0, \
            f"compile failed: {proc.stdout}\n{proc.stderr}"
        assert proc.stdout.strip() == "hi\nplain", proc.stdout.strip()
    print("PASS: scoped + plain libs coexist")


def test_mixed_case_scoped_and_file_modules_run() -> None:
    """Manifest/import casing is exact and case-preserving for both a
    scoped package directory and a plain PascalCase ``.lam`` filename."""
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        ext = d / "extlibs"
        _write_lib(ext, "@AliceTeam/LamHello",
                   "func scopedTag() -> str { return 'Scoped' }\n")
        plain = ext / "PascalCaseLib.lam"
        plain.write_text(
            "func plainTag() -> str { return 'Plain' }\n",
            encoding="utf-8",
        )
        main = _write_main(d, (
            "from @AliceTeam/LamHello import scopedTag\n"
            "from PascalCaseLib import plainTag\n"
            "func main() { print(scopedTag() + plainTag()) }\n"
        ))
        proc = _compile(main, ext)
        assert proc.returncode == 0, f"compile failed: {proc.stdout}\n{proc.stderr}"
        assert proc.stdout.strip() == "ScopedPlain", proc.stdout
    print("PASS: mixed-case scoped and file modules compile + run")


def test_missing_scoped_lib_fails_when_used() -> None:
    """A scoped import that names a non-existent library must
    produce a build failure as soon as the imported symbol is
    actually called — the resolver can't find it, so the Go pass
    has nothing to bind ``x`` to.

    (We deliberately don't assert on the case where the symbol is
    imported but never used; the existing compiler silently drops
    unused imports for both scoped and plain names — that's an
    orthogonal optimisation, not a regression in scoped-import
    handling.)"""
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        ext = d / "extlibs"
        ext.mkdir()
        main = _write_main(d, (
            "from @nobody/nope import missing_fn\n"
            "func main() { print(missing_fn()) }\n"
        ))
        proc = _compile(main, ext)
        assert proc.returncode != 0, \
            f"expected failure but got success:\n{proc.stdout}\n{proc.stderr}"
    print("PASS: missing scoped lib fails when its symbol is used")


# ── Driver ───────────────────────────────────────────────────

def main() -> int:
    tests = [
        test_imported_function_result_field_keeps_type,
        test_scoped_lib_resolves_and_runs,
        test_nested_scoped_lib_resolves_and_runs,
        test_nested_scoped_reexport_keeps_leaf_context,
        test_distinct_packages_can_reexport_same_relative_leaf_name,
        test_imported_library_calls_external_instance_overload,
        test_two_scoped_libs_in_same_program,
        test_scoped_lib_alongside_plain_lib,
        test_mixed_case_scoped_and_file_modules_run,
        test_missing_scoped_lib_fails_when_used,
    ]
    failures = 0
    for t in tests:
        try:
            t()
        except AssertionError as exc:
            failures += 1
            print(f"FAIL: {t.__name__}: {exc}")
        except Exception as exc:
            failures += 1
            print(f"ERROR: {t.__name__}: {exc!r}")
    print()
    print("=" * 60)
    if failures:
        print(f"Scoped imports: {failures} of {len(tests)} tests failed")
        return 1
    print(f"Scoped imports: {len(tests)} tests passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
