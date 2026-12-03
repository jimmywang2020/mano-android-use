"""Purity ratchet for the og/ core and TaskSpec examples.

The og/ core must not carry App-specific literals. Known violations are recorded
as per-file counts in BASELINE. The ratchet works in both directions:

- A count above its baseline fails: new App literals are not allowed.
- A count below its baseline also fails: lower the baseline so it can't creep back.

When a refactor step removes literals, lower the matching BASELINE entry in the
same commit. The end state of the M1 split is an empty BASELINE.

Checks:
- cjk:      string literals (incl. docstrings) containing CJK characters
- package:  string literals shaped like an Android package name (com.x.y)
- pixel:    module-level integer constants >= 10 (pixel windows, dedupe distances)
- inline_px: integer literals >= 10 inside comparisons, e.g. `-40 <= row.cy - n.cy`
             (len() comparisons are excluded: they are text-length rules, not geometry)

Fractions (e.g. 0.04 of screen height) are allowed: they are resolution-relative.
"""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
OG_DIR = ROOT / "src" / "mano_android_use" / "og"
TASKSPEC_DOC = ROOT / "docs" / "og" / "taskspec.md"

CJK = re.compile(r"[\u4e00-\u9fff]")
PACKAGE = re.compile(r"\b(?:com|tv|cn|ctrip)\.[a-z0-9_]+(?:\.[a-z0-9_]+)+")
PIXEL_MIN = 10

# Platform constants, not App layout. Named here so the exemption is visible and reviewed.
#   MDPI_BASE (160): Android's definition of dp (1 dp == 1 px at 160 dpi). Same on every device.
PLATFORM_INT_CONSTANTS = frozenset({"MDPI_BASE"})

# Per-file counts of known violations. Only lower these; never raise them.
# Keys are paths relative to src/mano_android_use/og/.
# 2c: project.py and pick.py read the profile; no App literals remain in og/.
# Any new entry here is a regression, not a baseline to extend.
BASELINE: dict[str, dict[str, int]] = {}


def _string_literals(tree: ast.AST) -> list[str]:
    out: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            out.append(node.value)
    return out


def _is_int_literal(node: ast.AST) -> bool:
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        node = node.operand  # `-40` is UnaryOp(USub, Constant(40))
    return (
        isinstance(node, ast.Constant)
        and isinstance(node.value, int)
        and not isinstance(node.value, bool)
        and abs(node.value) >= PIXEL_MIN
    )


def _is_len_call(node: ast.AST) -> bool:
    return isinstance(node, ast.Call) and getattr(node.func, "id", None) == "len"


def _inline_pixel_compares(tree: ast.AST) -> int:
    count = 0
    for node in ast.walk(tree):
        if not isinstance(node, ast.Compare):
            continue
        sides = [node.left, *node.comparators]
        if any(_is_len_call(s) for s in sides):
            continue
        if any(_is_int_literal(s) for s in sides):
            count += 1
    return count


def _module_int_constants(tree: ast.Module) -> list[int]:
    out: list[int] = []
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            value = node.value
            target = node.targets[0]
            if isinstance(target, ast.Name) and target.id in PLATFORM_INT_CONSTANTS:
                continue
            if isinstance(value, ast.Constant) and isinstance(value.value, int) and not isinstance(value.value, bool):
                if abs(value.value) >= PIXEL_MIN:
                    out.append(value.value)
    return out


def scan_og() -> dict[str, dict[str, int]]:
    found: dict[str, dict[str, int]] = {}
    for path in sorted(OG_DIR.glob("*.py")):
        rel = path.relative_to(OG_DIR).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        strings = _string_literals(tree)
        counts = {
            "cjk": sum(1 for s in strings if CJK.search(s)),
            "package": sum(1 for s in strings if PACKAGE.search(s)),
            "pixel": len(_module_int_constants(tree)),
            "inline_px": _inline_pixel_compares(tree),
        }
        found[rel] = {k: v for k, v in counts.items() if v}
    return found


# TaskSpec keys whose values are semantic keys or enums, never user-facing text.
SEMANTIC_KEYS = {"forbid", "forbid_states", "keys", "slot", "kind", "target", "evidence", "when", "mode", "schema", "archetype"}


def _walk_json(node, path=()):
    if isinstance(node, dict):
        for k, v in node.items():
            yield from _walk_json(v, path + (k,))
    elif isinstance(node, list):
        for item in node:
            yield from _walk_json(item, path)
    else:
        yield path, node


def taskspec_violations() -> list[str]:
    """Semantic fields in TaskSpec examples must not carry CJK or package names."""
    text = TASKSPEC_DOC.read_text(encoding="utf-8")
    blocks = re.findall(r"```json\n(.*?)```", text, flags=re.S)
    problems: list[str] = []
    for idx, block in enumerate(blocks):
        try:
            spec = json.loads(block)
        except json.JSONDecodeError:
            continue  # partial fragments (e.g. predicate lists) are not full specs
        for path, value in _walk_json(spec):
            if not isinstance(value, str):
                continue
            in_semantic = any(p in SEMANTIC_KEYS for p in path)
            if in_semantic and CJK.search(value):
                problems.append(f"block {idx}: CJK in semantic field {'.'.join(map(str, path))}={value!r}")
            if PACKAGE.search(value) and path[-2:] != ("app", "package"):
                problems.append(f"block {idx}: package name outside app.package at {'.'.join(map(str, path))}")
    return problems


def test_og_core_does_not_grow_app_literals():
    found = scan_og()
    over: list[str] = []
    for rel, counts in found.items():
        allowed = BASELINE.get(rel, {})
        for kind, n in counts.items():
            if n > allowed.get(kind, 0):
                over.append(f"{rel}: {kind} {n} > baseline {allowed.get(kind, 0)}")
    assert not over, "new App-specific literals in og/ core:\n  " + "\n  ".join(over)


def test_og_baseline_is_tight():
    """Stale baseline entries must be lowered, so the ratchet keeps moving down."""
    found = scan_og()
    loose: list[str] = []
    for rel, allowed in BASELINE.items():
        for kind, n in allowed.items():
            actual = found.get(rel, {}).get(kind, 0)
            if actual < n:
                loose.append(f"{rel}: {kind} baseline {n} but actual {actual}; lower BASELINE")
    assert not loose, "baseline is looser than reality:\n  " + "\n  ".join(loose)


def test_taskspec_examples_have_no_ui_literals():
    problems = taskspec_violations()
    assert not problems, "TaskSpec examples leak UI or package literals:\n  " + "\n  ".join(problems)


@pytest.mark.parametrize("kind", ["cjk", "package", "pixel", "inline_px"])
def test_scanner_detects_each_kind(kind):
    """Guard the guard: each detector must fire on a known-bad sample, and skip the exempt one."""
    samples = {
        "cjk": 'X = "立即支付"',
        "package": 'PKG = "com.sankuai.meituan"',
        "pixel": "ROW_WINDOW = 260",
        "inline_px": "ok = -40 <= a.cy - b.cy",
    }
    tree = ast.parse(samples[kind])
    if kind == "cjk":
        assert any(CJK.search(s) for s in _string_literals(tree))
    elif kind == "package":
        assert any(PACKAGE.search(s) for s in _string_literals(tree))
    elif kind == "pixel":
        assert _module_int_constants(tree) == [260]
    else:
        assert _inline_pixel_compares(tree) == 1


def test_scanner_exempts_len_comparisons_and_small_ints():
    tree = ast.parse("ok = len(text) > 24 or n < 2 or x == 1")
    assert _inline_pixel_compares(tree) == 0
