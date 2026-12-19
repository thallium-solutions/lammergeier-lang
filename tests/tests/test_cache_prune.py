#!/usr/bin/env python3
"""Automatic pruning of the compiler cache, end to end with the native
compiler (``LAMC_BIN``, default ``build/lamc``):

- ``lamc cache info`` / ``lamc cache prune`` / ``lamc cache clear``.
- After a build, pruning runs (``LAMC_CACHE_PRUNE_INTERVAL``,
  ``LAMC_CACHE_MAX_SIZE``); ``--no-cache`` builds leave the cache alone.
- A build after a prune produces the same Go (entries are recomputed).

The in-process cases (sizes, LRU order, own entries only, work in progress,
hits marking entries used, the stamp) are the Lam unit test
``compiler/tests/unit/test_cache_prune.lam``:

    (cd compiler && ../build/lamc tests/unit/test_cache_prune.lam -o ../build/unit/test_cache_prune)
    build/unit/test_cache_prune

Run with ``python3 tests/tests/test_cache_prune.py``.
"""
from __future__ import annotations

import os
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))

LAMC = shlex.split(os.environ["LAMC_BIN"]) if os.environ.get("LAMC_BIN") else [str(ROOT / "build" / "lamc")]

# The per-module entries a build stores: front-end entries (``*.lamfe``; the
# Python compiler's ``compiler/frontend.py`` cache, which the native compiler
# does not have), harvested module metadata (``harvest/*.lamc``) and
# transpiled library modules (``*.json``).
ENTRY_PATTERNS = ("*.lamfe", "*.lamc", "*.json")


def _entries(cache: Path) -> list[Path]:
    return [p for pattern in ENTRY_PATTERNS for p in cache.rglob(pattern)]


def _lamc(args: list[str], cache: Path, **env_extra: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "LAMC_CACHE_DIR": str(cache), **env_extra}
    return subprocess.run([*LAMC, *args], capture_output=True, text=True, timeout=600, env=env)


def case_builds_after_pruning() -> None:
    import test_parallel_build as T

    with tempfile.TemporaryDirectory() as tmp_name:
        tmp = Path(tmp_name)
        main = T._write_program(tmp / "app", T.MODULES)
        cache = tmp / "cache"
        first = _lamc(["build", str(main), "--emit-go"], cache, LAMC_CACHE_PRUNE_INTERVAL="0")
        assert first.returncode == 0, first.stderr
        info = _lamc(["cache", "info"], cache)
        assert info.returncode == 0, info.stderr
        for kind in ("library", "frontend", "harvest", "checks", "total", "max size"):
            assert kind in info.stdout, info.stdout
        # A cap below one entry: the next build's automatic prune empties the cache.
        pruned = _lamc(["build", str(main), "--emit-go"], cache,
                       LAMC_CACHE_PRUNE_INTERVAL="0", LAMC_CACHE_MAX_SIZE="1")
        assert pruned.returncode == 0 and pruned.stdout == first.stdout, "same Go with the cache in use"
        assert not _entries(cache), ("the cap was enforced", _entries(cache))
        again = _lamc(["build", str(main), "--emit-go"], cache)
        assert again.returncode == 0 and again.stdout == first.stdout, "entries are recomputed: same Go"
        assert list(cache.rglob("*.lamc")) and list(cache.rglob("*.json")), "and stored again"
        # ``lamc cache prune --max-size`` and ``lamc cache clear``.
        manual = _lamc(["cache", "prune", "--max-size", "1"], cache)
        assert manual.returncode == 0 and "removed" in manual.stdout, manual.stdout + manual.stderr
        assert not _entries(cache), _entries(cache)
        bad = _lamc(["cache", "prune", "--max-size", "lots"], cache)
        assert bad.returncode == 2, bad.stderr
        _lamc(["build", str(main), "--emit-go"], cache)
        clear = _lamc(["cache", "clear"], cache)
        assert clear.returncode == 0 and not _entries(cache), clear.stderr
        legacy = _lamc(["build", str(main), "--clear-cache"], cache)
        assert legacy.returncode == 0, legacy.stderr
        # --no-cache builds leave the cache alone (no prune either).
        _lamc(["build", str(main), "--emit-go"], cache)
        count = len(_entries(cache))
        assert count > 0, "the cached build stored entries"
        nocache = _lamc(["build", str(main), "--emit-go", "--no-cache"], cache,
                        LAMC_CACHE_PRUNE_INTERVAL="0", LAMC_CACHE_MAX_SIZE="1")
        assert nocache.returncode == 0 and len(_entries(cache)) == count


def main() -> int:
    cases = [
        case_builds_after_pruning,
    ]
    for case in cases:
        case()
        print(f"  ok  {case.__name__}")
    print(f"cache prune: {len(cases)} checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
