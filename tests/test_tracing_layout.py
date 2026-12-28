"""Phase AP1: trace layout, legacy journal reads, and resume_from_trace."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from mano_android_use import cli, mcp_server
from mano_android_use.resume_from_trace import resume_from_trace
from mano_android_use.session import DeviceSession
from mano_android_use.trace_report import load_step_spans, load_trace, resolve_trace_target
from mano_android_use.tracing import (
    normalize_legacy_row,
    read_legacy_journal,
    resolve_legacy_root,
    resolve_traces_root,
    validate_thread_id,
)


def _journal(d: Path, trace_id: str) -> Path:
    d.mkdir(parents=True, exist_ok=True)
    rows = [
        {"run_id": trace_id, "event": "begin_run", "run_dir": str(d)},
        {"run_id": trace_id, "event": "android_run_step", "step": 1, "step_ms": 10},
        {"run_id": trace_id, "event": "android_run_stop", "status": "GOAL_REACHED"},
    ]
    (d / "journal.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return d


def _session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> DeviceSession:
    s = DeviceSession(serial="ABC", trace_dir=tmp_path / "seed", adb=object())
    monkeypatch.setattr(s, "_refresh_fingerprint", lambda: None)
    return s


def test_traces_root_resolution(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.delenv("MAU_TRACES_DIR", raising=False)
    monkeypatch.delenv("MAU_RUNS_DIR", raising=False)
    assert resolve_traces_root() == Path("traces")

    monkeypatch.setenv("MAU_RUNS_DIR", str(tmp_path / "runs"))
    assert resolve_traces_root() == tmp_path / "traces"
    assert resolve_legacy_root() == tmp_path / "runs"

    monkeypatch.setenv("MAU_TRACES_DIR", str(tmp_path / "custom"))
    assert resolve_traces_root() == tmp_path / "custom"


def test_thread_id_rejects_path_segments():
    assert validate_thread_id("t-luckin_01") == "t-luckin_01"
    for bad in ("", "../x", "a/b", "x" * 65):
        with pytest.raises(ValueError):
            validate_thread_id(bad)


def test_begin_trace_nests_under_thread(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    s = _session(tmp_path, monkeypatch)
    first = s.begin_trace()
    first_dir = s.trace_dir
    second = s.begin_trace()

    assert first["trace_id"] != second["trace_id"]
    assert first_dir.parent == tmp_path / s.thread_id
    assert s.trace_dir.parent == first_dir.parent

    assert not (s.trace_dir / "journal.jsonl").exists()
    assert s.journal_tail(1)[0]["trace_id"] == s.trace_id


def test_og_legacy_aliases(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    s = _session(tmp_path, monkeypatch)
    out = s.begin_run()
    assert s.run_id == s.trace_id == out["run_id"]
    assert s.run_dir == s.trace_dir
    raw = json.loads((s.trace_dir / "journal.jsonl").read_text().splitlines()[0])
    assert raw["run_id"] == s.trace_id


def test_legacy_rows_read_as_trace(tmp_path: Path):
    d = _journal(tmp_path / "runs" / "20261215-174153-6d1a8b", "20261215-174153-6d1a8b")
    row = read_legacy_journal(d)[0]
    assert row["trace_id"] == d.name and row["trace_dir"] == str(d)
    assert "run_id" not in row
    assert load_step_spans(d)[0]["trace_id"] == d.name

    (d / "trace.json").write_text(
        json.dumps({"run_id": d.name, "run_dir": str(d), "steps": [{"run_id": d.name}]}),
        encoding="utf-8",
    )
    doc = load_trace(d)
    assert doc["trace_id"] == d.name and doc["steps"][0]["trace_id"] == d.name

    v2 = {"schema_version": 2, "run_id": "r-0001", "trace_id": "x"}
    assert normalize_legacy_row(v2) is v2


def test_resolve_nested_and_legacy(tmp_path: Path):
    legacy = tmp_path / "runs"
    root = tmp_path / "traces"
    old = _journal(legacy / "old-1", "old-1")
    assert resolve_trace_target(None, traces_root=root, legacy_root=legacy) == old

    new = _journal(root / "t-a" / "new-1", "new-1")
    os.utime(old, (1, 1))
    (root / "t-empty" / "x").mkdir(parents=True)
    assert resolve_trace_target(None, traces_root=root, legacy_root=legacy) == new
    assert resolve_trace_target("new-1", traces_root=root, legacy_root=legacy) == new
    assert resolve_trace_target("old-1", traces_root=root, legacy_root=legacy) == old
    assert resolve_trace_target(str(root / "t-a"), traces_root=root) == new
    with pytest.raises(FileNotFoundError):
        resolve_trace_target("missing", traces_root=root, legacy_root=legacy)


def test_resume_from_trace_by_id(tmp_path: Path):
    d = _journal(tmp_path / "t-a" / "abc", "abc")
    out = resume_from_trace("abc", traces_root=tmp_path)
    assert out["ok"] and out["trace_id"] == "abc" and out["trace_dir"] == str(d)


def test_mcp_and_cli_resume_aliases(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys):
    monkeypatch.delenv("MAU_RUNS_DIR", raising=False)
    root = tmp_path / "traces"
    _journal(root / "t-a" / "abc", "abc")
    s = _session(root, monkeypatch)
    monkeypatch.setattr(mcp_server, "_SESSION", s)

    assert json.loads(mcp_server.resume_from_trace(trace_id="abc"))["trace_id"] == "abc"
    assert json.loads(mcp_server.resume_from_run(run_id="abc"))["trace_id"] == "abc"

    for cmd in ("resume-from-trace", "resume-from-run"):
        assert cli.main(["--traces", str(root), cmd, "abc"]) == 0
        assert json.loads(capsys.readouterr().out)["trace_id"] == "abc"
