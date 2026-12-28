"""Phase AP6: thread_id, stage, new_thread, and thread summaries."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from mano_android_use import cli, mcp_server, run_loop, verify_cart
from mano_android_use.resume_from_trace import resume_from_trace
from mano_android_use.run_loop import merge_task_state
from mano_android_use.session import DeviceSession
from mano_android_use.tracing import read_trace_records, summarize_thread, thread_id_of, trace_dir_for


@pytest.fixture
def session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> DeviceSession:
    monkeypatch.setenv("MAU_TRACE", "full")
    monkeypatch.delenv("MAU_RUNS_DIR", raising=False)
    root = tmp_path / "traces"
    d = trace_dir_for(root, "t-seed", "seed")
    d.mkdir(parents=True)
    s = DeviceSession(serial="ABC", trace_dir=d, adb=object(), trace_id="seed", traces_root=root, thread_id="t-seed")
    monkeypatch.setattr(s, "_refresh_fingerprint", lambda: None)
    monkeypatch.setattr(s, "ensure_awake", lambda auto_wake=True: {"awake": True})
    monkeypatch.setattr(run_loop, "Grounder", lambda model=None: type("G", (), {"model": "fake"})())

    def no_frame(**kw):
        raise RuntimeError("no frame")

    monkeypatch.setattr(s, "observe", no_frame)
    monkeypatch.setattr(mcp_server, "_SESSION", s)
    monkeypatch.setattr(verify_cart, "verify_cart", lambda s, **kw: {"ok": True, "status": "VERIFIED"})
    return s


def _root(d: Path) -> dict:
    return next(r for r in read_trace_records(d) if r["kind"] == "run" and r["parent_run_id"] is None)


def test_thread_selection_and_ids(session: DeviceSession):
    out = json.loads(mcp_server.android_run(goal="go", thread_id="luckin-1", stage="A"))
    first = session.trace_dir
    assert first.parent == session.traces_root / "luckin-1"
    assert not (session.traces_root / "t-seed").exists()
    assert _root(first)["metadata"]["stage"] == "A"
    assert "thread_id" not in _root(first)["inputs"]

    ids = {"thread_id": "luckin-1", "trace_id": first.name}
    assert out["thread_id"] == "luckin-1"
    for blob in (out["task_patch"], out["resume"], out["continue_hint"], out["task_patch"]["resume"]):
        assert {k: blob[k] for k in ids} == ids
    assert merge_task_state({}, out["task_patch"])["thread_id"] == "luckin-1"

    mcp_server.verify_cart(sku_keys="x")
    assert session.trace_dir.parent == first.parent

    out = json.loads(mcp_server.android_run(goal="next", new_thread=True))
    assert out["thread_id"] not in {"luckin-1", "t-seed"}
    assert session.trace_dir.parent.name == out["thread_id"]

    mcp_server.verify_cart(sku_keys="x", thread_id="luckin-1", new_thread=True)
    assert session.trace_dir.parent == first.parent


def test_bad_thread_id_is_rejected(session: DeviceSession):
    before = session.trace_dir
    res = asyncio.run(mcp_server.mcp.call_tool("android_run", {"goal": "go", "thread_id": "../evil"}))
    assert json.loads(res.content[0].text)["code"] == "BAD_THREAD_ID"
    assert session.trace_dir == before and session.thread_id == "t-seed"


def test_plan_and_resume_carry_thread(session: DeviceSession):
    plan = json.dumps({"id": "p", "stages": [{"id": "A", "goal": "one"}]})
    out = json.loads(mcp_server.android_run_plan(plan_json=plan, thread_id="plan-1"))
    assert out["task_patch"]["thread_id"] == out["resume"]["thread_id"] == "plan-1"
    trace_id = out["trace_id"]

    session.thread_id = "t-other"
    resumed = json.loads(mcp_server.resume_from_trace(trace_id=trace_id))
    assert resumed["thread_id"] == resumed["resume"]["thread_id"] == "plan-1"
    assert resumed["resume"]["trace_id"] == trace_id
    assert resumed["mcp_hint"]["thread_id"] == "plan-1"
    assert session.thread_id == "plan-1"


def test_legacy_dirs_have_no_thread(tmp_path: Path):
    legacy = tmp_path / "runs" / "old"
    legacy.mkdir(parents=True)
    (legacy / "journal.jsonl").write_text(json.dumps({"run_id": "old", "event": "begin_run"}) + "\n")
    out = resume_from_trace("old", traces_root=tmp_path / "traces", legacy_root=tmp_path / "runs")
    assert out["ok"] and "thread_id" not in out
    assert thread_id_of(legacy) == ""


def test_thread_summary(session: DeviceSession, capsys):
    mcp_server.android_run(goal="go", thread_id="sum", stage="A")
    a = session.trace_dir
    mcp_server.verify_cart(sku_keys="x")
    b = session.trace_dir
    root_a = _root(a)

    rows = read_trace_records(b)
    for r in rows:
        r["start_ms"] = root_a["end_ms"] + 1500
        r["end_ms"] = r["start_ms"] + 200
        r["duration_ms"] = 200
    rows.insert(0, {**rows[-1], "run_id": "r-0002", "parent_run_id": "r-0001", "name": "grounder_call",
                    "run_type": "llm", "usage": {"input_tokens": 100, "output_tokens": 7}})
    (b / "trace.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))

    summary = summarize_thread(a.parent)
    assert [t["name"] for t in summary["traces"]] == ["android_run", "verify_cart"]
    assert summary["traces"][0]["stage"] == "A" and summary["traces"][1]["gap_ms"] == 1500
    totals = summary["totals"]
    assert totals["gap_ms"] == 1500 and totals["input_tokens"] == 100 and totals["output_tokens"] == 7
    assert totals["duration_ms"] == root_a["duration_ms"] + 200

    assert cli.main(["--traces", str(session.traces_root), "trace", "--thread", "sum", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["totals"]["traces"] == 2


def test_cli_thread_flags(session: DeviceSession, monkeypatch: pytest.MonkeyPatch, capsys):
    monkeypatch.setattr(DeviceSession, "open", classmethod(lambda cls, *a, **kw: session))
    root = str(session.traces_root)
    cli.main(["--traces", root, "run", "go", "--thread-id", "cli-1", "--stage", "B"])
    out = json.loads(capsys.readouterr().out)
    assert out["task_patch"]["thread_id"] == "cli-1"
    rec = _root(session.trace_dir)
    assert rec["metadata"]["stage"] == "B" and "new_thread" not in rec["inputs"]

    cli.main(["--traces", root, "run", "go", "--new-thread"])
    assert json.loads(capsys.readouterr().out)["thread_id"] != "cli-1"

    assert cli.main(["--traces", root, "run", "go", "--thread-id", "a/b"]) == 1
    assert json.loads(capsys.readouterr().out)["code"] == "BAD_THREAD_ID"


def test_ids_present_when_tracing_off(session: DeviceSession, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("MAU_TRACE", "off")
    out = json.loads(mcp_server.android_run(goal="go", thread_id="quiet"))
    assert out["resume"]["thread_id"] == "quiet"
    assert thread_id_of(session.trace_dir, session.traces_root) == "quiet"
