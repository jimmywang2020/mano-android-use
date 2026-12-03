"""2g: project_replay resolves goals from task_spec.json first, then docs/og/baseline/goals.json."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

from mano_android_use.og.ledger import SkuBind

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("project_replay", ROOT / "scripts" / "project_replay.py")
pr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pr)


def _task_spec(brand: str = "瑞幸", s1: dict | None = None, s2: dict | None = None) -> dict:
    return {
        "schema": "taskspec.v0",
        "scope": {"kind": "brand", "value": brand, "aliases": [], "hard": True},
        "predicates": [
            {"id": "p_sku1", "kind": "item_exists", "slot": "sku1", "attrs": s1 or {"drink_family": "美式", "ice": True}},
            {"id": "p_sku2", "kind": "item_exists", "slot": "sku2", "attrs": s2 or {"drink_family": "拿铁", "ice": True}},
            {"id": "p_distinct", "kind": "distinct_witnesses", "refs": ["p_sku1", "p_sku2"]},
        ],
    }


def test_manifest_prefix_order_matches_legacy_goal_for_session():
    m = pr.load_goal_manifest()
    # 库迪 is the only non-瑞幸 brand and must win for 20261202_S01 despite later rules.
    b, s1, s2, src = pr.resolve_goal("20261202_S01(0800-0900)", [], m)
    assert (b, s1, s2) == ("库迪", {"drink_family": "美式", "ice": True}, {"drink_family": "拿铁", "ice": True})
    assert src == "goals.json:20261202_S01"
    # 20261201_S06 uses the no-ice variant.
    b, s1, s2, src = pr.resolve_goal("20261201_S06(1200-1230)", [], m)
    assert (b, s1, s2) == ("瑞幸", {"drink_family": "美式"}, {"drink_family": "拿铁"})
    assert src == "goals.json:20261201_S06"


def test_unknown_and_explicit_sessions_use_default():
    m = pr.load_goal_manifest()
    for name in ("explicit", "20261130_S01(1000-1010)"):
        b, s1, s2, src = pr.resolve_goal(name, [], m)
        assert (b, s1, s2) == ("瑞幸", {"drink_family": "美式", "ice": True}, {"drink_family": "拿铁", "ice": True})
        assert src == "goals.json:default"


def test_task_spec_in_run_takes_precedence_over_manifest(tmp_path):
    run = tmp_path / "20261202-010000-aaaaaa"
    run.mkdir()
    (run / "task_spec.json").write_text(json.dumps(_task_spec("库迪")), encoding="utf-8")
    # Session name would match the manifest's 瑞幸 default; task_spec must win.
    b, s1, s2, src = pr.resolve_goal("20261201_S99", [str(run)], pr.load_goal_manifest())
    assert b == "库迪"
    assert src == "task_spec:20261202-010000-aaaaaa"


def test_task_spec_found_in_any_run_of_session(tmp_path):
    r1 = tmp_path / "r1"
    r2 = tmp_path / "r2"
    r1.mkdir()
    r2.mkdir()
    (r2 / "task_spec.json").write_text(json.dumps(_task_spec()), encoding="utf-8")
    _, _, _, src = pr.resolve_goal("x", [str(r1), str(r2)], pr.load_goal_manifest())
    assert src == "task_spec:r2"


def test_bad_task_spec_is_rejected(tmp_path):
    bad_schema = dict(_task_spec(), schema="taskspec.v9")
    p = tmp_path / "task_spec.json"
    p.write_text(json.dumps(bad_schema), encoding="utf-8")
    with pytest.raises(ValueError, match="schema"):
        pr.goal_from_task_spec(str(p))

    missing = _task_spec()
    missing["predicates"] = [q for q in missing["predicates"] if q.get("slot") != "sku2"]
    p.write_text(json.dumps(missing), encoding="utf-8")
    with pytest.raises(ValueError, match="sku1 and sku2"):
        pr.goal_from_task_spec(str(p))


def test_manifest_predicates_are_valid_sku_binds():
    """Every sku predicate in goals.json must pass the ledger's own class-key validation."""
    m = pr.load_goal_manifest()
    entries = list(m["sessions"]) + [m["default"]]
    for e in entries:
        for slot in ("sku1", "sku2"):
            SkuBind(slot, dict(e[slot]), "nl_explicit", "hard")  # raises on unknown keys


def test_density_for_run_prefers_journal_then_assumed(tmp_path):
    """2h: a run with a device_fingerprint event supplies its own density; others are labelled assumed."""
    recorded = tmp_path / "recorded"
    recorded.mkdir()
    (recorded / "journal.jsonl").write_text(
        '{"event": "begin_run"}\n{"event": "device_fingerprint", "density": 440, "size": [1080, 2412]}\n',
        encoding="utf-8",
    )
    assert pr.density_for_run(str(recorded)) == (440.0, "journal")

    legacy = tmp_path / "legacy"
    legacy.mkdir()
    (legacy / "journal.jsonl").write_text('{"event": "begin_run"}\n', encoding="utf-8")
    assert pr.density_for_run(str(legacy)) == (480.0, "assumed")
