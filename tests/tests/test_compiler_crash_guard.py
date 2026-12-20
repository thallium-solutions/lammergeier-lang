#!/usr/bin/env python3
"""The compiler crash guard (``compiler/support/ice.lam``, docs/SAFETY.md): whatever the
input, ``lamc`` ends with a Lam diagnostic or an ``internal compiler error``
report and a non-zero status, never a raw crash (a Go panic trace); a Go build
failure of generated code (not of a ``go!`` block) is an internal compiler
error with the Lam location of the Go error.

Black box: the native compiler (``LAMC_BIN``, default ``build/lamc``). The
internal-error cases run ``compiler/tests/unit/ice_inject.lam`` (``lamc``
behind the same crash guard, with a transpiler broken on purpose), built
by this test with the compiler under test (``LAMC_ICE_INJECT_BIN`` names a
prebuilt one)."""

from __future__ import annotations

import atexit
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
LAMC = shlex.split(os.environ["LAMC_BIN"]) if os.environ.get("LAMC_BIN") else [str(ROOT / "build" / "lamc")]


def lamc_bytes(data: bytes, extra_env: dict | None = None, name: str = "main.lam"):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / name
        path.write_bytes(data)
        env = dict(os.environ)
        env.pop("LAMC_TRACEBACK", None)
        env.setdefault("LAMC_WORKERS", "1")
        env.update(extra_env or {})
        return subprocess.run(
            [*LAMC, "build", str(path), "-o", str(Path(tmp) / "main")],
            capture_output=True, text=True, errors="replace", timeout=300, env=env, cwd=tmp,
        )


def lamc(text: str, **kw):
    return lamc_bytes(text.encode("utf-8"), **kw)


def no_traceback(proc) -> None:
    """No raw crash: neither a Python traceback nor a Go panic or runtime
    trace (the guard catches panics; a fatal Go error would print these)."""
    out = proc.stderr + proc.stdout
    for marker in ("Traceback (most recent call last)", "panic: ", "goroutine ", "fatal error: "):
        assert marker not in out, out[-3000:]
    assert proc.returncode >= 0, ("killed by a signal", proc.returncode, out[-3000:])


def test_invalid_utf8() -> None:
    proc = lamc_bytes(b"func main() {\n    print(\"\xfd\xfe\")\n}\n")
    no_traceback(proc)
    assert proc.returncode == 1, proc.returncode
    assert "is not valid UTF-8 (byte 0xfd at offset" in proc.stderr, proc.stderr
    print("PASS: invalid UTF-8 is a clean error")


def test_random_bytes() -> None:
    import random
    rng = random.Random(7)
    for _ in range(5):
        proc = lamc_bytes(bytes(rng.randrange(256) for _ in range(200)))
        no_traceback(proc)
        assert proc.returncode != 0
    print("PASS: random bytes give clean errors")


def test_deep_block_nesting() -> None:
    n = 400
    src = "func main() {\n    x: int = 0\n"
    for i in range(n):
        src += "    " * (i + 1) + f"if x < {i + 10} {{\n"
    src += "x += 1\n" + "}\n" * n + "    print(x)\n}\n"
    proc = lamc(src)
    no_traceback(proc)
    assert proc.returncode == 1, proc.returncode
    assert "nests too deeply for lamc" in proc.stderr, proc.stderr[-2000:]
    print("PASS: nesting beyond the compiler's depth is a clean error")


def test_deep_expression_nesting() -> None:
    for src in (
        "func main() {\n    x: int = " + "-" * 3000 + "1\n    print(x)\n}\n",
        "func main() {\n    x: list[int] = " + "[" * 1000 + "]" * 1000 + "\n}\n",
    ):
        proc = lamc(src)
        no_traceback(proc)
        assert proc.returncode != 0
    print("PASS: deep expressions give clean errors")


def test_truncations_and_encodings() -> None:
    base = textwrap.dedent("""\
        class Box {
            func init(self, v: int) {
                self.v: int = v
            }
        }

        func main() {
            b: Box = Box(3)
            print(f"v={b.v}")
        }
        """)
    for cut in range(0, len(base), 7):
        proc = lamc(base[:cut])
        no_traceback(proc)
    for data in (
        b"\xef\xbb\xbf" + base.encode(),
        base.replace("\n", "\r\n").encode(),
        base.replace("\n", "\r").encode(),
        base[:40].encode() + b"\x00" + base[40:].encode(),
        "func main() {\n    héllo: int = 1\n    print(héllo)\n}\n".encode(),
        ('func main() {\n    s: str = "' + "a" * 200000 + '"\n    print(len(s))\n}\n').encode(),
    ):
        no_traceback(lamc_bytes(data))
    crlf = lamc_bytes(base.replace("\n", "\r\n").encode())
    assert crlf.returncode == 0, crlf.stderr
    print("PASS: truncated files, BOM, CRLF, CR, NUL, unicode and huge literals never crash")


_INJECT_BIN: list[str] = []


def inject_bin() -> str:
    """The fault-injection compiler (compiler/tests/unit/ice_inject.lam),
    built once per run with the compiler under test."""
    if os.environ.get("LAMC_ICE_INJECT_BIN"):
        return os.environ["LAMC_ICE_INJECT_BIN"]
    if not _INJECT_BIN:
        out_dir = tempfile.mkdtemp(prefix="lamc-ice-inject-")
        atexit.register(shutil.rmtree, out_dir, True)
        out = Path(out_dir) / "ice_inject"
        env = dict(os.environ)
        env.setdefault("LAMC_CACHE_DIR", str(Path(tempfile.gettempdir()) / "lamc-ice-inject-cache"))
        built = subprocess.run(
            [*LAMC, "build", "tests/unit/ice_inject.lam", "-o", str(out)],
            capture_output=True, text=True, timeout=1200, env=env, cwd=ROOT / "compiler",
        )
        assert built.returncode == 0, built.stderr[-3000:] + built.stdout[-3000:]
        _INJECT_BIN.append(str(out))
    return _INJECT_BIN[0]


