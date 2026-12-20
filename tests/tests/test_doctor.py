#!/usr/bin/env python3
"""`lamc version` and `lamc doctor` (also `--version` / `--doctor`), black box.

Runs the native compiler (`LAMC_BIN`, default `build/lamc`, built by
`sh scripts/build-compiler.sh`): the version command prints the semantic
version, the human report and `--json` carry every section (project
discovery from the working directory, cache, Go, language server, bootstrap
compiler), `--strict` fails only on missing required tools. The native
compiler needs Go but neither Python nor `lark`: its report has no `python`,
`lark` or `requirements` entries, and reports the bootstrap compiler that
rebuilds `lamc` from source (`LAMC_BOOTSTRAP`, else the `lamc` on PATH) as
information, never as a strict failure.
"""
from __future__ import annotations

import json
import os
import re
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
LAMC_BIN = os.environ.get("LAMC_BIN") or str(ROOT / "build" / "lamc")
LAMC_VERSION = re.search(r'"([^"]+)"', (ROOT / "compiler" / "version.lam").read_text(encoding="utf-8")).group(1)


def run(args: list[str], env: dict[str, str] | None = None, cwd: str | None = None) -> subprocess.CompletedProcess:
    full = dict(os.environ)
    full.pop("LAMC_BOOTSTRAP", None)
    full["LAMC_CACHE_DIR"] = full.get("LAMC_TEST_CACHE_DIR", str(Path(tempfile.gettempdir()) / "lamc-doctor-cache"))
    full.update(env or {})
    return subprocess.run([LAMC_BIN, *args], capture_output=True, text=True, env=full, cwd=cwd, timeout=60)


def empty_path_env(td: str) -> dict[str, str]:
    empty = Path(td) / "empty-bin"
    empty.mkdir(exist_ok=True)
    return {"PATH": str(empty)}


