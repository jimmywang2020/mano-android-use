"""Tracing core, trace layout, and legacy-journal compatibility (docs/tracing.md)."""

from __future__ import annotations

import contextvars
import json
import os
import re
import threading
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

ENV_TRACES_DIR = "MAU_TRACES_DIR"
ENV_LEGACY_RUNS_DIR = "MAU_RUNS_DIR"
DEFAULT_TRACES_DIR = "traces"
DEFAULT_LEGACY_RUNS_DIR = "runs"

LEGACY_JOURNAL = "journal.jsonl"
TRACE_FILE = "trace.jsonl"
TRACE_REPORT = "trace.json"
TRACE_FILES = frozenset({LEGACY_JOURNAL, TRACE_FILE, TRACE_REPORT})

_THREAD_ID_RE = re.compile(r"[A-Za-z0-9_-]{1,64}")


def _stamp() -> str:
    return time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]


def new_trace_id() -> str:
    return _stamp()


def new_thread_id() -> str:
    return "t-" + _stamp()


def validate_thread_id(thread_id: str) -> str:
    value = str(thread_id or "").strip()
    if not _THREAD_ID_RE.fullmatch(value):
        raise ValueError(f"invalid thread_id: {thread_id!r} (use [A-Za-z0-9_-]{{1,64}})")
    return value


def traces_root_beside(legacy_root: str | Path) -> Path:
    """New traces live next to a legacy ``runs`` directory."""
    legacy = Path(legacy_root)
    root = legacy.parent / DEFAULT_TRACES_DIR
    if root == legacy:
        root = legacy.parent / (DEFAULT_TRACES_DIR + "-v2")
    return root


def resolve_traces_root() -> Path:
    """``MAU_TRACES_DIR``, else beside ``MAU_RUNS_DIR``, else ``traces``."""
    explicit = (os.getenv(ENV_TRACES_DIR) or "").strip()
    if explicit:
        return Path(explicit)
    legacy = (os.getenv(ENV_LEGACY_RUNS_DIR) or "").strip()
    if legacy:
        return traces_root_beside(legacy)
    return Path(DEFAULT_TRACES_DIR)


def resolve_legacy_root(traces_root: str | Path | None = None) -> Path:
    """Read-only legacy ``runs`` directory paired with ``traces_root``."""
    legacy = (os.getenv(ENV_LEGACY_RUNS_DIR) or "").strip()
    if legacy:
        return Path(legacy)
    root = Path(traces_root) if traces_root is not None else resolve_traces_root()
    return root.parent / DEFAULT_LEGACY_RUNS_DIR


def trace_dir_for(traces_root: str | Path, thread_id: str, trace_id: str) -> Path:
    return Path(traces_root) / validate_thread_id(thread_id) / trace_id


def is_trace_dir(path: Path) -> bool:
    return any((path / name).is_file() for name in TRACE_FILES)


def list_trace_dirs(root: str | Path) -> list[Path]:
    """Trace dirs under ``root``: ``<thread>/<trace>`` or legacy ``<trace>``."""
    base = Path(root)
    if not base.is_dir():
        return []
    out: list[Path] = []
    for child in base.iterdir():
        if not child.is_dir() or child.name.startswith(("_", ".")):
            continue
        if is_trace_dir(child):
            out.append(child)
            continue
        nested = [p for p in child.iterdir() if p.is_dir() and is_trace_dir(p)]
        if nested:
            out.extend(nested)
        elif not child.name.startswith("t-"):
            out.append(child)
    return out


def normalize_legacy_row(row: dict[str, Any]) -> dict[str, Any]:
    """Read a pre-v2 record: its ``run_id`` / ``run_dir`` mean the whole trace."""
    if "schema_version" in row:
        return row
    out = dict(row)
    if "run_id" in out:
        out.setdefault("trace_id", out.pop("run_id"))
    if "run_dir" in out:
        out.setdefault("trace_dir", out.pop("run_dir"))
    return out


def read_legacy_journal(trace_dir: str | Path) -> list[dict[str, Any]]:
    path = Path(trace_dir) / LEGACY_JOURNAL
    if not path.is_file():
        return []
    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(row, dict):
            rows.append(normalize_legacy_row(row))
    return rows


SCHEMA_VERSION = 2
ENV_TRACE = "MAU_TRACE"
TRACE_MODES = ("off", "basic", "full")
DEFAULT_TRACE_MODE = "full"

RUN_TYPES = frozenset({"chain", "llm", "tool", "parser"})
STATUSES = frozenset({"ok", "error", "skipped"})
ERROR_SOURCES = frozenset({"device", "model", "policy", "host"})
ERROR_MESSAGE_MAX = 800


def resolve_trace_mode(mode: str | None = None) -> str:
    value = (mode if mode is not None else os.getenv(ENV_TRACE) or "").strip().lower()
    return value if value in TRACE_MODES else DEFAULT_TRACE_MODE


def _now_ms() -> int:
    return int(time.time() * 1000)


