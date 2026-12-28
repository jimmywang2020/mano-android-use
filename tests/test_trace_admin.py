"""Phase AP8: trace.jsonl-only readers, feedback, stats, and cleanup."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest

from mano_android_use import cli, mcp_server, run_loop, verify_cart
from mano_android_use.grounder import GrounderResult
from mano_android_use.kpi import kpis_from_spans
from mano_android_use.resume_from_trace import resume_from_trace
from mano_android_use.run_plan import RunStage, android_run_plan
from mano_android_use.session import DeviceSession
from mano_android_use.trace_admin import clean_traces, read_feedback, trace_stats
from mano_android_use.trace_report import load_step_spans, load_trace, resolve_trace_target
from mano_android_use.tracing import Tracer, read_trace_records, summarize_thread, trace_dir_for


class FakeAdb:
    text_backend = None

    def __init__(self) -> None:
        self.n = 0

    def foreground_package(self) -> str:
        return "app.demo"

    def screenshot(self, path: Path) -> tuple[int, int]:
        Path(path).write_bytes(b"png")
        return 1000, 2000

    def ui_dump(self) -> bytes:
        return (f'<hierarchy><node text="已添加{self.n}件" package="app.demo" bounds="[0,0][1000,200]"/>'
                '<node text="拿铁" package="app.demo" bounds="[0,300][1000,400]"/></hierarchy>').encode()

    def tap(self, x: int, y: int) -> None:
        self.n += 1


class FakeGrounder:
    model = "fake"

    def propose(self, image: Path, instruction: str) -> GrounderResult:
        return GrounderResult(True, "fake", {"action": "click", "coordinate": [500, 500]}, "{}",
                              prompt_tokens=50, completion_tokens=5, call_count=1)


@pytest.fixture
def dev(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> DeviceSession:
    monkeypatch.setenv("MAU_TRACE", "full")
    monkeypatch.setenv("MAU_OBSERVE_BACKEND", "adb")
    root = tmp_path / "traces"
    d = trace_dir_for(root, "t-adm", "seed")
    d.mkdir(parents=True)
    s = DeviceSession(serial="ABC", trace_dir=d, adb=FakeAdb(), trace_id="seed", traces_root=root, thread_id="t-adm")
    monkeypatch.setattr(s, "_refresh_fingerprint", lambda: None)
    monkeypatch.setattr(s, "ensure_awake", lambda auto_wake=True: {"awake": True})
    monkeypatch.setattr(mcp_server, "_SESSION", s)
    monkeypatch.setattr(run_loop, "Grounder", lambda model=None: FakeGrounder())
    return s


def _run(stage: str = "B") -> dict:
    return json.loads(mcp_server.android_run(goal="浏览演示应用", max_steps=2, success_labels_any="已添加1件",
                                             stage=stage))


def test_readers_work_from_trace_jsonl_alone(dev: DeviceSession):
    out = _run()
    d = dev.trace_dir
    assert out["status"] == "GOAL_REACHED"
    assert not (d / "journal.jsonl").exists() and not (d / "trace.json").exists()

    resumed = resume_from_trace(None, traces_root=dev.traces_root)
    assert resumed["ok"] and resumed["trace_id"] == d.name
    assert resumed["last_status"] == "GOAL_REACHED" and resumed["package"] == "app.demo"
    assert resumed["draft_progress"]["world"]["cart_count"] == 1
    assert resumed["last_goal"] == "浏览演示应用" and resumed["goal_reached_stop_count"] == 1

    steps = load_step_spans(d)
    assert load_trace(d)["totals"]["prompt_tokens"] == 50
    assert kpis_from_spans(steps)["android_run_steps"] == len(steps)

    tail = json.loads(mcp_server.journal_tail(3))
    assert len(tail) == 3 and all(r["schema_version"] == 2 for r in tail)

    mcp_server.observe()
    os.utime(d, (1, 1))
    assert resolve_trace_target(None, traces_root=dev.traces_root) == d


def test_in_flight_trace_can_be_resumed(dev: DeviceSession):
    _run()
    path = dev.trace_dir / "trace.jsonl"
    rows = [r for r in read_trace_records(dev.trace_dir) if r.get("parent_run_id", "x") is not None]
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    resumed = resume_from_trace(None, traces_root=dev.traces_root)
    assert resumed["ok"] and resumed["last_status"] == "GOAL_REACHED"


def test_library_calls_open_their_own_trace(dev: DeviceSession):
    res = run_loop.android_run(dev, "浏览演示应用", max_steps=1, success_check={"labels_any": ["不存在"]})
    root = read_trace_records(res.trace_dir)[-1]
    assert root["name"] == "android_run" and root["metadata"]["entry"] == "library"
    assert root["inputs"]["goal"] == "浏览演示应用" and root["outputs"]["status"] == res.status

    plan = android_run_plan(dev, [RunStage(id="A", goal="浏览演示应用", max_steps=1)])
    names = [r.get("name") for r in read_trace_records(plan.trace_dir)]
    assert names[-1] == "android_run_plan" and "stage" in names


def test_feedback_targets_the_checked_run(dev: DeviceSession, monkeypatch: pytest.MonkeyPatch, capsys):
    monkeypatch.setattr(verify_cart, "verify_cart", lambda s, **kw: {"ok": True, "status": "VERIFIED"})
    mcp_server.verify_cart(sku_keys="拿铁")
    thread = dev.trace_dir.parent
    assert read_feedback(thread) == []

    first = _run(stage="A_enter_store")["trace_id"]
    dev.adb.n = 0
    second = _run(stage="B")["trace_id"]
    mcp_server.verify_cart(sku_keys="拿铁")
    cart = dev.trace_id
    mcp_server.commit_slot(slot_id="A_enter_store", skip_verify=True)

    fb = read_feedback(thread)
    assert [(f["key"], f["value"], f["target_trace_id"]) for f in fb] == [
        ("verify_cart", "VERIFIED", second), ("commit_slot", "COMMITTED", first)]
    assert fb[0]["source_trace_id"] == cart and fb[0]["kind"] == "feedback"

    root = str(dev.traces_root)
    assert cli.main(["--traces", root, "trace-feedback", second, "PASS", "--comment", "ok"]) == 0
    assert json.loads(capsys.readouterr().out)["key"] == "human"
    assert len(summarize_thread(thread)["feedback"]) == 3


def _fake_thread(root: Path, tid: str, status: str, ms: int, tokens: int, start: int) -> Path:
    d = trace_dir_for(root, tid, f"{tid}-1")
    d.mkdir(parents=True)
    t = Tracer(d, thread_id=tid, mode="full")
    with t.run("android_run") as r:
        with t.run("grounder_call", "llm") as c:
            c.set_usage(tokens, 0)
        r.outputs["status"] = status
    rows = read_trace_records(d)
    for row in rows:
        row.update(start_ms=start, end_ms=start + ms, duration_ms=ms)
    (d / "trace.jsonl").write_text("".join(json.dumps(x) + "\n" for x in rows))
    return d.parent


def test_stats_and_cleanup(tmp_path: Path, capsys):
    now = time.time()
    now_ms = int(now * 1000)
    _fake_thread(tmp_path, "t-a", "GOAL_REACHED", 100, 10, now_ms - 1000)
    _fake_thread(tmp_path, "t-b", "STUCK", 300, 30, now_ms - 2000)
    old = _fake_thread(tmp_path, "t-old", "GOAL_REACHED", 50, 5, now_ms - 30 * 86_400_000)
    (tmp_path / "_misc").mkdir()

    stats = trace_stats(tmp_path, days=7, now=now)
    assert stats["threads"] == 2 and stats["success_rate"] == 0.5
    assert stats["duration_ms"] == {"p50": 100, "p95": 300, "max": 300}
    assert stats["avg_tokens"] == 20 and stats["by_status"] == {"GOAL_REACHED": 1, "STUCK": 1}
    assert trace_stats(tmp_path, days=0)["threads"] == 3

    past = now - 30 * 86_400
    for p in [*old.rglob("*"), old]:
        os.utime(p, (past, past))
    dry = clean_traces(tmp_path, days=7, now=now)
    assert [t["thread_id"] for t in dry["threads"]] == ["t-old"] and old.exists()

    assert cli.main(["--traces", str(tmp_path), "trace-clean", "--days", "7", "--apply"]) == 0
    assert json.loads(capsys.readouterr().out)["applied"] and not old.exists()
    assert (tmp_path / "t-a").exists() and (tmp_path / "_misc").exists()
    assert cli.main(["--traces", str(tmp_path), "trace-clean", "--days", "0"]) == 1
    capsys.readouterr()
    assert cli.main(["--traces", str(tmp_path), "trace-stats"]) == 0
    assert json.loads(capsys.readouterr().out)["threads"] == 2


def test_kpi_counts_tree_shortcut_miss_events(tmp_path: Path):
    d = trace_dir_for(tmp_path, "t-kpi", "k1")
    t = Tracer(d, thread_id="t-kpi", mode="full")
    with t.run("android_run"):
        with t.run("step", metadata={"step": 1}):
            t.event("tree_shortcut_miss", reason="no_screen_change")
    assert kpis_from_spans(load_step_spans(d))["tree_shortcut_miss"] == 1


def test_og_keeps_legacy_journal_until_next_trace(dev: DeviceSession):
    _run()
    mcp_server._og_session().log_event({"event": "og_transition"})
    og_dir = dev.trace_dir
    assert (og_dir / "journal.jsonl").exists()
    assert dev.journal_tail(1)[0]["event"] == "og_transition"
    mcp_server.observe()
    assert dev.trace_dir != og_dir and not (dev.trace_dir / "journal.jsonl").exists()
