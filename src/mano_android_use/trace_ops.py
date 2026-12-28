"""Inner runs for steps, device operations, and embedded checks (docs/tracing.md §5.2)."""

from __future__ import annotations

import contextvars
import functools
import inspect
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from .tracing import Run, Tracer, _STACK, current_run, current_tracer

_ROOT_ALIASES = {
    "observe": "observe",
    "launch": "launch_app",
    "tap": "tap",
    "swipe": "swipe",
    "type_text": "type_text",
    "press": "press_button",
    "explore_list": "explore_list",
    "verify_cart": "verify_cart",
}

_MERGED_EVENTS = frozenset({
    "begin_run",
    "device_fingerprint",
    "device_fingerprint_error",
    "android_run_step",
    "android_run_stop",
    "propose_step",
    "l0_step",
    "observe",
    "launch",
    "tap",
    "swipe",
    "act",
    "tap_blocked",
    "swipe_blocked",
    "act_blocked",
    "act_error",
    "explore_list",
    "verify_cart",
})

_FAILURE_REASONS = frozenset({"guard_deny", "guard_noop", "unsupported_action"})
_STEP_META = ("via", "act_class", "target_key", "guard_code", "action_fp", "action", "vlm_skipped")
_GOAL_HINT_VIAS = frozenset({"android_run", "propose_execute"})
_TARGET_LABEL: contextvars.ContextVar[str | None] = contextvars.ContextVar("mau_target_label", default=None)
_STEPS: contextvars.ContextVar["StepTrace | None"] = contextvars.ContextVar("mau_step_trace", default=None)


def active_tracer(session: Any = None) -> Tracer | None:
    tracer = current_tracer()
    if tracer is None or not tracer.enabled:
        return None
    trace_dir = getattr(session, "trace_dir", None)
    if trace_dir is not None and Path(trace_dir) != tracer.trace_dir:
        return None
    return tracer


def rel_path(tracer: Tracer, path: Any) -> str:
    if not path:
        return ""
    p = Path(str(path))
    try:
        return str(p.relative_to(tracer.trace_dir))
    except ValueError:
        return str(p)


@contextmanager
def target_label(label: str) -> Iterator[None]:
    """Name the control an action lands on, for tracing only."""
    token = _TARGET_LABEL.set(label or "")
    try:
        yield
    finally:
        _TARGET_LABEL.reset(token)


def _enclosing_goal() -> str:
    for _, run in reversed(_STACK.get()):
        if run.name in {"android_run", "stage"}:
            return str(run.inputs.get("goal") or "")
    return ""


def _label(session: Any, args: dict[str, Any], point: tuple[Any, Any] | None) -> str:
    explicit = _TARGET_LABEL.get()
    if explicit is not None:
        return explicit
    hint = str(args.get("semantic_hint") or "").strip()
    goal = _enclosing_goal()
    is_goal = args.get("via") in _GOAL_HINT_VIAS or (goal and hint and goal.startswith(hint))
    if hint and not is_goal:
        return hint
    xml = getattr(session, "last_xml", "") or ""
    if point is not None and xml:
        from .tree import label_at_point

        return label_at_point(xml, int(point[0]), int(point[1]))
    return ""


def _device_inputs(name: str, session: Any, a: dict[str, Any]) -> dict[str, Any]:
    if name == "tap":
        xy = [a["x"], a["y"]]
        out: dict[str, Any] = {"xy": xy}
        label = _label(session, a, (a["x"], a["y"]))
    elif name == "swipe":
        out = {"from": [a["x1"], a["y1"]], "to": [a["x2"], a["y2"]], "swipe_ms": a["duration_ms"]}
        label = _label(session, a, (a["x1"], a["y1"]))
    elif name == "type_text":
        out = {"text": a["text"]}
        label = _label(session, a, None)
    elif name == "press":
        return {"button": str(a["button"] or "").upper()}
    elif name == "launch":
        return {"package": a["package"], "cold": bool(a["cold"])}
    else:
        mode = a.get("capture_mode") or session.capture_mode_for_detail(a["detail"])
        return {"capture_mode": mode}
    if label:
        out["target_label"] = label
    return out


def _owner_via() -> str:
    for _, owner in reversed(_STACK.get()):
        if owner.name in {"android_run", "stage"}:
            return "android_run"
    return ""


