#!/usr/bin/env python3
"""The compiler cache is private to its user.

Cache entries are code (transpiled Go) and parser tables the compiler loads,
so a cache another user can write could inject code into every build:

- a new cache directory (``LAMC_CACHE_DIR``) is created ``0700``, and the
  build's entries end up only under it;
- an existing cache directory of the user with group or other bits
  (``0755``, ``0775`` under umask 002) is tightened to ``0700``;
- a cache directory every user can write (``0777``, ``0773``) is not used: the
  build warns and works with a private cache it deletes afterwards, and the
  directory is left as it was.

The compiler under test is ``LAMC_BIN`` (shell-split), else the ``lamc``
launcher of this checkout.

Run with ``python3 tests/tests/test_cache_permissions.py``.
"""
from __future__ import annotations

import os
import shlex
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LAMC = (shlex.split(os.environ["LAMC_BIN"]) if os.environ.get("LAMC_BIN")
        else [str(ROOT / "lamc")])

PROGRAM = """from lamjson import Json

func main() {
    print(Json.encode({"ok": true}).unwrapOr(""))
}
"""


def build(work: Path, cache: Path) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ, LAMC_CACHE_DIR=str(cache), TMPDIR=str(work / "tmp"))
    (work / "tmp").mkdir(exist_ok=True)
    return subprocess.run(LAMC + ["build", str(work / "main.lam"), "-o", str(work / "main"), "--run"],
                          cwd=work, env=env, capture_output=True, text=True, timeout=300)


def mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def test_new_cache_is_private() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        (work / "main.lam").write_text(PROGRAM)
        cache = work / "cache"
        r = build(work, cache)
        assert r.returncode == 0, r.stderr
        assert r.stdout.strip() == '{"ok":true}', r.stdout
        assert mode(cache) == 0o700, oct(mode(cache))
        assert any(cache.iterdir()), "the build wrote no cache entry"
        assert "not private" not in r.stderr, r.stderr
    print("PASS: a new cache directory is created 0700")


def test_readable_cache_is_tightened() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        (work / "main.lam").write_text(PROGRAM)
        cache = work / "cache"
        cache.mkdir()
        for bits in (0o755, 0o775):
            cache.chmod(bits)
            r = build(work, cache)
            assert r.returncode == 0, r.stderr
            assert "not private" not in r.stderr, r.stderr
            assert mode(cache) == 0o700, oct(mode(cache))
            assert any(cache.iterdir()), "the build wrote no cache entry"
    print("PASS: an existing 0755 / 0775 cache directory is tightened to 0700")


def test_writable_cache_is_not_used() -> None:
    for bits in (0o777, 0o773):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            (work / "main.lam").write_text(PROGRAM)
            cache = work / "cache"
            cache.mkdir()
            cache.chmod(bits)
            r = build(work, cache)
            assert r.returncode == 0, r.stderr
            assert r.stdout.strip() == '{"ok":true}', r.stdout
            assert "not private" in r.stderr, r.stderr
            assert mode(cache) == bits, oct(mode(cache))
            assert not any(cache.iterdir()), sorted(p.name for p in cache.iterdir())
            leftovers = [p.name for p in (work / "tmp").iterdir()]
            assert leftovers == [], leftovers
    print("PASS: a cache directory every user can write is not used (private cache, warning)")


def main() -> int:
    tests = [test_new_cache_is_private, test_readable_cache_is_tightened, test_writable_cache_is_not_used]
    failed = 0
    for t in tests:
        try:
            t()
        except AssertionError as e:
            failed += 1
            print(f"FAIL: {t.__name__}: {e}")
    print("=" * 60)
    print(f"Cache permissions: {len(tests) - failed} tests passed" if failed == 0
          else f"Cache permissions: {failed} of {len(tests)} tests failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
