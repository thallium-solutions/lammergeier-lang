#!/usr/bin/env python3
"""End-to-end tests of the Phase-4 ``[replace]`` directive.

``[replace]`` (4.1) lets the project manifest redirect a
declared dependency to a local path or git URL without touching
``[dependencies]`` itself — the Lam analog of Go's ``go.mod
replace`` directive.

The manifest-level cases (``[replace]`` parsing and the reserved
``[workspace]`` keyword, 4.4) are Lam unit tests of
``compiler/tooling/manifest.lam``: ``compiler/tests/unit/test_replace_workspace.lam``.
These cases run ``lamc install`` black-box against the reference
registry: ``LAMC_BIN`` (a shell-split command, default
``build/lamc``) is the compiler under test.

Run with::

    python3 tests/tests/test_replace_workspace.py
"""

from __future__ import annotations

import atexit
import os
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import textwrap
import time
import urllib.request
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent

# The compiler under test: ``LAMC_BIN`` (shell-split), else the native
# ``build/lamc`` (``sh scripts/build-compiler.sh``).
LAMC = (shlex.split(os.environ["LAMC_BIN"]) if os.environ.get("LAMC_BIN")
        else [str(ROOT / "build" / "lamc")])
SERVER = ROOT / "tools" / "registry" / "server.py"


_TEST_CACHE = tempfile.mkdtemp(prefix="lamc-test-cache-replace-")
os.environ["LAMC_CACHE"] = _TEST_CACHE
atexit.register(lambda: shutil.rmtree(_TEST_CACHE, ignore_errors=True))


def _isolate_home(prefix: str) -> None:
    """Point ``HOME`` at a fresh directory so the compiler never reads or
    writes the developer's ``~/.lammergeier``; the Go toolchain keeps its
    configuration and caches (pinned from ``go env`` first)."""
    names = ("GOENV", "GOCACHE", "GOMODCACHE", "GOPATH")
    try:
        values = subprocess.run(["go", "env", *names], capture_output=True,
                                text=True, check=True).stdout.splitlines()
    except (OSError, subprocess.CalledProcessError):
        values = []
    for name, value in zip(names, values):
        if value and not os.environ.get(name):
            os.environ[name] = value
    home = tempfile.mkdtemp(prefix=prefix)
    os.environ["HOME"] = home
    atexit.register(lambda: shutil.rmtree(home, ignore_errors=True))


_isolate_home("lamc-test-home-replace-")


# ── Registry harness (matches the others) ───────────────────

