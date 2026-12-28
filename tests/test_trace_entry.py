"""Phase AP3: one trace per MCP tool or CLI command."""

from __future__ import annotations

import asyncio
import inspect
import json
import os
from pathlib import Path

import pytest

from mano_android_use import cli, mcp_server, run_plan, verify_cart
from mano_android_use.run_loop import TERMINAL_OK
from mano_android_use.session import DeviceSession
from mano_android_use.trace_entry import ROOT_RUN_TYPES, TRACE_PARAMS, trace_call
from mano_android_use.trace_report import resolve_trace_target
from mano_android_use.tracing import current_tracer, list_trace_dirs, read_trace_records, trace_dir_for

SLOTS = str(Path(__file__).resolve().parents[1] / "docs/examples/slots/meituan-luckin-dual-drink.slots.json")


@pytest.fixture
def session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> DeviceSession:
    monkeypatch.setenv("MAU_TRACE", "full")
    monkeypatch.setenv("MCP_REV", "test-rev")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "sk-secret")
    root = tmp_path / "traces"
    d = trace_dir_for(root, "t-test", "seed")
    d.mkdir(parents=True)
    s = DeviceSession(serial="ABC", trace_dir=d, adb=object(), trace_id="seed", traces_root=root, thread_id="t-test")
    s.fp_calls = 0

    def _fp() -> None:
        s.fp_calls += 1

    monkeypatch.setattr(s, "_refresh_fingerprint", _fp)
    monkeypatch.setattr(s, "ensure_awake", lambda auto_wake=True: {"awake": False})
    monkeypatch.setattr(mcp_server, "_SESSION", s)
    return s


def _root(d: Path) -> dict:
    roots = [r for r in read_trace_records(d) if r["kind"] == "run" and r["parent_run_id"] is None]
    assert len(roots) == 1
    return roots[0]


