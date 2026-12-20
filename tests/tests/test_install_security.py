#!/usr/bin/env python3
"""Security tests of the package manager (``lamc install``).

Black-box: every case drives the compiler under test (``LAMC_BIN``,
shell-split, default ``build/lamc``) against temporary directories, a
throwaway fake registry (``FakeRegistry``: a threaded HTTP server serving
crafted listings and tarballs, recording the requests it receives), the
reference registry ``tools/registry/server.py`` (through
``test_install_cli.registry``) and local git repositories.

Areas (docs/package_manager.md "Security"):

* tarball extraction: absolute names, ``..`` components, symbolic and hard
  links, device / FIFO entries, writes through an extracted link, duplicate
  entries, file modes, size and entry limits; ``lamc publish`` archiving
  no link;
* git sources: URLs and refs beginning with ``-``, ``ext::`` / ``fd::``
  transports and unknown schemes, no shell, no submodules, symbolic links
  leaving the checkout;
* lockfile integrity: ``sha256`` / ``tree_sha256`` checked on cache and
  network installs, ``--frozen`` and plain installs;
* registries: plain-HTTP warnings, ``LAMC_TOKEN`` kept to the registry's
  origin (also across redirects) and never printed.

Run with::

    python3 tests/tests/test_install_security.py [substring]
"""

from __future__ import annotations

import gzip
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import textwrap
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_install_cli as tic  # noqa: E402  (isolates HOME and LAMC_CACHE)

LAMC = tic.LAMC
TOKEN = "lamc-secret-token-6d1f"


# ── Fake registry ───────────────────────────────────────────

class FakeRegistry:
    """A registry serving fixed responses: ``routes[path]`` is
    ``(status, headers, body)``. ``requests`` records ``(path,
    Authorization header or None)`` of every request."""

    def __init__(self) -> None:
        self.routes: dict[str, tuple[int, dict[str, str], bytes]] = {}
        self.requests: list[tuple[str, str | None]] = []
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                owner.requests.append((self.path, self.headers.get("Authorization")))
                status, headers, body = owner.routes.get(
                    self.path, (404, {}, b'{"error": "not found"}'))
                self.send_response(status)
                sent_length = False
                for k, v in headers.items():
                    self.send_header(k, v)
                    sent_length = sent_length or k.lower() == "content-length"
                if not sent_length:
                    self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                try:
                    self.wfile.write(body)
                except OSError:
                    pass

            do_POST = do_GET  # noqa: N815

            def log_message(self, *_args) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self) -> "FakeRegistry":
        self.thread.start()
        return self

    def __exit__(self, *_exc) -> None:
        self.server.shutdown()
        self.server.server_close()

    def listing(self, name: str, versions: list[dict]) -> None:
        body = json.dumps({"name": name, "versions": versions}).encode()
        self.routes[f"/api/v1/libraries/{name}"] = (200, {"Content-Type": "application/json"}, body)

    def package(self, name: str, version: str, data: bytes, sha: str | None = "auto",
                tarball: str | None = None) -> str:
        """Serves ``data`` as ``name@version`` (its sha256 unless ``sha``
        is given; no ``sha256`` key when ``None``); the tarball path."""
        path = f"/t/{name}-{version}.tar.gz"
        self.routes[path] = (200, {"Content-Type": "application/gzip"}, data)
        entry: dict = {"version": version, "tarball": tarball or path}
        if sha == "auto":
            entry["sha256"] = hashlib.sha256(data).hexdigest()
        elif sha is not None:
            entry["sha256"] = sha
        self.listing(name, [entry])
        return path

    def auth_of(self, prefix: str) -> list[str | None]:
        return [auth for path, auth in self.requests if path.startswith(prefix)]


# ── Tarball builders ────────────────────────────────────────

MANIFEST = '[library]\nname = "{name}"\nversion = "{version}"\n'


def _info(name: str, kind: bytes = tarfile.REGTYPE, size: int = 0, mode: int = 0o644,
          link: str = "") -> tarfile.TarInfo:
    ti = tarfile.TarInfo(name)
    ti.type = kind
    ti.size = size
    ti.mode = mode
    ti.linkname = link
    ti.mtime = 1700000000
    return ti


