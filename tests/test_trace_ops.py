"""Phase AP4: step runs, device runs, forwarded events, unique attachments."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from mano.errors import ManoError

from mano_android_use import mcp_server, run_loop, session as session_mod
from mano_android_use.explore_list import explore_list
from mano_android_use.grounder import GrounderResult
from mano_android_use.session import DeviceSession
from mano_android_use.trace_entry import trace_call
from mano_android_use.tracing import current_tracer, read_trace_records, trace_dir_for
from mano_android_use.verify_cart import verify_cart


class FakeAdb:
    text_backend = None

    def __init__(self) -> None:
        self.screen = 0
        self.taps: list[tuple[int, int]] = []

    def foreground_package(self) -> str:
        return "app.demo"

    def screenshot(self, path: Path) -> tuple[int, int]:
        Path(path).write_bytes(b"png")
        return 1000, 2000

    def ui_dump(self) -> bytes:
        return (
            '<hierarchy><node text="页面%d" package="app.demo" bounds="[0,0][1000,200]"/>'
            '<node text="下一页" package="app.demo" clickable="true" bounds="[0,800][1000,1200]"/>'
            "</hierarchy>" % self.screen
        ).encode()

    def tap(self, x: int, y: int) -> None:
        self.taps.append((x, y))
        self.screen += 1

    def swipe(self, *a: Any, **kw: Any) -> None:
        self.screen += 1

    def warm_start(self, pkg: str) -> None:
        pass


@pytest.fixture
def dev(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> DeviceSession:
    monkeypatch.setenv("MAU_TRACE", "full")
    monkeypatch.setenv("MAU_OBSERVE_BACKEND", "adb")
    root = tmp_path / "traces"
    d = trace_dir_for(root, "t-ops", "seed")
    d.mkdir(parents=True)
    s = DeviceSession(serial="ABC", trace_dir=d, adb=FakeAdb(), trace_id="seed", traces_root=root, thread_id="t-ops")
    monkeypatch.setattr(s, "_refresh_fingerprint", lambda: None)
    monkeypatch.setattr(s, "ensure_awake", lambda auto_wake=True: {"awake": True})
    monkeypatch.setattr(session_mod, "execute_action", lambda *a, **kw: False)
    monkeypatch.setattr(mcp_server, "_SESSION", s)
    return s


def _runs(d: Path) -> list[dict[str, Any]]:
    return [r for r in read_trace_records(d) if r["kind"] == "run"]


def _events(d: Path) -> list[dict[str, Any]]:
    return [r for r in read_trace_records(d) if r["kind"] == "event"]


def _grounder(monkeypatch: pytest.MonkeyPatch, action: dict[str, Any]) -> None:
    class G:
        model = "fake"

        def propose(self, image: Path, instruction: str) -> GrounderResult:
            assert Path(image).is_file()
            return GrounderResult(True, "fake", dict(action), "{}")

    monkeypatch.setattr(run_loop, "Grounder", lambda model=None: G())


def test_android_run_tree(dev: DeviceSession, monkeypatch: pytest.MonkeyPatch):
    _grounder(monkeypatch, {"action": "click", "coordinate": [500, 500]})
    out = json.loads(mcp_server.android_run(goal="浏览演示应用", max_steps=2, package="app.demo",
                                            success_labels_any="不存在的标签"))
    assert out["status"] == "BUDGET_EXCEEDED"
    runs = _runs(dev.trace_dir)
    by_id = {r["run_id"]: r for r in runs}
    assert all(r["end_ms"] >= r["start_ms"] and r["duration_ms"] >= 0 for r in runs)
    assert all(r["parent_run_id"] is None or r["parent_run_id"] in by_id for r in runs)
    root = runs[-1]
    assert root["name"] == "android_run" and root["parent_run_id"] is None

    launch = next(r for r in runs if r["name"] == "launch")
    assert launch["parent_run_id"] == root["run_id"] and launch["outputs"]["mode"] == "already_foreground"

    steps = [r for r in runs if r["name"] == "step"]
    assert [s["metadata"]["step"] for s in steps] == [1, 2]
    for step in steps:
        assert step["parent_run_id"] == root["run_id"]
        assert step["metadata"]["via"] == "android_run" and step["metadata"]["action_fp"]
        kids = {r["name"]: r for r in runs if r["parent_run_id"] == step["run_id"]}
        obs, tap = kids["observe"], kids["tap"]
        assert obs["inputs"]["capture_mode"] == "full"
        assert obs["outputs"]["screenshot"] == f"step-{step['metadata']['step']:02d}-{obs['run_id']}.png"
        assert (dev.trace_dir / obs["outputs"]["xml"]).is_file()
        assert obs["metadata"]["observe_backend"] == "adb"
        assert tap["inputs"]["target_label"] == "下一页"
        assert tap["outputs"]["ok"] is True and tap["metadata"]["via"] == "android_run"
        assert "act_ms" in tap["metadata"]

    events = _events(dev.trace_dir)
    names = {e["event"] for e in events}
    assert "stage_preflight" in names and "ui_refresh_skipped" in names
    assert not names & {"observe", "tap", "android_run_step", "android_run_stop", "begin_run"}
    assert next(e for e in events if e["event"] == "stage_preflight")["run_id"] == steps[0]["run_id"]
    assert not list(dev.trace_dir.glob("step-0?.png"))
    assert current_tracer() is None


def test_skip_and_failure_reasons(dev: DeviceSession, monkeypatch: pytest.MonkeyPatch):
    _grounder(monkeypatch, {"action": "type", "text": "茶百道"})
    monkeypatch.setattr(run_loop.time, "sleep", lambda s: None)
    mcp_server.android_run(goal="搜索茶百道", max_steps=1, success_labels_any="不存在的标签")
    step = next(r for r in _runs(dev.trace_dir) if r["name"] == "step")
    assert step["metadata"]["failure_reason"] == "act_verify_type"
    assert "skip_reason" not in step["metadata"]
    typed = next(r for r in _runs(dev.trace_dir) if r["name"] == "type_text")
    assert typed["inputs"] == {"text": "茶百道"}
    shots = [r["outputs"]["xml"] for r in _runs(dev.trace_dir) if r["name"] == "observe"]
    assert len(shots) == len(set(shots)) == 2

    mcp_server.android_run(goal="浏览", max_steps=1, success_labels_any="下一页")
    step = next(r for r in _runs(dev.trace_dir) if r["name"] == "step")
    assert step["metadata"]["skip_reason"] and step["outputs"]["stop"] == "GOAL_REACHED"


def test_step_closes_on_exception(dev: DeviceSession, monkeypatch: pytest.MonkeyPatch):
    _grounder(monkeypatch, {"action": "click", "coordinate": [500, 500]})

    def boom(*a: Any, **kw: Any) -> None:
        raise RuntimeError("boom")

    monkeypatch.setattr(dev.adb, "tap", boom)
    with pytest.raises(RuntimeError):
        mcp_server.android_run(goal="浏览演示应用", max_steps=2, success_labels_any="不存在的标签")
    status = {r["name"]: r["status"] for r in _runs(dev.trace_dir)}
    assert status["tap"] == status["step"] == status["android_run"] == "error"
    assert current_tracer() is None


def test_standalone_ops_reuse_root(dev: DeviceSession, monkeypatch: pytest.MonkeyPatch):
    mcp_server.observe(detail="both")
    (obs,) = _runs(dev.trace_dir)
    assert obs["outputs"]["screenshot"] == "step-01-r-0001.png"

    mcp_server.tap(10, 900, semantic_hint="下一页")
    (tap,) = _runs(dev.trace_dir)
    assert tap["inputs"]["xy"] == [10, 900] and tap["inputs"]["target_label"] == "下一页"
    assert tap["metadata"]["via"] == "l0_direct"

    mcp_server.launch_app("app.demo")
    (launch,) = _runs(dev.trace_dir)
    assert launch["name"] == "launch_app" and launch["outputs"]["mode"] == "already_foreground"

    mcp_server.press_button("back")
    (press,) = _runs(dev.trace_dir)
    assert press["name"] == "press_button" and press["inputs"]["button"] == "BACK"

    def fail(*a: Any, **kw: Any) -> None:
        raise ManoError("ime down")

    monkeypatch.setattr(session_mod, "execute_action", fail)
    mcp_server.type_text("abc")
    (typed,) = _runs(dev.trace_dir)
    assert typed["status"] == "error" and typed["error"]["code"] == "ACT_ERROR"


def test_ui_refresh_and_embedded_checks(dev: DeviceSession):
    mcp_server.find("下一页")
    names = [r["name"] for r in _runs(dev.trace_dir)]
    assert names == ["ui_refresh", "find"]

    with trace_call(dev, "commit_slot", {}, entry="mcp") as root:
        verify_cart(dev, sku_keys=["下一页"])
        explore_list(dev, targets=["不存在"], max_swipes=1)
    runs = _runs(dev.trace_dir)
    cart = next(r for r in runs if r["name"] == "verify_cart")
    assert cart["parent_run_id"] == root.run_id and cart["outputs"]["status"] == "VERIFIED"
    assert not cart["outputs"]["evidence_refs"]["xml"].startswith("/")
    exp = next(r for r in runs if r["name"] == "explore_list")
    assert exp["outputs"]["swipes"] == 1
    assert any(r["name"] == "swipe" and r["parent_run_id"] == exp["run_id"] for r in runs)


def test_untraced_ops_keep_legacy_files(dev: DeviceSession):
    out = dev.observe(detail="both")
    assert Path(out["screenshot_path"]).name == "step-01.png"
    assert not (dev.trace_dir / "trace.jsonl").exists()
