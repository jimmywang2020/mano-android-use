"""Phase AP7: cost_report and mau trace views from trace.jsonl."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import pytest

from mano_android_use import cli, mcp_server, run_loop
from mano_android_use.grounder import Grounder
from mano_android_use.session import DeviceSession
from mano_android_use.trace_cost import format_trace_tree, load_trace_steps
from mano_android_use.trace_report import cost_report_from_history, load_trace
from mano_android_use.tracing import read_trace_records, trace_dir_for

CLICK = '<tool_call>{"name":"mobile_use","arguments":{"action":"click","coordinate":[500,500]}}</tool_call>'


class FakeAdb:
    text_backend = None

    def __init__(self) -> None:
        self.screen = 0

    def foreground_package(self) -> str:
        return "app.demo"

    def screenshot(self, path: Path) -> tuple[int, int]:
        time.sleep(0.005)
        Path(path).write_bytes(b"png")
        return 1000, 2000

    def ui_dump(self) -> bytes:
        return ('<hierarchy><node text="页面%d" package="app.demo" bounds="[0,0][1000,200]"/></hierarchy>'
                % self.screen).encode()

    def tap(self, x: int, y: int) -> None:
        time.sleep(0.005)
        self.screen += 1


@pytest.fixture
def dev(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> DeviceSession:
    monkeypatch.setenv("MAU_TRACE", "full")
    monkeypatch.setenv("MAU_OBSERVE_BACKEND", "adb")
    monkeypatch.setenv("MAU_DASHSCOPE_API_KEY", "k")
    monkeypatch.setenv("MANO_API_KEY", "k")
    root = tmp_path / "traces"
    d = trace_dir_for(root, "t-cost", "seed")
    d.mkdir(parents=True)
    s = DeviceSession(serial="ABC", trace_dir=d, adb=FakeAdb(), trace_id="seed", traces_root=root, thread_id="t-cost")
    monkeypatch.setattr(s, "_refresh_fingerprint", lambda: None)
    monkeypatch.setattr(s, "ensure_awake", lambda auto_wake=True: {"awake": True})
    monkeypatch.setattr(mcp_server, "_SESSION", s)

    def make(model: str | None = None) -> Grounder:
        g = Grounder("gui-plus-2026-02-26")
        n = {"i": 0}

        def complete(messages: list[dict[str, Any]], max_tokens: int = 700) -> dict[str, Any]:
            time.sleep(0.01)
            n["i"] += 1
            g._client.call_count += 1
            g._client.prompt_tokens += 100
            g._client.completion_tokens += 10
            text = "garbage" if n["i"] == 1 else CLICK
            return {"choices": [{"message": {"content": text}}]}

        g._client.complete = complete
        return g

    monkeypatch.setattr(run_loop, "Grounder", make)
    monkeypatch.setattr(mcp_server, "Grounder", make)
    return s


def _run(**kw: Any) -> dict[str, Any]:
    return json.loads(mcp_server.android_run(goal="浏览演示应用", max_steps=2,
                                             success_labels_any="不存在的标签", **kw))


def test_cost_report_matches_tokens_and_wall_time(dev: DeviceSession, monkeypatch: pytest.MonkeyPatch):
    real_guard = run_loop.guard_proposed_act

    def slow_guard(**kw: Any):
        time.sleep(0.05)
        return real_guard(**kw)

    monkeypatch.setattr(run_loop, "guard_proposed_act", slow_guard)
    t0 = time.perf_counter()
    out = _run()
    wall = (time.perf_counter() - t0) * 1000

    new = out["cost_report"]
    old = cost_report_from_history(out["history"])
    assert new.keys() == old.keys()
    assert new["per_step"][0].keys() == old["per_step"][0].keys()
    assert new["by_phase"].keys() == old["by_phase"].keys()
    for key in ("steps", "prompt_tokens", "completion_tokens", "grounder_calls"):
        assert new[key] == old[key], key
    assert new["prompt_tokens"] == 300 and new["grounder_calls"] == 3

    assert new["total_ms"] >= old["total_ms"] + 80
    assert abs(new["total_ms"] - wall) < 250
    phases = new["by_phase"]
    assert all(phases[p]["ms"] > 0 for p in ("observe", "grounder", "act"))
    assert phases["observe"]["by_backend"] == {"adb": 2}

    doc = load_trace(dev.trace_dir)
    assert doc["totals"]["prompt_tokens"] == 300 and doc["goal"] == "浏览演示应用"
    assert doc["status"] == out["status"]


def test_stage_scoping_with_two_stages(dev: DeviceSession, monkeypatch: pytest.MonkeyPatch):
    from mano_android_use import run_plan

    real = run_plan.android_run

    def ok_run(*a: Any, **kw: Any):
        res = real(*a, **kw)
        res.status = run_loop.TERMINAL_OK
        return res

    monkeypatch.setattr(run_plan, "android_run", ok_run)
    stages = [{"id": i, "goal": "浏览演示应用", "max_steps": 1, "success_check": {"labels_any": ["不存在"]}}
              for i in ("A", "B")]
    out = json.loads(mcp_server.android_run_plan(plan_json=json.dumps({"id": "p", "stages": stages})))
    assert [s["prompt_tokens"] for s in out["cost_report"]["stages"]] == [200, 200]
    assert out["cost_report"]["prompt_tokens"] == 400


def test_fallback_without_trace(dev: DeviceSession, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("MAU_TRACE", "off")
    out = _run()
    assert out["cost_report"] == cost_report_from_history(out["history"])


def test_propose_and_l0_costs(dev: DeviceSession, monkeypatch: pytest.MonkeyPatch):
    real_observe = dev.observe
    monkeypatch.setattr(dev, "observe", lambda **kw: real_observe(detail="both"))
    out = json.loads(mcp_server.propose_action("tap"))
    frag = out["cost_fragment"]
    assert frag["prompt_tokens"] == 200 and frag["per_step"][0]["via"] == "propose"
    assert load_trace_steps(dev.trace_dir)[0]["event"] == "propose_step"

    mcp_server.tap(5, 5)
    (row,) = load_trace_steps(dev.trace_dir)
    assert row["event"] == "l0_step" and row["via"] == "l0_direct"


def test_cli_tree_and_thread_views(dev: DeviceSession, capsys):
    _run()
    tree = format_trace_tree(read_trace_records(dev.trace_dir))
    assert tree.splitlines()[0].startswith("android_run")
    assert "├─ step #1" in tree and "grounder_call try1 100+10tok" in tree
    assert "[error:PARSE_ERROR]" in tree

    root = str(dev.traces_root)
    assert cli.main(["--traces", root, "trace", dev.trace_id]) == 0
    assert "normalize_action" in capsys.readouterr().out
    assert cli.main(["--traces", root, "trace", dev.trace_id, "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["runs"]
    assert cli.main(["--traces", root, "trace", "--thread", "t-cost"]) == 0
    text = capsys.readouterr().out
    assert "thread_id=t-cost" in text and "tokens=300+30" in text