class Tar:
    """A .tar.gz built entry by entry (names exactly as given)."""

    def __init__(self) -> None:
        self.raw = io.BytesIO()
        self.tar = tarfile.open(fileobj=self.raw, mode="w", format=tarfile.PAX_FORMAT)

    def dir(self, name: str, mode: int = 0o755) -> "Tar":
        self.tar.addfile(_info(name, tarfile.DIRTYPE, mode=mode))
        return self

    def file(self, name: str, text: str, mode: int = 0o644) -> "Tar":
        data = text.encode()
        self.tar.addfile(_info(name, size=len(data), mode=mode), io.BytesIO(data))
        return self

    def entry(self, name: str, kind: bytes, link: str = "") -> "Tar":
        self.tar.addfile(_info(name, kind, link=link))
        return self

    def package(self, name: str = "evil", version: str = "1.0.0") -> "Tar":
        root = f"{name}-{version}"
        self.dir(root)
        self.file(f"{root}/lamlib.toml", MANIFEST.format(name=name, version=version))
        self.file(f"{root}/__init__.lam", 'func tag() -> str { return "evil" }\n')
        return self

    def bytes(self) -> bytes:
        self.tar.close()
        return gzip.compress(self.raw.getvalue())


def _run(args: list[str], cwd: Path, env: dict | None = None) -> subprocess.CompletedProcess:
    full = dict(os.environ)
    full.pop("LAMC_TOKEN", None)
    full.update(env or {})
    return subprocess.run(LAMC + args, cwd=str(cwd), capture_output=True, text=True, env=full)


def _install_global(url: str, tmp: Path, spec: str, env: dict | None = None) -> subprocess.CompletedProcess:
    return _run(["install", "--registry", url, "--global", "--extlibs-dir", str(tmp / "ext"), spec], tmp, env)


def _tar_case(build, expect: str) -> Path:
    """Installs the tarball ``build(Tar(), outside)`` from a fake registry:
    the install must fail with ``expect`` in stderr, write nothing below
    ``outside`` and install nothing. Returns the temporary directory (kept
    until the process ends)."""
    tmp = Path(tempfile.mkdtemp(prefix="lamcsec-"))
    outside = tmp / "outside"
    outside.mkdir()
    with FakeRegistry() as reg:
        reg.package("evil", "1.0.0", build(Tar(), outside).bytes())
        proc = _install_global(reg.url, tmp, "evil")
    assert proc.returncode != 0, (proc.stdout, proc.stderr)
    assert expect in proc.stderr, proc.stderr
    assert list(outside.iterdir()) == [], list(outside.iterdir())
    assert not (tmp / "ext" / "evil").exists()
    shutil.rmtree(tmp, ignore_errors=True)
    return tmp


# ── 1. Tarball extraction ───────────────────────────────────

def test_tar_wellformed_package_installs() -> None:
    """The fake registry harness itself: a regular tarball installs."""
    with tempfile.TemporaryDirectory() as t, FakeRegistry() as reg:
        tmp = Path(t)
        reg.package("evil", "1.0.0", Tar().package().bytes())
        proc = _install_global(reg.url, tmp, "evil")
        assert proc.returncode == 0, proc.stderr
        assert (tmp / "ext" / "evil" / "__init__.lam").exists()
    print("PASS: a well-formed tarball installs")


def test_tar_absolute_entry_refused() -> None:
    _tar_case(lambda t, out: t.package().file(str(out / "abs.txt"), "pwned"),
              "tarball entry escapes install dir")
    print("PASS: an absolute tarball entry is refused")


def test_tar_dotdot_entry_refused() -> None:
    # Deep enough to leave the temporary extraction directory and land in
    # ``outside`` would need its path; any ``..`` is refused, even one
    # that stays inside after normalisation.
    _tar_case(lambda t, out: t.package().file("evil-1.0.0/../../../../../../../../.." + str(out) + "/x", "pwned"),
              "tarball entry escapes install dir")
    _tar_case(lambda t, out: t.package().file("evil-1.0.0/sub/../inside.lam", "x"),
              "tarball entry escapes install dir")
    print("PASS: tarball entries with .. are refused")