def write_script(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


def test_version_command_reports_semver() -> None:
    for args in (["version"], ["--version"]):
        proc = run(args)
        assert proc.returncode == 0, proc.stderr
        assert proc.stdout.strip() == LAMC_VERSION, proc.stdout
        assert re.fullmatch(r"\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?", proc.stdout.strip()), proc.stdout


def test_doctor_reports_native_fields() -> None:
    proc = run(["doctor"])
    assert proc.returncode == 0, proc.stderr
    out = proc.stdout
    for field in (
        "Lammergeier doctor",
        "lamc:",
        "go:",
        "bootstrap:",
        "project root:",
        "manifest:",
        "compiler root:",
        "stdlib path:",
        "cache path:",
        "cache library:",
        "cache parser:",
        "cache package:",
        "cache max size:",
        "lammergeier-lsp:",
        "path entries:",
        "go env:",
        "extension vscode:",
    ):
        assert field in out, out
    for absent in ("\npython:", "\nlark:", "\nrequirements:"):
        assert absent not in out, out
    assert f"lamc: {LAMC_VERSION} (native, " in out, out


def test_doctor_flag_alias_works() -> None:
    proc = run(["--doctor"])
    assert proc.returncode == 0, proc.stderr
    assert "Lammergeier doctor" in proc.stdout


def test_doctor_missing_tools_are_clear() -> None:
    with tempfile.TemporaryDirectory() as td:
        proc = run(["doctor"], env=empty_path_env(td))
    assert proc.returncode == 0, proc.stderr
    out = proc.stdout
    assert "go: missing (go not found on PATH)" in out, out
    assert "go env: unavailable (go not found on PATH)" in out, out
    assert "lammergeier-lsp:" in out and "not on PATH" in out, out
    assert "bootstrap: missing (" in out and "LAMC_BOOTSTRAP" in out, out


def test_doctor_json_reports_required_sections() -> None:
    proc = run(["doctor", "--json"])
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    for key in (
        "lamc", "go", "lsp", "bootstrap", "paths", "stdlib", "compiler_files",
        "path", "cache", "go_env", "extensions", "platform", "strict",
    ):
        assert key in payload, payload.keys()
    for key in ("python", "lark", "dependencies"):
        assert key not in payload, payload.keys()
    assert payload["lamc"]["version"] == LAMC_VERSION
    assert payload["lamc"]["kind"] == "native"
    assert Path(payload["lamc"]["path"]).resolve() == Path(LAMC_BIN).resolve(), payload["lamc"]
    assert payload["strict"] == {"enabled": False, "ok": True, "failures": []}, payload["strict"]
    assert payload["paths"]["compiler_root"] == str(ROOT), payload["paths"]
    assert payload["compiler_files"]["files"] == {"grammar": True}, payload["compiler_files"]
    assert payload["stdlib"]["ok"] is True
    # Python's json.dumps(indent=2, sort_keys=True)
    assert proc.stdout == json.dumps(payload, indent=2, sort_keys=True) + "\n", proc.stdout


def test_doctor_strict_fails_on_missing_go_but_not_on_bootstrap() -> None:
    with tempfile.TemporaryDirectory() as td:
        proc = run(["doctor", "--strict", "--json"], env=empty_path_env(td))
    assert proc.returncode == 1, proc.stdout + proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["strict"]["enabled"] is True
    assert payload["strict"]["ok"] is False
    assert "go" in payload["strict"]["failures"], payload["strict"]
    assert "bootstrap" not in payload["strict"]["failures"], payload["strict"]
    assert payload["bootstrap"]["ok"] is False


def test_doctor_strict_passes_with_go() -> None:
    proc = run(["doctor", "--strict"])
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "strict failures" not in proc.stdout, proc.stdout


def test_doctor_reports_a_python_bootstrap() -> None:
    with tempfile.TemporaryDirectory() as td:
        fake = write_script(
            Path(td) / "lamc-py",
            "#!/usr/bin/env python3\nimport sys\nprint('4.16.0' if sys.argv[1:] == ['version'] else 'usage')\n",
        )
        proc = run(["doctor", "--json"], env={"LAMC_BOOTSTRAP": str(fake)})
        human = run(["doctor"], env={"LAMC_BOOTSTRAP": str(fake)})
    assert proc.returncode == 0, proc.stderr
    boot = json.loads(proc.stdout)["bootstrap"]
    assert boot["kind"] == "python", boot
    assert boot["version"] == "4.16.0", boot
    assert boot["path"] == str(fake), boot
    assert boot["source"] == "LAMC_BOOTSTRAP", boot
    assert boot["python"]["ok"] is True and boot["python"]["version"], boot
    assert boot["lark"]["required"] == "installed", boot
    # a Python bootstrap builds lamc only with lark installed
    assert boot["ok"] is boot["lark"]["ok"], boot
    if boot["ok"]:
        assert f"bootstrap: ok (4.16.0 python ({fake}))" in human.stdout, human.stdout
    else:
        assert "bootstrap: missing (" in human.stdout and "lark" in human.stdout, human.stdout
    assert "  python: " in human.stdout and "  lark: " in human.stdout, human.stdout


def test_doctor_reports_a_native_bootstrap_on_path() -> None:
    with tempfile.TemporaryDirectory() as td:
        bindir = Path(td) / "bin"
        bindir.mkdir()
        (bindir / "lamc").symlink_to(Path(LAMC_BIN).resolve())
        env = {"PATH": str(bindir)}
        proc = run(["doctor", "--json"], env=env)
    assert proc.returncode == 0, proc.stderr
    boot = json.loads(proc.stdout)["bootstrap"]
    assert boot["ok"] is True, boot
    assert boot["kind"] == "native", boot
    assert boot["version"] == LAMC_VERSION, boot
    assert boot["source"] == "PATH", boot
    assert "python" not in boot and "lark" not in boot, boot


def test_doctor_reports_the_checkout_launcher_as_native() -> None:
    """`~/.local/bin/lamc` is the checkout's `lamc` shell launcher (install.sh
    links it): the bootstrap is the native build/lamc it runs."""
    with tempfile.TemporaryDirectory() as td:
        bindir = Path(td) / "bin"
        bindir.mkdir()
        (bindir / "lamc").symlink_to(ROOT / "lamc")
        env = {"PATH": f"{bindir}{os.pathsep}/usr/bin{os.pathsep}/bin"}
        proc = run(["doctor", "--json"], env=env)
    assert proc.returncode == 0, proc.stderr
    boot = json.loads(proc.stdout)["bootstrap"]
    assert boot["ok"] is True, boot
    assert boot["kind"] == "native", boot
    assert boot["version"] == LAMC_VERSION, boot


def test_doctor_reports_a_broken_bootstrap() -> None:
    proc = run(["doctor", "--json"], env={"LAMC_BOOTSTRAP": "/nonexistent/lamc"})
    assert proc.returncode == 0, proc.stderr
    boot = json.loads(proc.stdout)["bootstrap"]
    assert boot["ok"] is False, boot
    assert boot["source"] == "LAMC_BOOTSTRAP", boot
    assert "/nonexistent/lamc" in boot["message"], boot


def test_doctor_project_discovery_reports_nearest_manifest() -> None:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td).resolve()
        nested = root / "a" / "b"
        nested.mkdir(parents=True)
        manifest = root / "lamlib.toml"
        manifest.write_text('[library]\nname = "doctor_proj"\nversion = "0.1.0"\n', encoding="utf-8")
        proc = run(["doctor", "--json"], cwd=str(nested))
    assert proc.returncode == 0, proc.stderr
    paths = json.loads(proc.stdout)["paths"]
    assert paths["project_root"] == str(root), paths
    assert paths["manifest"] == str(manifest), paths
    assert paths["cwd"] == str(nested), paths


