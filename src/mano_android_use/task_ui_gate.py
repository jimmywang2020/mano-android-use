"""Phase AB2: task ↔ ui cross-check before adopting progress into task memory.

Generic memory hygiene: do not promote stage success into authoritative
``completed_slots`` / ``world.store`` when the live UI surface contradicts
store-arrive proof. Recipe needles stay in success_check; this gate is the
second line when Host already OR-merged weak bits.
"""

from __future__ import annotations

from typing import Any

from .context_contract import guess_surface
from .success_check import arrive_proof_ok


def cross_check_task_ui(
    progress: dict[str, Any] | None,
    *,
    summary: str = "",
    labels: list[str] | None = None,
    surface_guess: str | None = None,
) -> tuple[dict[str, Any], list[str]]:
    """Return (safe_progress, warnings).

    If progress claims store arrive (``world.store`` or enter-like slots) while
    UI is home/list without strong arrive proof, strip those claims and warn.
    """
    prog = dict(progress or {})
    warnings: list[str] = []
    labs = [str(x) for x in (labels or []) if str(x).strip()]
    surface = surface_guess or guess_surface(summary, labs)
    blob = " ".join([str(summary or "")] + labs)
    world = prog.get("world") if isinstance(prog.get("world"), dict) else {}
    slots = prog.get("completed_slots")
    slot_list = list(slots) if isinstance(slots, list) else []

    claims_arrive = bool(world.get("store")) or any(
        "enter" in str(s).lower() or str(s).startswith("A_") for s in slot_list
    )
    if not claims_arrive:
        return prog, warnings

    if arrive_proof_ok(blob):
        return prog, warnings

    # Weak or contradictory UI — strip world.store; flag needs_confirm for Host.
    warnings.append(
        "task_ui_cross: store-arrive claim rejected "
        f"(surface={surface}; need 请输入商品名 or 商家背景墙+(外送|自取))"
    )
    if world.get("store") is not None:
        world = dict(world)
        world.pop("store", None)
        if world:
            prog["world"] = world
        else:
            prog.pop("world", None)
    prog["needs_confirm"] = list(
        dict.fromkeys(list(prog.get("needs_confirm") or []) + ["store_arrive"])
    )
    return prog, warnings
