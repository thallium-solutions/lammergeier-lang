#!/usr/bin/env python3
"""Black-box test harness for the Lammergeier LSP.

Spawns the language server (``bin/lammergeier-lsp``, which runs
``build/lammergeier-lsp``) as a subprocess, talks JSON-RPC over its
stdio, and asserts on every supported request. Exits non-zero (and
prints a summary) on the first failure so it slots into the existing
CI pipeline.

Run with:

    python3 tests/lsp/test_lsp.py

Set ``LAMMERGEIER_LSP_BIN`` to run the same tests against another server
binary (a path relative to the checkout, or absolute).

The whole harness is intentionally pure-stdlib so it runs anywhere
the regular test suite does.
"""

from __future__ import annotations

import json
import os
import queue
import re
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
LAMC_VERSION = re.search(
    r'^const\s+LAMC_VERSION\s*:\s*str\s*=\s*"([^"]+)"',
    (PROJECT_ROOT / "compiler" / "version.lam").read_text(encoding="utf-8"),
    re.M,
).group(1)

# The server binary (relative paths are taken from the project root).
LSP_BIN = os.environ.get("LAMMERGEIER_LSP_BIN", "bin/lammergeier-lsp")


def _server_command() -> List[str]:
    return [str(PROJECT_ROOT / LSP_BIN)]


def _frame(msg: Dict[str, Any]) -> bytes:
    body = json.dumps(msg).encode("utf-8")
    return f"Content-Length: {len(body)}\r\n\r\n".encode("ascii") + body


class LspClient:
    """Minimal LSP client used only by these tests."""

    def __init__(self, env: Optional[Dict[str, str]] = None):
        self.proc = subprocess.Popen(
            _server_command(),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=str(PROJECT_ROOT),
            env=env,
        )
        self._next_id = 1

    def _send(self, msg: Dict[str, Any]) -> None:
        assert self.proc.stdin is not None
        self.proc.stdin.write(_frame(msg))
        self.proc.stdin.flush()

    def request(self, method: str, params: Optional[Dict[str, Any]] = None,
                 timeout: float = 8.0) -> Dict[str, Any]:
        msg_id = self._next_id
        self._next_id += 1
        self._send({"jsonrpc": "2.0", "id": msg_id, "method": method,
                    "params": params or {}})
        deadline = time.time() + timeout
        while time.time() < deadline:
            msg = self._recv(timeout=deadline - time.time())
            if msg is None:
                continue
            if msg.get("id") == msg_id:
                return msg
        raise TimeoutError(f"no response to {method} within {timeout}s")

    def notify(self, method: str, params: Optional[Dict[str, Any]] = None) -> None:
        self._send({"jsonrpc": "2.0", "method": method, "params": params or {}})

    def _recv(self, timeout: float = 5.0) -> Optional[Dict[str, Any]]:
        assert self.proc.stdout is not None
        # Read headers
        deadline = time.time() + timeout
        headers = b""
        while True:
            ch = self.proc.stdout.read(1)
            if not ch:
                return None
            headers += ch
            if headers.endswith(b"\r\n\r\n"):
                break
            if time.time() > deadline:
                return None
        # Parse Content-Length
        length = 0
        for line in headers.decode("ascii").split("\r\n"):
            if line.lower().startswith("content-length:"):
                length = int(line.split(":", 1)[1].strip())
        body = b""
        while len(body) < length:
            chunk = self.proc.stdout.read(length - len(body))
            if not chunk:
                return None
            body += chunk
        return json.loads(body.decode("utf-8"))

    def collect_notifications(self, method: str, n: int = 1,
                               timeout: float = 3.0) -> List[Dict[str, Any]]:
        """Read messages until ``n`` notifications of ``method`` arrive."""
        out: List[Dict[str, Any]] = []
        deadline = time.time() + timeout
        while len(out) < n and time.time() < deadline:
            msg = self._recv(timeout=deadline - time.time())
            if msg is None:
                break
            if msg.get("method") == method:
                out.append(msg)
        return out

    def shutdown(self) -> None:
        try:
            self.request("shutdown")
            self.notify("exit")
        except Exception:
            pass
        try:
            self.proc.stdin.close()
        except Exception:
            pass
        try:
            self.proc.wait(timeout=2)
        except Exception:
            self.proc.kill()


# ────────────────────────────────────────────────────────────
# Test cases
# ────────────────────────────────────────────────────────────

VALID_DOC = """class Greeter {
    func init(self, name: str) {
        self.name = name
    }

    func greet(self) -> str {
        return "hello " + self.name
    }

    static func global_(prefix: str) -> str {
        return prefix + ": world"
    }
}

func helper(x: int) -> int {
    return x * 2
}

func main() {
    g: Greeter = Greeter("ada")
    print(g.greet())
    print(helper(21))
}
"""

WARNING_DOC = """func main() {
    value: int = 1;
    print("hi");
}
"""

ERROR_DOC = """func main() {
    value: int = "wrong"
    print(missing)
    print(1 == None)
}
"""

POSITION_DOC = """class Position {
    func init(self, x: int, y: int) {
        self.x: int = x
        self.y: int = y
    }
}
"""

STATBLOCK_DOC = """class StatBlock {
    func init(self) {
        self.maxHp: int = 100
        self.hp: int = 100
        self.maxMp: int = 30
        self.mp: int = 30
        self.str_: int = 8
        self.agi: int = 8
        self.int_: int = 8
        self.vit: int = 8
        self.spd: int = 8
        self.luk: int = 8
    }
}
"""

ENTITY_DOC = """from position import Position
from statblock import StatBlock

class Entity {
    func init(self, name: str, pos: Position, stats: StatBlock, spriteKey: str) {
        self.name: str = name
        self.pos: Position = pos
        self.stats: StatBlock = stats
        self.spriteKey: str = spriteKey
    }
}
"""

PLAYER_DOC = """from entity import Entity
from position import Position
from statblock import StatBlock

class Player(Entity) {
    func init(self, name: str, pos: Position, stats: StatBlock, spriteKey: str, race: str, job: str) {
        base.init(name, pos, stats, spriteKey)
        self.race: str = race
        self.job: str = job
        self.level: int = 1
        self.exp: int = 0
        self.expToNext: int = 100
    }

    func levelUp(self) {
        self.level += 1
        self.expToNext = self.level * 100 + self.level * self.level * 10
        self.stats.maxHp += 10 + self.stats.vit // 2
        self.stats.hp = self.stats.maxHp
        self.stats.maxMp += 5 + self.stats.int_ // 3
        self.stats.mp = self.stats.maxMp
        self.stats.str_ += 2
        self.stats.agi += 1
        self.stats.int_ += 1
        self.stats.vit += 1
        self.stats.spd += 1
        self.stats.luk += 1
    }
}
"""

INVALID_DOC = """func main() {
    if oops_unbalanced_paren( {
        print("nope")
    }
}
"""

# Document that imports from the bundled stdlib and an open user module so we
# can exercise cross-file hover / completion / go-to-definition for classes
# and functions.
CROSS_DOC = """from lamenv import Dotenv, Config
from helper import double

func main() {
    env: Dotenv = Dotenv.parse(\"K=v\")
    print(env.get(\"K\"))
}
"""

STDLIB_FIELD_DOC = """from lamdb import Db

func main() {
    db: Db = Db()
    print(db.driver)
}
"""

USER_HELPER_DOC = """func double(x: int) -> int {
    return x * 2
}
"""

USER_MAIN_DOC = """from helper import double

func main() {
    print(double(21))
}
"""

SUBMODULE_DOC = """func decode(path: str) -> str {
    return path
}
"""

REFERENCES_DOC = """func target(x: int) -> int {
    return x
}

func main() {
    a: int = target(1)
    b: int = target(a)
    print(b)
}
"""

GENERIC_DOC = """func identity[T](x: T) -> T {
    return x
}

class Box[T] {
    func get(self) -> T {
        return self.value
    }
}
"""

SIGNATURE_DOC = """func combine(left: str, right: str) -> str {
    return left + right
}

func main() {
    print(combine("a", "b"))
}
"""

INSTANCE_DOC = """class Account {
    func init(self, owner: str, tenant: str) {
        self.owner: str = owner
        self.tenant: str = tenant
    }

    func label(self) -> str {
        return f"{self.owner}@{self.tenant}"
    }
}

class UserAccount(Account) {
    func init(self, owner: str) {
        base.init(owner, "internal")
    }

    func label(self) -> str {
        return f"user:{base.label()}"
    }
}

func main() {
    user: UserAccount = UserAccount("alice")
    print(user.label())
    print(user.owner)
}
"""

CAST_DOC = """class Member {
    func init(self, name: str) {
        self.name: str = name
    }

    func greet(self) -> str {
        return "hi " + self.name
    }
}

func lookup(key: str) -> any {
    return Member(key)
}

func main() {
    row: dict[str, any] = {"n": 1}
    print((lookup("ada") as Member).greet())
    found = lookup("bob") as Member
    print(found.name)
    print(row["n"] + 1)
}
"""

# Intentionally mixes both constructor spellings to cover LSP alias handling.
NAMED_BASE_DOC = """class Account {
    func __init__(self, owner: str) {
        self.owner: str = owner
    }

    func label(self) -> str {
        return self.owner
    }
}

class Flags {
    func init(self, enabled: bool) {
        self.enabled: bool = enabled
    }

    func status(self) -> str {
        return "on"
    }
}

class ServiceAccount(account: Account, flags: Flags) {
    func init(self, owner: str) {
        account.init(owner)
        flags.__init__(true)
    }

    func summary(self) -> str {
        return f"{account.label()}:{flags.status()}"
    }
}
"""

EXPECTED_ERROR_DOC = """# expect-error: undefined name `mystery`
# expect-error: line 5

func main() {
    print(mystery)
}
"""

MISMATCHED_EXPECTED_ERROR_DOC = """# expect-error: undefined name `different`

func main() {
    print(mystery)
}
"""

RENAME_DOC = """func compute(value: int) -> int {
    total: int = value + 1
    print("total")
    return total
}

func main() {
    print(compute(41))
}
"""

FORMAT_DOC = """func main(){
value:int=1
if value>0{
print("x:y", value)# inline
}
}
"""

FORMAT_EXPECTED = """func main() {
    value: int = 1
    if value > 0 {
        print("x:y", value)  # inline
    }
}
"""

EDITOR_REGRESSION_DOC = """go! {
    func ready(s *Schema) bool {
        return s.Ready()
    }
}

go! {
    func (s *Schema) valid() bool {
        return s.Ready()
    }
}

func hasAttrs(attrs: dict[str, str] = None) -> bool {
    return attrs != None
}

func discard(fields: dict[str, str]) {
    _ = fields
}
"""

JSON_CONVERSION_DOC = """class Profile {
    func init(self, name: str) {
        self.name: str = name
    }

    func __json__(self) -> json {
        return {"name": self.name}
    }
}

func main() {
    payload: json = json(Profile("Ada"))
    print(payload)
}
"""

OVERLOADED_METHOD_DOC = """class Formatter {
    static func render(value: int) -> str { return str(value) }
    static func render(value: str) -> str { return value }
}

func main() {
    print(Formatter.render("Ada"))
}
"""

TYPE_DETAIL_DOC = """func inspect(values: list[int], fallback: int | str) -> list[int] {
    _ = fallback
    return values
}
"""

SYMBOL_ACCURACY_DOC = """class Profile {
    func init(self) {
        self.name: str = "Ada"
        print(self.name)
        print(self.missing)
    }
}
"""

FOLDING_DOC = """#-
A foldable module description.
-#

class Folder {
    func nested(self) {
        if True {
            print("inside")
        }
    }

    func legacy(self) -> bool {
        go!:
            if nativeReady() {
                return true
            }
        return false
    }
}
"""

MALFORMED_FOLDING_DOC = """#-
A spaced terminator is not a documentation-comment delimiter.
-  #

func main() {
    print("still code")
}
"""


def assert_eq(label: str, actual, expected) -> None:
    if actual != expected:
        raise AssertionError(f"{label}: expected {expected!r}, got {actual!r}")


def assert_true(label: str, actual) -> None:
    if not actual:
        raise AssertionError(f"{label}: expected truthy, got {actual!r}")



# ────────────────────────────────────────────────────────────
# Robustness: framing, malformed JSON-RPC, paths, resource limits
# ────────────────────────────────────────────────────────────

