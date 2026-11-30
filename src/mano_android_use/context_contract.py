"""Phase W: explicit ui / task / stage context buckets (roles, not a fifth agent)."""

from __future__ import annotations

from typing import Any

# Advisory surface labels from digest/summary chrome.
_SURFACE_MARKERS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("cart", ("去结算", "已添加", "购物车")),
    ("menu", ("选规格", "点菜", "请输入商品名", "加入购物车")),
    ("list", ("综合排序", "0元起送", "起送", "减配送费", "30分钟送达")),
    ("home", ("扫一扫", "消息，有", "团购", "闪购")),
)


def guess_surface(summary: str = "", labels: list[str] | None = None) -> str:
    """Best-effort UI surface for Host (advisory only)."""
    blob = " ".join(
        [str(summary or "")] + [str(x) for x in (labels or []) if str(x).strip()]
    )
    for name, markers in _SURFACE_MARKERS:
        if any(m in blob for m in markers):
            return name
    return "unknown"


def build_ui_bucket(
    *,
    screen_digest: dict[str, Any] | None = None,
    package: str = "",
    summary: str = "",
    dirty: bool = False,
    surface_guess: str | None = None,
) -> dict[str, Any]:
    digest = dict(screen_digest) if isinstance(screen_digest, dict) else {}
    labels = digest.get("labels") if isinstance(digest.get("labels"), list) else []
    refs = digest.get("evidence_refs") if isinstance(digest.get("evidence_refs"), dict) else {}
    pkg = str(digest.get("package") or package or "")
    summ = str(summary or digest.get("summary") or "")[:400]
    surface = surface_guess or guess_surface(summ, [str(x) for x in labels])
    return {
        "package": pkg,
        "summary": summ,
        "labels": [str(x) for x in labels][:32],
        "evidence_refs": dict(refs) if refs else {},
        "dirty": bool(dirty),
        "surface_guess": surface,
    }


def build_task_bucket(progress: dict[str, Any] | None = None) -> dict[str, Any]:
    prog = dict(progress or {})
    world = prog.get("world") if isinstance(prog.get("world"), dict) else {}
    policy = prog.get("policy") if isinstance(prog.get("policy"), dict) else {}
    slots = prog.get("completed_slots")
    return {
        "completed_slots": list(slots) if isinstance(slots, list) else [],
        "world": dict(world),
        "policy": dict(policy),
    }


def build_stage_bucket(
    *,
    goal: str = "",
    tree_hints: list[str] | None = None,
    success_check: dict[str, Any] | None = None,
) -> dict[str, Any]:
    hints = [str(h).strip() for h in (tree_hints or []) if str(h).strip()]
    check = dict(success_check) if isinstance(success_check, dict) else {}
    return {
        "goal": str(goal or ""),
        "tree_hints": hints,
        "success_check": check,
    }


def build_context_buckets(
    *,
    progress: dict[str, Any] | None = None,
    screen_digest: dict[str, Any] | None = None,
    goal: str = "",
    tree_hints: list[str] | None = None,
    success_check: dict[str, Any] | None = None,
    ui_dirty: bool = False,
    package: str = "",
    summary: str = "",
) -> dict[str, Any]:
    """Host-facing context contract attached to task_patch."""
    return {
        "ui": build_ui_bucket(
            screen_digest=screen_digest,
            package=package,
            summary=summary,
            dirty=ui_dirty,
        ),
        "task": build_task_bucket(progress),
        "stage": build_stage_bucket(
            goal=goal,
            tree_hints=tree_hints,
            success_check=success_check,
        ),
    }
