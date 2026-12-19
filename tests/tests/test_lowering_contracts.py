#!/usr/bin/env python3
"""Static contracts for typed expression lowering.

These tests are intentionally narrow. They do not try to prove every
``exprToGo`` call is wrong or right; instead they guard the known
typed-context entry points so future refactors keep routing values through
``typedValueToGo`` before generated Go sees them.

They scan the transpiler of the native compiler: ``compiler/transpiler.lam``,
``compiler/transpiler_part1..11.lam`` and ``compiler/transpiler_state.lam``
(the Lam port of ``compiler/transpiler.py`` and ``compiler/visitors/*.py``;
a Python ``_snake_case`` method is the Lam ``camelCase`` method, e.g.
``_typed_value_to_go`` -> ``typedValueToGo``). A method is the one
non-stub definition across those files (the stubs of ``TranspilerState``
throw ``NotImplementedError`` and are skipped). Where a contract names
Python-specific syntax, the needle is the equivalent Lam text (noted at
each one).
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
COMPILER = ROOT / "compiler"


def _port_files() -> list[Path]:
    parts = sorted(
        COMPILER.glob("transpiler_part*.lam"),
        key=lambda p: int(re.sub(r"\D", "", p.stem) or 0),
    )
    files = [COMPILER / "transpiler.lam", *parts, COMPILER / "transpiler_state.lam"]
    missing = [str(f) for f in files if not f.is_file()]
    assert not missing, f"transpiler port files missing: {missing}"
    return files


def _method_bodies(path: Path, name: str) -> list[str]:
    """Every definition of ``name`` in ``path``: the ``func`` line through its
    closing brace, the first later line holding only ``}`` at the ``func``
    line's indentation (the formatter's layout)."""
    lines = path.read_text(encoding="utf-8").splitlines()
    head = re.compile(rf"^(\s*)(?:(?:static|private|async)\s+)*func\s+{re.escape(name)}\s*\(")
    bodies: list[str] = []
    for i, line in enumerate(lines):
        m = head.match(line)
        if not m:
            continue
        close = m.group(1) + "}"
        for j in range(i + 1, len(lines)):
            if lines[j] == close:
                bodies.append("\n".join(lines[i:j + 1]))
                break
        else:
            raise AssertionError(f"{path.name}:{i + 1}: end of `{name}` not found")
    return bodies


def _is_stub(body: str) -> bool:
    inner = body.splitlines()[1:-1]
    return len(inner) == 1 and "throw NotImplementedError(" in inner[0]


def _function_source(name: str) -> tuple[str, str]:
    """(file name, source) of the one implementation of method ``name``."""
    found: list[tuple[str, str]] = []
    for path in _port_files():
        for body in _method_bodies(path, name):
            if not _is_stub(body):
                found.append((path.name, body))
    assert found, f"{name} not found (implemented) in the transpiler port"
    assert len(found) == 1, (
        f"{name} is implemented more than once: {[f for f, _ in found]}"
    )
    return found[0]


def _assert_contains(func: str, needles: list[str]) -> None:
    path, source = _function_source(func)
    missing = [needle for needle in needles if needle not in source]
    assert not missing, f"{path}:{func} missing {missing}"


def test_typed_value_to_go_is_the_context_boundary() -> None:
    _assert_contains(
        "typedValueToGo",
        [
            "typedListLiteralToGo",
            "typedDictLiteralToGo",
            "typedSetLiteralToGo",
            # Python: `self._scoped(_expected_expr_go_type=go_type, ...)`;
            # Lam: `enterScoped(ScopedState().withExpectedExprGoType(goType)...)`.
            "withExpectedExprGoType(goType)",
            # Python: `_propagate_cast_hint=go_type` in the same `_scoped`.
            "withPropagateCastHint(goType)",
        ],
    )
    print("PASS: typed value lowering remains the contextual boundary")


def test_call_arguments_are_lowered_with_parameter_types() -> None:
    _assert_contains(
        "collectCallArgsForFunc",
        ["transpileArgvalueWithType", "paramGoTypeAt"],
    )
    # Python's `_apply_call_kwargs` lowers a default inline with
    # `self._typed_value_to_go(entry, target_type)`; the Lam port moves that
    # lowering into the helper `p8LowerDefault` (the default is a
    # `FuncDefault`, its node `entry.node`): `applyCallKwargs` must go
    # through it, and it through `typedValueToGo` with the parameter type.
    _assert_contains(
        "applyCallKwargs",
        ["self.p8LowerDefault(funcKey, i, "],
    )
    _assert_contains(
        "p8LowerDefault",
        ["typedValueToGo(entry.node, targetType)", "paramGoTypeAt("],
    )
    _assert_contains(
        "transpileArgvalueWithType",
        # Python: `_typed_value_to_go(inner, go_type)` and the f-string
        # `f"[]{go_type}"`; Lam: `typedValueToGo(inner, goType)` and the
        # concatenation `"[]" + goType`.
        ["typedValueToGo(inner, goType)", '"[]" + goType'],
    )
    _assert_contains(
        "plannedCallArgs",
        ["collectCallArgsForFunc"],
    )
    print("PASS: call-site lowering keeps parameter type context")


def test_statement_typed_contexts_use_typed_lowering() -> None:
    for func in ["visitAnnassign", "visitConstStmt", "visitAssign", "visitReturnStmt"]:
        _assert_contains(
            func,
            ["typedValueToGo"],
        )
    print("PASS: statement typed contexts use typed expression lowering")


def main() -> int:
    tests = [
        test_typed_value_to_go_is_the_context_boundary,
        test_call_arguments_are_lowered_with_parameter_types,
        test_statement_typed_contexts_use_typed_lowering,
    ]
    for test in tests:
        test()
    print(f"\nlowering contracts: {len(tests)} passed, 0 failed, {len(tests)} total")
    return 0


if __name__ == "__main__":
    sys.exit(main())