def make_error(code: str, message: Any, source: str = "policy") -> dict[str, str]:
    return {
        "code": str(code or "ERROR"),
        "message": str(message)[:ERROR_MESSAGE_MAX],
        "source": source if source in ERROR_SOURCES else "policy",
    }


def _error_from_exception(exc: BaseException, source: str) -> dict[str, str]:
    code = getattr(exc, "code", None) or type(exc).__name__
    return make_error(str(code), str(exc) or type(exc).__name__, source)


class Run:
    """Handle for one open run. Fill ``outputs`` / ``metadata`` before it closes."""

    def __init__(
        self,
        *,
        run_id: str,
        parent_run_id: str | None,
        name: str,
        run_type: str,
        inputs: dict[str, Any] | None,
        metadata: dict[str, Any] | None,
        tags: list[str] | None,
    ) -> None:
        self.run_id = run_id
        self.parent_run_id = parent_run_id
        self.name = name
        self.run_type = run_type
        self.inputs: dict[str, Any] = dict(inputs or {})
        self.outputs: dict[str, Any] = {}
        self.metadata: dict[str, Any] = dict(metadata or {})
        self.tags: list[str] = list(tags or [])
        self.status = "ok"
        self.error: dict[str, str] | None = None
        self.usage: dict[str, int] | None = None
        self.start_ms = _now_ms()
        self._t0 = time.perf_counter()

    def fail(self, code: str, message: Any, source: str = "policy") -> None:
        self.status = "error"
        self.error = make_error(code, message, source)

    def skip(self, code: str = "") -> None:
        self.status = "skipped"
        if code:
            self.outputs["code"] = code

    def set_usage(self, input_tokens: int = 0, output_tokens: int = 0) -> None:
        self.usage = {
            "input_tokens": max(0, int(input_tokens or 0)),
            "output_tokens": max(0, int(output_tokens or 0)),
        }


_STACK: contextvars.ContextVar[tuple[tuple["Tracer", Run], ...]] = contextvars.ContextVar(
    "mau_trace_stack", default=()
)


def current_tracer() -> "Tracer | None":
    """Tracer owning the innermost open run in this context."""
    stack = _STACK.get()
    return stack[-1][0] if stack else None


def current_run() -> Run | None:
    stack = _STACK.get()
    return stack[-1][1] if stack else None