def test_tar_symlink_entry_refused() -> None:
    _tar_case(lambda t, out: t.package().entry("evil-1.0.0/link", tarfile.SYMTYPE, str(out)),
              "tarball entry is a symbolic link")
    _tar_case(lambda t, out: t.package().entry("evil-1.0.0/alias.lam", tarfile.SYMTYPE, "__init__.lam"),
              "tarball entry is a symbolic link")
    print("PASS: symbolic link entries are refused")


def test_tar_write_through_symlink_refused() -> None:
    """A link to ``outside`` then a file below the link: nothing reaches
    ``outside`` (the archive is refused before anything is written)."""
    _tar_case(lambda t, out: t.package()
              .entry("evil-1.0.0/link", tarfile.SYMTYPE, str(out))
              .file("evil-1.0.0/link/pwned.txt", "pwned"),
              "tarball entry is a symbolic link")
    # The chain of links each staying inside lexically.
    _tar_case(lambda t, out: t.package()
              .entry("evil-1.0.0/a", tarfile.SYMTYPE, "..")
              .entry("evil-1.0.0/a/b", tarfile.SYMTYPE, "..")
              .file("evil-1.0.0/a/b/pwned.txt", "pwned"),
              "tarball entry is a symbolic link")
    print("PASS: writes through an extracted symbolic link are refused")


def test_tar_hardlink_entry_refused() -> None:
    _tar_case(lambda t, out: t.package().entry("evil-1.0.0/passwd", tarfile.LNKTYPE, "/etc/passwd"),
              "tarball entry is a hard link")
    _tar_case(lambda t, out: t.package().entry("evil-1.0.0/copy.lam", tarfile.LNKTYPE, "evil-1.0.0/__init__.lam"),
              "tarball entry is a hard link")
    print("PASS: hard link entries are refused")


def test_tar_special_entries_refused() -> None:
    for kind in (tarfile.FIFOTYPE, tarfile.CHRTYPE, tarfile.BLKTYPE):
        _tar_case(lambda t, out, k=kind: t.package().entry("evil-1.0.0/dev", k),
                  "tarball entry is not a regular file or directory")
    print("PASS: device and FIFO entries are refused")


def test_tar_duplicate_entries_refused() -> None:
    _tar_case(lambda t, out: t.package().file("evil-1.0.0/__init__.lam", "func tag() -> str { return \"swapped\" }\n"),
              "duplicate tarball entry")
    _tar_case(lambda t, out: t.package().file("evil-1.0.0/x.lam", "a").file("./evil-1.0.0/x.lam", "b"),
              "duplicate tarball entry")
    print("PASS: duplicate tarball entries are refused")


def test_tar_modes_normalised() -> None:
    """setuid / setgid / world-writable modes are not installed: files
    are 0644 (0755 when executable), directories 0755."""
    with tempfile.TemporaryDirectory() as t, FakeRegistry() as reg:
        tmp = Path(t)
        data = (Tar().dir("evil-1.0.0", 0o777)
                .file("evil-1.0.0/lamlib.toml", MANIFEST.format(name="evil", version="1.0.0"), 0o666)
                .file("evil-1.0.0/__init__.lam", "func tag() -> str { return \"m\" }\n", 0o6777)
                .dir("evil-1.0.0/sub", 0o3777)
                .file("evil-1.0.0/sub/tool.sh", "#!/bin/sh\n", 0o4755)
                .file("evil-1.0.0/sub/ro.lam", "x", 0o400)
                .bytes())
        reg.package("evil", "1.0.0", data)
        proc = _install_global(reg.url, tmp, "evil")
        assert proc.returncode == 0, proc.stderr
        root = tmp / "ext" / "evil"
        modes = {p.relative_to(root).as_posix(): p.stat().st_mode & 0o7777
                 for p in [root, *root.rglob("*")]}
        assert modes == {".": 0o755, "lamlib.toml": 0o644, "__init__.lam": 0o755,
                         "sub": 0o755, "sub/tool.sh": 0o755, "sub/ro.lam": 0o644}, modes
    print("PASS: installed file modes are 0644 / 0755 at most")