def _device_outputs(tracer: Tracer, run: Run, name: str, a: dict[str, Any], out: dict[str, Any]) -> None:
    if name == "observe":
        bd = out.get("observe_breakdown") or {}
        run.inputs["capture_mode"] = out.get("capture_mode") or run.inputs.get("capture_mode")
        for key in ("package", "summary", "summary_stale", "stability"):
            run.outputs[key] = out.get(key)
        if out.get("screenshot_path"):
            run.outputs["screenshot"] = rel_path(tracer, out["screenshot_path"])
        if out.get("xml_path"):
            run.outputs["xml"] = rel_path(tracer, out["xml_path"])
        for key in ("observe_backend", "screenshot_ms", "xml_ms", "skew_ms", "capture_attempt", "degraded_from"):
            if key in bd:
                run.metadata[key] = bd[key]
        return
    ok = bool(out.get("ok"))
    run.outputs["ok"] = ok
    if name == "launch" and out.get("mode"):
        run.outputs["mode"] = out["mode"]
    via = a.get("via")
    if not via:
        via = "l0_direct" if run.parent_run_id is None else (_owner_via() or "")
    run.metadata["via"] = via
    if name == "launch":
        run.metadata["act_ms"] = a.get("_elapsed_ms", 0) if ok else 0
    else:
        run.metadata["act_ms"] = int(out.get("act_ms") or 0)
    if ok:
        return
    code = str(out.get("code") or "")
    if out.get("allow") is False:
        run.skip(code)
    else:
        run.fail(code or "ACT_ERROR", out.get("reason") or code or "failed", "device")


def _check_outputs(tracer: Tracer, run: Run, out: dict[str, Any]) -> None:
    for key in ("ok", "status", "code", "reason", "hit", "swipes", "matched", "missing",
                "forbidden_hits", "cart_count", "surface_guess", "dirty"):
        if key in out and out[key] not in (None, ""):
            run.outputs[key] = out[key]
    refs = out.get("evidence_refs")
    if isinstance(refs, dict) and refs:
        run.outputs["evidence_refs"] = {k: rel_path(tracer, v) for k, v in refs.items()}


def _op(name: str, run_type: str, make_inputs: Callable[..., dict[str, Any]],
        write_outputs: Callable[..., None], error_source: str) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    def decorate(fn: Callable[..., Any]) -> Callable[..., Any]:
        sig = inspect.signature(fn)

        @functools.wraps(fn)
        def wrapper(session: Any, *args: Any, **kwargs: Any) -> Any:
            tracer = active_tracer(session)
            if tracer is None:
                return fn(session, *args, **kwargs)
            try:
                bound = sig.bind(session, *args, **kwargs)
                bound.apply_defaults()
                a = dict(bound.arguments)
                inputs = make_inputs(session, a)
            except Exception:  # noqa: BLE001
                return fn(session, *args, **kwargs)
            parent = current_run()
            reuse = (
                parent is not None
                and parent.parent_run_id is None
                and parent.name == _ROOT_ALIASES.get(name)
                and not getattr(parent, "_op_claimed", False)
            )
            t0 = time.perf_counter()
            if reuse:
                parent._op_claimed = True  # type: ignore[attr-defined]
                parent.inputs.update(inputs)
                out = fn(session, *args, **kwargs)
                a["_elapsed_ms"] = int((time.perf_counter() - t0) * 1000)
                _safe(write_outputs, tracer, parent, a, out)
                return out
            with tracer.run(name, run_type, inputs=inputs, error_source=error_source) as run:
                out = fn(session, *args, **kwargs)
                a["_elapsed_ms"] = int((time.perf_counter() - t0) * 1000)
                _safe(write_outputs, tracer, run, a, out)
                return out

        return wrapper

    return decorate


def _safe(fn: Callable[..., Any], *args: Any) -> None:
    try:
        fn(*args)
    except Exception:  # noqa: BLE001 — tracing must never break the caller
        pass


def traced_device(name: str) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    return _op(
        name,
        "tool",
        lambda s, a: _device_inputs(name, s, a),
        lambda t, r, a, o: _device_outputs(t, r, name, a, o),
        "device",
    )


def traced_check(name: str, *keys: str) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    def make_inputs(_s: Any, a: dict[str, Any]) -> dict[str, Any]:
        out = {}
        for key in keys:
            value = a.get(key)
            if hasattr(value, "to_dict"):
                value = value.to_dict()
            out[key] = value
        return out

    return _op(name, "chain", make_inputs, lambda t, r, a, o: _check_outputs(t, r, o), "policy")


@contextmanager
def trace_ui_refresh(session: Any) -> Iterator[Run | None]:
    tracer = active_tracer(session)
    if tracer is None:
        yield None
        return
    with tracer.run("ui_refresh", "tool", error_source="device") as run:
        yield run


