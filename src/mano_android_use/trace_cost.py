"""Step costs and tree views derived from trace.jsonl."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from .trace_ops import active_tracer
from .tracing import current_run, read_trace_records

_ACTS = frozenset({"tap", "swipe", "type_text", "press", "press_button", "launch", "launch_app"})
_L0_ROOTS = frozenset({"tap", "swipe", "type_text", "press_button"})


def _runs(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    runs = [r for r in records if r.get("kind") == "run"]
    return sorted(runs, key=lambda r: (int(r.get("start_ms") or 0), str(r.get("run_id") or "")))


def _children(runs: list[dict[str, Any]]) -> dict[str | None, list[dict[str, Any]]]:
    kids: dict[str | None, list[dict[str, Any]]] = {}
    for r in runs:
        kids.setdefault(r.get("parent_run_id"), []).append(r)
    return kids


def _descendants(run_id: str, kids: dict[str | None, list[dict[str, Any]]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    stack = list(reversed(kids.get(run_id, [])))
    while stack:
        r = stack.pop()
        out.append(r)
        stack.extend(reversed(kids.get(r.get("run_id"), [])))
    return out


def _ms(r: dict[str, Any]) -> int:
    return int(r.get("duration_ms") or 0)


def _step_row(step: dict[str, Any], kids: dict[str | None, list[dict[str, Any]]], event: str) -> dict[str, Any]:
    meta = step.get("metadata") or {}
    below = _descendants(step["run_id"], kids)
    observes = [r for r in below if r.get("name") == "observe"]
    grounders = [r for r in below if r.get("name") == "grounder"]
    calls = [r for r in below if r.get("run_type") == "llm"]
    acts = [r for r in below if r.get("name") in _ACTS]
    row: dict[str, Any] = {
        "ts_ms": int(step.get("end_ms") or 0),
        "trace_id": step.get("trace_id") or "",
        "event": event,
        "step": int(meta.get("step") or 0),
        "model": str(meta.get("model") or ""),
        "observe_ms": sum(_ms(r) for r in observes),
        "grounder_ms": sum(_ms(r) for r in grounders),
        "act_ms": sum(_ms(r) for r in acts),
        "step_ms": _ms(step),
        "prompt_tokens": sum(int((c.get("usage") or {}).get("input_tokens") or 0) for c in calls),
        "completion_tokens": sum(int((c.get("usage") or {}).get("output_tokens") or 0) for c in calls),
        "grounder_calls": sum(int((c.get("metadata") or {}).get("calls", 1 if c.get("status") == "ok" else 0))
                              for c in calls),
        "action": str(meta.get("action") or ""),
        "via": str(meta.get("via") or "android_run"),
        "vlm_skipped": bool(meta.get("vlm_skipped")),
    }
    reason = meta.get("failure_reason") or meta.get("skip_reason")
    if reason:
        row["skip_reason"] = str(reason)
    for key in ("act_class", "target_key", "guard_code", "action_fp"):
        if meta.get(key):
            row[key] = str(meta[key])
    if observes:
        modes = [str((o.get("inputs") or {}).get("capture_mode") or "") for o in observes]
        modes = [m for m in modes if m]
        row["observe_screenshot_ms"] = sum(int((o.get("metadata") or {}).get("screenshot_ms") or 0) for o in observes)
        row["observe_xml_ms"] = sum(int((o.get("metadata") or {}).get("xml_ms") or 0) for o in observes)
        if modes:
            row["observe_modes"] = modes
            row["observe_mode"] = modes[-1]
        backend = next(((o.get("metadata") or {}).get("observe_backend") for o in reversed(observes)
                        if (o.get("metadata") or {}).get("observe_backend")), "")
        if backend:
            row["observe_backend"] = str(backend)
    return row


def steps_from_records(records: list[dict[str, Any]], parent_id: str | None = None) -> list[dict[str, Any]]:
    """One cost row per ``step`` run, optionally limited to one android_run or stage."""
    runs = _runs(records)
    kids = _children(runs)
    scope = runs if parent_id is None else _descendants(parent_id, kids)
    rows = []
    misses = {rec.get("run_id") for rec in records
              if rec.get("kind") == "event" and rec.get("event") == "tree_shortcut_miss"}
    for r in scope:
        if r.get("name") == "step":
            row = _step_row(r, kids, "android_run_step")
            if r.get("run_id") in misses:
                row["tree_shortcut_miss"] = True
            rows.append(row)
    if rows or parent_id is not None:
        return rows
    root = next((r for r in runs if r.get("parent_run_id") is None), None)
    if root is None:
        return []
    if root.get("name") == "propose_action":
        row = _step_row(root, kids, "propose_step")
        row["action"] = str((root.get("outputs") or {}).get("action") or "")
        row["via"] = str((root.get("metadata") or {}).get("via") or "propose")
        return [row]
    if root.get("name") in _L0_ROOTS and root.get("status") == "ok":
        row = _step_row(root, kids, "l0_step")
        row.update(act_ms=_ms(root), model="", via="l0_direct",
                   action="click" if root["name"] == "tap" else root["name"])
        return [row]
    return []


def load_trace_steps(trace_dir: str | Path) -> list[dict[str, Any]]:
    return steps_from_records(read_trace_records(trace_dir))


def live_steps(session: Any) -> tuple[list[dict[str, Any]], int] | None:
    """Steps of the open android_run/stage and its elapsed time so far."""
    tracer = active_tracer(session)
    owner = current_run()
    if tracer is None or owner is None or owner.name not in {"android_run", "stage"}:
        return None
    try:
        rows = steps_from_records(read_trace_records(tracer.trace_dir), owner.run_id)
    except Exception:  # noqa: BLE001
        return None
    elapsed = max(0, int(round((time.perf_counter() - owner._t0) * 1000)))
    return rows, elapsed


def live_propose_step(session: Any, fallback: dict[str, Any]) -> dict[str, Any]:
    """Cost row for the open propose_action root, or ``fallback`` without a trace."""
    tracer = active_tracer(session)
    root = current_run()
    if tracer is None or root is None or root.name != "propose_action":
        return fallback
    try:
        kids = _children(_runs(read_trace_records(tracer.trace_dir)))
        elapsed = max(0, int(round((time.perf_counter() - root._t0) * 1000)))
        pseudo = {"run_id": root.run_id, "trace_id": tracer.trace_id, "duration_ms": elapsed,
                  "end_ms": root.start_ms + elapsed,
                  "metadata": {"step": fallback.get("step"), "model": fallback.get("model"),
                               "action": fallback.get("action"), "via": fallback.get("via")}}
        return _step_row(pseudo, kids, "propose_step")
    except Exception:  # noqa: BLE001
        return fallback


def _label(r: dict[str, Any]) -> str:
    name = str(r.get("name") or "")
    meta, inp, out = r.get("metadata") or {}, r.get("inputs") or {}, r.get("outputs") or {}
    bits: list[str] = []
    if name == "step":
        bits.append(f"#{meta.get('step')}")
        bits += [str(meta[k]) for k in ("action", "skip_reason", "failure_reason") if meta.get(k)]
    elif name == "stage":
        bits.append(str(meta.get("stage") or ""))
    elif name == "observe":
        bits.append(str(inp.get("capture_mode") or ""))
    elif name in _ACTS:
        target = inp.get("target_label") or inp.get("text") or inp.get("button") or inp.get("package") or inp.get("xy")
        if target:
            bits.append(str(target)[:40])
    elif r.get("run_type") == "llm":
        u = r.get("usage") or {}
        bits.append(f"try{meta.get('attempt', 1)} {u.get('input_tokens', 0)}+{u.get('output_tokens', 0)}tok")
    if out.get("status") and name != "step":
        bits.append(str(out["status"]))
    if r.get("status") != "ok":
        code = (r.get("error") or {}).get("code") or out.get("code") or ""
        bits.append(f"[{r.get('status')}{':' + str(code) if code else ''}]")
    return " ".join([name, *[b for b in bits if b]])


def format_trace_tree(records: list[dict[str, Any]]) -> str:
    runs = _runs(records)
    if not runs:
        return ""
    kids = _children(runs)
    ids = {r.get("run_id") for r in runs}
    events: dict[str, list[str]] = {}
    for rec in records:
        if rec.get("kind") == "event":
            events.setdefault(str(rec.get("run_id")), []).append(str(rec.get("event")))
    lines: list[str] = []

    def walk(r: dict[str, Any], prefix: str, last: bool, top: bool) -> None:
        branch = "" if top else ("└─ " if last else "├─ ")
        evs = events.get(str(r.get("run_id")))
        tail = f"  · {', '.join(dict.fromkeys(evs))}" if evs else ""
        lines.append(f"{prefix}{branch}{_label(r)}  {_ms(r)}ms{tail}")
        child_prefix = prefix if top else prefix + ("   " if last else "│  ")
        children = kids.get(r.get("run_id"), [])
        for i, c in enumerate(children):
            walk(c, child_prefix, i == len(children) - 1, False)

    for r in runs:
        if r.get("parent_run_id") is None or r.get("parent_run_id") not in ids:
            walk(r, "", True, True)
    return "\n".join(lines)


def format_thread_summary(summary: dict[str, Any]) -> str:
    lines = [
        f"thread_id={summary.get('thread_id')}",
        f"{'trace_id':<24}  {'call':<16}  {'stage':<18}  {'status':<16}  {'ms':>8}  {'gap_ms':>8}  {'ptok':>7}  {'ctok':>6}",
        "-" * 120,
    ]
    for t in summary.get("traces") or []:
        lines.append(
            f"{str(t['trace_id']):<24}  {str(t['name'])[:16]:<16}  {str(t['stage'])[:18]:<18}  "
            f"{str(t['status'])[:16]:<16}  {t['duration_ms']:>8}  {t['gap_ms']:>8}  "
            f"{t['input_tokens']:>7}  {t['output_tokens']:>6}"
        )
    tot = summary.get("totals") or {}
    lines.append("-" * 120)
    lines.append(
        f"traces={tot.get('traces', 0)}  busy={tot.get('duration_ms', 0)}ms  gaps={tot.get('gap_ms', 0)}ms  "
        f"wall={tot.get('wall_ms', 0)}ms  tokens={tot.get('input_tokens', 0)}+{tot.get('output_tokens', 0)}  "
        f"llm_calls={tot.get('llm_calls', 0)}"
    )
    for fb in summary.get("feedback") or []:
        lines.append(f"feedback {fb.get('target_trace_id')}  {fb.get('key')}={fb.get('value')}"
                     + (f"  {fb['comment']}" if fb.get("comment") else ""))
    return "\n".join(lines)