def _huge_header(name: str, size: int) -> bytes:
    """A gzipped tar holding a package and one header claiming ``size``
    bytes, with no data after it."""
    t = Tar().package()
    body = t.raw.getvalue()  # the entries, no end-of-archive blocks yet
    header = _info(name, size=size).tobuf(tarfile.GNU_FORMAT)
    return gzip.compress(body + header)


def test_tar_unpacked_size_limit() -> None:
    _tar_case(lambda t, out: _RawTar(_huge_header("evil-1.0.0/bomb.lam", 5 << 30)),
              "tarball too large")
    print("PASS: an archive claiming more than the unpacked limit is refused")


def test_tar_entry_count_limit() -> None:
    def build(t: Tar, _out: Path) -> Tar:
        t.package()
        t.dir("evil-1.0.0/many")
        for i in range(100_001):
            t.tar.addfile(_info(f"evil-1.0.0/many/{i}"))
        return t
    _tar_case(build, "tarball too large")
    print("PASS: an archive with more than the entry limit is refused")


class _RawTar:
    def __init__(self, data: bytes) -> None:
        self.data = data

    def bytes(self) -> bytes:
        return self.data


def test_tarball_download_size_limit() -> None:
    """A response announcing more than the download limit is refused
    before its body is read."""
    with tempfile.TemporaryDirectory() as t, FakeRegistry() as reg:
        tmp = Path(t)
        path = reg.package("evil", "1.0.0", b"x" * 16)
        reg.routes[path] = (200, {"Content-Length": str(300 << 20)}, b"x" * 16)
        proc = _install_global(reg.url, tmp, "evil")
        assert proc.returncode != 0, proc.stderr
        assert "too large" in proc.stderr, proc.stderr
    print("PASS: a tarball larger than the download limit is refused")


def test_publish_refuses_symlinks() -> None:
    """``lamc publish`` archives no link (``lamc install`` would refuse
    the tarball)."""
    with tempfile.TemporaryDirectory() as t, tic.registry() as url:
        tmp = Path(t)
        lib = tic._make_lib(tmp, "lamlinked", "1.0.0")
        (lib / "alias.lam").symlink_to("__init__.lam")
        pub = tic._publish(url, lib)
        assert pub.returncode != 0, pub.stderr
        assert "cannot publish the symbolic link" in pub.stderr, pub.stderr
        (lib / "alias.lam").unlink()
        assert tic._publish(url, lib).returncode == 0
    print("PASS: lamc publish refuses symbolic links")


# ── 2. Git sources ──────────────────────────────────────────

def _project(tmp: Path, deps: str) -> Path:
    proj = tmp / "proj"
    proj.mkdir(exist_ok=True)
    (proj / "lamlib.toml").write_text(textwrap.dedent("""
        [library]
        name    = "app"
        version = "0.1.0"

        [dependencies]
    """).lstrip() + deps + "\n", encoding="utf-8")
    return proj


def _toml(s: str) -> str:
    return json.dumps(s)


def test_git_url_starting_with_dash_refused() -> None:
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        marker = tmp / "marker"
        url = f"--upload-pack=touch {marker};false.git"
        proj = _project(tmp, f"x = {{ git = {_toml(url)} }}")
        proc = _run(["install"], proj)
        assert proc.returncode != 0, proc.stderr
        assert "must not start with '-'" in proc.stderr, proc.stderr
        assert not marker.exists()
    print("PASS: a git URL beginning with - is refused")


def test_git_ref_starting_with_dash_refused() -> None:
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        repo = tic._make_git_lib(tmp, "lamgitdash", "1.0.0")
        proj = _project(tmp, f"lamgitdash = {{ git = {_toml(repo.as_uri())}, ref = \"--orphan=evil\" }}")
        proc = _run(["install"], proj)
        assert proc.returncode != 0, proc.stderr
        assert "must not start with '-'" in proc.stderr, proc.stderr
        assert not (proj / "extlibs" / "lamgitdash").exists()
    print("PASS: a git ref beginning with - is refused")


def test_git_transport_helpers_refused() -> None:
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        marker = tmp / "marker"
        for url in (f"ext::sh -c touch% {marker}% .git", "fd::0.git", "file::/tmp/x.git",
                    "foo://example.com/x.git"):
            proj = _project(tmp, f"x = {{ git = {_toml(url)} }}")
            proc = _run(["install"], proj)
            assert proc.returncode != 0, (url, proc.stderr)
            assert "unsupported git transport" in proc.stderr, (url, proc.stderr)
        assert not marker.exists()
    print("PASS: ext::, fd:: and unknown git transports are refused")