def forward_event(session: Any, row: dict[str, Any]) -> None:
    """Route one legacy journal row into the open trace."""
    tracer = active_tracer(session)
    if tracer is None:
        return
    try:
        event = str(row.get("event") or "")
        if not event:
            return
        run = current_run()
        if event == "android_run_stop":
            for _, owner in reversed(_STACK.get()):
                if owner.name in {"android_run", "stage"}:
                    owner.outputs["status"] = row.get("status")
                    if row.get("reason"):
                        owner.outputs["reason"] = row["reason"]
                    break
            if run is not None and run.name == "step":
                run.outputs["stop"] = row.get("status")
                if row.get("reason") == "observe_failed":
                    run.fail("OBSERVE_FAILED", row.get("error") or "observe failed", "device")
            return
        if event == "device_fingerprint_error":
            for _, owner in _STACK.get():
                if owner.parent_run_id is None:
                    owner.fail("FINGERPRINT_ERROR", row.get("error") or event, "device")
                    break
            return
        if event == "propose_step" and run is not None:
            run.metadata["model"] = row.get("model") or run.metadata.get("model", "")
            run.metadata["via"] = row.get("via")
            if row.get("action"):
                run.outputs["action"] = row["action"]
            return
        if event in _MERGED_EVENTS:
            return
        data = {k: v for k, v in row.items() if k not in {"event", "ts_ms", "run_id"}}
        tracer.event(event, **data)
    except Exception:  # noqa: BLE001
        pass


def _is_failure(reason: str) -> bool:
    return reason in _FAILURE_REASONS or reason.startswith("act_verify")


class StepTrace:
    """Holds the open ``step`` run across the android_run loop body."""

    def __init__(self, tracer: Tracer) -> None:
        self.tracer = tracer
        self._cm: Any = None
        self.run: Run | None = None
        self.entry: dict[str, Any] | None = None

    def begin(self, step: int) -> None:
        self.end()
        self._cm = self.tracer.run("step", "chain", metadata={"step": step, "via": "android_run"})
        self.run = self._cm.__enter__()
        self.entry = None

    def bind(self, entry: dict[str, Any]) -> None:
        self.entry = entry

    def _fill(self) -> None:
        run, entry = self.run, self.entry
        if run is None or entry is None:
            return
        span = entry.get("timing") if isinstance(entry.get("timing"), dict) else {}
        for key in _STEP_META:
            value = span.get(key)
            if value not in (None, ""):
                run.metadata[key] = value
        if span.get("model"):
            run.metadata["model"] = span["model"]
        reason = str(entry.get("skip_reason") or span.get("skip_reason") or "")
        if reason:
            run.metadata["failure_reason" if _is_failure(reason) else "skip_reason"] = reason
        if entry.get("stop"):
            run.outputs["stop"] = entry["stop"]
        execution = entry.get("execution")
        if isinstance(execution, dict):
            run.outputs["ok"] = bool(execution.get("ok"))
            if execution.get("code"):
                run.outputs["code"] = execution["code"]

    def end(self, exc: BaseException | None = None) -> None:
        cm, self._cm = self._cm, None
        if cm is None:
            return
        _safe(self._fill)
        self.run = None
        self.entry = None
        if exc is None:
            cm.__exit__(None, None, None)
        else:
            cm.__exit__(type(exc), exc, exc.__traceback__)


def stamp_thread(session: Any, result: Any) -> Any:
    thread_id = getattr(session, "thread_id", "")
    if isinstance(thread_id, str) and thread_id and hasattr(result, "thread_id"):
        result.thread_id = thread_id
    return result


def with_steps(fn: Callable[..., Any]) -> Callable[..., Any]:
    """Guarantee the last step run closes even if android_run raises."""

    @functools.wraps(fn)
    def wrapper(session: Any, *args: Any, **kwargs: Any) -> Any:
        tracer = active_tracer(session)
        if tracer is None:
            return stamp_thread(session, fn(session, *args, **kwargs))
        steps = StepTrace(tracer)
        token = _STEPS.set(steps)
        try:
            return stamp_thread(session, fn(session, *args, **kwargs))
        except BaseException as exc:
            steps.end(exc)
            raise
        finally:
            steps.end()
            _STEPS.reset(token)

    return wrapper


def step_begin(step: int) -> None:
    steps = _STEPS.get()
    if steps is not None:
        steps.begin(step)


def step_bind(entry: dict[str, Any]) -> None:
    steps = _STEPS.get()
    if steps is not None:
        steps.bind(entry)


def step_end() -> None:
    steps = _STEPS.get()
    if steps is not None:
        steps.end()
