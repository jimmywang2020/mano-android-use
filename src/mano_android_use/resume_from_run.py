"""Deprecated alias of ``resume_from_trace``."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .resume_from_trace import resume_from_trace
from .tracing import DEFAULT_TRACES_DIR


def resume_from_run(
    target: str | Path | None = None,
    *,
    runs_root: str | Path = DEFAULT_TRACES_DIR,
    slots_path: str | Path | None = None,
    goal: str = "",
) -> dict[str, Any]:
    return resume_from_trace(target, traces_root=runs_root, slots_path=slots_path, goal=goal)
