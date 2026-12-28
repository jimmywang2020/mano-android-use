"""Feedback, cross-task statistics, and cleanup for the traces directory."""

from __future__ import annotations

import json
import math
import shutil
import time
from collections import Counter
from pathlib import Path
from typing import Any

from .tracing import SCHEMA_VERSION, TRACE_FILE, read_trace_records, summarize_thread

FEEDBACK_FILE = "feedback.jsonl"
FEEDBACK_KEYS = frozenset({"verify_cart", "commit_slot"})
_ORCHESTRATION = frozenset({"android_run", "android_run_plan"})
_DAY_S = 86_400


def _root_of(trace_dir: Path) -> dict[str, Any] | None:
    path = trace_dir / TRACE_FILE
    if not path.is_file():
        return None
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None
    for line in reversed(lines):
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(row, dict) and row.get("kind") == "run" and row.get("parent_run_id") is None:
            return row
    return None


def latest_orchestration(thread_dir: Path, *, exclude: str = "", stage: str = "") -> str:
    """Newest finished android_run/plan in the thread, preferring a matching stage."""
    found: list[dict[str, Any]] = []
    for child in thread_dir.iterdir() if thread_dir.is_dir() else ():
        if not child.is_dir() or child.name == exclude:
            continue
        root = _root_of(child)
        if root and root.get("name") in _ORCHESTRATION:
            found.append(root)
    if not found:
        return ""
    found.sort(key=lambda r: int(r.get("end_ms") or 0))
    if stage:
        same = [r for r in found if (r.get("metadata") or {}).get("stage") == stage]
        if same:
            found = same
    return str(found[-1].get("trace_id") or "")


def write_feedback(
    thread_dir: str | Path,
    *,
    target_trace_id: str,
    key: str,
    value: str,
    source_trace_id: str | None = None,
    comment: str = "",
) -> dict[str, Any]:
    base = Path(thread_dir)
    row: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "kind": "feedback",
        "thread_id": base.name,
        "target_trace_id": target_trace_id,
        "source_trace_id": source_trace_id,
        "ts_ms": int(time.time() * 1000),
        "key": key,
        "value": value,
    }
    if comment:
        row["comment"] = comment[:800]
    with (base / FEEDBACK_FILE).open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    return row


def read_feedback(thread_dir: str | Path) -> list[dict[str, Any]]:
    path = Path(thread_dir) / FEEDBACK_FILE
    if not path.is_file():
        return []
    out = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(row, dict):
            out.append(row)
    return out


def record_call_feedback(trace_dir: Path, name: str, outputs: dict[str, Any], stage: str = "") -> None:
    if name not in FEEDBACK_KEYS:
        return
    value = str(outputs.get("status") or "")
    if not value or value == "ERROR":
        return
    try:
        thread_dir = trace_dir.parent
        target = latest_orchestration(thread_dir, exclude=trace_dir.name, stage=stage)
        if target:
            write_feedback(thread_dir, target_trace_id=target, key=name, value=value,
                           source_trace_id=trace_dir.name, comment=str(outputs.get("reason") or ""))
    except Exception:  # noqa: BLE001 — feedback must never break the call
        pass


def thread_dirs(traces_root: str | Path) -> list[Path]:
    base = Path(traces_root)
    if not base.is_dir():
        return []
    out = []
    for child in base.iterdir():
        if child.is_symlink() or not child.is_dir() or child.name.startswith(("_", ".")):
            continue
        if (child / TRACE_FILE).is_file():
            continue
        if any((g / TRACE_FILE).is_file() for g in child.iterdir() if g.is_dir()):
            out.append(child)
    return sorted(out)


def _pct(values: list[int], q: float) -> int:
    if not values:
        return 0
    ordered = sorted(values)
    idx = max(0, min(len(ordered) - 1, math.ceil(q * len(ordered)) - 1))
    return ordered[idx]


def trace_stats(traces_root: str | Path, *, days: float = 7, now: float | None = None) -> dict[str, Any]:
    """Success rate, latency percentiles, and average tokens over a time window."""
    now_s = time.time() if now is None else now
    since_ms = int((now_s - days * _DAY_S) * 1000) if days > 0 else 0
    threads = 0
    calls: list[dict[str, Any]] = []
    runs: list[dict[str, Any]] = []
    feedback: Counter[str] = Counter()
    for tdir in thread_dirs(traces_root):
        summary = summarize_thread(tdir)
        inside = [t for t in summary["traces"] if t["start_ms"] >= since_ms]
        if not inside:
            continue
        threads += 1
        calls.extend(inside)
        for t in inside:
            if t["name"] == "android_run":
                runs.append(t)
            elif t["name"] == "android_run_plan":
                for r in read_trace_records(tdir / t["trace_id"]):
                    if r.get("kind") == "run" and r.get("name") == "stage":
                        runs.append({"status": (r.get("outputs") or {}).get("status") or r.get("status"),
                                     "duration_ms": int(r.get("duration_ms") or 0)})
        for fb in read_feedback(tdir):
            if int(fb.get("ts_ms") or 0) >= since_ms:
                feedback[f"{fb.get('key')}:{fb.get('value')}"] += 1
    statuses = Counter(str(r["status"]) for r in runs)
    durations = [r["duration_ms"] for r in runs]
    tokens = [t["input_tokens"] + t["output_tokens"] for t in calls if t["llm_calls"]]
    return {
        "traces_root": str(traces_root),
        "days": days,
        "threads": threads,
        "traces": len(calls),
        "android_runs": len(runs),
        "success_rate": round(statuses.get("GOAL_REACHED", 0) / len(runs), 3) if runs else 0.0,
        "by_status": dict(statuses.most_common()),
        "duration_ms": {"p50": _pct(durations, 0.5), "p95": _pct(durations, 0.95),
                        "max": max(durations, default=0)},
        "avg_tokens": round(sum(tokens) / len(tokens)) if tokens else 0,
        "total_tokens": sum(tokens),
        "llm_calls": sum(t["llm_calls"] for t in calls),
        "feedback": dict(feedback.most_common()),
    }


def _last_activity(path: Path) -> float:
    newest = path.stat().st_mtime
    for child in path.rglob("*"):
        try:
            newest = max(newest, child.lstat().st_mtime)
        except OSError:
            pass
    return newest


def _size(path: Path) -> int:
    return sum(p.lstat().st_size for p in path.rglob("*") if p.is_file() and not p.is_symlink())


def clean_traces(traces_root: str | Path, *, days: float, apply: bool = False,
                 now: float | None = None) -> dict[str, Any]:
    """List (or with ``apply`` delete) thread dirs idle for more than ``days``."""
    if not math.isfinite(days) or days <= 0:
        raise ValueError("days must be > 0")
    cutoff = (time.time() if now is None else now) - days * _DAY_S
    victims = []
    for tdir in thread_dirs(traces_root):
        last = _last_activity(tdir)
        if last >= cutoff:
            continue
        victims.append({"thread_id": tdir.name, "bytes": _size(tdir),
                        "last_activity": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(last))})
        if apply:
            shutil.rmtree(tdir)
    return {"ok": True, "applied": apply, "days": days, "threads": victims,
            "bytes": sum(v["bytes"] for v in victims)}