def test_each_call_gets_its_own_trace(session: DeviceSession, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(verify_cart, "verify_cart", lambda s, **kw: {"ok": True, "status": "VERIFIED"})

    out = json.loads(mcp_server.android_run(goal="open settings", tree_hints="设置", success_labels_any="关于"))
    run_dir = session.trace_dir
    assert out["trace_id"] == run_dir.name == "seed"
    assert session.fp_calls == 1

    mcp_server.verify_cart(sku_keys="拿铁")
    cart_dir = session.trace_dir
    assert cart_dir != run_dir and cart_dir.parent == run_dir.parent
    assert session.fp_calls == 1
    assert current_tracer() is None

    run = _root(run_dir)
    assert run["name"] == "android_run" and run["run_type"] == "chain"
    assert run["status"] == "ok" and run["outputs"]["status"] == "NEED_HUMAN"
    assert run["outputs"]["reason"] == out["reason"] and run["outputs"]["steps"] == 0
    inputs = run["inputs"]
    for key in ("goal", "tree_hints", "success_check", "max_steps", "wall_budget_ms", "package",
                "cold_start", "slot_id", "slots_path", "context_forbid_labels", "context_expect_any",
                "force_stage"):
        assert key in inputs
    assert inputs["tree_hints"] == ["设置"] and inputs["wall_budget_ms"] == 90_000
    assert "success_labels_any" not in inputs
    meta = run["metadata"]
    assert meta["entry"] == "mcp" and meta["mcp_rev"] == "test-rev" and meta["mau_version"]
    assert meta["device"] == {"serial": "ABC"} and meta["config"]["MAU_TRACE"] == "full"
    assert "sk-secret" not in (run_dir / "trace.jsonl").read_text()

    cart = _root(cart_dir)
    assert cart["name"] == "verify_cart" and cart["outputs"]["status"] == "VERIFIED"

    os.utime(run_dir, (1, 1))
    assert resolve_trace_target(None, traces_root=session.traces_root) == run_dir


def test_slot_run_records_effective_inputs(session: DeviceSession):
    progress = json.dumps({"completed_slots": ["A_enter_store"], "verified_slots": ["A_enter_store"],
                           "world": {"cart_count": 0}, "noise": "x" * 500})
    mcp_server.android_run(goal="paraphrase", slot_id="A1_open_search", progress_json=progress)
    run = _root(session.trace_dir)
    assert run["inputs"]["goal"] != "paraphrase"
    assert run["inputs"]["slots_path"].endswith("meituan-luckin-dual-drink.slots.json")
    assert run["metadata"]["stage"] == "A1_open_search"
    assert "progress_json" not in run["inputs"]
    assert run["inputs"]["progress"]["active_slot"] == "A1_open_search"
    assert "noise" not in run["inputs"]["progress"]


def test_l0_gate_survives_new_trace(session: DeviceSession):
    session.arm_orchestration_gate_after_stuck(quota=0)
    before = session.trace_dir
    out = json.loads(mcp_server.tap(1, 2))
    assert out["code"] == "L0_BLOCKED_AFTER_STUCK"
    assert session._orch_gate_armed and session.trace_dir != before
    run = _root(session.trace_dir)
    assert run["run_type"] == "tool" and run["status"] == "skipped"
    assert run["outputs"]["code"] == "L0_BLOCKED_AFTER_STUCK"

    mcp_server.android_run(goal="again")
    assert not session._orch_gate_armed


def test_error_and_exception_close_trace(session: DeviceSession, monkeypatch: pytest.MonkeyPatch):
    mcp_server.android_run()
    assert _root(session.trace_dir)["status"] == "error"

    def boom(*a, **kw):
        raise RuntimeError("adb gone")

    monkeypatch.setattr(session, "observe", boom)
    with pytest.raises(RuntimeError):
        mcp_server.observe()
    run = _root(session.trace_dir)
    assert run["status"] == "error" and run["error"]["source"] == "device"
    assert current_tracer() is None and not session._trace_open


def test_plan_stages_share_one_trace(session: DeviceSession, monkeypatch: pytest.MonkeyPatch):
    real = run_plan.android_run

    def ok_run(*a, **kw):
        result = real(*a, **kw)
        result.status = TERMINAL_OK
        return result

    monkeypatch.setattr(run_plan, "android_run", ok_run)
    plan = json.dumps({"id": "p", "stages": [{"id": "A", "goal": "one"}, {"id": "B", "goal": "two"}]})
    out = json.loads(mcp_server.android_run_plan(plan_json=plan))
    assert out["trace_id"] == session.trace_id
    records = read_trace_records(session.trace_dir)
    root = _root(session.trace_dir)
    stages = [r for r in records if r.get("name") == "stage"]
    assert [s["metadata"]["stage"] for s in stages] == ["A", "B"]
    assert all(s["parent_run_id"] == root["run_id"] for s in stages)
    assert stages[1]["inputs"]["goal"] == "two" and stages[1]["outputs"]["status"] == TERMINAL_OK
    assert "plan_json" not in root["inputs"]


def test_off_mode_writes_no_trace(session: DeviceSession, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("MAU_TRACE", "off")
    out = json.loads(mcp_server.android_run(goal="x"))
    assert out["trace_id"] == session.trace_id
    assert not (session.trace_dir / "trace.jsonl").exists()
    assert not (session.trace_dir / "journal.jsonl").exists()


def test_nested_call_reuses_open_trace(session: DeviceSession):
    with trace_call(session, "commit_slot", {}, entry="mcp"):
        d = session.trace_dir
        with trace_call(session, "verify_cart", {}, entry="mcp") as inner:
            assert inner is None and session.trace_dir == d
    assert _root(d)["name"] == "commit_slot"


def test_mcp_signatures_preserved(session: DeviceSession, monkeypatch: pytest.MonkeyPatch):
    tools = {t.name: t for t in asyncio.run(mcp_server.mcp.list_tools())}
    for name in ROOT_RUN_TYPES:
        fn = getattr(mcp_server, name)
        original = inspect.signature(fn.__wrapped__)
        schema = getattr(tools[name], "input_schema", None) or getattr(tools[name], "inputSchema")
        assert list(schema.get("properties", {})) == [*original.parameters, *TRACE_PARAMS]
        required = [p.name for p in original.parameters.values() if p.default is p.empty]
        assert schema.get("required", []) == required
        assert tools[name].description.strip() == fn.__wrapped__.__doc__.strip()
    for name in ("doctor", "ready", "journal_tail", "slot_peek", "resume_from_trace",
                 "og_inspect", "og_run", "debug_act"):
        assert not hasattr(getattr(mcp_server, name), "__wrapped__")

    monkeypatch.setattr(session, "observe", lambda detail, max_nodes: {"package": "pkg", "summary": "s"})
    asyncio.run(mcp_server.mcp.call_tool("observe", {"detail": "both"}))
    run = _root(session.trace_dir)
    assert run["inputs"] == {"detail": "both", "max_nodes": 80}


def test_commit_slot_without_session_stays_deviceless(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(mcp_server, "_SESSION", None)
    monkeypatch.setattr(mcp_server, "_session", lambda: pytest.fail("opened a session"))
    out = json.loads(mcp_server.commit_slot(slot_id="A_enter_store", slots_path=SLOTS, skip_verify=True))
    assert out["status"] == "COMMITTED"


def test_cli_run_and_doctor(session: DeviceSession, monkeypatch: pytest.MonkeyPatch, capsys):
    monkeypatch.setattr(DeviceSession, "open", classmethod(lambda cls, *a, **kw: session))
    monkeypatch.setattr(session, "doctor", lambda: {"ok": True})
    root = str(session.traces_root)

    assert cli.main(["--traces", root, "doctor"]) == 0
    assert list_trace_dirs(root) == []

    cli.main(["--traces", root, "run", "open settings"])
    capsys.readouterr()
    run = _root(session.trace_dir)
    assert run["name"] == "android_run" and run["metadata"]["entry"] == "cli"
    assert run["inputs"]["goal"] == "open settings" and "cmd" not in run["inputs"]
    assert run["outputs"]["status"] == "NEED_HUMAN"