def _redact_basic(inputs: dict[str, Any], outputs: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    if "messages" in inputs:
        inputs = dict(inputs)
        messages = inputs.pop("messages")
        inputs["messages_chars"] = len(json.dumps(messages, ensure_ascii=False, default=str))
    if "raw" in outputs:
        outputs = dict(outputs)
        raw = outputs.pop("raw")
        outputs["raw_chars"] = len(str(raw or ""))
    return inputs, outputs


class Tracer:
    """Writes the runs and events of one trace to ``<trace_dir>/trace.jsonl``."""

    def __init__(
        self,
        trace_dir: str | Path,
        *,
        thread_id: str,
        trace_id: str | None = None,
        mode: str | None = None,
    ) -> None:
        self.trace_dir = Path(trace_dir)
        self.thread_id = validate_thread_id(thread_id)
        self.trace_id = trace_id or self.trace_dir.name
        self.mode = resolve_trace_mode(mode)
        self.path = self.trace_dir / TRACE_FILE
        self.write_errors = 0
        self._seq = 0
        self._lock = threading.Lock()

    @property
    def enabled(self) -> bool:
        return self.mode != "off"

    def current(self) -> Run | None:
        for owner, run in reversed(_STACK.get()):
            if owner is self:
                return run
        return None

    def _next_id(self) -> str:
        with self._lock:
            self._seq += 1
            return f"r-{self._seq:04d}"

    def _write(self, record: dict[str, Any]) -> None:
        if not self.enabled:
            return
        try:
            line = json.dumps(record, ensure_ascii=False, default=str)
            with self._lock:
                self.trace_dir.mkdir(parents=True, exist_ok=True)
                with self.path.open("a", encoding="utf-8") as fh:
                    fh.write(line + "\n")
        except Exception:  # noqa: BLE001 — tracing must never break the caller
            self.write_errors += 1

    def _header(self, kind: str) -> dict[str, Any]:
        return {
            "schema_version": SCHEMA_VERSION,
            "kind": kind,
            "thread_id": self.thread_id,
            "trace_id": self.trace_id,
        }

    @contextmanager
    def run(
        self,
        name: str,
        run_type: str = "chain",
        *,
        inputs: dict[str, Any] | None = None,
        metadata: dict[str, Any] | None = None,
        tags: list[str] | None = None,
        error_source: str = "policy",
    ) -> Iterator[Run]:
        parent = self.current()
        run = Run(
            run_id=self._next_id(),
            parent_run_id=parent.run_id if parent else None,
            name=name,
            run_type=run_type if run_type in RUN_TYPES else "chain",
            inputs=inputs,
            metadata=metadata,
            tags=tags,
        )
        token = _STACK.set((*_STACK.get(), (self, run)))
        try:
            yield run
        except BaseException as exc:
            if run.error is None:
                run.status = "error"
                run.error = _error_from_exception(exc, error_source)
            raise
        finally:
            try:
                _STACK.reset(token)
            except ValueError:
                _STACK.set(tuple(item for item in _STACK.get() if item[1] is not run))
            self._close(run)

    def _close(self, run: Run) -> None:
        if not self.enabled:
            return
        try:
            duration_ms = max(0, int(round((time.perf_counter() - run._t0) * 1000)))
            status = run.status if run.status in STATUSES else "error"
            error = run.error
            if status == "error" and error is None:
                error = make_error("ERROR", "unspecified error")
            inputs, outputs = run.inputs, run.outputs
            if self.mode == "basic":
                inputs, outputs = _redact_basic(inputs, outputs)
            record = {
                **self._header("run"),
                "run_id": run.run_id,
                "parent_run_id": run.parent_run_id,
                "name": run.name,
                "run_type": run.run_type,
                "start_ms": run.start_ms,
                "end_ms": _now_ms(),
                "duration_ms": duration_ms,
                "status": status,
                "inputs": inputs,
                "outputs": outputs,
                "error": error,
                "usage": run.usage if run.run_type == "llm" else None,
                "metadata": run.metadata,
                "tags": run.tags,
            }
        except Exception:  # noqa: BLE001
            self.write_errors += 1
            return
        self._write(record)

    def event(self, event: str, /, **data: Any) -> None:
        """Attach an event to the current run; dropped when no run is open."""
        run = self.current()
        if run is None or not self.enabled:
            return
        self._write(
            {
                **self._header("event"),
                "run_id": run.run_id,
                "ts_ms": _now_ms(),
                "event": event,
                "data": data,
            }
        )


def read_trace_records(trace_dir: str | Path) -> list[dict[str, Any]]:
    path = Path(trace_dir) / TRACE_FILE
    if not path.is_file():
        return []
    out: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(row, dict):
            out.append(row)
    return out


def thread_id_of(trace_dir: str | Path, traces_root: str | Path | None = None) -> str:
    """thread_id owning ``trace_dir``; empty for legacy flat run dirs."""
    path = Path(trace_dir)
    trace_file = path / TRACE_FILE
    if trace_file.is_file():
        try:
            with trace_file.open(encoding="utf-8") as fh:
                row = json.loads(fh.readline() or "{}")
            if isinstance(row, dict) and row.get("thread_id"):
                return str(row["thread_id"])
        except (OSError, json.JSONDecodeError):
            pass
    parent = path.parent
    nested = parent.name.startswith("t-")
    if traces_root is not None:
        nested = parent.parent.resolve() == Path(traces_root).resolve()
    if not nested:
        return ""
    try:
        return validate_thread_id(parent.name)
    except ValueError:
        return ""


def summarize_thread(thread_dir: str | Path) -> dict[str, Any]:
    """Per-trace timing, tokens, and the idle gaps between calls of one thread."""
    base = Path(thread_dir)
    traces: list[dict[str, Any]] = []
    for child in base.iterdir() if base.is_dir() else ():
        if not child.is_dir():
            continue
        runs = [r for r in read_trace_records(child) if r.get("kind") == "run"]
        root = next((r for r in runs if r.get("parent_run_id") is None), None)
        if root is None:
            continue
        usage = [r.get("usage") or {} for r in runs if r.get("run_type") == "llm"]
        traces.append({
            "trace_id": root.get("trace_id") or child.name,
            "name": root.get("name"),
            "stage": (root.get("metadata") or {}).get("stage", ""),
            "status": (root.get("outputs") or {}).get("status") or root.get("status"),
            "start_ms": int(root.get("start_ms") or 0),
            "end_ms": int(root.get("end_ms") or 0),
            "duration_ms": int(root.get("duration_ms") or 0),
            "input_tokens": sum(int(u.get("input_tokens") or 0) for u in usage),
            "output_tokens": sum(int(u.get("output_tokens") or 0) for u in usage),
            "llm_calls": len(usage),
        })
    traces.sort(key=lambda t: (t["start_ms"], t["trace_id"]))
    prev_end: int | None = None
    for t in traces:
        t["gap_ms"] = 0 if prev_end is None else max(0, t["start_ms"] - prev_end)
        prev_end = t["end_ms"]
    from .trace_admin import read_feedback

    return {
        "thread_id": base.name,
        "thread_dir": str(base),
        "traces": traces,
        "feedback": read_feedback(base),
        "totals": {
            "traces": len(traces),
            "duration_ms": sum(t["duration_ms"] for t in traces),
            "gap_ms": sum(t["gap_ms"] for t in traces),
            "wall_ms": (traces[-1]["end_ms"] - traces[0]["start_ms"]) if traces else 0,
            "input_tokens": sum(t["input_tokens"] for t in traces),
            "output_tokens": sum(t["output_tokens"] for t in traces),
            "llm_calls": sum(t["llm_calls"] for t in traces),
        },
    }