def test_git_url_reaches_no_shell() -> None:
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        marker = tmp / "marker"
        url = f"file:///nonexistent/$(touch {marker})`touch {marker}`.git"
        proj = _project(tmp, f"x = {{ git = {_toml(url)} }}")
        proc = _run(["install"], proj)
        assert proc.returncode != 0, proc.stderr
        assert not marker.exists()
    print("PASS: git commands run without a shell")


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=str(repo), check=True, capture_output=True)


def test_git_submodules_not_fetched() -> None:
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        sub = tic._make_git_lib(tmp / "s", "lamsubmod", "1.0.0")
        repo = tic._make_git_lib(tmp, "lamwithsub", "1.0.0")
        _git(repo, "-c", "protocol.file.allow=always", "submodule", "add", "--quiet", sub.as_uri(), "vendored")
        _git(repo, "commit", "--quiet", "-m", "submodule")
        proj = _project(tmp, f"lamwithsub = {{ git = {_toml(repo.as_uri())} }}")
        proc = _run(["install"], proj)
        assert proc.returncode == 0, proc.stderr
        vendored = proj / "extlibs" / "lamwithsub" / "vendored"
        assert not vendored.exists() or list(vendored.iterdir()) == [], list(vendored.iterdir())
    print("PASS: git submodules are not fetched")


def test_git_symlink_leaving_checkout_refused() -> None:
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        secret = tmp / "secret.txt"
        secret.write_text("TOP-SECRET\n")
        repo = tic._make_lib(tmp, "lamgitlink", "1.0.0")
        (repo / "leak.lam").symlink_to(secret)
        (repo / "alias.lam").symlink_to("__init__.lam")
        subprocess.run(["git", "init", "--quiet"], cwd=str(repo), check=True)
        _git(repo, "add", ".")
        _git(repo, "-c", "user.email=t@example.invalid", "-c", "user.name=T", "commit", "--quiet", "-m", "links")
        proj = _project(tmp, f"lamgitlink = {{ git = {_toml(repo.as_uri())} }}")
        proc = _run(["install"], proj)
        assert proc.returncode != 0, proc.stderr
        assert "symbolic link" in proc.stderr and "leak.lam" in proc.stderr, proc.stderr
        assert not (proj / "extlibs" / "lamgitlink").exists()
        # A link staying inside the checkout installs (as a copy).
        (repo / "leak.lam").unlink()
        _git(repo, "add", "-A")
        _git(repo, "-c", "user.email=t@example.invalid", "-c", "user.name=T", "commit", "--quiet", "-m", "inside")
        proc = _run(["install"], proj)
        assert proc.returncode == 0, proc.stderr
        assert "tag()" in (proj / "extlibs" / "lamgitlink" / "alias.lam").read_text()
    print("PASS: a git symbolic link leaving the checkout is refused")


def test_git_path_dependency_leaving_library_refused() -> None:
    """A git library's `path` dependency resolves inside its checkout: one
    pointing outside it (an absolute path, `../..`) would copy any local
    directory with a lamlib.toml into extlibs/."""
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        outside = tic._make_lib(tmp, "lamoutside", "1.0.0")
        repo = tic._make_lib(tmp, "lamgitpathdep", "1.0.0")
        inner = repo / "inner"
        inner.mkdir()
        (inner / "lamlib.toml").write_text('[library]\nname = "laminner"\nversion = "1.0.0"\n')
        (inner / "__init__.lam").write_text('func innerTag() -> str { return "inner" }\n')
        rel = str(outside)
        with open(repo / "lamlib.toml", "a", encoding="utf-8") as fh:
            fh.write(f'\n[dependencies]\nlamoutside = {{ path = {_toml(rel)} }}\n')
        subprocess.run(["git", "init", "--quiet"], cwd=str(repo), check=True)
        _git(repo, "add", ".")
        _git(repo, "-c", "user.email=t@example.invalid", "-c", "user.name=T", "commit", "--quiet", "-m", "deps")
        proj = _project(tmp, f"lamgitpathdep = {{ git = {_toml(repo.as_uri())} }}")
        proc = _run(["install"], proj)
        assert proc.returncode != 0, proc.stdout + proc.stderr
        assert "outside the library" in proc.stderr and "lamoutside" in proc.stderr, proc.stderr
        assert not (proj / "extlibs" / "lamoutside").exists()
        # A path dependency inside the checkout installs.
        text = (repo / "lamlib.toml").read_text().replace(f"lamoutside = {{ path = {_toml(rel)} }}", 'laminner = { path = "inner" }')
        (repo / "lamlib.toml").write_text(text)
        _git(repo, "-c", "user.email=t@example.invalid", "-c", "user.name=T", "commit", "--quiet", "-am", "inner")
        proc = _run(["install"], proj)
        assert proc.returncode == 0, proc.stderr
        assert (proj / "extlibs" / "laminner" / "__init__.lam").exists()
    print("PASS: a git library's path dependency leaving its checkout is refused")


