"""Trace layout and legacy-journal compatibility (docs/tracing.md)."""

from __future__ import annotations

import json
import os
import re
import time
import uuid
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
