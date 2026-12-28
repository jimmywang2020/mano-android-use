"""Open one trace per MCP tool or CLI command (docs/tracing.md §5.1)."""

from __future__ import annotations

import functools
import inspect
import json
import os
import subprocess
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from importlib import metadata as importlib_metadata
from pathlib import Path
from typing import Any

from .grounder import DEFAULT_MODEL
from .tracing import (
    Run,
    Tracer,
    current_run,
    current_tracer,
    new_thread_id,
    resolve_trace_mode,
    validate_thread_id,
)

TRACE_PARAMS = ("thread_id", "stage", "new_thread")

ROOT_RUN_TYPES = {
    "android_run": "chain",
    "android_run_plan": "chain",
    "explore_list": "chain",
    "verify_cart": "chain",
    "commit_slot": "chain",
    "propose_action": "chain",
    "find": "chain",
    "observe": "tool",
    "launch_app": "tool",
    "tap": "tool",
    "swipe": "tool",
    "type_text": "tool",
    "press_button": "tool",
}

CLI_ROOTS = {
    "run": "android_run",
    "run-plan": "android_run_plan",
    "explore-list": "explore_list",
    "verify-cart": "verify_cart",
    "commit-slot": "commit_slot",
    "propose": "propose_action",
    "find": "find",
    "observe": "observe",
    "launch": "launch_app",
    "tap": "tap",
    "type": "type_text",
    "press": "press_button",
}

_CONFIG_KEYS = (
    "MAU_OBSERVE_BACKEND",
    "MAU_STUCK_SAME_SUMMARY",
    "MAU_HEURISTIC_STUCK",
    "MAU_AUTO_BACK_RECOVER",
    "MAU_NO_PROGRESS_K",
    "MAU_UI_REFRESH_MAX_AGE_MS",
    "MAU_ALLOW_PROPOSE_EXECUTE",
    "MAU_PACKAGE_ALLOWLIST",
)
_OUTPUT_KEYS = ("status", "reason", "steps", "ok", "code", "package", "summary", "plan_id", "failed_stage_id")
_SKIP_CODES = frozenset({"BLOCKED_BY_POLICY", "NEED_HUMAN", "L0_BLOCKED_AFTER_STUCK"})
_REPO_ROOT = Path(__file__).resolve().parents[2]


