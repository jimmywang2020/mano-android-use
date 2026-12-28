"""Local android_run step traces: trace.jsonl (or legacy journal) → cost and CLI summary."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .tracing import (
    DEFAULT_TRACES_DIR,
    TRACE_FILE,
    TRACE_FILES,
    current_tracer,
    is_trace_dir,
    list_trace_dirs,
    normalize_legacy_row,
    read_legacy_journal,
    read_trace_records,
)
from .trace_cost import live_steps, load_trace_steps


EVENT_STEP = "android_run_step"
EVENT_PROPOSE_STEP = "propose_step"
EVENT_L0_STEP = "l0_step"
SPAN_EVENTS = frozenset({EVENT_STEP, EVENT_PROPOSE_STEP, EVENT_L0_STEP})

_MS_KEYS = ("observe_ms", "grounder_ms", "act_ms", "step_ms")
_TOKEN_KEYS = ("prompt_tokens", "completion_tokens")


def build_step_span(
    *,
    step: int,
    model: str,
    observe_ms: int,
    grounder_ms: int,
    act_ms: int,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    grounder_calls: int = 0,
    action: str = "",
    via: str = "android_run",
    event: str = EVENT_STEP,
    vlm_skipped: bool = False,
    skip_reason: str = "",
    observe_breakdown: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Normalize one step span for history + journal."""
    observe_ms = max(0, int(observe_ms))
    grounder_ms = max(0, int(grounder_ms))
    act_ms = max(0, int(act_ms))
    ev = event if event in SPAN_EVENTS else EVENT_STEP
    out = {
        "event": ev,
        "step": int(step),
        "model": model or "",
        "observe_ms": observe_ms,
        "grounder_ms": grounder_ms,
        "act_ms": act_ms,
        "step_ms": observe_ms + grounder_ms + act_ms,
        "prompt_tokens": max(0, int(prompt_tokens)),
        "completion_tokens": max(0, int(completion_tokens)),
        "grounder_calls": max(0, int(grounder_calls)),
        "action": action or "",
        "via": via or "android_run",
        "vlm_skipped": bool(vlm_skipped),
    }
    if skip_reason:
        out["skip_reason"] = str(skip_reason)
    if isinstance(observe_breakdown, dict) and observe_breakdown:
        out["observe_screenshot_ms"] = int(observe_breakdown.get("screenshot_ms") or 0)
        out["observe_xml_ms"] = int(observe_breakdown.get("xml_ms") or 0)
        modes = observe_breakdown.get("modes")
        if isinstance(modes, list) and modes:
            out["observe_modes"] = [str(m) for m in modes]
        final_mode = observe_breakdown.get("final_mode") or (
            modes[-1] if isinstance(modes, list) and modes else ""
        )
        if final_mode:
            out["observe_mode"] = str(final_mode)
        backend = observe_breakdown.get("observe_backend") or observe_breakdown.get(
            "final_backend"
        )
        if backend:
            out["observe_backend"] = str(backend)
    return out


def load_step_spans(trace_dir: Path | str) -> list[dict[str, Any]]:
    """Load timing rows from trace.jsonl, else a legacy journal.jsonl."""
    traced = load_trace_steps(trace_dir)
    if traced:
        return traced
    return [row for row in read_legacy_journal(trace_dir) if row.get("event") in SPAN_EVENTS]


