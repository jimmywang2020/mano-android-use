"""Phase AP2: Tracer nesting, errors, isolation, and MAU_TRACE modes."""

from __future__ import annotations

import asyncio
import threading
from pathlib import Path

import pytest

from mano_android_use.tracing import (
    Tracer,
    current_run,
    current_tracer,
    read_trace_records,
    resolve_trace_mode,
)


def _tracer(tmp_path: Path, mode: str = "full") -> Tracer:
    return Tracer(tmp_path / "t-a" / "tr-1", thread_id="t-a", mode=mode)


def _by_name(tracer: Tracer) -> dict[str, dict]:
    return {r["name"]: r for r in read_trace_records(tracer.trace_dir) if r["kind"] == "run"}


def test_nested_runs_and_events(tmp_path: Path):
    tracer = _tracer(tmp_path)
    with tracer.run("android_run", inputs={"goal": "进店"}) as root:
        assert current_tracer() is tracer
        with tracer.run("step", metadata={"step": 1}) as step:
            with tracer.run("observe", "tool") as obs:
                obs.outputs["screenshot"] = Path("step-01.png")
                tracer.event("ui_refresh_skipped", reason="fresh_xml")
            with tracer.run("tap", "tool"):
                pass
        assert current_run() is root
        root.outputs["status"] = "GOAL_REACHED"
    assert current_run() is None and current_tracer() is None

    records = read_trace_records(tracer.trace_dir)
    runs = _by_name(tracer)
    assert runs["android_run"]["parent_run_id"] is None
    assert runs["step"]["parent_run_id"] == root.run_id
    assert runs["observe"]["parent_run_id"] == step.run_id
    assert runs["tap"]["parent_run_id"] == step.run_id
    assert records[-1]["name"] == "android_run"

    event = next(r for r in records if r["kind"] == "event")
    assert event["run_id"] == obs.run_id
    assert event["data"] == {"reason": "fresh_xml"}

    for r in runs.values():
        assert r["schema_version"] == 2
        assert r["thread_id"] == "t-a" and r["trace_id"] == "tr-1"
        assert r["end_ms"] >= r["start_ms"] and r["duration_ms"] >= 0
        assert r["status"] == "ok" and r["error"] is None
    assert runs["observe"]["outputs"]["screenshot"] == "step-01.png"


def test_exception_is_recorded_and_reraised(tmp_path: Path):
    tracer = _tracer(tmp_path)
    with pytest.raises(RuntimeError, match="boom"):
        with tracer.run("root"):
            with tracer.run("tap", "tool", error_source="device"):
                raise RuntimeError("boom" + "x" * 1000)
    assert current_run() is None
    runs = _by_name(tracer)
    assert runs["tap"]["status"] == "error"
    assert runs["tap"]["error"]["code"] == "RuntimeError"
    assert runs["tap"]["error"]["source"] == "device"
    assert len(runs["tap"]["error"]["message"]) == 800
    assert runs["root"]["status"] == "error"


def test_fail_skip_and_usage(tmp_path: Path):
    tracer = _tracer(tmp_path)
    with tracer.run("call", "llm") as r:
        r.set_usage(100, 7)
    with tracer.run("tap", "tool") as r:
        r.skip("BLOCKED_BY_POLICY")
        r.set_usage(1, 1)
    with tracer.run("parse", "parser") as r:
        r.fail("PARSE", "bad json", "model")
    runs = _by_name(tracer)
    assert runs["call"]["usage"] == {"input_tokens": 100, "output_tokens": 7}
    assert runs["tap"]["status"] == "skipped" and runs["tap"]["usage"] is None
    assert runs["tap"]["outputs"]["code"] == "BLOCKED_BY_POLICY"
    assert runs["parse"]["error"] == {"code": "PARSE", "message": "bad json", "source": "model"}


def test_event_without_run_is_dropped(tmp_path: Path):
    tracer = _tracer(tmp_path)
    tracer.event("orphan")
    assert not tracer.path.exists()


def test_tracers_do_not_share_parents(tmp_path: Path):
    a = _tracer(tmp_path / "a")
    b = _tracer(tmp_path / "b")
    with a.run("a-root"):
        with b.run("b-root"):
            a.event("for-a")
    assert _by_name(b)["b-root"]["parent_run_id"] is None
    event = next(r for r in read_trace_records(a.trace_dir) if r["kind"] == "event")
    assert event["run_id"] == _by_name(a)["a-root"]["run_id"]


def test_threads_are_isolated(tmp_path: Path):
    tracer = _tracer(tmp_path)
    barrier = threading.Barrier(2)

    def worker(tag: str) -> None:
        with tracer.run(f"root-{tag}"):
            barrier.wait()
            with tracer.run(f"child-{tag}", "tool"):
                barrier.wait()

    threads = [threading.Thread(target=worker, args=(t,)) for t in ("x", "y")]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    runs = _by_name(tracer)
    assert len({r["run_id"] for r in runs.values()}) == 4
    for tag in ("x", "y"):
        assert runs[f"root-{tag}"]["parent_run_id"] is None
        assert runs[f"child-{tag}"]["parent_run_id"] == runs[f"root-{tag}"]["run_id"]


def test_async_tasks_are_isolated(tmp_path: Path):
    tracer = _tracer(tmp_path)

    async def task(tag: str) -> None:
        with tracer.run(f"root-{tag}"):
            await asyncio.sleep(0)
            with tracer.run(f"child-{tag}", "tool"):
                await asyncio.sleep(0)

    async def main() -> None:
        await asyncio.gather(task("x"), task("y"))

    asyncio.run(main())
    runs = _by_name(tracer)
    for tag in ("x", "y"):
        assert runs[f"child-{tag}"]["parent_run_id"] == runs[f"root-{tag}"]["run_id"]


def test_write_failure_does_not_interrupt(tmp_path: Path):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    tracer = Tracer(blocker / "sub", thread_id="t-a", mode="full")
    with tracer.run("root"):
        tracer.event("e")
    assert tracer.write_errors == 2


def test_unserializable_payload_does_not_interrupt(tmp_path: Path):
    tracer = _tracer(tmp_path)
    loop: dict = {}
    loop["self"] = loop
    with tracer.run("root") as r:
        r.outputs["loop"] = loop
    assert tracer.write_errors == 1


def test_modes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("MAU_TRACE", raising=False)
    assert resolve_trace_mode() == "full"
    monkeypatch.setenv("MAU_TRACE", "BASIC")
    assert resolve_trace_mode() == "basic"
    monkeypatch.setenv("MAU_TRACE", "nonsense")
    assert resolve_trace_mode() == "full"

    off = _tracer(tmp_path / "off", "off")
    with off.run("root"):
        off.event("e")
    assert not off.trace_dir.exists()

    basic = _tracer(tmp_path / "basic", "basic")
    messages = [{"role": "user", "content": "秘密"}]
    with basic.run("call", "llm", inputs={"messages": messages}) as r:
        r.outputs["raw"] = "reply"
    rec = _by_name(basic)["call"]
    assert "messages" not in rec["inputs"] and rec["inputs"]["messages_chars"] > 0
    assert rec["outputs"] == {"raw_chars": 5}
    assert "秘密" not in basic.path.read_text(encoding="utf-8")
