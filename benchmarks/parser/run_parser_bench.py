#!/usr/bin/env python3
"""Parser benchmarks: how fast is the Lark front-end on its own?

Isolates the parser from the rest of the compiler: the compiler's Lark port
(``compiler/lark``), and with ``--python`` the Python ``lark`` package on the
same input (its numbers before the migration are in benchmarks/results/):

* ``grammar build``: ``Lark(lammergeier.lark, parser="lalr")`` from the
  grammar text (LALR tables and lexers, no cache);
* ``grammar load``: the parser restored from its serialised form (what a
  ``lamc`` build pays with a warm cache);
* ``parse``: one parse of each program (lexing + LALR + tree building with
  ``propagate_positions``), median of ``--runs``.

The corpus is preprocessed once (the compiler's parse preprocessing,
``larkbench preprocess``, not timed): the
generated programs of the compiler benchmark (``gen_program.py``, three
sizes), ``benchmarks/compiler/corpus/*.lam`` and every stdlib module
(``lib/*.lam``, reported as one ``stdlib`` row).

The port runs as ``build/larkbench bench --grammar GRAMMAR --runs N FILE...``
(``--lam-bin`` overrides it; built from compiler/cmd/larkbench.lam when
missing), which prints one ``LARK_BENCH {json}`` line on stdout.

Usage::

    python3 benchmarks/parser/run_parser_bench.py
    python3 benchmarks/parser/run_parser_bench.py --runs 9 --json out/parser.json
    python3 benchmarks/parser/run_parser_bench.py --python
"""
from __future__ import annotations

import argparse
import io
import json
import platform
import re
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT / "benchmarks" / "compiler"))

SIZES = {"small": 5, "medium": 50, "large": 200}


def effective_lines(text: str) -> int:
    return sum(1 for line in text.splitlines() if line.strip() and not line.strip().startswith("#"))


def build_corpus(tmp: Path, lam_bin: str) -> list[tuple[str, list[Path], int]]:
    """``(name, preprocessed files, effective source lines)`` per row (the
    compiler's parse preprocessing: ``larkbench preprocess``)."""
    from gen_program import generate

    rows: list[tuple[str, list[tuple[str, str]]]] = []
    for label, units in SIZES.items():
        rows.append((f"generated-{label}", [(f"generated_{label}.lam", generate(units))]))
    for path in sorted((ROOT / "benchmarks" / "compiler" / "corpus").glob("*.lam")):
        rows.append((path.stem, [(path.name, path.read_text(encoding="utf-8"))]))
    rows.append(("stdlib", [(p.name, p.read_text(encoding="utf-8")) for p in sorted((ROOT / "lib").glob("*.lam"))]))

    corpus: list[tuple[str, list[Path], int]] = []
    pairs: list[str] = []
    for name, sources in rows:
        files: list[Path] = []
        lines = 0
        for filename, text in sources:
            src = tmp / "src" / name / filename
            src.parent.mkdir(parents=True, exist_ok=True)
            src.write_text(text, encoding="utf-8")
            out = tmp / name / filename
            out.parent.mkdir(parents=True, exist_ok=True)
            pairs += [str(src), str(out)]
            files.append(out)
            lines += effective_lines(text)
        corpus.append((name, files, lines))
    subprocess.run([lam_bin, "preprocess", *pairs], check=True)
    return corpus


def bench_python(corpus: list[tuple[str, list[Path], int]], grammar: str, runs: int) -> dict:
    import lark
    from lark import Lark

    builds = []
    parser = None
    for _ in range(runs):
        start = time.perf_counter()
        parser = Lark(grammar, parser="lalr", start="file_input", propagate_positions=True)
        builds.append((time.perf_counter() - start) * 1000.0)
    blob = io.BytesIO()
    parser.save(blob)
    loads = []
    for _ in range(runs):
        blob.seek(0)
        start = time.perf_counter()
        parser = Lark.load(blob)
        loads.append((time.perf_counter() - start) * 1000.0)

    rows = []
    for name, files, lines in corpus:
        texts = [f.read_text(encoding="utf-8") for f in files]
        samples = []
        for _ in range(runs):
            start = time.perf_counter()
            for text in texts:
                parser.parse(text)
            samples.append((time.perf_counter() - start) * 1000.0)
        rows.append({"name": name, "files": len(files), "lines": lines,
                     "bytes": sum(len(t.encode("utf-8")) for t in texts),
                     "parse_ms": statistics.median(samples), "best_ms": min(samples)})
    return {"impl": f"python lark {lark.__version__}", "build_ms": statistics.median(builds),
            "load_ms": statistics.median(loads), "rows": rows}


