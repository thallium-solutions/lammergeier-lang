"""The formatter of the native compiler, called as a black box.

``format_lam_source(source)`` runs ``lamc fmt`` (``LAMC_BIN``: a command,
split like a shell; default ``build/lamc``, built by
``sh scripts/build-compiler.sh``) on a temporary copy of ``source`` and
returns what the compiler's ``Formatter.formatLamSource`` returns:
``FormatResult(text, changed)``, ``text`` from ``lamc fmt --stdout`` and
``changed`` from ``lamc fmt --check`` (exit status 1: the file is not
formatted; ``check=False`` skips that run, for callers that only read
``text``: ``changed`` is then ``text != source``, the compiler's own
definition). A source the formatter refuses (``error: cannot format``)
raises ``FormatError``; any other failure (a crash) raises
``FormatterCrash``.
"""

from __future__ import annotations

import os
import shlex
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
LAMC = shlex.split(os.environ["LAMC_BIN"]) if os.environ.get("LAMC_BIN") else [str(ROOT / "build" / "lamc")]


@dataclass(frozen=True)
class FormatResult:
    text: str
    changed: bool


class FormatError(Exception):
    """``lamc fmt`` refused the source (the compiler's ``FormatError``)."""


class FormatterCrash(Exception):
    """``lamc fmt`` failed in another way."""


def _fmt(path: Path, flag: str) -> subprocess.CompletedProcess:
    # Bytes, not text: the output is compared byte for byte (no newline
    # translation).
    return subprocess.run(LAMC + ["fmt", str(path), flag], capture_output=True, timeout=120)


def format_lam_source(source: str, check: bool = True) -> FormatResult:
    if "\r" in source:
        # `lamc fmt` reads files with universal newlines; the in-process
        # formatter would see the `\r`.
        raise ValueError("format_lam_source: the source contains a carriage return")
    with tempfile.TemporaryDirectory(prefix="lam_fmt_") as tmp:
        path = Path(tmp) / "source.lam"
        path.write_bytes(source.encode("utf-8"))
        out = _fmt(path, "--stdout")
        stderr = out.stderr.decode("utf-8", "replace")
        if out.returncode != 0:
            prefix = f"error: cannot format {path}: "
            if out.returncode == 1 and stderr.startswith(prefix):
                raise FormatError(stderr[len(prefix):].rstrip("\n"))
            raise FormatterCrash(f"lamc fmt --stdout exited with {out.returncode}: {stderr}")
        text = out.stdout.decode("utf-8")
        if not check:
            return FormatResult(text, text != source)
        checked = _fmt(path, "--check")
        if checked.returncode not in (0, 1):
            raise FormatterCrash(f"lamc fmt --check exited with {checked.returncode}: {checked.stderr.decode('utf-8', 'replace')}")
        changed = checked.returncode == 1
        if changed != (text != source):
            raise FormatterCrash(f"lamc fmt --check says changed={changed}, --stdout says changed={text != source}")
        return FormatResult(text, changed)