def test_doctor_cache_report_reads_the_environment() -> None:
    with tempfile.TemporaryDirectory() as td:
        cache = Path(td) / "libs"
        (cache / "parsers").mkdir(parents=True)
        (cache / "parsers" / "t.bin").write_bytes(b"x" * 2048)
        (cache / "a.json").write_text("{}", encoding="utf-8")
        proc = run(
            ["doctor", "--json"],
            env={"LAMC_CACHE_DIR": str(cache), "LAMC_CACHE": str(Path(td) / "pkgs"), "LAMC_CACHE_MAX_SIZE": "3MiB"},
        )
        human = run(["doctor"], env={"LAMC_CACHE_DIR": str(cache), "LAMC_CACHE_MAX_SIZE": "3MiB"})
    assert proc.returncode == 0, proc.stderr
    report = json.loads(proc.stdout)["cache"]
    assert report["library"] == {"path": str(cache), "exists": True, "files": 2, "size_bytes": 2050, "unreadable": 0}, report
    assert report["parser"]["files"] == 1 and report["parser"]["size_bytes"] == 2048, report
    assert report["package"] == {"path": str(Path(td) / "pkgs"), "exists": False, "files": 0, "size_bytes": 0, "unreadable": 0}, report
    assert report["max_size_bytes"] == 3 * 1024 * 1024, report
    assert f"cache library: 2 file(s), 2.0 KiB, unreadable=0 ({cache})" in human.stdout, human.stdout
    assert "cache max size: 3.0 MiB (LAMC_CACHE_MAX_SIZE; `lamc cache info`)" in human.stdout, human.stdout


def test_doctor_requires_go_1_27() -> None:
    """lamc needs Go 1.27+ (the stdlib's golang.org/x/crypto needs 1.26; lamc is
    built and tested with 1.27, whose encoding/json is the v2 engine)."""
    for version, ok in (("go1.26.12", False), ("go1.27.0", True), ("go1.28.1", True)):
        with tempfile.TemporaryDirectory() as td:
            env = empty_path_env(td)
            write_script(Path(td) / "empty-bin" / "go", f"#!/bin/sh\necho 'go version {version} linux/amd64'\n")
            proc = run(["doctor", "--json"], env=env)
            payload = json.loads(proc.stdout)
            go = payload["go"]
            assert go["ok"] is ok, (version, go)
            assert go["required"] == ">=1.27", go
            if not ok:
                assert "below required >=1.27" in go["message"], go
                human = run(["doctor"], env=env).stdout
                line = next((l for l in human.splitlines() if l.startswith("go:")), "")
                assert line.startswith("go: failed (") and "below required >=1.27" in line, human


def main() -> int:
    if not Path(LAMC_BIN).exists():
        print(f"error: {LAMC_BIN} does not exist: build it with `sh scripts/build-compiler.sh`")
        return 2
    tests = [
        test_version_command_reports_semver,
        test_doctor_reports_native_fields,
        test_doctor_flag_alias_works,
        test_doctor_missing_tools_are_clear,
        test_doctor_json_reports_required_sections,
        test_doctor_strict_fails_on_missing_go_but_not_on_bootstrap,
        test_doctor_strict_passes_with_go,
        test_doctor_requires_go_1_27,
        test_doctor_reports_a_python_bootstrap,
        test_doctor_reports_a_native_bootstrap_on_path,
        test_doctor_reports_the_checkout_launcher_as_native,
        test_doctor_reports_a_broken_bootstrap,
        test_doctor_project_discovery_reports_nearest_manifest,
        test_doctor_cache_report_reads_the_environment,
    ]
    failures = 0
    for test in tests:
        try:
            test()
        except AssertionError as exc:
            failures += 1
            print(f"FAIL: {test.__name__}: {exc}")
        except Exception as exc:
            failures += 1
            print(f"ERROR: {test.__name__}: {exc!r}")
    print()
    print("=" * 60)
    if failures:
        print(f"doctor: {failures} of {len(tests)} tests failed")
        return 1
    print(f"doctor: {len(tests)} tests passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