# ── 3. Lockfile integrity ───────────────────────────────────

def _set_pin_field(lock: Path, name: str, key: str, value: str | None) -> None:
    text = lock.read_text()
    section = re.search(r"(?ms)^\[pins\." + re.escape(name) + r"\]\n.*?(?=^\[|\Z)", text)
    assert section, text
    body = section.group(0)
    if value is None:
        new = re.sub(r"(?m)^" + key + r" = .*\n", "", body)
    elif re.search(r"(?m)^" + key + r" = ", body):
        new = re.sub(r"(?m)^" + key + r' = ".*"', f'{key} = "{value}"', body)
    else:
        new = body.rstrip("\n") + f'\n{key} = "{value}"\n\n'
    assert new != body, (key, body)
    lock.write_text(text.replace(body, new))


def _registry_project(tmp: Path, url: str, name: str) -> Path:
    tic._publish(url, tic._make_lib(tmp, name, "1.0.0"))
    proj = _project(tmp, f'{name} = "^1.0"')
    ok = _run(["install", "--registry", url], proj)
    assert ok.returncode == 0, ok.stderr
    return proj


BAD = "0" * 64


def test_lock_sha256_mismatch_fails_plain_install() -> None:
    """A registry whose sha256 for a locked version differs from the
    lockfile (a version re-published with other bytes) fails."""
    with tempfile.TemporaryDirectory() as t, tic.registry() as url:
        tmp = Path(t)
        proj = _registry_project(tmp, url, "lamlocksha")
        lock = proj / "lamlib.lock.toml"
        _set_pin_field(lock, "lamlocksha", "sha256", BAD)
        before = lock.read_text()
        proc = _run(["install", "--registry", url, "--force"], proj)
        assert proc.returncode != 0, proc.stderr
        assert "differs from lamlib.lock.toml" in proc.stderr, proc.stderr
        assert lock.read_text() == before
    print("PASS: a registry sha256 differing from the lockfile fails the install")


def test_lock_sha256_mismatch_fails_frozen_network_and_cache() -> None:
    with tempfile.TemporaryDirectory() as t, tic.registry() as url:
        tmp = Path(t)
        proj = _registry_project(tmp, url, "lamfrozensha")
        lock = proj / "lamlib.lock.toml"
        _set_pin_field(lock, "lamfrozensha", "sha256", BAD)
        shutil.rmtree(proj / "extlibs")
        proc = _run(["install", "--registry", url, "--frozen"], proj)
        assert proc.returncode != 0, proc.stderr
        assert "sha256 mismatch" in proc.stderr, proc.stderr
        offline = _run(["install", "--frozen", "--offline"], proj)
        assert offline.returncode != 0, offline.stderr
        assert not (proj / "extlibs" / "lamfrozensha").exists()
    print("PASS: --frozen verifies the locked sha256 (network and cache)")