# The limits the server documents (docs/installation.md §5.1).
MAX_CONTENT_LENGTH = 32 * 1024 * 1024
MAX_HEADER_BYTES = 64 * 1024
MAX_ANALYZED_BYTES = 2 * 1024 * 1024


class RawServer:
    """A server driven with raw bytes: a reader thread parses its frames, a
    writer thread feeds its input (so a server that stops reading never
    blocks the test)."""

    def __init__(self, args: Optional[List[str]] = None, env: Optional[Dict[str, str]] = None):
        self.proc = subprocess.Popen(
            _server_command() + (args or []),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=str(PROJECT_ROOT),
            env=env,
        )
        self.messages: "queue.Queue[Dict[str, Any]]" = queue.Queue()
        self.stderr = b""
        threading.Thread(target=self._read, daemon=True).start()
        threading.Thread(target=self._read_stderr, daemon=True).start()
        self.writes: "queue.Queue[Optional[bytes]]" = queue.Queue()
        threading.Thread(target=self._write, daemon=True).start()

    def _read(self) -> None:
        out = self.proc.stdout
        while True:
            headers = b""
            while not headers.endswith(b"\r\n\r\n"):
                ch = out.read(1)
                if not ch:
                    return
                headers += ch
            length = 0
            for line in headers.decode("ascii").split("\r\n"):
                if line.lower().startswith("content-length:"):
                    length = int(line.split(":", 1)[1].strip())
            body = out.read(length)
            if len(body) < length:
                return
            self.messages.put(json.loads(body.decode("utf-8")))

    def _read_stderr(self) -> None:
        self.stderr = self.proc.stderr.read()

    def _write(self) -> None:
        while True:
            data = self.writes.get()
            try:
                if data is None:
                    self.proc.stdin.close()
                    return
                self.proc.stdin.write(data)
                self.proc.stdin.flush()
            except (BrokenPipeError, OSError, ValueError):
                return

    def write(self, data: bytes) -> None:
        self.writes.put(data)

    def send(self, msg: Any) -> None:
        self.write(_frame(msg) if not isinstance(msg, bytes) else
                   f"Content-Length: {len(msg)}\r\n\r\n".encode("ascii") + msg)

    def close_input(self) -> None:
        self.writes.put(None)

    def initialize(self, root: Path = PROJECT_ROOT) -> None:
        self.send({"jsonrpc": "2.0", "id": "init", "method": "initialize",
                   "params": {"processId": os.getpid(), "rootUri": f"file://{root}", "capabilities": {}}})
        assert_true("initialize answered", self.response("init", 15))
        self.send({"jsonrpc": "2.0", "method": "initialized", "params": {}})

    def next(self, timeout: float) -> Optional[Dict[str, Any]]:
        try:
            return self.messages.get(timeout=timeout)
        except queue.Empty:
            return None

    def wait_for(self, predicate, timeout: float = 10.0,
                 seen: Optional[List[Dict[str, Any]]] = None) -> Optional[Dict[str, Any]]:
        deadline = time.time() + timeout
        while time.time() < deadline:
            msg = self.next(deadline - time.time())
            if msg is None:
                return None
            if seen is not None:
                seen.append(msg)
            if predicate(msg):
                return msg
        return None

    def response(self, msg_id: Any, timeout: float = 10.0,
                 seen: Optional[List[Dict[str, Any]]] = None) -> Optional[Dict[str, Any]]:
        return self.wait_for(lambda m: "method" not in m and m.get("id") == msg_id, timeout, seen)

    def request(self, msg_id: Any, method: str, params: Any = None,
                timeout: float = 10.0) -> Optional[Dict[str, Any]]:
        msg: Dict[str, Any] = {"jsonrpc": "2.0", "id": msg_id, "method": method}
        if params is not None:
            msg["params"] = params
        self.send(msg)
        return self.response(msg_id, timeout)

    def diagnostics(self, uri: str, timeout: float = 10.0) -> Optional[List[Dict[str, Any]]]:
        note = self.wait_for(lambda m: m.get("method") == "textDocument/publishDiagnostics"
                             and m.get("params", {}).get("uri") == uri, timeout)
        return None if note is None else note["params"]["diagnostics"]

    def open(self, uri: str, text: str) -> None:
        self.send({"jsonrpc": "2.0", "method": "textDocument/didOpen", "params": {
            "textDocument": {"uri": uri, "languageId": "lammergeier", "version": 1, "text": text}}})

    def peak_rss(self) -> int:
        """VmHWM (peak resident memory) in bytes, 0 when unknown."""
        try:
            for line in Path(f"/proc/{self.proc.pid}/status").read_text().splitlines():
                if line.startswith("VmHWM:"):
                    return int(line.split()[1]) * 1024
        except OSError:
            pass
        return 0

    def exit_code(self, timeout: float = 10.0) -> Any:
        try:
            return self.proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            return "still running"

    def kill(self) -> None:
        if self.proc.poll() is None:
            self.proc.kill()
        self.proc.wait()


def _error_code(resp: Optional[Dict[str, Any]]) -> Any:
    return None if resp is None else (resp.get("error") or {}).get("code")


def _null_id_error(server: RawServer, timeout: float = 10.0) -> Optional[Dict[str, Any]]:
    return server.wait_for(lambda m: "method" not in m and m.get("id") is None and "error" in m, timeout)


def _robustness_case(failures: List[str], name: str):
    """Decorator: run one robustness case with a fresh server, record a
    failure instead of stopping the suite."""
    def wrap(fn):
        server = RawServer()
        try:
            fn(server)
            print(f"PASS: {name}")
        except Exception as e:  # AssertionError, TimeoutError, ...
            failures.append(f"{name}: {e}")
        finally:
            server.kill()
        return fn
    return wrap