def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@contextmanager
def registry():
    with tempfile.TemporaryDirectory(prefix="lamcreg-") as tmp:
        port = _free_port()
        env = dict(os.environ)
        env["LAMC_REGISTRY_DATA"] = tmp
        env["LAMC_REGISTRY_PORT"] = str(port)
        env["LAMC_REGISTRY_HOST"] = "127.0.0.1"
        env["PYTHONPATH"] = (
            f"{os.environ.get('PYTHONPATH', '')}{os.pathsep}{ROOT}"
            .strip(os.pathsep)
        )
        proc = subprocess.Popen(
            [sys.executable, str(SERVER)],
            env=env,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        url = f"http://127.0.0.1:{port}"
        try:
            for _ in range(60):
                try:
                    urllib.request.urlopen(url + "/health", timeout=0.2)
                    break
                except Exception:
                    time.sleep(0.1)
            else:
                proc.kill()
                raise AssertionError(f"registry never came up on {url}")
            yield url
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()


def _make_lib(parent: Path, name: str, version: str,
              body: str = 'func tag() -> str { return "registry" }') -> Path:
    safe = name.replace("/", "__").lstrip("@")
    d = parent / f"{safe}-{version}"
    d.mkdir(parents=True, exist_ok=True)
    (d / "lamlib.toml").write_text(textwrap.dedent(f"""
        [library]
        name    = "{name}"
        version = "{version}"
    """).lstrip(), encoding="utf-8")
    (d / "__init__.lam").write_text(body + "\n", encoding="utf-8")
    return d


def _publish(reg_url: str, lib_dir: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        LAMC + ["publish", str(lib_dir), "--registry", reg_url, "-q"],
        capture_output=True, text=True)


def _run(*args, cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        LAMC + list(args),
        cwd=str(cwd),
        capture_output=True,
        text=True,
    )


# ── End-to-end resolver tests ───────────────────────────────

def test_replace_path_overrides_registry() -> None:
    """The big one: project declares ``lamfoo = "^1.0"`` *and*
    ``[replace] lamfoo = { path = "..." }``. ``lamc install``
    must materialise the local checkout's tree, not the registry's
    version."""
    with tempfile.TemporaryDirectory() as tmp, registry() as url:
        tmp_p = Path(tmp)
        # Registry version says "registry"; local checkout says
        # "local". The body each lib emits is the smoke-test
        # signal we'll grep in the install output.
        _publish(url, _make_lib(
            tmp_p, "lamrep_a", "1.0.0",
            body='func tag() -> str { return "registry" }'))

        local = tmp_p / "local-lamrep_a"
        local.mkdir()
        (local / "lamlib.toml").write_text(textwrap.dedent("""
            [library]
            name    = "lamrep_a"
            version = "1.0.0-local"
        """).lstrip(), encoding="utf-8")
        (local / "__init__.lam").write_text(
            'func tag() -> str { return "local" }\n', encoding="utf-8")

        proj = tmp_p / "proj"
        proj.mkdir()
        (proj / "lamlib.toml").write_text(textwrap.dedent(f"""
            [library]
            name    = "myapp"
            version = "0.1.0"

            [dependencies]
            lamrep_a = "^1.0"

            [replace]
            lamrep_a = {{ path = "{local}" }}
        """).lstrip(), encoding="utf-8")
        (proj / "main.lam").write_text(textwrap.dedent("""
            from lamrep_a import tag;
            func main() { print(tag()); }
        """).lstrip(), encoding="utf-8")

        r = _run("install", "--registry", url, cwd=proj)
        assert r.returncode == 0, (r.returncode, r.stderr)

        # On-disk install carries the LOCAL body, not the registry one.
        installed = (proj / "extlibs" / "lamrep_a" / "__init__.lam"
                     ).read_text()
        assert '"local"' in installed, installed
        assert '"registry"' not in installed, installed

        # And the lockfile records the source as path, not registry.
        lock = (proj / "lamlib.lock.toml").read_text()
        assert 'source = "path"' in lock, lock
    print("PASS: [replace] path redirects a registry dep to a local checkout")


def test_replace_propagates_to_transitive_deps() -> None:
    """If the project replaces a *transitive* dep, every library
    that asks for it gets the replacement. Mirrors Go's ``go.mod
    replace`` semantics."""
    with tempfile.TemporaryDirectory() as tmp, registry() as url:
        tmp_p = Path(tmp)
        # B is the leaf the user wants to override.
        _publish(url, _make_lib(
            tmp_p, "lamrep_b", "1.0.0",
            body='func tag() -> str { return "registry-b" }'))
        # A imports B transitively.
        a_dir = tmp_p / "lamrep_a-1.0.0"
        a_dir.mkdir()
        (a_dir / "lamlib.toml").write_text(textwrap.dedent("""
            [library]
            name    = "lamrep_a"
            version = "1.0.0"

            [dependencies]
            lamrep_b = { git = "https://example.invalid/lamrep_b.git", ref = "v1.0.0" }
        """).lstrip(), encoding="utf-8")
        (a_dir / "__init__.lam").write_text(
            'from lamrep_b import tag;\n'
            'func tag_a() -> str { return tag(); }\n',
            encoding="utf-8")
        _publish(url, a_dir)

        # Local override of B.
        local_b = tmp_p / "local-lamrep_b"
        local_b.mkdir()
        (local_b / "lamlib.toml").write_text(textwrap.dedent("""
            [library]
            name    = "lamrep_b"
            version = "1.0.0-local"
        """).lstrip(), encoding="utf-8")
        (local_b / "__init__.lam").write_text(
            'func tag() -> str { return "local-b" }\n',
            encoding="utf-8")

        proj = tmp_p / "proj"
        proj.mkdir()
        (proj / "lamlib.toml").write_text(textwrap.dedent(f"""
            [library]
            name    = "myapp"
            version = "0.1.0"

            [dependencies]
            lamrep_a = "^1.0"

            [replace]
            lamrep_b = {{ path = "{local_b}" }}
        """).lstrip(), encoding="utf-8")
        (proj / "main.lam").write_text(textwrap.dedent("""
            from lamrep_a import tag_a;
            func main() { print(tag_a()); }
        """).lstrip(), encoding="utf-8")

        r = _run("install", "--registry", url, cwd=proj)
        assert r.returncode == 0, (r.returncode, r.stderr)

        # B on disk is the local override.
        installed_b = (proj / "extlibs" / "lamrep_b" / "__init__.lam"
                       ).read_text()
        assert "local-b" in installed_b, installed_b
        # Lockfile pins B as path, not registry.
        lock = (proj / "lamlib.lock.toml").read_text()
        # B's pin block should be tagged source = "path".
        b_idx = lock.index("[pins.lamrep_b]")
        b_block = lock[b_idx:b_idx + 400]
        assert 'source = "path"' in b_block, b_block
    print("PASS: [replace] applies to transitive deps too")


# ── Driver ──────────────────────────────────────────────────

def main() -> int:
    tests = [
        test_replace_path_overrides_registry,
        test_replace_propagates_to_transitive_deps,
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
        print(f"Replace / workspace: {failures} of {len(tests)} tests failed")
        return 1
    print(f"Replace / workspace: {len(tests)} tests passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