@functools.lru_cache(maxsize=1)
def _build_info() -> dict[str, str]:
    info: dict[str, str] = {}
    try:
        info["mau_version"] = importlib_metadata.version("mano-android-use")
    except importlib_metadata.PackageNotFoundError:
        info["mau_version"] = ""
    try:
        out = subprocess.run(
            ["git", "-C", str(_REPO_ROOT), "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
        if out.returncode == 0 and out.stdout.strip():
            info["git_commit"] = out.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return info


def summarize_progress(progress: Any) -> dict[str, Any]:
    if isinstance(progress, str):
        text = progress.strip()
        if not text:
            return {}
        try:
            progress = json.loads(text)
        except json.JSONDecodeError:
            return {"invalid": True}
    if not isinstance(progress, dict):
        return {}
    out: dict[str, Any] = {}
    for key in ("completed_slots", "verified_slots", "pending_verify"):
        if progress.get(key):
            out[key] = progress[key]
    active = progress.get("active_slot")
    if isinstance(active, dict):
        active = active.get("id") or active.get("slot_id")
    if isinstance(active, str) and active:
        out["active_slot"] = active
    world = progress.get("world")
    if isinstance(world, dict):
        picked = {k: world[k] for k in ("sku_keys", "cart_count") if k in world}
        if picked:
            out["world"] = picked
    return out


def _call_inputs(args: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in args.items():
        if key == "progress_json":
            summary = summarize_progress(value)
            if summary:
                out["progress"] = summary
            continue
        if key == "plan_json" and value:
            out["plan_json_chars"] = len(str(value))
            continue
        out[key] = value
    return out


def _root_metadata(session: Any, inputs: dict[str, Any], entry: str, mode: str) -> dict[str, Any]:
    config = {"MAU_TRACE": mode}
    for key in _CONFIG_KEYS:
        value = os.getenv(key)
        if value:
            config[key] = value
    meta: dict[str, Any] = {
        "entry": entry,
        **_build_info(),
        "mcp_rev": os.getenv("MCP_REV", ""),
        "model": str(
            inputs.get("model")
            or os.getenv("MAU_GROUNDER_MODEL")
            or os.getenv("MANO_MODEL")
            or DEFAULT_MODEL
        ),
        "config": config,
    }
    stage = str(inputs.get("slot_id") or "").strip()
    if stage:
        meta["stage"] = stage
    _attach_device(session, meta)
    return meta


def _attach_device(session: Any, meta: dict[str, Any]) -> None:
    fp = getattr(session, "fingerprint", None)
    if fp is not None and hasattr(fp, "to_dict"):
        meta["device"] = fp.to_dict()
    elif getattr(session, "serial", None):
        meta.setdefault("device", {"serial": session.serial})


def record_outcome(run: Run, payload: Any) -> None:
    """Copy the business outcome of a call onto its run."""
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except json.JSONDecodeError:
            return
    if not isinstance(payload, dict):
        return
    for key in _OUTPUT_KEYS:
        if key in payload and payload[key] not in (None, ""):
            run.outputs[key] = payload[key]
    status = str(payload.get("status") or "")
    code = str(payload.get("code") or "")
    if status == "ERROR":
        run.fail("ERROR", payload.get("reason") or payload.get("error") or "ERROR")
    elif run.run_type == "tool" and payload.get("ok") is False:
        if code in _SKIP_CODES or payload.get("allow") is False:
            run.skip(code)
        else:
            run.fail(code or "ERROR", payload.get("reason") or code or "failed", "device")


def check_thread_id(thread_id: str) -> str:
    text = str(thread_id or "").strip()
    return validate_thread_id(text) if text else ""


def select_thread(session: Any, thread_id: str = "", new_thread: bool = False) -> str:
    """Explicit id wins, then a fresh one, then the session's current thread."""
    chosen = check_thread_id(thread_id)
    if not chosen:
        current = getattr(session, "thread_id", "") or ""
        chosen = new_thread_id() if new_thread or not current else current
    session.thread_id = chosen
    return chosen


def attach_trace_ids(out: dict[str, Any], thread_id: str, trace_id: str) -> dict[str, Any]:
    """Stamp thread_id and trace_id onto a result, its task_patch, and its resume."""
    if not thread_id:
        return out
    ids = {"thread_id": thread_id, "trace_id": trace_id}
    out["thread_id"] = thread_id
    resume = out.get("resume") if isinstance(out.get("resume"), dict) else out.get("continue_hint")
    if isinstance(resume, dict):
        resume = {**resume, **ids}
        out["resume"] = resume
        if "continue_hint" in out:
            out["continue_hint"] = resume
    patch = out.get("task_patch")
    if isinstance(patch, dict):
        patch.update(ids)
        if isinstance(resume, dict):
            patch["resume"] = resume
    return out


@contextmanager
def trace_call(
    session: Any,
    name: str,
    args: dict[str, Any],
    *,
    entry: str,
    thread_id: str = "",
    stage: str = "",
    new_thread: bool = False,
) -> Iterator[Run | None]:
    """Open a fresh trace for one call and yield its root run."""
    if name not in ROOT_RUN_TYPES or current_tracer() is not None or not hasattr(session, "open_trace"):
        yield None
        return
    select_thread(session, thread_id, new_thread)
    try:
        trace_dir = session.open_trace()
        mode = resolve_trace_mode()
        tracer = Tracer(trace_dir, thread_id=session.thread_id, trace_id=session.trace_id, mode=mode)
        inputs = _call_inputs(args)
        meta = _root_metadata(session, inputs, entry, mode) if tracer.enabled else {}
        if tracer.enabled and str(stage or "").strip():
            meta["stage"] = str(stage).strip()
    except Exception:  # noqa: BLE001 — never block the call on tracing setup
        session.close_trace()
        yield None
        return
    try:
        run_type = ROOT_RUN_TYPES[name]
        source = "device" if run_type == "tool" else "policy"
        with tracer.run(name, run_type, inputs=inputs, metadata=meta, error_source=source) as root:
            try:
                yield root
            finally:
                try:
                    _attach_device(session, root.metadata)
                except Exception:  # noqa: BLE001
                    pass
        if tracer.enabled:
            from .trace_admin import record_call_feedback

            record_call_feedback(Path(trace_dir), name, root.outputs, str(root.metadata.get("stage") or ""))
    finally:
        session.close_trace()


def ensure_trace(name: str) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Open a trace for direct library calls that did not come through MCP or CLI."""

    def decorate(fn: Callable[..., Any]) -> Callable[..., Any]:
        @functools.wraps(fn)
        def wrapper(session: Any, *args: Any, **kwargs: Any) -> Any:
            if current_tracer() is not None or not isinstance(getattr(session, "thread_id", None), str) \
                    or not hasattr(session, "open_trace"):
                return fn(session, *args, **kwargs)
            call_args = {k: v for k, v in kwargs.items() if k in {"model", "plan_id", "wall_budget_ms"}}
            with trace_call(session, name, call_args, entry="library") as root:
                result = fn(session, *args, **kwargs)
                if root is not None:
                    try:
                        record_outcome(root, {"status": result.status, "reason": result.reason,
                                              "steps": getattr(result, "steps", None)})
                    except Exception:  # noqa: BLE001
                        pass
                return result

        return wrapper

    return decorate


def traced_mcp_tool(get_session: Callable[[str, dict[str, Any]], Any]) -> Callable[[Callable[..., str]], Callable[..., str]]:
    """Decorator for MCP tools; keeps the original signature."""

    def decorate(fn: Callable[..., str]) -> Callable[..., str]:
        sig = inspect.signature(fn)
        name = fn.__name__
        extra = [
            inspect.Parameter("thread_id", inspect.Parameter.KEYWORD_ONLY, default="", annotation=str),
            inspect.Parameter("stage", inspect.Parameter.KEYWORD_ONLY, default="", annotation=str),
            inspect.Parameter("new_thread", inspect.Parameter.KEYWORD_ONLY, default=False, annotation=bool),
        ]

        @functools.wraps(fn)
        def wrapper(*args: Any, thread_id: str = "", stage: str = "", new_thread: bool = False,
                    **kwargs: Any) -> str:
            try:
                thread_id = check_thread_id(thread_id)
            except ValueError as exc:
                return json.dumps({"ok": False, "status": "ERROR", "code": "BAD_THREAD_ID",
                                   "reason": str(exc)}, ensure_ascii=False, indent=2)
            try:
                bound = sig.bind(*args, **kwargs)
                bound.apply_defaults()
                call_args = dict(bound.arguments)
                session = get_session(name, call_args)
            except Exception:  # noqa: BLE001 — let the tool report its own error
                return fn(*args, **kwargs)
            if session is None:
                return fn(*args, **kwargs)
            with trace_call(session, name, call_args, entry="mcp", thread_id=thread_id,
                            stage=stage, new_thread=bool(new_thread)) as root:
                result = fn(*args, **kwargs)
                if root is not None:
                    try:
                        record_outcome(root, result)
                    except Exception:  # noqa: BLE001
                        pass
                return result

        wrapper.__signature__ = sig.replace(parameters=[*sig.parameters.values(), *extra])  # type: ignore[attr-defined]
        wrapper.__annotations__ = {
            **getattr(fn, "__annotations__", {}),
            "thread_id": str,
            "stage": str,
            "new_thread": bool,
        }
        return wrapper

    return decorate


def note_android_run_inputs(**values: Any) -> None:
    """Record the effective android_run arguments on the current root or stage run."""
    run = current_run()
    if run is None or run.name not in {"android_run", "stage"}:
        return
    try:
        if "success_check" in values:
            for key in ("success_package", "success_labels_any", "success_labels_all",
                        "success_forbid_labels", "success_labels"):
                run.inputs.pop(key, None)
        progress = values.pop("progress", None)
        summary = summarize_progress(progress)
        if summary:
            run.inputs["progress"] = summary
        if run.name == "android_run":
            run.inputs.setdefault("slot_id", "")
            run.inputs.setdefault("slots_path", "")
        run.inputs.update(values)
    except Exception:  # noqa: BLE001
        pass


def note_android_run_model(model: str | None) -> None:
    run = current_run()
    if run is None or run.name not in {"android_run", "stage"} or not model:
        return
    run.metadata["model"] = str(model)


@contextmanager
def trace_stage(stage_id: str) -> Iterator[Run | None]:
    tracer = current_tracer()
    if tracer is None:
        yield None
        return
    parent = current_run()
    with tracer.run("stage", "chain", metadata={"stage": stage_id}) as run:
        try:
            yield run
        finally:
            if parent is not None and run.metadata.get("model"):
                parent.metadata["model"] = run.metadata["model"]