def run_robustness_tests(failures: List[str]) -> None:
    case = lambda name: _robustness_case(failures, name)  # noqa: E731

    # ── framing ──────────────────────────────────────────────

    @case("framing: an oversized Content-Length is answered and skipped without allocating it")
    def _(s: RawServer) -> None:
        s.initialize()
        before = s.peak_rss()
        size = MAX_CONTENT_LENGTH + 16 * 1024 * 1024
        s.write(f"Content-Length: {size}\r\n\r\n".encode("ascii"))
        chunk = b" " * (1024 * 1024)
        for _ in range(size // len(chunk)):
            s.write(chunk)
        err = _null_id_error(s, 30)
        assert_eq("oversized message error code", _error_code(err), -32600)
        assert_true("error names the limit", str(MAX_CONTENT_LENGTH) in err["error"]["message"])
        assert_true("next request answered", s.request(2, "shutdown", timeout=60))
        if before:
            grown = s.peak_rss() - before
            assert_true(f"peak memory grew by {grown} bytes (< 32 MiB)", grown < 32 * 1024 * 1024)

    for length in ("4611686018427387904", "99999999999999999999999"):
        @case(f"framing: Content-Length {length[:6]}… then end of input exits cleanly")
        def _(s: RawServer, length: str = length) -> None:
            s.initialize()
            s.write(f"Content-Length: {length}\r\n\r\n{{}}".encode("ascii"))
            s.close_input()
            assert_eq("too-large error code", _error_code(_null_id_error(s)), -32600)
            assert_eq("exit status at end of input", s.exit_code(), 0)
            assert_true("no panic on stderr", b"panic" not in s.stderr)

    for header in ("Content-Length: -5", "Content-Length: abc", "Content-Length: ",
                   "Content-Type: application/vscode-jsonrpc", "garbage without a colon"):
        @case(f"framing: header block {header!r} answers -32700 and the server goes on")
        def _(s: RawServer, header: str = header) -> None:
            s.initialize()
            s.write(header.encode("ascii") + b"\r\n\r\n")
            assert_eq("framing error code", _error_code(_null_id_error(s)), -32700)
            assert_true("next request answered", s.request(2, "shutdown"))

    @case("framing: an oversized header block is answered and skipped")
    def _(s: RawServer) -> None:
        s.initialize()
        s.write(b"X-Junk: " + b"a" * (4 * MAX_HEADER_BYTES) + b"\r\n\r\n")
        err = _null_id_error(s)
        assert_eq("oversized header error code", _error_code(err), -32700)
        assert_true("next request answered", s.request(2, "shutdown"))

    for name, tail in (("in the middle of a header", b"Content-Length: 10\r\n"),
                       ("in the middle of a body", b"Content-Length: 100\r\n\r\n{\"jsonrpc\""),
                       ("after a header without the blank line", b"Content-Length: 2\r\n{}")):
        @case(f"framing: end of input {name} exits cleanly")
        def _(s: RawServer, tail: bytes = tail) -> None:
            s.initialize()
            s.write(tail)
            s.close_input()
            assert_eq("exit status", s.exit_code(), 0)
            assert_true("no panic on stderr", b"panic" not in s.stderr)

    @case("lifecycle: exit without shutdown ends the process with status 1")
    def _(s: RawServer) -> None:
        s.initialize()
        s.send({"jsonrpc": "2.0", "method": "exit"})
        assert_eq("exit status", s.exit_code(), 1)

    @case("lifecycle: a request after shutdown is refused with -32600")
    def _(s: RawServer) -> None:
        s.initialize()
        assert_true("shutdown answered", s.request(1, "shutdown"))
        assert_eq("request after shutdown", _error_code(s.request(2, "workspace/symbol", {"query": "x"})), -32600)
        s.send({"jsonrpc": "2.0", "method": "exit"})
        assert_eq("exit status after shutdown", s.exit_code(), 0)

    # ── malformed JSON-RPC ───────────────────────────────────

    @case("json-rpc: invalid JSON answers -32700 with a null id")
    def _(s: RawServer) -> None:
        s.initialize()
        for body in (b"{not json", b"\xff\xfe", b"", b'{"jsonrpc":"2.0","id":1,"method":"x"} trailing'):
            s.send(body)
            assert_eq(f"parse error for {body[:12]!r}", _error_code(_null_id_error(s)), -32700)
        assert_true("next request answered", s.request(2, "shutdown"))

    @case("json-rpc: JSON nested 10 million levels deep answers -32700 without a stack overflow")
    def _(s: RawServer) -> None:
        s.initialize()
        depth = 10_000_000
        s.send(b'{"jsonrpc":"2.0","id":3,"method":"workspace/symbol","params":' + b"[" * depth + b"]" * depth + b"}")
        assert_eq("deep JSON error code", _error_code(_null_id_error(s, 30)), -32700)
        assert_true("next request answered", s.request(4, "shutdown"))

    @case("json-rpc: batches and non-object messages answer -32600")
    def _(s: RawServer) -> None:
        s.initialize()
        for body in ('[{"jsonrpc":"2.0","id":1,"method":"shutdown"}]', "[]", "42", '"text"', "null", "true"):
            s.send(body.encode("utf-8"))
            assert_eq(f"invalid request for {body[:12]}", _error_code(_null_id_error(s)), -32600)
        assert_true("next request answered", s.request(2, "shutdown"))

    @case("json-rpc: a missing or non-string method and an invalid id answer -32600")
    def _(s: RawServer) -> None:
        s.initialize()
        s.send({"jsonrpc": "2.0", "id": 5})
        assert_eq("missing method", _error_code(s.response(5)), -32600)
        s.send({"jsonrpc": "2.0", "id": 6, "method": 7})
        assert_eq("non-string method", _error_code(s.response(6)), -32600)
        s.send({"jsonrpc": "2.0", "id": {"x": 1}, "method": "shutdown"})
        assert_eq("object id", _error_code(_null_id_error(s)), -32600)
        s.send({"jsonrpc": "2.0", "id": 8, "result": None})  # a response: ignored
        assert_eq("unknown request", _error_code(s.request(9, "lam/unknown", {})), -32601)

    @case("json-rpc: wrong parameter types answer -32602")
    def _(s: RawServer) -> None:
        s.initialize()
        uri = "file:///tmp/lsp_robust_params.lam"
        s.open(uri, "func main() {\n    x: int = 1\n    print(x)\n}\n")
        assert_eq("diagnostics of the open document", s.diagnostics(uri), [])
        bad = [
            ("textDocument/hover", [1, 2]),
            ("textDocument/hover", {"textDocument": "file:///tmp/x.lam", "position": {"line": 0, "character": 0}}),
            ("textDocument/hover", {"textDocument": {"uri": 5}, "position": {"line": 0, "character": 0}}),
            ("textDocument/hover", {"textDocument": {"uri": uri}, "position": {"line": "1", "character": "4"}}),
            ("textDocument/definition", {"textDocument": {"uri": uri}, "position": {"line": -1, "character": 0}}),
            ("textDocument/completion", {"textDocument": {"uri": uri}, "position": {"line": 1, "character": 2 ** 40}}),
            ("textDocument/references", {"textDocument": {"uri": uri}}),
            ("textDocument/formatting", {"textDocument": None}),
            ("textDocument/documentSymbol", "params"),
            ("initialize", 5),
        ]
        for i, (method, params) in enumerate(bad):
            resp = s.request(100 + i, method, params)
            assert_eq(f"{method} with {json.dumps(params)[:60]}", _error_code(resp), -32602)

    @case("json-rpc: notifications with wrong parameter types are ignored")
    def _(s: RawServer) -> None:
        s.initialize()
        for params in ({"textDocument": 5}, {"textDocument": {"uri": 5, "text": "x"}},
                       {"textDocument": {"uri": "file:///tmp/x.lam", "text": 5}}, [1]):
            s.send({"jsonrpc": "2.0", "method": "textDocument/didOpen", "params": params})
        s.send({"jsonrpc": "2.0", "method": "textDocument/didChange", "params": {"textDocument": 3, "contentChanges": 4}})
        s.send({"jsonrpc": "2.0", "method": "textDocument/didClose", "params": {"textDocument": []}})
        s.send({"jsonrpc": "2.0", "method": "workspace/didChangeWatchedFiles", "params": {"changes": [5, {"uri": 3}]}})
        seen: List[Dict[str, Any]] = []
        s.send({"jsonrpc": "2.0", "id": 2, "method": "shutdown"})
        assert_true("next request answered", s.response(2, seen=seen))
        notes = [m for m in seen if m.get("method") == "textDocument/publishDiagnostics"]
        assert_eq("no diagnostics published for invalid notifications", notes, [])

    # ── paths ────────────────────────────────────────────────

    with tempfile.TemporaryDirectory(prefix="lsp-paths-") as tmp:
        workspace = Path(tmp) / "workspace"
        outside = Path(tmp) / "outside"
        (workspace / "sub").mkdir(parents=True)
        outside.mkdir()
        # FIFOs: a server that opens one for reading blocks, so an answer
        # proves the file was not read.
        os.mkfifo(outside / "evil.lam")
        os.mkfifo(workspace / "notes.txt")
        os.mkfifo(workspace / "sub" / "pipe.lam")
        (workspace / "sub" / "real.lam").write_text("func visibleHelper() -> int {\n    return 1\n}\n", encoding="utf-8")
        unopened = workspace / "unopened.lam"
        unopened.write_text("func   main( ) {\n  x:int=1\n  print(x)\n}\n", encoding="utf-8")

        @case("paths: watched-file events outside the workspace, not .lam or not regular files are not read")
        def _(s: RawServer) -> None:
            s.initialize(workspace)
            changes = [
                {"uri": f"file://{outside}/evil.lam", "type": 2},
                {"uri": f"file://{workspace}/sub/%2e%2e/%2E%2E/outside/evil.lam", "type": 1},
                {"uri": f"file://{workspace}/notes.txt", "type": 2},
                {"uri": f"file://{workspace}/sub/pipe.lam", "type": 1},
            ]
            s.send({"jsonrpc": "2.0", "method": "workspace/didChangeWatchedFiles", "params": {"changes": changes}})
            resp = s.request(2, "workspace/symbol", {"query": "visibleHelper"})
            assert_true("server still answers (no FIFO opened)", resp)
            names = [sym.get("name") for sym in resp.get("result") or []]
            assert_eq("workspace scan reads the regular modules", names, ["visibleHelper"])

        @case("paths: formatting and rename answer nothing for a file the client did not open")
        def _(s: RawServer) -> None:
            s.initialize(workspace)
            uri = f"file://{unopened}"
            resp = s.request(2, "textDocument/formatting", {"textDocument": {"uri": uri}, "options": {"tabSize": 4, "insertSpaces": True}})
            assert_eq("no formatting edits for an unopened file", resp.get("result"), [])
            resp = s.request(3, "textDocument/rename", {"textDocument": {"uri": uri}, "position": {"line": 2, "character": 8}, "newName": "y"})
            assert_eq("no rename of an unopened file", _error_code(resp), -32602)

    @case("paths: non-file URIs and a 1 MB URI are analyzed from the editor text only")
    def _(s: RawServer) -> None:
        s.initialize()
        text = "func main() {\n    x: int = 1\n    print(x)\n}\n"
        for uri in ("untitled:Untitled-1", "http://example.com/x.lam", "file:///tmp/" + "a" * 1_000_000 + ".lam"):
            s.open(uri, text)
            assert_eq(f"diagnostics of {uri[:30]}", s.diagnostics(uri), [])
            resp = s.request("hover-" + uri[:20], "textDocument/hover", {"textDocument": {"uri": uri}, "position": {"line": 1, "character": 4}})
            assert_true(f"hover answered for {uri[:30]}", resp is not None and "error" not in resp)

    # ── resource limits ──────────────────────────────────────

    @case("limits: deeply nested code reports the compiler's nesting limit")
    def _(s: RawServer) -> None:
        s.initialize()
        uri = "file:///tmp/lsp_robust_deep.lam"
        s.open(uri, "func main() {\n    x: any = " + "[" * 3000 + "1" + "]" * 3000 + "\n    print(x)\n}\n")
        diags = s.diagnostics(uri)
        assert_true("a diagnostic", diags)
        assert_true("nesting message", "nests too deeply" in diags[0]["message"])
        assert_eq("nesting line", diags[0]["range"]["start"]["line"], 1)

    huge_line = "func f(x: int) -> int {\n    return x + 1\n}\n"

    @case("limits: a 10 MB document is not analyzed (one warning) and requests stay fast")
    def _(s: RawServer) -> None:
        s.initialize()
        uri = "file:///tmp/lsp_robust_huge.lam"
        text = huge_line * (10 * 1024 * 1024 // len(huge_line))
        started = time.time()
        s.open(uri, text)
        diags = s.diagnostics(uri, timeout=60)
        assert_true("diagnostics published", diags is not None)
        assert_eq("one diagnostic", len(diags), 1)
        assert_eq("warning severity", diags[0]["severity"], 2)
        assert_true("names the limit", str(MAX_ANALYZED_BYTES) in diags[0]["message"])
        resp = s.request(2, "textDocument/formatting", {"textDocument": {"uri": uri}, "options": {"tabSize": 4, "insertSpaces": True}}, timeout=30)
        assert_eq("formatting refused", _error_code(resp), -32602)
        for i, method in enumerate(("textDocument/documentSymbol", "textDocument/foldingRange", "textDocument/semanticTokens/full")):
            resp = s.request(3 + i, method, {"textDocument": {"uri": uri}}, timeout=30)
            assert_true(f"{method} answered", resp is not None and "error" not in resp)
        resp = s.request(6, "textDocument/hover", {"textDocument": {"uri": uri}, "position": {"line": 1, "character": 8}}, timeout=30)
        assert_true("hover answered", resp is not None and "error" not in resp)
        elapsed = time.time() - started
        assert_true(f"handled in {elapsed:.1f}s (< 60s)", elapsed < 60)

    @case("limits: a 50 MB document exceeds the message limit and the server stays responsive")
    def _(s: RawServer) -> None:
        s.initialize()
        uri = "file:///tmp/lsp_robust_huger.lam"
        s.open(uri, huge_line * (50 * 1024 * 1024 // len(huge_line)))
        assert_eq("oversized didOpen error code", _error_code(_null_id_error(s, 30)), -32600)
        resp = s.request(2, "textDocument/documentSymbol", {"textDocument": {"uri": uri}}, timeout=30)
        assert_eq("the document is not open", resp.get("result"), [])


def run_limit_options_test(failures: List[str]) -> None:
    """The limits are options: ``--max-document-size`` / ``--max-message-size``
    / ``--max-header-size`` / ``--max-json-depth`` (the editor's
    ``lammergeier.lsp.args``) or the ``LAMMERGEIER_LSP_MAX_*`` variables; sizes
    take units (``64KiB``); a bad value stops the server at startup; ``--help``
    lists them with their defaults."""
    try:
        server = RawServer(args=["--max-document-size", "1KiB"])
        try:
            server.initialize()
            uri = "file:///tmp/lsp_limit_option_doc.lam"
            text = "func main() {\n" + "    print(1)\n" * 200 + "}\n"
            server.send({"jsonrpc": "2.0", "method": "textDocument/didOpen", "params": {"textDocument": {
                "uri": uri, "languageId": "lammergeier", "version": 1, "text": text}}})
            note = server.wait_for(lambda m: m.get("method") == "textDocument/publishDiagnostics"
                                   and m["params"].get("uri") == uri, 15)
            codes = [d.get("code") for d in (note or {}).get("params", {}).get("diagnostics", [])]
            assert_true("--max-document-size 1KiB: a 2.6 KB document is not analyzed", "LAM9002" in codes)
        finally:
            server.close_input()
            server.proc.wait(timeout=10)

        server = RawServer(env=dict(os.environ, LAMMERGEIER_LSP_MAX_MESSAGE_SIZE="2KiB"))
        try:
            server.send(b"{" + b'"x": "' + b"a" * 4096 + b'"}')
            resp = _null_id_error(server)
            assert_eq("LAMMERGEIER_LSP_MAX_MESSAGE_SIZE=2KiB: a 4 KB message is refused", _error_code(resp), -32600)
            assert_true("the error names the limit", "2048-byte limit" in (resp or {}).get("error", {}).get("message", ""))
        finally:
            server.close_input()
            server.proc.wait(timeout=10)

        bad = subprocess.run(_server_command() + ["--max-json-depth", "deep"], capture_output=True, text=True, timeout=30)
        assert_eq("a bad value stops the server", bad.returncode, 2)
        assert_true("and says why", "--max-json-depth" in bad.stderr and "deep" in bad.stderr)

        helped = subprocess.run(_server_command() + ["--help"], capture_output=True, text=True, timeout=30)
        assert_eq("--help exits 0", helped.returncode, 0)
        for option, default in (("--max-message-size", "32MiB"), ("--max-header-size", "64KiB"),
                                ("--max-json-depth", "512"), ("--max-document-size", "2MiB")):
            assert_true(f"--help lists {option} (default {default})", option in helped.stdout and default in helped.stdout)
        assert_true("--help names the variables", "LAMMERGEIER_LSP_MAX_DOCUMENT_SIZE" in helped.stdout)
        print("PASS: the limits are command-line options and environment variables")
    except AssertionError as e:
        failures.append(f"limit options: {e}")


def run_log_file_test(failures: List[str]) -> None:
    """``LAMMERGEIER_LSP_LOG`` (the extension's ``lammergeier.lsp.logFile``)
    makes the server append a trace of every message it reads and writes, and
    of handler failures, to that file; stderr stays empty."""
    with tempfile.TemporaryDirectory() as tmp:
        log = Path(tmp) / "lsp.log"
        client = LspClient(env=dict(os.environ, LAMMERGEIER_LSP_LOG=str(log)))
        try:
            client.request("initialize", {"processId": os.getpid(), "rootUri": f"file://{PROJECT_ROOT}", "capabilities": {}})
            client.notify("initialized")
            client.request("textDocument/hover", {"textDocument": {"uri": "file:///tmp/lsp_log_unopened.lam"},
                                                  "position": {"line": 0, "character": 0}})
        finally:
            client.shutdown()
        try:
            text = log.read_text() if log.exists() else ""
            assert_true("the log file is written", text != "")
            assert_true("incoming requests are logged", "<-- " in text and '"method": "initialize"' in text)
            assert_true("responses are logged", "--> " in text and '"result"' in text)
            assert_true("the hover request is logged", "textDocument/hover" in text)
            assert_true("the exit notification is logged", '"method": "exit"' in text)
            err = client.proc.stderr.read().decode("utf-8", "replace") if client.proc.stderr else ""
            assert_eq("nothing on stderr", err, "")
            print("PASS: LAMMERGEIER_LSP_LOG traces the messages to its file")
        except AssertionError as e:
            failures.append(f"log file: {e}")


def run_tests() -> int:
    client = LspClient()
    failures: List[str] = []

    try:
        # ── initialize ──────────────────────────────────────
        resp = client.request("initialize", {
            "processId": os.getpid(),
            "rootUri": f"file://{PROJECT_ROOT}",
            "capabilities": {},
        })
        caps = resp.get("result", {}).get("capabilities", {})
        try:
            assert_true("hoverProvider", caps.get("hoverProvider"))
            assert_true("definitionProvider", caps.get("definitionProvider"))
            assert_true("documentSymbolProvider", caps.get("documentSymbolProvider"))
            assert_true("signatureHelpProvider", isinstance(caps.get("signatureHelpProvider"), dict))
            assert_true("referencesProvider", caps.get("referencesProvider"))
            assert_true("renameProvider", isinstance(caps.get("renameProvider"), dict))
            assert_true("rename prepareProvider", caps.get("renameProvider", {}).get("prepareProvider"))
            assert_true("documentFormattingProvider", caps.get("documentFormattingProvider"))
            assert_true("completionProvider", isinstance(caps.get("completionProvider"), dict))
            assert_true("workspaceSymbolProvider", caps.get("workspaceSymbolProvider"))
            assert_true("foldingRangeProvider", caps.get("foldingRangeProvider"))
            semantic_provider = caps.get("semanticTokensProvider")
            assert_true("semanticTokensProvider", isinstance(semantic_provider, dict))
            assert_true("semantic tokens full", semantic_provider.get("full"))
            assert_true("semantic token legend", semantic_provider.get("legend", {}).get("tokenTypes"))
            assert_eq("server version", resp.get("result", {}).get("serverInfo", {}).get("version"), LAMC_VERSION)
            print("PASS: initialize advertises capabilities")
        except AssertionError as e:
            failures.append(str(e))

        client.notify("initialized")

        # ── didOpen (valid doc) — expect empty diagnostics ──
        uri = "file:///tmp/lsp_test.lam"
        client.notify("textDocument/didOpen", {
            "textDocument": {
                "uri": uri, "languageId": "lammergeier",
                "version": 1, "text": VALID_DOC,
            },
        })
        notes = client.collect_notifications("textDocument/publishDiagnostics", n=1, timeout=4)
        try:
            assert_true("got publishDiagnostics on open", notes)
            params = notes[0].get("params", {})
            assert_eq("clean diagnostics for valid doc",
                      params.get("diagnostics"), [])
            print("PASS: clean document yields empty diagnostics")
        except AssertionError as e:
            failures.append(str(e))

        regression_uri = "file:///tmp/lsp_editor_regressions.lam"
        client.notify("textDocument/didOpen", {
            "textDocument": {
                "uri": regression_uri, "languageId": "lammergeier",
                "version": 1, "text": EDITOR_REGRESSION_DOC,
            },
        })
        notes = client.collect_notifications("textDocument/publishDiagnostics", n=1, timeout=4)
        try:
            assert_true("got editor regression diagnostics notification", notes)
            assert_eq("no false-positive editor diagnostics",
                      notes[0].get("params", {}).get("diagnostics"), [])
            print("PASS: valid discard, None comparison, and raw-Go parameter avoid false diagnostics")
        except AssertionError as e:
            failures.append(f"editor diagnostic regressions: {e}")

        error_uri = "file:///tmp/lsp_semantic_errors.lam"
        client.notify("textDocument/didOpen", {
            "textDocument": {
                "uri": error_uri, "languageId": "lammergeier",
                "version": 1, "text": ERROR_DOC,
            },
        })
        notes = client.collect_notifications("textDocument/publishDiagnostics", n=1, timeout=4)
        try:
            diags = notes[0].get("params", {}).get("diagnostics", []) if notes else []
            wrong_type = next(diag for diag in diags if "cannot assign `str` to `int`" in diag.get("message", ""))
            missing_name = next(diag for diag in diags if "undefined name `missing`" in diag.get("message", ""))
            invalid_none = next(diag for diag in diags if "cannot compare `int` and `None`" in diag.get("message", ""))
            assert_eq("wrong-type severity", wrong_type.get("severity"), 1)
            assert_eq("missing-name severity", missing_name.get("severity"), 1)
            assert_eq("invalid None comparison severity", invalid_none.get("severity"), 1)
            print("PASS: missing names and wrong types publish as error diagnostics")
        except (AssertionError, StopIteration) as e:
            failures.append(f"semantic error diagnostics: {e}")

        json_error_uri = "file:///tmp/lsp_native_json_error.lam"
        client.notify("textDocument/didOpen", {
            "textDocument": {
                "uri": json_error_uri, "languageId": "lammergeier", "version": 1,
                "text": "func main() {\n    payload: json = {1: \"bad\"}\n}\n",
            },
        })
        notes = client.collect_notifications("textDocument/publishDiagnostics", n=1, timeout=4)
        try:
            diags = notes[0].get("params", {}).get("diagnostics", []) if notes else []
            diagnostic = next(diag for diag in diags if "json object keys must be strings" in diag.get("message", ""))
            assert_eq("native-json severity", diagnostic.get("severity"), 1)
            print("PASS: native json diagnostics publish as editor errors")
        except (AssertionError, StopIteration) as e:
            failures.append(f"native json diagnostics: {e}")

        json_conversion_uri = "file:///tmp/lsp_json_conversion.lam"
        client.notify("textDocument/didOpen", {
            "textDocument": {
                "uri": json_conversion_uri, "languageId": "lammergeier", "version": 1,
                "text": JSON_CONVERSION_DOC,
            },
        })
        notes = client.collect_notifications("textDocument/publishDiagnostics", n=1, timeout=4)
        try:
            assert_true("got json conversion diagnostics notification", notes)
            assert_eq("clean diagnostics for __json__ and json(value)",
                      notes[0].get("params", {}).get("diagnostics"), [])
            print("PASS: __json__ and json(value) are recognized by the LSP")
        except AssertionError as e:
            failures.append(f"json conversion diagnostics: {e}")

        # ── didOpen valid dict destructuring syntax ─────────
        dict_uri = "file:///tmp/lsp_dict_destructure.lam"
        dict_doc = (PROJECT_ROOT / "tests" / "tests" / "cases" / "test_dict_destructure.lam").read_text(encoding="utf-8")
        client.notify("textDocument/didOpen", {
            "textDocument": {
                "uri": dict_uri, "languageId": "lammergeier",
                "version": 1, "text": dict_doc,
            },
        })
        notes = client.collect_notifications("textDocument/publishDiagnostics", n=1, timeout=4)
        try:
            assert_true("got dict destructure diagnostics notification", notes)
            params = notes[0].get("params", {})
            assert_eq("dict destructure has no diagnostics",
                      params.get("diagnostics"), [])
            print("PASS: dict destructuring syntax is accepted by LSP")
        except AssertionError as e:
            failures.append(str(e))

        dict_error_uri = "file:///tmp/lsp_dict_destructure_error.lam"
        client.notify("textDocument/didOpen", {
            "textDocument": {
                "uri": dict_error_uri, "languageId": "lammergeier", "version": 1,
                "text": "func main() {\n    {name, role} = {\"name\": \"Ada\"}\n}\n",
            },
        })
        notes = client.collect_notifications("textDocument/publishDiagnostics", n=1, timeout=4)
        try:
            diags = notes[0].get("params", {}).get("diagnostics", []) if notes else []
            assert_true("dict missing-key diagnostic", any(
                "key `role` is missing" in diag.get("message", "") for diag in diags
            ))
            print("PASS: LSP publishes dict-destructuring preprocess diagnostics")
        except AssertionError as e:
            failures.append(f"dict destructuring diagnostic parity: {e}")

        capture_uri = "file:///tmp/lsp_loop_capture.lam"
        client.notify("textDocument/didOpen", {
            "textDocument": {
                "uri": capture_uri, "languageId": "lammergeier", "version": 1,
                "text": "func main() {\n    callbacks: list[any] = []\n    for i in range(2) {\n        callbacks.append(lambda: i)\n    }\n}\n",
            },
        })
        notes = client.collect_notifications("textDocument/publishDiagnostics", n=1, timeout=4)
        try:
            diags = notes[0].get("params", {}).get("diagnostics", []) if notes else []
            warning = next(diag for diag in diags if "captures loop variable `i`" in diag.get("message", ""))
            assert_eq("capture warning severity", warning.get("severity"), 2)
            print("PASS: LSP publishes loop-capture warnings")
        except (AssertionError, StopIteration) as e:
            failures.append(f"capture diagnostic parity: {e}")

        namespace_uri = "file:///tmp/lsp_lammergeier_typo.lam"
        client.notify("textDocument/didOpen", {
            "textDocument": {
                "uri": namespace_uri, "languageId": "lammergeier", "version": 1,
                "text": "func main() {\n    _ = LAMMERGEIER.Missing()\n}\n",
            },
        })
        notes = client.collect_notifications("textDocument/publishDiagnostics", n=1, timeout=4)
        try:
            diags = notes[0].get("params", {}).get("diagnostics", []) if notes else []
            assert_true("LAMMERGEIER typo diagnostic", any(
                "does not resolve to a known Lam symbol" in diag.get("message", "") for diag in diags
            ))
            print("PASS: LSP publishes LAMMERGEIER namespace diagnostics")
        except AssertionError as e:
            failures.append(f"LAMMERGEIER diagnostic parity: {e}")

        # ── didOpen with semantic warning ───────────────────
        warn_uri = "file:///tmp/lsp_warning.lam"
        client.notify("textDocument/didOpen", {
            "textDocument": {
                "uri": warn_uri, "languageId": "lammergeier",
                "version": 1, "text": WARNING_DOC,
            },
        })
        notes = client.collect_notifications("textDocument/publishDiagnostics", n=1, timeout=4)
        try:
            assert_true("got warning diagnostics on open", notes)
            diags = notes[0].get("params", {}).get("diagnostics", [])
            assert_true("at least one semantic warning", diags)
            assert_eq("warning severity",
                      diags[0].get("severity"), 2)
            assert_true("warning message",
                        "unused local `value`" in diags[0].get("message", ""))
            print("PASS: semantic warnings publish as LSP warning diagnostics")
        except AssertionError as e:
            failures.append(str(e))

        # ── imported parent fields should not false-positive ───────
        for dep_uri, dep_text in (
            ("file:///tmp/position.lam", POSITION_DOC),
            ("file:///tmp/statblock.lam", STATBLOCK_DOC),
            ("file:///tmp/entity.lam", ENTITY_DOC),
        ):
            client.notify("textDocument/didOpen", {
                "textDocument": {
                    "uri": dep_uri, "languageId": "lammergeier",
                    "version": 1, "text": dep_text,
                },
            })
            client.collect_notifications("textDocument/publishDiagnostics", n=1, timeout=2)
        player_uri = "file:///tmp/player.lam"
        client.notify("textDocument/didOpen", {
            "textDocument": {
                "uri": player_uri, "languageId": "lammergeier",
                "version": 1, "text": PLAYER_DOC,
            },
        })
        notes = client.collect_notifications("textDocument/publishDiagnostics", n=1, timeout=3)
        try:
            assert_true("got player diagnostics notification", notes)
            diags = notes[0].get("params", {}).get("diagnostics", [])
            assert_eq("imported inherited stats member has no diagnostics", diags, [])
            print("PASS: LSP diagnostics accept imported inherited fields")
        except AssertionError as e:
            failures.append(f"imported inherited fields: {e}")

        references_uri = "file:///tmp/lsp_references.lam"
        client.notify("textDocument/didOpen", {
            "textDocument": {
                "uri": references_uri, "languageId": "lammergeier",
                "version": 1, "text": REFERENCES_DOC,
            },
        })
        client.collect_notifications("textDocument/publishDiagnostics", n=1, timeout=2)
        ref_lines = REFERENCES_DOC.splitlines()
        target_line = next(i for i, l in enumerate(ref_lines) if "func target" in l)
        target_col = ref_lines[target_line].index("target") + 1
        resp = client.request("textDocument/references", {
            "textDocument": {"uri": references_uri},
            "position": {"line": target_line, "character": target_col},
            "context": {"includeDeclaration": True},
        })
        refs = resp.get("result") or []
        try:
            ref_positions = {
                (loc["uri"], loc["range"]["start"]["line"], loc["range"]["start"]["character"])
                for loc in refs
            }
            expected = {
                (references_uri, target_line, ref_lines[target_line].index("target")),
                (references_uri, next(i for i, l in enumerate(ref_lines) if "target(1)" in l),
                 next(l.index("target") for l in ref_lines if "target(1)" in l)),
                (references_uri, next(i for i, l in enumerate(ref_lines) if "target(a)" in l),
                 next(l.index("target") for l in ref_lines if "target(a)" in l)),
            }
            assert_eq("same-file reference count", len(refs), 3)
            assert_eq("same-file reference locations", ref_positions, expected)
            print("PASS: references finds definition and two same-file usages")
        except AssertionError as e:
            failures.append(f"references same-file: {e}")

        rename_uri = "file:///tmp/lsp_rename.lam"
        client.notify("textDocument/didOpen", {
            "textDocument": {
                "uri": rename_uri, "languageId": "lammergeier",
                "version": 1, "text": RENAME_DOC,
            },
        })
        client.collect_notifications("textDocument/publishDiagnostics", n=1, timeout=2)
        rename_lines = RENAME_DOC.splitlines()
        local_line = next(i for i, l in enumerate(rename_lines) if "return total" in l)
        local_col = rename_lines[local_line].index("total") + 1
        resp = client.request("textDocument/definition", {
            "textDocument": {"uri": rename_uri},
            "position": {"line": local_line, "character": local_col},
        })
        local_definition = resp.get("result") or {}
        try:
            assert_eq("local definition URI", local_definition.get("uri"), rename_uri)
            assert_eq("local definition line",
                      local_definition.get("range", {}).get("start", {}).get("line"), 1)
            assert_eq("local definition character",
                      local_definition.get("range", {}).get("start", {}).get("character"),
                      rename_lines[1].index("total"))
            print("PASS: go-to-definition resolves local declarations")
        except AssertionError as e:
            failures.append(f"local definition: {e}")

        resp = client.request("textDocument/prepareRename", {
            "textDocument": {"uri": rename_uri},
            "position": {"line": local_line, "character": local_col},
        })
        prep = resp.get("result") or {}
        resp = client.request("textDocument/rename", {
            "textDocument": {"uri": rename_uri},
            "position": {"line": local_line, "character": local_col},
            "newName": "answer",
        })
        edits = ((resp.get("result") or {}).get("changes") or {}).get(rename_uri, [])
        try:
            edit_positions = {
                (edit["range"]["start"]["line"], edit["range"]["start"]["character"], edit["newText"])
                for edit in edits
            }
            assert_eq("prepareRename placeholder for local", prep.get("placeholder"), "total")
            assert_eq("local rename edit count", len(edits), 2)
            assert_true("local rename edits declaration",
                        (1, rename_lines[1].index("total"), "answer") in edit_positions)
            assert_true("local rename edits use",
                        (local_line, rename_lines[local_line].index("total"), "answer") in edit_positions)
            print("PASS: rename edits a local variable in the current function")
        except AssertionError as e:
            failures.append(f"rename local: {e}")

        func_line = next(i for i, l in enumerate(rename_lines) if "func compute" in l)
        func_col = rename_lines[func_line].index("compute") + 1
        resp = client.request("textDocument/rename", {
            "textDocument": {"uri": rename_uri},
            "position": {"line": func_line, "character": func_col},
            "newName": "calculate",
        })
        edits = ((resp.get("result") or {}).get("changes") or {}).get(rename_uri, [])
        try:
            edit_positions = {
                (edit["range"]["start"]["line"], edit["range"]["start"]["character"], edit["newText"])
                for edit in edits
            }
            call_line = next(i for i, l in enumerate(rename_lines) if "compute(41)" in l)
            assert_eq("top-level rename edit count", len(edits), 2)
            assert_true("top-level rename edits declaration",
                        (func_line, rename_lines[func_line].index("compute"), "calculate") in edit_positions)
            assert_true("top-level rename edits call",
                        (call_line, rename_lines[call_line].index("compute"), "calculate") in edit_positions)
            print("PASS: rename edits a top-level function in one file")
        except AssertionError as e:
            failures.append(f"rename top-level: {e}")

        format_uri = "file:///tmp/lsp_format.lam"
        client.notify("textDocument/didOpen", {
            "textDocument": {
                "uri": format_uri, "languageId": "lammergeier",
                "version": 1, "text": FORMAT_DOC,
            },
        })
        client.collect_notifications("textDocument/publishDiagnostics", n=1, timeout=2)
        resp = client.request("textDocument/formatting", {
            "textDocument": {"uri": format_uri},
            "options": {"tabSize": 4, "insertSpaces": True},
        })
        edits = resp.get("result") or []
        try:
            assert_eq("formatting edit count", len(edits), 1)
            assert_eq("formatting edit text", edits[0].get("newText"), FORMAT_EXPECTED)
            assert_eq("formatting edit starts at document start",
                      edits[0].get("range", {}).get("start"), {"line": 0, "character": 0})
            print("PASS: LSP formatting returns a text edit")
        except AssertionError as e:
            failures.append(f"formatting: {e}")

        # ── documentSymbol ──────────────────────────────────
        resp = client.request("textDocument/documentSymbol", {
            "textDocument": {"uri": uri},
        })
        symbols = resp.get("result", [])
        try:
            names = {s["name"] for s in symbols}
            assert_true("Greeter symbol", "Greeter" in names)
            assert_true("helper symbol", "helper" in names)
            assert_true("main symbol", "main" in names)
            greeter = next(s for s in symbols if s["name"] == "Greeter")
            child_names = {c["name"] for c in greeter.get("children", [])}
            assert_true("greet method nested under Greeter",
                        "greet" in child_names)
            print("PASS: documentSymbol returns a class with nested methods")
        except (AssertionError, StopIteration) as e:
            failures.append(f"documentSymbol: {e}")

        generic_uri = "file:///tmp/lsp_generics.lam"
        client.notify("textDocument/didOpen", {
            "textDocument": {
                "uri": generic_uri, "languageId": "lammergeier",
                "version": 1, "text": GENERIC_DOC,
            },
        })
        client.collect_notifications("textDocument/publishDiagnostics", n=1, timeout=2)
        resp = client.request("textDocument/documentSymbol", {
            "textDocument": {"uri": generic_uri},
        })
        symbols = resp.get("result", [])
        try:
            names = {s["name"] for s in symbols}
            assert_true("generic function symbol", "identity" in names)
            assert_true("generic class symbol", "Box" in names)
            box = next(s for s in symbols if s["name"] == "Box")
            child_names = {c["name"] for c in box.get("children", [])}
            assert_true("generic class method symbol", "get" in child_names)
            print("PASS: documentSymbol includes generic function and class")
        except (AssertionError, StopIteration) as e:
            failures.append(f"generic documentSymbol: {e}")

        type_uri = "file:///tmp/lsp_type_details.lam"
        client.notify("textDocument/didOpen", {
            "textDocument": {
                "uri": type_uri, "languageId": "lammergeier",
                "version": 1, "text": TYPE_DETAIL_DOC,
            },
        })
        client.collect_notifications("textDocument/publishDiagnostics", n=1, timeout=2)
        resp = client.request("textDocument/hover", {
            "textDocument": {"uri": type_uri},
            "position": {"line": 0, "character": TYPE_DETAIL_DOC.splitlines()[0].index("inspect") + 1},
        })
        try:
            val = ((resp.get("result") or {}).get("contents") or {}).get("value", "")
            assert_true("hover preserves generic types", "list[int]" in val)
            assert_true("hover preserves union types", "int | str" in val)
            print("PASS: hover preserves generic and union type details")
        except AssertionError as e:
            failures.append(f"type detail hover: {e}")

        accuracy_uri = "file:///tmp/lsp_symbol_accuracy.lam"
        client.notify("textDocument/didOpen", {
            "textDocument": {
                "uri": accuracy_uri, "languageId": "lammergeier",
                "version": 1, "text": SYMBOL_ACCURACY_DOC,
            },
        })
        client.collect_notifications("textDocument/publishDiagnostics", n=1, timeout=2)
        resp = client.request("textDocument/documentSymbol", {
            "textDocument": {"uri": accuracy_uri},
        })
        try:
            profile = next(s for s in (resp.get("result") or []) if s.get("name") == "Profile")
            child_names = [child.get("name") for child in profile.get("children", [])]
            assert_eq("field declaration appears once", child_names.count("name"), 1)
            assert_true("field reads are not declarations", "missing" not in child_names)
            print("PASS: document symbols contain field declarations without read-site duplicates")
        except (AssertionError, StopIteration) as e:
            failures.append(f"symbol field accuracy: {e}")

        folding_uri = "file:///tmp/lsp_folding.lam"
        client.notify("textDocument/didOpen", {
            "textDocument": {
                "uri": folding_uri, "languageId": "lammergeier",
                "version": 1, "text": FOLDING_DOC,
            },
        })
        client.collect_notifications("textDocument/publishDiagnostics", n=1, timeout=2)
        resp = client.request("textDocument/foldingRange", {
            "textDocument": {"uri": folding_uri},
        })
        try:
            ranges = resp.get("result") or []
            starts = {item.get("startLine") for item in ranges}
            assert_true("block comment folding range", 0 in starts)
            assert_true("class folding range", 4 in starts)
            assert_true("function folding range", 5 in starts)
            assert_true("control-flow folding range", 6 in starts)
            assert_true("legacy go folding range", 12 in starts)
            assert_true("comment folding kind", any(
                item.get("startLine") == 0 and item.get("kind") == "comment" for item in ranges
            ))
            print("PASS: folding ranges cover comments and nested brace blocks")
        except AssertionError as e:
            failures.append(f"folding ranges: {e}")

        malformed_folding_uri = "file:///tmp/lsp_malformed_folding.lam"
        client.notify("textDocument/didOpen", {
            "textDocument": {
                "uri": malformed_folding_uri, "languageId": "lammergeier",
                "version": 1, "text": MALFORMED_FOLDING_DOC,
            },
        })
        client.collect_notifications("textDocument/publishDiagnostics", n=1, timeout=2)
        resp = client.request("textDocument/foldingRange", {
            "textDocument": {"uri": malformed_folding_uri},
        })
        try:
            ranges = resp.get("result") or []
            assert_true("spaced doc terminator is not folded", not any(
                item.get("startLine") == 0 and item.get("kind") == "comment"
                for item in ranges
            ))
            print("PASS: folding ranges require exact documentation terminators")
        except AssertionError as e:
            failures.append(f"exact doc-comment folding: {e}")

        resp = client.request("textDocument/semanticTokens/full", {
            "textDocument": {"uri": folding_uri},
        })
        try:
            data = (resp.get("result") or {}).get("data") or []
            token_lines = []
            current_line = 0
            for index in range(0, len(data), 5):
                current_line += data[index]
                token_lines.append(current_line)
            assert_true("legacy go body is excluded from semantic tokens",
                        not any(13 <= line <= 15 for line in token_lines))
            print("PASS: semantic tokens exclude legacy indented Go bodies")
        except AssertionError as e:
            failures.append(f"legacy go semantic tokens: {e}")

        resp = client.request("textDocument/semanticTokens/full", {
            "textDocument": {"uri": uri},
        })
        try:
            data = (resp.get("result") or {}).get("data") or []
            token_types = caps.get("semanticTokensProvider", {}).get("legend", {}).get("tokenTypes", [])
            emitted = {token_types[data[i + 3]] for i in range(0, len(data), 5)}
            for token_type in ("class", "function", "method", "parameter", "type", "property"):
                assert_true(f"semantic token type {token_type}", token_type in emitted)
            print("PASS: semantic tokens distinguish declarations, parameters, types, and members")
        except (AssertionError, IndexError) as e:
            failures.append(f"semantic tokens: {e}")

        # ── hover on `helper` ───────────────────────────────
        # Find "helper" in the source.
        for line_idx, line in enumerate(VALID_DOC.splitlines()):
            col = line.find("helper(21)")
            if col >= 0:
                resp = client.request("textDocument/hover", {
                    "textDocument": {"uri": uri},
                    "position": {"line": line_idx, "character": col + 1},
                })
                try:
                    contents = (resp.get("result") or {}).get("contents") or {}
                    val = contents.get("value", "") if isinstance(contents, dict) else ""
                    assert_true("hover contains 'helper'", "helper" in val)
                    assert_true("hover shows type info", "int" in val)
                    print("PASS: hover returns signature for top-level function")
                except AssertionError as e:
                    failures.append(str(e))
                break

        builtin_line = next(i for i, text in enumerate(VALID_DOC.splitlines()) if "print(g.greet())" in text)
        builtin_col = VALID_DOC.splitlines()[builtin_line].index("print") + 1
        resp = client.request("textDocument/hover", {
            "textDocument": {"uri": uri},
            "position": {"line": builtin_line, "character": builtin_col},
        })
        try:
            value = ((resp.get("result") or {}).get("contents") or {}).get("value", "")
            assert_true("builtin hover detail", "builtin func print" in value)
            print("PASS: hover describes Lammergeier builtins")
        except AssertionError as e:
            failures.append(f"builtin hover: {e}")

        signature_uri = "file:///tmp/lsp_signature.lam"
        client.notify("textDocument/didOpen", {
            "textDocument": {
                "uri": signature_uri, "languageId": "lammergeier",
                "version": 1, "text": SIGNATURE_DOC,
            },
        })
        client.collect_notifications("textDocument/publishDiagnostics", n=1, timeout=2)
        sig_lines = SIGNATURE_DOC.splitlines()
        sig_line = next(i for i, l in enumerate(sig_lines) if "combine(\"a\"" in l)
        first_param_char = sig_lines[sig_line].index('combine("a"') + len('combine(')
        resp = client.request("textDocument/signatureHelp", {
            "textDocument": {"uri": signature_uri},
            "position": {"line": sig_line, "character": first_param_char},
        })
        try:
            result = resp.get("result") or {}
            signatures = result.get("signatures") or []
            assert_true("signature help result", signatures)
            assert_true("signature label", "func combine(left: str, right: str) -> str" in signatures[0].get("label", ""))
            assert_eq("active parameter before comma", result.get("activeParameter"), 0)
            params = signatures[0].get("parameters") or []
            assert_eq("first parameter label", params[0].get("label"), "left: str")
            print("PASS: signatureHelp returns function signature inside a call")
        except (AssertionError, IndexError) as e:
            failures.append(f"signatureHelp: {e}")

        second_param_char = sig_lines[sig_line].index(', "b"') + len(', ')
        resp = client.request("textDocument/signatureHelp", {
            "textDocument": {"uri": signature_uri},
            "position": {"line": sig_line, "character": second_param_char},
        })
        try:
            result = resp.get("result") or {}
            signatures = result.get("signatures") or []
            assert_true("signature help result after comma", signatures)
            assert_eq("active parameter after comma", result.get("activeParameter"), 1)
            params = signatures[0].get("parameters") or []
            assert_eq("second parameter label", params[1].get("label"), "right: str")
            print("PASS: signatureHelp advances active parameter after comma")
        except (AssertionError, IndexError) as e:
            failures.append(f"signatureHelp active parameter: {e}")

        # ── completion at top level ─────────────────────────
        resp = client.request("textDocument/completion", {
            "textDocument": {"uri": uri},
            "position": {"line": 0, "character": 0},
        })
        items = (resp.get("result") or {}).get("items", [])
        try:
            labels = {it.get("label") for it in items}
            assert_true("completion has helper", "helper" in labels)
            assert_true("completion has Greeter", "Greeter" in labels)
            assert_true("completion has 'func' keyword", "func" in labels)
            assert_true("completion has async keyword", "async" in labels)
            assert_true("completion has True constant", "True" in labels)
            assert_true("completion has panic builtin", "panic" in labels)
            print("PASS: completion lists symbols, language keywords, constants, and builtins")
        except AssertionError as e:
            failures.append(str(e))

        # ── completion lists variables + parameters (scope-aware) ──
        # Build a doc where the cursor sits inside a function body so
        # the LSP should surface the function's locals + params AND
        # the module-level variables.
        vars_uri = "file:///tmp/lsp_vars.lam"
        vars_doc = (
            "const PI: float = 3.14\n"                 # 0
            "topName: str = \"alice\"\n"              # 1
            "\n"                                        # 2
            "func greet(name: str) -> str {\n"         # 3
            "    counter: int = 0\n"                  # 4
            "    prefix: str = \"hi \"\n"             # 5
            "    \n"                                    # 6
            "    return prefix + name\n"                # 7
            "}\n"                                        # 8
        )
        client.notify("textDocument/didOpen", {
            "textDocument": {
                "uri": vars_uri, "languageId": "lammergeier",
                "version": 1, "text": vars_doc,
            },
        })
        client.collect_notifications("textDocument/publishDiagnostics", n=1, timeout=2)
        resp = client.request("textDocument/completion", {
            "textDocument": {"uri": vars_uri},
            "position": {"line": 6, "character": 4},  # blank line inside greet()
        })
        items = (resp.get("result") or {}).get("items", [])
        labels = {it.get("label") for it in items}
        try:
            assert_true("local 'counter' in completion",  "counter" in labels)
            assert_true("local 'prefix' in completion",  "prefix" in labels)
            assert_true("param 'name' in completion",     "name" in labels)
            assert_true("top-level const 'PI' in completion", "PI" in labels)
            assert_true("top-level var 'topName' in completion",
                         "topName" in labels)
            assert_true("top-level func 'greet' in completion",
                         "greet" in labels)
            print("PASS: completion lists variables, parameters, and top-level names")
        except AssertionError as e:
            failures.append(str(e))

        # ── instance / inherited member completion + definition ─────
        instance_uri = "file:///tmp/lsp_instance_members.lam"
        client.notify("textDocument/didOpen", {
            "textDocument": {
                "uri": instance_uri, "languageId": "lammergeier",
                "version": 1, "text": INSTANCE_DOC,
            },
        })
        client.collect_notifications("textDocument/publishDiagnostics", n=1, timeout=2)
        instance_lines = INSTANCE_DOC.splitlines()
        user_label_line = next(i for i, l in enumerate(instance_lines) if "user.label()" in l)
        dot_col = instance_lines[user_label_line].index("user.") + len("user.")
        resp = client.request("textDocument/completion", {
            "textDocument": {"uri": instance_uri},
            "position": {"line": user_label_line, "character": dot_col},
        })
        labels = {it.get("label") for it in (resp.get("result") or {}).get("items", [])}
        try:
            assert_true("instance completion includes child method", "label" in labels)
            assert_true("instance completion includes inherited field", "owner" in labels)
            assert_true("instance completion includes inherited field tenant", "tenant" in labels)
            print("PASS: completion resolves instance and inherited members")
        except AssertionError as e:
            failures.append(f"instance member completion: {e}")

        owner_line = next(i for i, l in enumerate(instance_lines) if "user.owner" in l)
        owner_col = instance_lines[owner_line].index("owner") + 1
        resp = client.request("textDocument/definition", {
            "textDocument": {"uri": instance_uri},
            "position": {"line": owner_line, "character": owner_col},
        })
        loc = resp.get("result")
        try:
            assert_true("inherited field definition non-null", loc)
            field_line = next(i for i, l in enumerate(instance_lines) if "self.owner: str" in l)
            assert_eq("inherited field definition URI", loc.get("uri"), instance_uri)
            assert_eq("inherited field definition line", loc["range"]["start"]["line"], field_line)
            print("PASS: definition jumps to inherited field declaration")
        except (AssertionError, StopIteration) as e:
            failures.append(f"inherited field definition: {e}")

        base_line = next(i for i, l in enumerate(instance_lines) if "base.label()" in l)
        base_col = instance_lines[base_line].index("label") + 1
        resp = client.request("textDocument/hover", {
            "textDocument": {"uri": instance_uri},
            "position": {"line": base_line, "character": base_col},
        })
        try:
            val = ((resp.get("result") or {}).get("contents") or {}).get("value", "")
            assert_true("base hover resolves parent method", "func label(self) -> str" in val)
            print("PASS: hover resolves default base alias methods")
        except AssertionError as e:
            failures.append(f"base alias hover: {e}")

        ctor_line = next(i for i, l in enumerate(instance_lines) if 'UserAccount("alice")' in l)
        ctor_char = instance_lines[ctor_line].index("UserAccount(") + len("UserAccount(")
        resp = client.request("textDocument/signatureHelp", {
            "textDocument": {"uri": instance_uri},
            "position": {"line": ctor_line, "character": ctor_char},
        })
        try:
            result = resp.get("result") or {}
            signatures = result.get("signatures") or []
            assert_true("constructor signature help result", signatures)
            assert_eq("constructor signature sugar",
                      signatures[0].get("label"), "func init(owner: str)")
            params = signatures[0].get("parameters") or []
            assert_eq("constructor first parameter", params[0].get("label"), "owner: str")
            print("PASS: signatureHelp uses init sugar for constructors")
        except (AssertionError, IndexError) as e:
            failures.append(f"constructor signatureHelp: {e}")

        method_char = instance_lines[user_label_line].index("label(") + len("label(")
        resp = client.request("textDocument/signatureHelp", {
            "textDocument": {"uri": instance_uri},
            "position": {"line": user_label_line, "character": method_char},
        })
        try:
            result = resp.get("result") or {}
            signatures = result.get("signatures") or []
            assert_true("method signature help result", signatures)
            assert_eq("method signature hides self",
                      signatures[0].get("label"), "func label() -> str")
            assert_eq("method signature has no explicit params",
                      signatures[0].get("parameters"), [])
            print("PASS: signatureHelp resolves instance methods and hides self")
        except AssertionError as e:
            failures.append(f"method signatureHelp: {e}")

        # ── inline casts: members after `(expr as T).`, `x = expr as T` ──
        cast_uri = "file:///tmp/lsp_inline_cast.lam"
        client.notify("textDocument/didOpen", {
            "textDocument": {
                "uri": cast_uri, "languageId": "lammergeier",
                "version": 1, "text": CAST_DOC,
            },
        })
        cast_notes = client.collect_notifications("textDocument/publishDiagnostics", n=1, timeout=4)
        cast_lines = CAST_DOC.splitlines()
        try:
            diags = cast_notes[0].get("params", {}).get("diagnostics", []) if cast_notes else []
            any_line = next(i for i, l in enumerate(cast_lines) if 'row["n"] + 1' in l)
            matching = [d for d in diags if "has type `any`" in d.get("message", "")]
            assert_true("any operand diagnostic published", matching)
            assert_eq("any operand diagnostic line", matching[0]["range"]["start"]["line"], any_line)
            assert_true("any operand diagnostic suggests a cast", "as int" in matching[0]["message"])
            print("PASS: diagnostics report operators on `any` values with a cast fix-it")
        except (AssertionError, StopIteration, IndexError) as e:
            failures.append(f"any operand diagnostic: {e}")
        greet_line = next(i for i, l in enumerate(cast_lines) if "as Member).greet()" in l)
        greet_dot = cast_lines[greet_line].index("as Member).") + len("as Member).")
        resp = client.request("textDocument/completion", {
            "textDocument": {"uri": cast_uri},
            "position": {"line": greet_line, "character": greet_dot},
        })
        cast_labels = {it.get("label") for it in (resp.get("result") or {}).get("items", [])}
        resp = client.request("textDocument/hover", {
            "textDocument": {"uri": cast_uri},
            "position": {"line": greet_line, "character": greet_dot + 1},
        })
        cast_hover = ((resp.get("result") or {}).get("contents") or {}).get("value", "")
        found_line = next(i for i, l in enumerate(cast_lines) if "print(found.name)" in l)
        found_dot = cast_lines[found_line].index("found.") + len("found.")
        resp = client.request("textDocument/completion", {
            "textDocument": {"uri": cast_uri},
            "position": {"line": found_line, "character": found_dot},
        })
        found_labels = {it.get("label") for it in (resp.get("result") or {}).get("items", [])}
        try:
            assert_true("completion after `(expr as T).` lists methods", "greet" in cast_labels)
            assert_true("completion after `(expr as T).` lists fields", "name" in cast_labels)
            assert_true("hover after `(expr as T).` shows the method", "func greet(self) -> str" in cast_hover)
            assert_true("completion on `x = expr as T` lists members", "greet" in found_labels)
            print("PASS: completion and hover resolve members of a cast value")
        except AssertionError as e:
            failures.append(f"inline cast members: {e}")

        overload_uri = "file:///tmp/lsp_method_overloads.lam"
        client.notify("textDocument/didOpen", {
            "textDocument": {
                "uri": overload_uri, "languageId": "lammergeier",
                "version": 1, "text": OVERLOADED_METHOD_DOC,
            },
        })
        client.collect_notifications("textDocument/publishDiagnostics", n=1, timeout=2)
        overload_lines = OVERLOADED_METHOD_DOC.splitlines()
        overload_line = next(i for i, text in enumerate(overload_lines) if "Formatter.render" in text)
        overload_char = overload_lines[overload_line].index('"Ada"') + len('"Ada"')
        resp = client.request("textDocument/signatureHelp", {
            "textDocument": {"uri": overload_uri},
            "position": {"line": overload_line, "character": overload_char},
        })
        try:
            signatures = (resp.get("result") or {}).get("signatures") or []
            labels = {signature.get("label") for signature in signatures}
            assert_true("overloaded static method int signature", "static func render(value: int) -> str" in labels)
            assert_true("overloaded static method str signature", "static func render(value: str) -> str" in labels)
            assert_eq("overloaded static method active signature", signatures[(resp.get("result") or {}).get("activeSignature", 0)].get("label"), "static func render(value: str) -> str")
            print("PASS: signatureHelp shows and selects method overloads")
        except AssertionError as e:
            failures.append(f"overloaded method signatureHelp: {e}")

        named_uri = "file:///tmp/lsp_named_bases.lam"
        client.notify("textDocument/didOpen", {
            "textDocument": {
                "uri": named_uri, "languageId": "lammergeier",
                "version": 1, "text": NAMED_BASE_DOC,
            },
        })
        client.collect_notifications("textDocument/publishDiagnostics", n=1, timeout=2)
        named_lines = NAMED_BASE_DOC.splitlines()
        account_line = next(i for i, l in enumerate(named_lines) if "account.label()" in l)
        account_dot = named_lines[account_line].index("account.") + len("account.")
        resp = client.request("textDocument/completion", {
            "textDocument": {"uri": named_uri},
            "position": {"line": account_line, "character": account_dot},
        })
        account_labels = {it.get("label") for it in (resp.get("result") or {}).get("items", [])}
        flags_line = next(i for i, l in enumerate(named_lines) if "flags.status()" in l)
        flags_dot = named_lines[flags_line].index("flags.") + len("flags.")
        resp = client.request("textDocument/completion", {
            "textDocument": {"uri": named_uri},
            "position": {"line": flags_line, "character": flags_dot},
        })
        flags_labels = {it.get("label") for it in (resp.get("result") or {}).get("items", [])}
        try:
            assert_true("named base account completion", "label" in account_labels)
            assert_true("named base flags completion", "status" in flags_labels)
            print("PASS: completion resolves named inheritance aliases")
        except AssertionError as e:
            failures.append(f"named inheritance completion: {e}")

        # ── semantic/syntax fixture expectation awareness ─────
        expected_uri = "file:///tmp/lsp_expected_error_fixture.lam"
        client.notify("textDocument/didOpen", {
            "textDocument": {
                "uri": expected_uri, "languageId": "lammergeier",
                "version": 1, "text": EXPECTED_ERROR_DOC,
            },
        })
        notes = client.collect_notifications("textDocument/publishDiagnostics", n=1, timeout=2)
        try:
            diags = notes[0].get("params", {}).get("diagnostics", []) if notes else []
            diagnostic = next(diag for diag in diags if "undefined name `mystery`" in diag.get("message", ""))
            assert_eq("expected-error fixture severity", diagnostic.get("severity"), 1)
            print("PASS: expected-error fixtures show red diagnostics by default")
        except (AssertionError, StopIteration) as e:
            failures.append(f"expected fixture diagnostics: {e}")

        mismatch_uri = "file:///tmp/lsp_mismatched_expected_error_fixture.lam"
        client.notify("textDocument/didOpen", {
            "textDocument": {
                "uri": mismatch_uri, "languageId": "lammergeier",
                "version": 1, "text": MISMATCHED_EXPECTED_ERROR_DOC,
            },
        })
        notes = client.collect_notifications("textDocument/publishDiagnostics", n=1, timeout=2)
        try:
            diags = notes[0].get("params", {}).get("diagnostics", []) if notes else []
            diagnostic = next(diag for diag in diags if "undefined name `mystery`" in diag.get("message", ""))
            assert_eq("mismatched fixture error severity", diagnostic.get("severity"), 1)
            print("PASS: mismatched fixture directives do not replace source errors by default")
        except (AssertionError, StopIteration) as e:
            failures.append(f"expected fixture mismatch diagnostics: {e}")

        # ── completion after `Greeter.` shows static methods ──
        resp = client.request("textDocument/completion", {
            "textDocument": {"uri": uri},
            # End of line: insert imaginary ``Greeter.`` at top.
            "position": {"line": 0, "character": 0},
        })
        # Re-do with a doc that triggers the dot-completion code path.
        dotted_uri = "file:///tmp/lsp_dot.lam"
        client.notify("textDocument/didOpen", {
            "textDocument": {
                "uri": dotted_uri, "languageId": "lammergeier",
                "version": 1,
                "text": VALID_DOC + "\nGreeter.\n",
            },
        })
        # Drain the diagnostics notification before asking for completion.
        client.collect_notifications("textDocument/publishDiagnostics", n=1, timeout=2)
        last_line = (VALID_DOC + "\nGreeter.\n").splitlines().index("Greeter.")
        resp = client.request("textDocument/completion", {
            "textDocument": {"uri": dotted_uri},
            "position": {"line": last_line, "character": len("Greeter.")},
        })
        items = (resp.get("result") or {}).get("items", [])
        try:
            labels = {it.get("label") for it in items}
            assert_true("static method 'global_' in completion after Greeter.",
                        "global_" in labels)
            print("PASS: dot-completion lists class members")
        except AssertionError as e:
            failures.append(str(e))

        # ── definition jumps to declaration ─────────────────
        for line_idx, line in enumerate(VALID_DOC.splitlines()):
            col = line.find("helper(21)")
            if col >= 0:
                resp = client.request("textDocument/definition", {
                    "textDocument": {"uri": uri},
                    "position": {"line": line_idx, "character": col + 1},
                })
                loc = resp.get("result")
                try:
                    assert_true("definition non-null", loc)
                    assert_eq("definition URI", loc.get("uri"), uri)
                    # Helper is declared on a known line — find it.
                    helper_line = next(i for i, l in enumerate(VALID_DOC.splitlines())
                                       if "func helper(" in l)
                    assert_eq("definition line",
                              loc["range"]["start"]["line"], helper_line)
                    print("PASS: definition jumps to declaration line")
                except (AssertionError, StopIteration) as e:
                    failures.append(f"definition: {e}")
                break

        # ── cross-file resolution against stdlib and user modules ─
        helper_uri = "file:///tmp/helper.lam"
        client.notify("textDocument/didOpen", {
            "textDocument": {
                "uri": helper_uri, "languageId": "lammergeier",
                "version": 1, "text": USER_HELPER_DOC,
            },
        })
        notes = client.collect_notifications("textDocument/publishDiagnostics", n=1, timeout=2)
        try:
            # A library module needs no ``func main()``.
            assert_true("got helper diagnostics notification", notes)
            assert_eq("main-less module has no diagnostics",
                      notes[0].get("params", {}).get("diagnostics", []), [])
            print("PASS: a library module without main publishes no diagnostics")
        except AssertionError as e:
            failures.append(f"main-less module diagnostics: {e}")
        cross_uri = "file:///tmp/lsp_cross.lam"
        client.notify("textDocument/didOpen", {
            "textDocument": {
                "uri": cross_uri, "languageId": "lammergeier",
                "version": 1, "text": CROSS_DOC,
            },
        })
        client.collect_notifications("textDocument/publishDiagnostics", n=1, timeout=2)
        cross_lines = CROSS_DOC.splitlines()

        module_col = cross_lines[0].index("lamenv") + 1
        resp = client.request("textDocument/definition", {
            "textDocument": {"uri": cross_uri},
            "position": {"line": 0, "character": module_col},
        })
        try:
            module_location = resp.get("result") or {}
            assert_true("module definition target", "lib/lamenv.lam" in module_location.get("uri", ""))
            print("PASS: go-to-definition resolves imported module paths")
        except AssertionError as e:
            failures.append(f"module definition: {e}")
        resp = client.request("textDocument/hover", {
            "textDocument": {"uri": cross_uri},
            "position": {"line": 0, "character": module_col},
        })
        try:
            value = ((resp.get("result") or {}).get("contents") or {}).get("value", "")
            assert_true("module hover detail", "module lamenv" in value)
            print("PASS: hover describes imported modules")
        except AssertionError as e:
            failures.append(f"module hover: {e}")

        # Hover on the ``Dotenv`` annotation: should return a markdown
        # block that mentions the originating module.
        dot_line = next(i for i, l in enumerate(cross_lines)
                         if "env: Dotenv" in l)
        dot_col = cross_lines[dot_line].index("Dotenv") + 1
        resp = client.request("textDocument/hover", {
            "textDocument": {"uri": cross_uri},
            "position": {"line": dot_line, "character": dot_col},
        })
        try:
            val = ((resp.get("result") or {}).get("contents") or {}).get("value", "")
            assert_true("hover mentions imported class", "Dotenv" in val)
            assert_true("hover annotates origin module", "lamenv" in val)
            print("PASS: hover resolves imported stdlib class")
        except AssertionError as e:
            failures.append(f"cross-file hover: {e}")

        # Hover on ``double`` (an imported function — not a class).
        imported_func_line = next(i for i, line in enumerate(cross_lines)
                                  if "import double" in line)
        imported_func_col = cross_lines[imported_func_line].index("double") + 1
        resp = client.request("textDocument/hover", {
            "textDocument": {"uri": cross_uri},
            "position": {"line": imported_func_line, "character": imported_func_col},
        })
        try:
            val = ((resp.get("result") or {}).get("contents") or {}).get("value", "")
            assert_true("hover on imported func", "double" in val)
            assert_true("hover origin", "helper" in val)
            print("PASS: hover resolves imported function")
        except AssertionError as e:
            failures.append(f"cross-file hover (func): {e}")

        resp = client.request("textDocument/rename", {
            "textDocument": {"uri": cross_uri},
            "position": {"line": imported_func_line, "character": imported_func_col},
            "newName": "renamedDouble",
        })
        try:
            err = resp.get("error") or {}
            assert_true("imported rename rejected", err)
            assert_true("imported rename clear error",
                        "imported symbol `double`" in err.get("message", ""))
            print("PASS: rename rejects imported symbols clearly")
        except AssertionError as e:
            failures.append(f"imported rename rejection: {e}")

        # Top-level completion should expose every imported alias.
        resp = client.request("textDocument/completion", {
            "textDocument": {"uri": cross_uri},
            "position": {"line": 0, "character": 0},
        })
        items = (resp.get("result") or {}).get("items", [])
        labels = {it.get("label") for it in items}
        try:
            assert_true("Dotenv in top-level completion", "Dotenv" in labels)
            assert_true("Config in top-level completion", "Config" in labels)
            assert_true("double in top-level completion", "double" in labels)
            print("PASS: completion lists imported aliases")
        except AssertionError as e:
            failures.append(f"cross-file completion (top): {e}")

        # ``from lam|`` should suggest module names.
        module_uri = "file:///tmp/lsp_from_module.lam"
        client.notify("textDocument/didOpen", {
            "textDocument": {
                "uri": module_uri, "languageId": "lammergeier",
                "version": 1, "text": "from lam\n",
            },
        })
        client.collect_notifications("textDocument/publishDiagnostics", n=1, timeout=2)
        resp = client.request("textDocument/completion", {
            "textDocument": {"uri": module_uri},
            "position": {"line": 0, "character": len("from lam")},
        })
        items = (resp.get("result") or {}).get("items", [])
        labels = {it.get("label") for it in items}
        try:
            assert_true("lamenv suggested after 'from lam|'", "lamenv" in labels)
            print("PASS: module-name completion suggests stdlib modules")
        except AssertionError as e:
            failures.append(f"module-name completion: {e}")

        submodule_uri = "file:///tmp/lamwebp/codec.lam"
        client.notify("textDocument/didOpen", {
            "textDocument": {
                "uri": submodule_uri, "languageId": "lammergeier",
                "version": 1, "text": SUBMODULE_DOC,
            },
        })
        client.collect_notifications("textDocument/publishDiagnostics", n=1, timeout=2)
        dotted_module_uri = "file:///tmp/lsp_from_submodule.lam"
        client.notify("textDocument/didOpen", {
            "textDocument": {
                "uri": dotted_module_uri, "languageId": "lammergeier",
                "version": 1, "text": "from lamwebp.\n",
            },
        })
        client.collect_notifications("textDocument/publishDiagnostics", n=1, timeout=2)
        resp = client.request("textDocument/completion", {
            "textDocument": {"uri": dotted_module_uri},
            "position": {"line": 0, "character": len("from lamwebp.")},
        })
        labels = {it.get("label") for it in (resp.get("result") or {}).get("items", [])}
        try:
            assert_true("nested module suggested after 'from lamwebp.|'",
                        "lamwebp.codec" in labels)
            print("PASS: module-name completion suggests nested submodules")
        except AssertionError as e:
            failures.append(f"submodule-name completion: {e}")

        dotted_import_uri = "file:///tmp/lsp_from_submodule_import.lam"
        client.notify("textDocument/didOpen", {
            "textDocument": {
                "uri": dotted_import_uri, "languageId": "lammergeier",
                "version": 1, "text": "from lamwebp.codec import \n",
            },
        })
        client.collect_notifications("textDocument/publishDiagnostics", n=1, timeout=2)
        resp = client.request("textDocument/completion", {
            "textDocument": {"uri": dotted_import_uri},
            "position": {"line": 0, "character": len("from lamwebp.codec import ")},
        })
        labels = {it.get("label") for it in (resp.get("result") or {}).get("items", [])}
        try:
            assert_true("decode suggested from nested submodule", "decode" in labels)
            print("PASS: import completion lists nested submodule exports")
        except AssertionError as e:
            failures.append(f"submodule import completion: {e}")

        # Bare completion should suggest importable symbols without
        # automatically editing imports.
        suggest_uri = "file:///tmp/lsp_import_suggest.lam"
        client.notify("textDocument/didOpen", {
            "textDocument": {
                "uri": suggest_uri, "languageId": "lammergeier",
                "version": 1, "text": "func main() {\n    \n}\n",
            },
        })
        client.collect_notifications("textDocument/publishDiagnostics", n=1, timeout=2)
        resp = client.request("textDocument/completion", {
            "textDocument": {"uri": suggest_uri},
            "position": {"line": 1, "character": 4},
        })
        items = (resp.get("result") or {}).get("items", [])
        try:
            dotenv = next(it for it in items if it.get("label") == "Dotenv")
            assert_eq("import suggestion detail",
                      dotenv.get("detail"), "from lamenv import Dotenv")
            assert_true("import suggestion has no text edits",
                        "additionalTextEdits" not in dotenv)
            print("PASS: completion suggests imports without auto-editing them")
        except (AssertionError, StopIteration) as e:
            failures.append(f"import suggestion completion: {e}")

        # ``from lamenv import |`` should suggest the module's exports.
        from_uri = "file:///tmp/lsp_from.lam"
        client.notify("textDocument/didOpen", {
            "textDocument": {
                "uri": from_uri, "languageId": "lammergeier",
                "version": 1, "text": "from lamenv import \n",
            },
        })
        client.collect_notifications("textDocument/publishDiagnostics", n=1, timeout=2)
        resp = client.request("textDocument/completion", {
            "textDocument": {"uri": from_uri},
            "position": {"line": 0, "character": len("from lamenv import ")},
        })
        items = (resp.get("result") or {}).get("items", [])
        labels = {it.get("label") for it in items}
        try:
            assert_true("Dotenv suggested in 'from lamenv import |'",
                         "Dotenv" in labels)
            assert_true("Config suggested in 'from lamenv import |'",
                         "Config" in labels)
            print("PASS: 'from <module> import' suggests module exports")
        except AssertionError as e:
            failures.append(f"cross-file completion (import list): {e}")

        # Dotted-member completion against an imported class.
        dot_uri = "file:///tmp/lsp_dotted.lam"
        client.notify("textDocument/didOpen", {
            "textDocument": {
                "uri": dot_uri, "languageId": "lammergeier",
                "version": 1,
                "text": "from lamenv import Dotenv\n\nDotenv.\n",
            },
        })
        client.collect_notifications("textDocument/publishDiagnostics", n=1, timeout=2)
        resp = client.request("textDocument/completion", {
            "textDocument": {"uri": dot_uri},
            "position": {"line": 2, "character": len("Dotenv.")},
        })
        items = (resp.get("result") or {}).get("items", [])
        labels = {it.get("label") for it in items}
        try:
            assert_true("Dotenv.parse in dot completion", "parse" in labels)
            print("PASS: dot-completion lists imported class methods")
        except AssertionError as e:
            failures.append(f"cross-file dot completion: {e}")

        # Go-to-definition on ``Dotenv`` should jump into lamenv.lam.
        resp = client.request("textDocument/definition", {
            "textDocument": {"uri": cross_uri},
            "position": {"line": dot_line, "character": dot_col},
        })
        loc = resp.get("result")
        try:
            assert_true("definition non-null", loc)
            target = loc.get("uri", "")
            assert_true("definition URI points into lib/lamenv.lam",
                         "lib/lamenv.lam" in target)
            print("PASS: go-to-definition jumps into the lib file")
        except AssertionError as e:
            failures.append(f"cross-file definition: {e}")

        stdlib_field_uri = "file:///tmp/lsp_stdlib_field.lam"
        client.notify("textDocument/didOpen", {
            "textDocument": {
                "uri": stdlib_field_uri, "languageId": "lammergeier",
                "version": 1, "text": STDLIB_FIELD_DOC,
            },
        })
        client.collect_notifications("textDocument/publishDiagnostics", n=1, timeout=2)
        stdlib_field_lines = STDLIB_FIELD_DOC.splitlines()
        field_line = next(i for i, text in enumerate(stdlib_field_lines) if "db.driver" in text)
        field_dot = stdlib_field_lines[field_line].index("db.") + len("db.")
        resp = client.request("textDocument/completion", {
            "textDocument": {"uri": stdlib_field_uri},
            "position": {"line": field_line, "character": field_dot},
        })
        try:
            labels = {item.get("label") for item in (resp.get("result") or {}).get("items", [])}
            assert_true("imported stdlib field completion", "driver" in labels)
            print("PASS: completion includes imported stdlib class fields")
        except AssertionError as e:
            failures.append(f"stdlib field completion: {e}")
        resp = client.request("textDocument/definition", {
            "textDocument": {"uri": stdlib_field_uri},
            "position": {"line": field_line, "character": field_dot + 1},
        })
        try:
            location = resp.get("result") or {}
            assert_true("imported stdlib field definition URI",
                        "lib/lamdb.lam" in location.get("uri", ""))
            print("PASS: go-to-definition resolves imported stdlib class fields")
        except AssertionError as e:
            failures.append(f"stdlib field definition: {e}")

        # ── cross-file user module resolution ───────────────
        user_main_uri = "file:///tmp/user_main.lam"
        resp = client.request("workspace/symbol", {"query": "double"})
        workspace_symbols = resp.get("result") or []
        try:
            symbol_hits = {
                (item.get("name"), item.get("location", {}).get("uri"))
                for item in workspace_symbols
            }
            assert_true("workspace symbols include helper.double",
                        ("double", helper_uri) in symbol_hits)
            print("PASS: workspace/symbol finds open user-module exports")
        except AssertionError as e:
            failures.append(f"workspace symbols: {e}")

        suggest_user_uri = "file:///tmp/lsp_user_import_suggest.lam"
        client.notify("textDocument/didOpen", {
            "textDocument": {
                "uri": suggest_user_uri, "languageId": "lammergeier",
                "version": 1, "text": "func main() {\n    \n}\n",
            },
        })
        client.collect_notifications("textDocument/publishDiagnostics", n=1, timeout=2)
        resp = client.request("textDocument/completion", {
            "textDocument": {"uri": suggest_user_uri},
            "position": {"line": 1, "character": 4},
        })
        try:
            user_items = (resp.get("result") or {}).get("items", [])
            double = next(it for it in user_items if it.get("label") == "double")
            assert_eq("user import suggestion detail",
                      double.get("detail"), "from helper import double")
            assert_true("user import suggestion has no text edits",
                        "additionalTextEdits" not in double)
            print("PASS: completion suggests user-module imports without edits")
        except (AssertionError, StopIteration) as e:
            failures.append(f"user import suggestion completion: {e}")

        client.notify("textDocument/didOpen", {
            "textDocument": {
                "uri": user_main_uri, "languageId": "lammergeier",
                "version": 1, "text": USER_MAIN_DOC,
            },
        })
        client.collect_notifications("textDocument/publishDiagnostics", n=1, timeout=2)
        user_lines = USER_MAIN_DOC.splitlines()
        call_line = next(i for i, l in enumerate(user_lines) if "double(21)" in l)
        call_col = user_lines[call_line].index("double") + 1

        resp = client.request("textDocument/hover", {
            "textDocument": {"uri": user_main_uri},
            "position": {"line": call_line, "character": call_col},
        })
        try:
            val = ((resp.get("result") or {}).get("contents") or {}).get("value", "")
            assert_true("hover on user import shows signature",
                         "func double(x: int) -> int" in val)
            assert_true("hover on user import shows module", "helper" in val)
            print("PASS: hover resolves imported user module function")
        except AssertionError as e:
            failures.append(f"user-module hover: {e}")

        resp = client.request("textDocument/completion", {
            "textDocument": {"uri": user_main_uri},
            "position": {"line": 0, "character": 0},
        })
        labels = {it.get("label") for it in (resp.get("result") or {}).get("items", [])}
        try:
            assert_true("double in imported completion", "double" in labels)
            print("PASS: completion lists imported user module symbols")
        except AssertionError as e:
            failures.append(f"user-module completion: {e}")

        resp = client.request("textDocument/definition", {
            "textDocument": {"uri": user_main_uri},
            "position": {"line": call_line, "character": call_col},
        })
        loc = resp.get("result")
        try:
            assert_true("user definition non-null", loc)
            assert_eq("user definition URI", loc.get("uri"), helper_uri)
            assert_eq("user definition line", loc["range"]["start"]["line"], 0)
            print("PASS: go-to-definition jumps into user module")
        except AssertionError as e:
            failures.append(f"user-module definition: {e}")

        resp = client.request("textDocument/references", {
            "textDocument": {"uri": helper_uri},
            "position": {"line": 0, "character": USER_HELPER_DOC.splitlines()[0].index("double") + 1},
            "context": {"includeDeclaration": True},
        })
        refs = resp.get("result") or []
        try:
            ref_positions = {
                (loc["uri"], loc["range"]["start"]["line"], loc["range"]["start"]["character"])
                for loc in refs
            }
            assert_true("cross-file includes helper definition",
                        (helper_uri, 0, USER_HELPER_DOC.splitlines()[0].index("double")) in ref_positions)
            assert_true("cross-file includes import usage",
                        (user_main_uri, 0, USER_MAIN_DOC.splitlines()[0].index("double")) in ref_positions)
            assert_true("cross-file includes call usage",
                        (user_main_uri, call_line, USER_MAIN_DOC.splitlines()[call_line].index("double")) in ref_positions)
            print("PASS: references finds usage across two open workspace files")
        except AssertionError as e:
            failures.append(f"user-module references: {e}")

        # ── didChange with broken doc → diagnostics ─────────
        client.notify("textDocument/didChange", {
            "textDocument": {"uri": uri, "version": 2},
            "contentChanges": [{"text": INVALID_DOC}],
        })
        notes = client.collect_notifications("textDocument/publishDiagnostics", n=1, timeout=3)
        try:
            assert_true("got publishDiagnostics on change", notes)
            diags = notes[0].get("params", {}).get("diagnostics", [])
            assert_true("at least one diagnostic for syntax error", diags)
            assert_eq("severity is Error",
                      diags[0].get("severity"), 1)
            print("PASS: invalid document produces a parse-error diagnostic")
        except AssertionError as e:
            failures.append(str(e))

    finally:
        client.shutdown()

    quiet_client = LspClient()
    try:
        quiet_client.request("initialize", {
            "processId": os.getpid(),
            "rootUri": f"file://{PROJECT_ROOT}",
            "capabilities": {},
            "initializationOptions": {"suppressExpectedDiagnostics": True},
        })
        quiet_client.notify("initialized")
        quiet_uri = "file:///tmp/lsp_quiet_expected_error_fixture.lam"
        quiet_client.notify("textDocument/didOpen", {
            "textDocument": {
                "uri": quiet_uri, "languageId": "lammergeier",
                "version": 1, "text": EXPECTED_ERROR_DOC,
            },
        })
        notes = quiet_client.collect_notifications("textDocument/publishDiagnostics", n=1, timeout=3)
        diags = notes[0].get("params", {}).get("diagnostics", []) if notes else None
        assert_eq("opt-in expected diagnostic suppression", diags, [])
        print("PASS: expected-error diagnostic suppression remains opt-in")
    except AssertionError as e:
        failures.append(f"opt-in expected fixture suppression: {e}")
    finally:
        quiet_client.shutdown()

    run_log_file_test(failures)
    run_limit_options_test(failures)
    run_robustness_tests(failures)

    print()
    if failures:
        print(f"FAILED: {len(failures)} assertion(s):")
        for f in failures:
            print(f"  - {f}")
        return 1
    print("All LSP tests passed.")
    return 0


if __name__ == "__main__":
    sys.exit(run_tests())