def bench_lam(corpus: list[tuple[str, list[Path], int]], grammar_path: Path, runs: int, lam_bin: str) -> dict:
    rows = []
    build_ms = load_ms = 0.0
    impl = "lam"
    for name, files, lines in corpus:
        cmd = [lam_bin, "bench", "--grammar", str(grammar_path), "--runs", str(runs), *map(str, files)]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        match = re.search(r"^LARK_BENCH (\{.*\})$", proc.stdout, re.M)
        if proc.returncode != 0 or not match:
            tail = (proc.stderr.strip().splitlines() or ["no LARK_BENCH line"])[-1]
            raise RuntimeError(f"{name}: {tail}")
        doc = json.loads(match.group(1))
        impl = doc.get("impl", impl)
        build_ms, load_ms = doc["build_ms"], doc["load_ms"]
        rows.append({"name": name, "files": len(files), "lines": lines,
                     "bytes": sum(f.stat().st_size for f in files),
                     "parse_ms": doc["parse_ms"], "best_ms": doc["best_ms"]})
    return {"impl": impl, "build_ms": build_ms, "load_ms": load_ms, "rows": rows}


def report(result: dict) -> None:
    print()
    print(f"{result['impl']}: grammar build {result['build_ms']:.1f} ms, grammar load {result['load_ms']:.1f} ms")
    header = f"{'program':<28}{'files':>6}{'lines':>8}{'parse ms':>11}{'best ms':>10}{'lines/s':>11}{'MB/s':>8}"
    print(header)
    print("-" * len(header))
    for r in result["rows"]:
        secs = r["parse_ms"] / 1000.0
        lps = r["lines"] / secs if secs > 0 else 0.0
        mbs = r["bytes"] / secs / 1e6 if secs > 0 else 0.0
        print(f"{r['name']:<28}{r['files']:>6}{r['lines']:>8}{r['parse_ms']:>11.1f}{r['best_ms']:>10.1f}{lps:>11.0f}{mbs:>8.2f}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--runs", type=int, default=5, help="repetitions per measurement (default 5)")
    ap.add_argument("--lam-bin", default=str(ROOT / "build" / "larkbench"),
                    help="the Lark port's driver (compiler/cmd/larkbench.lam; default build/larkbench, built when missing)")
    ap.add_argument("--python", action="store_true",
                    help="also measure the Python lark package (pip install lark) on the same input, for comparison")
    ap.add_argument("-f", "--filter", default="", help="only programs whose name contains this text")
    ap.add_argument("--json", help="write the results to this file")
    args = ap.parse_args()

    grammar_path = ROOT / "lammergeier.lark"
    grammar = grammar_path.read_text(encoding="utf-8")
    if not Path(args.lam_bin).exists():
        subprocess.run([str(ROOT / "lamc"), "build", "cmd/larkbench.lam", "-o", args.lam_bin],
                       cwd=str(ROOT / "compiler"), check=True)
    results = []
    with tempfile.TemporaryDirectory(prefix="lam-parser-bench-") as tmp_name:
        corpus = [c for c in build_corpus(Path(tmp_name), args.lam_bin) if args.filter.lower() in c[0].lower()]
        if args.python:
            results.append(bench_python(corpus, grammar, args.runs))
        try:
            results.append(bench_lam(corpus, grammar_path, args.runs, args.lam_bin))
        except RuntimeError as exc:
            print(f"FAILED: lam port: {exc}", file=sys.stderr)
            return 1
    for result in results:
        report(result)
    if len(results) == 2:
        base = {r["name"]: r for r in results[0]["rows"]}
        print()
        print(f"{'program':<28}{'python ms':>11}{'lam ms':>10}{'speed-up':>10}")
        for r in results[1]["rows"]:
            p = base[r["name"]]["parse_ms"]
            print(f"{r['name']:<28}{p:>11.1f}{r['parse_ms']:>10.1f}{(p / r['parse_ms'] if r['parse_ms'] else 0):>9.1f}x")
    if args.json:
        doc = {"schema_version": 1, "kind": "parser", "runs": args.runs,
               "host": {"python": platform.python_version(), "machine": platform.machine(), "system": platform.system()},
               "results": results}
        Path(args.json).parent.mkdir(parents=True, exist_ok=True)
        Path(args.json).write_text(json.dumps(doc, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