def test_lock_tree_sha256_checked_by_frozen_registry() -> None:
    with tempfile.TemporaryDirectory() as t, tic.registry() as url:
        tmp = Path(t)
        proj = _registry_project(tmp, url, "lamfrozentree")
        _set_pin_field(proj / "lamlib.lock.toml", "lamfrozentree", "tree_sha256", BAD)
        shutil.rmtree(proj / "extlibs")
        for extra in ([], ["--offline"]):
            proc = _run(["install", "--registry", url, "--frozen", *extra], proj)
            assert proc.returncode != 0, (extra, proc.stderr)
            assert "tree_sha256" in proc.stderr, proc.stderr
            assert not (proj / "extlibs" / "lamfrozentree").exists()
    print("PASS: --frozen verifies the locked tree_sha256 of registry pins")


def test_lock_tree_sha256_checked_by_frozen_git() -> None:
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        repo = tic._make_git_lib(tmp, "lamgittree", "1.0.0", tag="1.0.0")
        proj = _project(tmp, f'lamgittree = {{ git = {_toml(repo.as_uri())}, ref = "1.0.0" }}')
        ok = _run(["install"], proj)
        assert ok.returncode == 0, ok.stderr
        _set_pin_field(proj / "lamlib.lock.toml", "lamgittree", "tree_sha256", BAD)
        shutil.rmtree(proj / "extlibs")
        proc = _run(["install", "--frozen"], proj)
        assert proc.returncode != 0, proc.stderr
        assert "tree_sha256" in proc.stderr, proc.stderr
        assert not (proj / "extlibs" / "lamgittree").exists()
    print("PASS: --frozen verifies the locked tree_sha256 of git pins")


def test_lock_registry_pin_without_sha256_refused() -> None:
    with tempfile.TemporaryDirectory() as t, tic.registry() as url:
        tmp = Path(t)
        proj = _registry_project(tmp, url, "lamnosha")
        _set_pin_field(proj / "lamlib.lock.toml", "lamnosha", "sha256", None)
        shutil.rmtree(proj / "extlibs")
        proc = _run(["install", "--registry", url, "--frozen"], proj)
        assert proc.returncode != 0, proc.stderr
        assert "no sha256" in proc.stderr, proc.stderr
    print("PASS: --frozen refuses a registry pin without sha256")


def test_registry_listing_without_sha256_refused() -> None:
    with tempfile.TemporaryDirectory() as t, FakeRegistry() as reg:
        tmp = Path(t)
        reg.package("evil", "1.0.0", Tar().package().bytes(), sha=None)
        proc = _install_global(reg.url, tmp, "evil")
        assert proc.returncode != 0, proc.stderr
        assert "no sha256" in proc.stderr, proc.stderr
        assert not (tmp / "ext" / "evil").exists()
    print("PASS: a registry listing without sha256 is refused")


# ── 4. Registries and tokens ────────────────────────────────

def test_token_not_sent_to_other_origin() -> None:
    """The listing points the tarball at another server: the token goes
    to the registry only."""
    with tempfile.TemporaryDirectory() as t, FakeRegistry() as reg, FakeRegistry() as other:
        tmp = Path(t)
        data = Tar().package().bytes()
        other.routes["/t/evil.tar.gz"] = (200, {}, data)
        reg.package("evil", "1.0.0", data, tarball=other.url + "/t/evil.tar.gz")
        proc = _install_global(reg.url, tmp, "evil", {"LAMC_TOKEN": TOKEN})
        assert proc.returncode == 0, proc.stderr
        assert reg.auth_of("/api/v1/libraries/") == [f"Bearer {TOKEN}"], reg.requests
        assert other.auth_of("/t/") == [None], other.requests
        assert TOKEN not in proc.stdout + proc.stderr
    print("PASS: LAMC_TOKEN is not sent to a tarball host of another origin")


def test_token_not_sent_after_cross_origin_redirect() -> None:
    with tempfile.TemporaryDirectory() as t, FakeRegistry() as reg, FakeRegistry() as other:
        tmp = Path(t)
        data = Tar().package().bytes()
        other.routes["/t/evil.tar.gz"] = (200, {}, data)
        path = reg.package("evil", "1.0.0", data)
        reg.routes[path] = (302, {"Location": other.url + "/t/evil.tar.gz"}, b"")
        proc = _install_global(reg.url, tmp, "evil", {"LAMC_TOKEN": TOKEN})
        assert proc.returncode == 0, proc.stderr
        assert reg.auth_of(path) == [f"Bearer {TOKEN}"], reg.requests
        assert other.auth_of("/t/") == [None], other.requests
    print("PASS: LAMC_TOKEN is dropped on a redirect to another origin")