def spans_from_history(history: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Fallback: collect timing dicts attached to android_run history entries."""
    out: list[dict[str, Any]] = []
    for entry in history or []:
        timing = entry.get("timing")
        if isinstance(timing, dict) and timing.get("event") in SPAN_EVENTS:
            out.append(dict(timing))
        elif isinstance(timing, dict) and any(k in timing for k in _MS_KEYS):
            row = dict(timing)
            row.setdefault("event", EVENT_STEP)
            out.append(row)
    return out


def _via_bucket(row: dict[str, Any]) -> str:
    via = str(row.get("via") or "")
    ev = str(row.get("event") or "")
    if via in {
        "android_run",
        "propose",
        "l0_direct",
        "propose_execute",
        "tree_shortcut",
        "unchanged_recover",
    }:
        return via
    if ev == EVENT_PROPOSE_STEP:
        return "propose"
    if ev == EVENT_L0_STEP:
        return "l0_direct"
    return via or "android_run"


def aggregate_totals(steps: list[dict[str, Any]]) -> dict[str, Any]:
    totals: dict[str, Any] = {
        "steps": len(steps),
        "observe_ms": 0,
        "grounder_ms": 0,
        "act_ms": 0,
        "step_ms": 0,
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "grounder_calls": 0,
        "vlm_skipped": 0,
        "observe_screenshot_ms": 0,
        "observe_xml_ms": 0,
        "by_via": {},
        "by_observe_mode": {},
        "by_observe_backend": {},
    }
    for row in steps:
        for key in _MS_KEYS:
            totals[key] += int(row.get(key) or 0)
        for key in _TOKEN_KEYS:
            totals[key] += int(row.get(key) or 0)
        totals["grounder_calls"] += int(row.get("grounder_calls") or 0)
        totals["observe_screenshot_ms"] += int(row.get("observe_screenshot_ms") or 0)
        totals["observe_xml_ms"] += int(row.get("observe_xml_ms") or 0)
        if row.get("vlm_skipped"):
            totals["vlm_skipped"] += 1
        modes = row.get("observe_modes")
        if isinstance(modes, list):
            for m in modes:
                key = str(m or "")
                if key:
                    totals["by_observe_mode"][key] = int(totals["by_observe_mode"].get(key) or 0) + 1
        elif row.get("observe_mode"):
            key = str(row.get("observe_mode"))
            totals["by_observe_mode"][key] = int(totals["by_observe_mode"].get(key) or 0) + 1
        backend = str(row.get("observe_backend") or "").strip()
        if backend:
            totals["by_observe_backend"][backend] = (
                int(totals["by_observe_backend"].get(backend) or 0) + 1
            )
        bucket = _via_bucket(row)
        slot = totals["by_via"].setdefault(
            bucket,
            {"steps": 0, "step_ms": 0, "prompt_tokens": 0, "completion_tokens": 0},
        )
        slot["steps"] += 1
        slot["step_ms"] += int(row.get("step_ms") or 0)
        slot["prompt_tokens"] += int(row.get("prompt_tokens") or 0)
        slot["completion_tokens"] += int(row.get("completion_tokens") or 0)
    return totals


def build_trace_doc(
    *,
    trace_id: str,
    goal: str,
    status: str,
    model: str,
    steps: list[dict[str, Any]],
    trace_dir: str | None = None,
) -> dict[str, Any]:
    return {
        "trace_id": trace_id,
        "goal": goal,
        "status": status,
        "model": model,
        "trace_dir": trace_dir or "",
        "totals": aggregate_totals(steps),
        "steps": steps,
    }


def write_trace(
    trace_dir: Path | str,
    *,
    trace_id: str,
    goal: str,
    status: str,
    model: str,
    history: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build the trace doc; persist trace.json only when no trace.jsonl is being written."""
    trace_dir = Path(trace_dir)
    trace_dir.mkdir(parents=True, exist_ok=True)
    steps = load_step_spans(trace_dir)
    if not steps:
        steps = spans_from_history(history)
    doc = build_trace_doc(
        trace_id=trace_id,
        goal=goal,
        status=status,
        model=model,
        steps=steps,
        trace_dir=str(trace_dir),
    )
    tracer = current_tracer()
    live = tracer is not None and tracer.enabled and tracer.trace_dir == trace_dir
    if live or (trace_dir / TRACE_FILE).is_file():
        return doc
    path = trace_dir / "trace.json"
    path.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return doc


_ORCHESTRATION_EVENTS = frozenset({"begin_run", "android_run_step", "android_run_stop"})


def _is_orchestration_trace(path: Path) -> bool:
    if (path / "trace.json").is_file():
        return True
    trace = path / TRACE_FILE
    if trace.is_file():
        try:
            with trace.open(encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    if '"step"' not in line and '"stage"' not in line and "android_run" not in line:
                        continue
                    try:
                        row = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if isinstance(row, dict) and row.get("kind") == "run" and row.get("name") in {
                        "step", "stage", "android_run", "android_run_plan"
                    }:
                        return True
        except OSError:
            pass
    journal = path / "journal.jsonl"
    if not journal.is_file():
        return False
    try:
        with journal.open(encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if "begin_run" not in line and "android_run_" not in line:
                    continue
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(row, dict) and row.get("event") in _ORCHESTRATION_EVENTS:
                    return True
    except OSError:
        return False
    return False


def _newest(candidates: list[Path]) -> Path:
    """Newest android_run / plan trace; fall back to the newest trace of any kind."""
    ordered = sorted(candidates, key=lambda p: p.stat().st_mtime, reverse=True)
    for path in ordered:
        if _is_orchestration_trace(path):
            return path
    return ordered[0]


def resolve_trace_target(
    target: str | Path | None,
    *,
    traces_root: str | Path = DEFAULT_TRACES_DIR,
    legacy_root: str | Path | None = None,
) -> Path:
    """Resolve a trace dir from a path, a bare trace_id, or empty for the newest run."""
    roots = [Path(traces_root)]
    if legacy_root is not None and Path(legacy_root) not in roots:
        roots.append(Path(legacy_root))

    if target:
        path = Path(target).expanduser()
        if path.is_file():
            return path.parent if path.name in TRACE_FILES else path
        if path.is_dir():
            if not is_trace_dir(path):
                nested = [p for p in path.iterdir() if p.is_dir() and is_trace_dir(p)]
                if nested:
                    return _newest(nested)
            return path
        name = str(target)
        if Path(name).name == name and name not in {".", ".."}:
            for root in roots:
                if not root.is_dir():
                    continue
                direct = root / name
                if direct.is_dir() and is_trace_dir(direct):
                    return direct
                for child in root.iterdir():
                    nested_dir = child / name
                    if child.is_dir() and nested_dir.is_dir():
                        return nested_dir
                if direct.is_dir():
                    return direct
        raise FileNotFoundError(f"trace target not found: {target}")

    existing = [root for root in roots if root.is_dir()]
    if not existing:
        raise FileNotFoundError(f"traces root not found: {roots[0]}")
    candidates = [p for root in existing for p in list_trace_dirs(root)]
    if not candidates:
        raise FileNotFoundError(f"no trace dirs under {roots[0]}")
    return _newest(candidates)


def load_trace(trace_dir: Path | str) -> dict[str, Any]:
    """Prefer trace.jsonl; else trace.json; else rebuild from journal only."""
    trace_dir = Path(trace_dir)
    path = trace_dir / "trace.json"
    traced = load_trace_steps(trace_dir)
    if traced or ((trace_dir / TRACE_FILE).is_file() and not path.is_file()
                  and not (trace_dir / "journal.jsonl").is_file()):
        runs = [r for r in read_trace_records(trace_dir) if r.get("kind") == "run"]
        root = next((r for r in runs if r.get("parent_run_id") is None), {})
        prior = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        inputs, outputs, meta = (root.get(k) or {} for k in ("inputs", "outputs", "metadata"))
        stage_goal = next((str((r.get("inputs") or {}).get("goal") or "") for r in reversed(runs)
                           if r.get("name") == "stage"), "")
        step_stop = next((str((r.get("outputs") or {})["stop"]) for r in reversed(runs)
                          if r.get("name") == "step" and (r.get("outputs") or {}).get("stop")), "")
        return build_trace_doc(
            trace_id=str(root.get("trace_id") or trace_dir.name),
            goal=str(inputs.get("goal") or inputs.get("instruction") or prior.get("goal") or stage_goal),
            status=str(outputs.get("status") or prior.get("status") or ("" if root else step_stop)),
            model=str(meta.get("model") or prior.get("model") or ""),
            steps=traced,
            trace_dir=str(trace_dir),
        )
    if path.is_file():
        doc = normalize_legacy_row(json.loads(path.read_text(encoding="utf-8")))
        if isinstance(doc.get("steps"), list):
            doc["steps"] = [
                normalize_legacy_row(row) if isinstance(row, dict) else row for row in doc["steps"]
            ]
        return doc
    steps = load_step_spans(trace_dir)
    return build_trace_doc(
        trace_id=trace_dir.name,
        goal="",
        status="",
        model="",
        steps=steps,
        trace_dir=str(trace_dir),
    )


def format_trace_table(doc: dict[str, Any]) -> str:
    steps = list(doc.get("steps") or [])
    totals = doc.get("totals") or aggregate_totals(steps)
    lines = [
        f"trace_id={doc.get('trace_id') or ''}  status={doc.get('status') or ''}  model={doc.get('model') or ''}",
        f"goal={doc.get('goal') or ''}",
        "",
        f"{'step':>4}  {'obs_ms':>8}  {'vlm_ms':>8}  {'act_ms':>8}  {'step_ms':>8}  "
        f"{'ptok':>6}  {'ctok':>6}  {'via':<16}  action",
        "-" * 96,
    ]
    for row in steps:
        lines.append(
            f"{int(row.get('step') or 0):>4}  "
            f"{int(row.get('observe_ms') or 0):>8}  "
            f"{int(row.get('grounder_ms') or 0):>8}  "
            f"{int(row.get('act_ms') or 0):>8}  "
            f"{int(row.get('step_ms') or 0):>8}  "
            f"{int(row.get('prompt_tokens') or 0):>6}  "
            f"{int(row.get('completion_tokens') or 0):>6}  "
            f"{str(row.get('via') or ''):<16}  "
            f"{row.get('action') or ''}"
        )
    lines.append("-" * 96)
    lines.append(
        f"{'tot':>4}  "
        f"{int(totals.get('observe_ms') or 0):>8}  "
        f"{int(totals.get('grounder_ms') or 0):>8}  "
        f"{int(totals.get('act_ms') or 0):>8}  "
        f"{int(totals.get('step_ms') or 0):>8}  "
        f"{int(totals.get('prompt_tokens') or 0):>6}  "
        f"{int(totals.get('completion_tokens') or 0):>6}  "
        f"{'':16}  "
        f"steps={int(totals.get('steps') or 0)}"
    )
    by_via = totals.get("by_via") or {}
    if by_via:
        bits = [
            f"{k}:{int(v.get('steps') or 0)}/{_fmt_ms(int(v.get('step_ms') or 0))}"
            for k, v in sorted(by_via.items())
            if isinstance(v, dict)
        ]
        lines.append("by_via  " + "  ".join(bits))
    return "\n".join(lines)


def trace_summary_from_doc(doc: dict[str, Any]) -> dict[str, Any]:
    totals = doc.get("totals") or aggregate_totals(list(doc.get("steps") or []))
    return {
        "step_ms_total": int(totals.get("step_ms") or 0),
        "observe_ms_total": int(totals.get("observe_ms") or 0),
        "grounder_ms_total": int(totals.get("grounder_ms") or 0),
        "act_ms_total": int(totals.get("act_ms") or 0),
        "prompt_tokens": int(totals.get("prompt_tokens") or 0),
        "completion_tokens": int(totals.get("completion_tokens") or 0),
        "steps": int(totals.get("steps") or 0),
    }


def _pct(part: int, whole: int) -> float:
    if whole <= 0:
        return 0.0
    return round(100.0 * part / whole, 1)


def _fmt_ms(ms: int) -> str:
    ms = max(0, int(ms))
    if ms < 1000:
        return f"{ms}ms"
    return f"{ms / 1000:.1f}s"


def cost_report_from_doc(doc: dict[str, Any]) -> dict[str, Any]:
    """Host-facing breakdown: who spent time/tokens (observe / VLM / act)."""
    steps = list(doc.get("steps") or [])
    totals = doc.get("totals") if isinstance(doc.get("totals"), dict) else None
    if totals is None:
        totals = aggregate_totals(steps)
    obs = int(totals.get("observe_ms") or 0)
    vlm = int(totals.get("grounder_ms") or 0)
    act = int(totals.get("act_ms") or 0)
    total = int(totals.get("step_ms") or (obs + vlm + act))
    ptok = int(totals.get("prompt_tokens") or 0)
    ctok = int(totals.get("completion_tokens") or 0)
    n = int(totals.get("steps") or len(steps))
    by_via = totals.get("by_via") if isinstance(totals.get("by_via"), dict) else {}
    if not by_via:
        by_via = aggregate_totals(steps).get("by_via") or {}

    shot_ms = int(totals.get("observe_screenshot_ms") or 0)
    xml_ms = int(totals.get("observe_xml_ms") or 0)
    by_mode = totals.get("by_observe_mode") if isinstance(totals.get("by_observe_mode"), dict) else {}
    by_phase = {
        "observe": {
            "ms": obs,
            "pct": _pct(obs, total),
            "what": "Device capture (android_run: full every step; backend adb|u2)",
            "screenshot_ms": shot_ms,
            "xml_ms": xml_ms,
            "by_mode": dict(by_mode) if by_mode else {},
            "by_backend": dict(totals.get("by_observe_backend") or {}),
        },
        "grounder": {
            "ms": vlm,
            "pct": _pct(vlm, total),
            "what": "VLM propose (main token consumer)",
            "prompt_tokens": ptok,
            "completion_tokens": ctok,
        },
        "act": {
            "ms": act,
            "pct": _pct(act, total),
            "what": "tap / swipe / type / press via L0",
        },
    }
    vlm_skipped = int(totals.get("vlm_skipped") or 0)
    if not vlm_skipped:
        vlm_skipped = sum(1 for row in steps if row.get("vlm_skipped"))
    step_rows = [
        {
            "step": int(row.get("step") or 0),
            "action": str(row.get("action") or ""),
            "via": str(row.get("via") or ""),
            "vlm_skipped": bool(row.get("vlm_skipped")),
            "skip_reason": str(row.get("skip_reason") or ""),
            "observe_ms": int(row.get("observe_ms") or 0),
            "grounder_ms": int(row.get("grounder_ms") or 0),
            "act_ms": int(row.get("act_ms") or 0),
            "step_ms": int(row.get("step_ms") or 0),
            "prompt_tokens": int(row.get("prompt_tokens") or 0),
            "completion_tokens": int(row.get("completion_tokens") or 0),
        }
        for row in steps
    ]
    dominant = max(
        (("observe", obs), ("grounder", vlm), ("act", act)),
        key=lambda x: x[1],
    )[0]
    bypass_ms = sum(
        int((by_via.get(k) or {}).get("step_ms") or 0)
        for k in ("propose", "l0_direct", "propose_execute", "tree_shortcut", "unchanged_recover")
    )
    narrative = (
        f"Total {_fmt_ms(total)} across {n} step(s). "
        f"Breakdown: observe {_fmt_ms(obs)} ({by_phase['observe']['pct']}%), "
        f"grounder/VLM {_fmt_ms(vlm)} ({by_phase['grounder']['pct']}%), "
        f"act {_fmt_ms(act)} ({by_phase['act']['pct']}%). "
        f"Tokens: {ptok} prompt + {ctok} completion (grounder only). "
        f"Dominant: {dominant}."
    )
    if vlm_skipped:
        narrative += f" VLM skipped on {vlm_skipped} step(s)."
    guard_noop = sum(1 for row in steps if str(row.get("skip_reason") or "") == "guard_noop")
    guard_deny = sum(1 for row in steps if str(row.get("skip_reason") or "") == "guard_deny")
    if guard_noop or guard_deny:
        narrative += f" Guard: noop×{guard_noop}, deny×{guard_deny}."
    if bypass_ms > 0:
        narrative += f" Includes bypass via propose/L0/tree/recover: {_fmt_ms(bypass_ms)}."
    by_backend = totals.get("by_observe_backend") if isinstance(totals.get("by_observe_backend"), dict) else {}
    if shot_ms or xml_ms or by_mode or by_backend:
        mode_bits = ",".join(f"{k}×{v}" for k, v in sorted(by_mode.items())) if by_mode else ""
        backend_bits = (
            ",".join(f"{k}×{v}" for k, v in sorted(by_backend.items())) if by_backend else ""
        )
        narrative += (
            f" Observe split: screenshot {_fmt_ms(shot_ms)}, xml {_fmt_ms(xml_ms)}"
            + (f" (modes {mode_bits})" if mode_bits else "")
            + (f" (backends {backend_bits})" if backend_bits else "")
            + "."
        )
    from .kpi import kpis_from_spans, kpi_narrative

    kpis = kpis_from_spans(steps)
    kn = kpi_narrative(kpis)
    if kn:
        narrative += " " + kn
    return {
        "total_ms": total,
        "steps": n,
        "prompt_tokens": ptok,
        "completion_tokens": ctok,
        "grounder_calls": int(totals.get("grounder_calls") or 0),
        "vlm_skipped": vlm_skipped,
        "by_phase": by_phase,
        "by_via": by_via,
        "dominant_phase": dominant,
        "per_step": step_rows,
        "kpis": kpis,
        "narrative": narrative,
    }


def cost_report_from_trace(session: Any, history: list[dict[str, Any]] | None) -> dict[str, Any]:
    """cost_report from the open trace's runs; history is the fallback without one."""
    live = live_steps(session)
    if live is None or (not live[0] and spans_from_history(history)):
        return cost_report_from_history(history)
    steps, elapsed = live
    totals = aggregate_totals(steps)
    totals["step_ms"] = max(int(totals["step_ms"]), elapsed)
    return cost_report_from_history(history, steps=steps, totals=totals)


def cost_report_from_history(
    history: list[dict[str, Any]] | None,
    *,
    steps: list[dict[str, Any]] | None = None,
    totals: dict[str, Any] | None = None,
) -> dict[str, Any]:
    from .kpi import kpis_from_history, kpis_from_spans, kpi_narrative, merge_kpi_views

    if steps is None:
        steps = spans_from_history(history)
    if totals is None:
        totals = aggregate_totals(steps)
    report = cost_report_from_doc({"steps": steps, "totals": totals})
    kpis = merge_kpi_views(kpis_from_history(history), kpis_from_spans(steps))
    report["kpis"] = kpis
    # Replace span-only KPI clause with merged narrative bits
    base = str(report.get("narrative") or "")
    # Drop trailing "KPIs: …" from span-only pass if present, then append merged.
    if " KPIs: " in base:
        base = base.split(" KPIs: ", 1)[0].rstrip()
        if not base.endswith("."):
            base += "."
    kn = kpi_narrative(kpis)
    if kn:
        report["narrative"] = base + (" " if base else "") + kn
    return report


def plan_cost_report(stage_rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Aggregate per-stage cost_report from PlanResult.stages rows."""
    stages_out: list[dict[str, Any]] = []
    total_ms = 0
    ptok = 0
    ctok = 0
    obs = vlm = act = 0
    for row in stage_rows:
        sid = str(row.get("id") or "")
        result = row.get("result") if isinstance(row.get("result"), dict) else {}
        cr = result.get("cost_report") if isinstance(result, dict) else None
        if not isinstance(cr, dict):
            hist = result.get("history") if isinstance(result, dict) else None
            cr = cost_report_from_history(hist if isinstance(hist, list) else [])
        stages_out.append(
            {
                "id": sid,
                "status": result.get("status") if isinstance(result, dict) else "",
                "goal": row.get("goal") or (result.get("goal") if isinstance(result, dict) else ""),
                "total_ms": int(cr.get("total_ms") or 0),
                "prompt_tokens": int(cr.get("prompt_tokens") or 0),
                "completion_tokens": int(cr.get("completion_tokens") or 0),
                "dominant_phase": cr.get("dominant_phase") or "",
                "by_phase": cr.get("by_phase") or {},
                "narrative": cr.get("narrative") or "",
            }
        )
        total_ms += int(cr.get("total_ms") or 0)
        ptok += int(cr.get("prompt_tokens") or 0)
        ctok += int(cr.get("completion_tokens") or 0)
        bp = cr.get("by_phase") or {}
        obs += int((bp.get("observe") or {}).get("ms") or 0)
        vlm += int((bp.get("grounder") or {}).get("ms") or 0)
        act += int((bp.get("act") or {}).get("ms") or 0)

    by_phase = {
        "observe": {"ms": obs, "pct": _pct(obs, total_ms), "what": "ADB screenshot + accessibility tree"},
        "grounder": {
            "ms": vlm,
            "pct": _pct(vlm, total_ms),
            "what": "VLM propose (main token consumer)",
            "prompt_tokens": ptok,
            "completion_tokens": ctok,
        },
        "act": {"ms": act, "pct": _pct(act, total_ms), "what": "tap / swipe / type / press via L0"},
    }
    dominant = max(
        (("observe", obs), ("grounder", vlm), ("act", act)),
        key=lambda x: x[1],
    )[0]
    stage_bits = ", ".join(
        f"{s['id']} {_fmt_ms(int(s['total_ms']))}" for s in stages_out
    ) or "(none)"
    narrative = (
        f"Plan total {_fmt_ms(total_ms)} over {len(stages_out)} stage(s) [{stage_bits}]. "
        f"Phases: observe {_fmt_ms(obs)} ({by_phase['observe']['pct']}%), "
        f"grounder/VLM {_fmt_ms(vlm)} ({by_phase['grounder']['pct']}%), "
        f"act {_fmt_ms(act)} ({by_phase['act']['pct']}%). "
        f"Tokens: {ptok} prompt + {ctok} completion. Dominant: {dominant}."
    )
    return {
        "total_ms": total_ms,
        "prompt_tokens": ptok,
        "completion_tokens": ctok,
        "by_phase": by_phase,
        "dominant_phase": dominant,
        "stages": stages_out,
        "narrative": narrative,
    }