def run_injected(mode: str, extra_env: dict | None = None):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "main.lam"
        path.write_text("func main() {\n    x: int = 2\n    print(x)\n}\n", encoding="utf-8")
        env = dict(os.environ)
        env.pop("LAMC_TRACEBACK", None)
        env["LAMC_WORKERS"] = "1"
        env["LAMC_ROOT"] = str(ROOT)
        env.update(extra_env or {})
        return subprocess.run([inject_bin(), mode, "build", str(path), "-o", str(Path(tmp) / "main")],
                              capture_output=True, text=True, errors="replace", timeout=300, env=env, cwd=tmp)


def test_internal_exception_is_reported() -> None:
    proc = run_injected("raise-in-loop")
    no_traceback(proc)
    assert proc.returncode == 70, (proc.returncode, proc.stderr)
    assert "internal compiler error: KeyError: 'boom'" in proc.stderr, proc.stderr
    assert "--> " in proc.stderr and "main.lam" in proc.stderr, proc.stderr
    assert "please report it" in proc.stderr, proc.stderr
    with_tb = run_injected("raise", {"LAMC_TRACEBACK": "1"})
    assert "Traceback (most recent call last)" in with_tb.stderr, with_tb.stderr
    print("PASS: a compiler exception is an internal compiler error (LAMC_TRACEBACK=1 shows the traceback)")


def test_generated_go_failure_is_internal_error() -> None:
    proc = run_injected("bad-go")
    no_traceback(proc)
    assert proc.returncode == 1, (proc.returncode, proc.stderr)
    assert "internal compiler error: the generated Go did not build" in proc.stderr, proc.stderr
    assert "line 2: cannot use \"x\"" in proc.stderr, proc.stderr
    assert ">>>    2 |     x: int = 2" in proc.stderr, proc.stderr
    assert "please report it" in proc.stderr, proc.stderr
    print("PASS: a Go build failure of generated code is an internal compiler error at the Lam line")


def test_go_block_failure_stays_user_error() -> None:
    proc = lamc("func main() {\n    go! { var typed string = 1 }\n}\n")
    no_traceback(proc)
    assert proc.returncode == 1
    assert "error: Go build failed for" in proc.stderr, proc.stderr
    assert "internal compiler error" not in proc.stderr, proc.stderr
    print("PASS: a Go error inside go! stays the user's Go build error")


def test_go_block_error_line() -> None:
    """Found by the fuzzer: a Go error in a multi-line go! block was reported
    one line too high (at the line before the faulty Go line), also after
    an ``import`` line of the block."""
    proc = lamc(
        "func f(pair: any) -> str {\n"
        "    go! {\n"
        "        p := pair.([]interface{})\n"
        "        return p.Sprintf(\"%v\", p[0])\n"
        "    }\n"
        "}\n"
        "\n"
        "func main() {\n"
        "    go! {\n"
        "        import \"strings\"\n"
        "        _ = strings.ToUpper(undefinedName)\n"
        "    }\n"
        "    print(f([1]))\n"
        "}\n")
    no_traceback(proc)
    assert proc.returncode == 1
    assert "error: Go build failed for" in proc.stderr, proc.stderr
    assert "line 4: p.Sprintf undefined" in proc.stderr, proc.stderr
    assert "line 11: undefined: undefinedName" in proc.stderr, proc.stderr
    print("PASS: a Go error inside go! is reported at its own line")


def test_program_without_main() -> None:
    """Found by the fuzzer: a file without ``func main()`` failed in go build
    ("function main is undeclared in the main package")."""
    proc = lamc("# only declarations\nfunc helper() -> int {\n    return 1\n}\n")
    no_traceback(proc)
    assert proc.returncode == 1, proc.returncode
    assert "error[main]: the program has no `func main()`" in proc.stderr, proc.stderr
    assert "Go build failed" not in proc.stderr and "internal compiler error" not in proc.stderr, proc.stderr
    proc = lamc("")
    no_traceback(proc)
    assert "the program has no `func main()`" in proc.stderr, proc.stderr
    print("PASS: a program without main is a Lam error")


def test_nul_byte_is_a_lam_error() -> None:
    """Found by the fuzzer: a NUL byte in a markup tag reached the Go source
    ("invalid NUL character")."""
    proc = lamc_bytes(b'func main() {\n    h: html = <><p\x00 class="a">x</p></>\n    print(h)\n}\n')
    no_traceback(proc)
    assert proc.returncode == 1, proc.returncode
    assert "line 2: the source contains a NUL byte" in proc.stderr, proc.stderr
    assert "internal compiler error" not in proc.stderr and "Go build failed" not in proc.stderr, proc.stderr
    print("PASS: a NUL byte in the source is a Lam error")


def main() -> int:
    tests = [
        test_invalid_utf8,
        test_random_bytes,
        test_deep_block_nesting,
        test_deep_expression_nesting,
        test_truncations_and_encodings,
        test_internal_exception_is_reported,
        test_generated_go_failure_is_internal_error,
        test_go_block_failure_stays_user_error,
        test_go_block_error_line,
        test_program_without_main,
        test_nul_byte_is_a_lam_error,
    ]
    failed = 0
    for test in tests:
        try:
            test()
        except AssertionError as exc:
            failed += 1
            print(f"FAIL: {test.__name__}: {str(exc)[:3000]}")
    print(f"Crash guard results: {len(tests) - failed} passed, {failed} failed, {len(tests)} total")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