def test_token_never_printed() -> None:
    with tempfile.TemporaryDirectory() as t, FakeRegistry() as reg:
        tmp = Path(t)
        reg.routes["/api/v1/libraries/evil"] = (401, {}, b"unauthorized")
        proc = _install_global(reg.url, tmp, "evil", {"LAMC_TOKEN": TOKEN})
        assert proc.returncode != 0
        assert TOKEN not in proc.stdout + proc.stderr, proc.stderr
        pub = _run(["publish", str(tic._make_lib(tmp, "evil", "1.0.0")), "--registry", reg.url], tmp,
                   {"LAMC_TOKEN": TOKEN})
        assert pub.returncode != 0
        assert TOKEN not in pub.stdout + pub.stderr, pub.stderr
    print("PASS: LAMC_TOKEN is never printed")


def test_plain_http_registry_warned() -> None:
    with tempfile.TemporaryDirectory() as t, FakeRegistry() as reg:
        tmp = Path(t)
        remote = _install_global("http://lamc-registry.invalid", tmp, "evil")
        assert remote.returncode != 0
        assert "warning: registry http://lamc-registry.invalid is not HTTPS" in remote.stderr, remote.stderr
        reg.package("evil", "1.0.0", Tar().package().bytes())
        local = _install_global(reg.url, tmp, "evil")
        assert local.returncode == 0, local.stderr
        assert "not HTTPS" not in local.stderr, local.stderr
    print("PASS: a plain-HTTP registry other than loopback is warned about")


def test_token_refused_over_plain_http() -> None:
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        proc = _install_global("http://lamc-registry.invalid", tmp, "evil", {"LAMC_TOKEN": TOKEN})
        assert proc.returncode != 0
        assert "refusing to send LAMC_TOKEN" in proc.stderr, proc.stderr
        assert TOKEN not in proc.stdout + proc.stderr
    print("PASS: LAMC_TOKEN is not sent over plain HTTP to another host")


TESTS = [
    test_tar_wellformed_package_installs,
    test_tar_absolute_entry_refused,
    test_tar_dotdot_entry_refused,
    test_tar_symlink_entry_refused,
    test_tar_write_through_symlink_refused,
    test_tar_hardlink_entry_refused,
    test_tar_special_entries_refused,
    test_tar_duplicate_entries_refused,
    test_tar_modes_normalised,
    test_tar_unpacked_size_limit,
    test_tar_entry_count_limit,
    test_tarball_download_size_limit,
    test_publish_refuses_symlinks,
    test_git_url_starting_with_dash_refused,
    test_git_ref_starting_with_dash_refused,
    test_git_transport_helpers_refused,
    test_git_url_reaches_no_shell,
    test_git_submodules_not_fetched,
    test_git_symlink_leaving_checkout_refused,
    test_git_path_dependency_leaving_library_refused,
    test_lock_sha256_mismatch_fails_plain_install,
    test_lock_sha256_mismatch_fails_frozen_network_and_cache,
    test_lock_tree_sha256_checked_by_frozen_registry,
    test_lock_tree_sha256_checked_by_frozen_git,
    test_lock_registry_pin_without_sha256_refused,
    test_registry_listing_without_sha256_refused,
    test_token_not_sent_to_other_origin,
    test_token_not_sent_after_cross_origin_redirect,
    test_token_never_printed,
    test_plain_http_registry_warned,
    test_token_refused_over_plain_http,
]


def main(argv: list[str]) -> int:
    wanted = [t for t in TESTS if not argv or any(a in t.__name__ for a in argv)]
    failures = 0
    for t in wanted:
        try:
            t()
        except AssertionError as exc:
            failures += 1
            print(f"FAIL: {t.__name__}: {exc}")
        except Exception as exc:  # noqa: BLE001
            failures += 1
            print(f"ERROR: {t.__name__}: {exc!r}")
    print()
    print("=" * 60)
    if failures:
        print(f"Install security: {failures} of {len(wanted)} tests failed")
        return 1
    print(f"Install security: {len(wanted)} tests passed")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
