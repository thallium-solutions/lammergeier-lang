#!/usr/bin/env python3
"""Tests for Go dependency-resolution diagnostics in the compiler driver.

Black box: the native compiler (``LAMC_BIN``, default ``build/lamc``) runs
with a ``go`` wrapper first on ``PATH`` that records every invocation, makes
``go mod tidy`` fail like a module lookup error and hands every other
command to the real ``go``.
"""

from __future__ import annotations

import os
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
LAMC = shlex.split(os.environ["LAMC_BIN"]) if os.environ.get("LAMC_BIN") else [str(ROOT / "build" / "lamc")]

FAKE_GO = """#!/bin/sh
# Records the command line (one argument per line, a blank line after it).
for arg in "$@"; do printf '%s\\n' "$arg" >> "{log}"; done
printf '\\n' >> "{log}"
if [ "$1" = "mod" ] && [ "$2" = "tidy" ]; then
    echo "go: example.com/missing@v0.0.1: module lookup disabled" >&2
    exit 1
fi
exec "{real_go}" "$@"
"""


def _recorded_calls(log: Path) -> list[list[str]]:
    if not log.exists():
        return []
    calls: list[list[str]] = []
    current: list[str] = []
    for line in log.read_text(encoding="utf-8").split("\n")[:-1]:
        if line == "":
            calls.append(current)
            current = []
        else:
            current.append(line)
    return calls


def test_go_mod_tidy_failure_reports_module_resolution_error() -> None:
    real_go = shutil.which("go")
    assert real_go, "go is not on PATH"
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        source = root / "main.lam"
        output = root / "app"
        source.write_text(
            'func main() {\n    print("ok")\n}\n',
            encoding="utf-8",
        )
        bindir = root / "bin"
        bindir.mkdir()
        log = root / "go-calls.log"
        fake = bindir / "go"
        fake.write_text(FAKE_GO.format(log=log, real_go=real_go), encoding="utf-8")
        fake.chmod(fake.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        env = dict(os.environ)
        env["PATH"] = f"{bindir}{os.pathsep}{env.get('PATH', '')}"
        env["LAMC_CACHE_DIR"] = str(root / "cache")
        proc = subprocess.run(
            [*LAMC, "build", str(source), "-o", str(output), "--no-cache"],
            capture_output=True, text=True, timeout=300, env=env, cwd=td,
        )
        calls = _recorded_calls(log)

    assert proc.returncode == 1, (proc.returncode, proc.stderr)
    err = proc.stderr
    assert "error: Go module resolution failed for" in err, err
    assert "module lookup disabled" in err, err
    assert ["mod", "tidy"] in calls, calls
    assert ["build", "-buildvcs=false", "-o", str(output.resolve()), "."] not in calls, calls
    assert not any(call[:1] == ["build"] for call in calls), calls
    print("PASS: go mod tidy failures are reported before go build")


def main() -> int:
    tests = [test_go_mod_tidy_failure_reports_module_resolution_error]
    for test in tests:
        test()
    print(f"\nGo dependency diagnostics: {len(tests)} passed, 0 failed, {len(tests)} total")
    return 0


if __name__ == "__main__":
    sys.exit(main())
