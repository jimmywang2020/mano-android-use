"""Phase S: in-loop wrong-context / no-progress early stop helpers."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import Any

from .tree import label_index

ENV_NO_PROGRESS_K = "MAU_NO_PROGRESS_K"
DEFAULT_NO_PROGRESS_K = 3
# Automatic system BACK as a *blind* recovery (no-progress, wrong-context, unchanged
# screen) is OFF by default: it can undo a result whose frame has not rendered yet
# (loading skeleton after confirm_add) and the BACK stack depth is unknown. Opt in with
# ``MAU_AUTO_BACK_RECOVER=1`` or ``android_run(auto_back_recover=True)``.
ENV_AUTO_BACK_RECOVER = "MAU_AUTO_BACK_RECOVER"
# Inferred ("I did not see progress") stops are warnings by default, not STUCK:
# ``no_progress`` K=3, ``progress_hold`` and ``unchanged_screen``. They guess; a false
# stop costs a Host round trip plus the one-shot L0 quota, a missed stop only costs a few
# cheap steps before max_steps / TIME_BUDGET. STUCK stays for evidence-based stops
# (wrong_package, absent_after_explore, wrong_context, terminate, repeated action).
# Opt back into the old terminal behaviour with ``MAU_HEURISTIC_STUCK=1`` or
# ``android_run(heuristic_stuck=True)``.
ENV_HEURISTIC_STUCK = "MAU_HEURISTIC_STUCK"
CONTEXT_STREAK_NEED = 2

REASON_NO_PROGRESS = "no_progress"
REASON_WRONG_CONTEXT = "wrong_context"

# Act classes that legitimately do not grow the cart by themselves: moving
# toward a SKU (search, open spec sheet, open cart drawer) or leaving a page.
# They must not feed the cart-stage no-progress streak; otherwise a normal
# search → spec sheet → add run trips K=3 on its *third* tap, which is the add.
NON_CART_ACT_CLASSES = frozenset(
    {
        "open_spec",
        "type_query",
        "open_cart",
        "navigate_back",
        "swipe_scroll",
        "wait",
        "terminate",
    }
)


def resolve_no_progress_k(value: int | None = None) -> int:
    """Consecutive no-progress executes before recover/STUCK. ``0`` disables."""
    if value is not None:
        return max(0, int(value))
    raw = (os.getenv(ENV_NO_PROGRESS_K) or "").strip()
    if not raw:
        return DEFAULT_NO_PROGRESS_K
    try:
        return max(0, int(raw))
    except ValueError:
        return DEFAULT_NO_PROGRESS_K


def resolve_heuristic_stuck(value: bool | None = None) -> bool:
    """Whether inferred no-progress / unchanged / hold may end a run as STUCK."""
    if value is not None:
        return bool(value)
    raw = (os.getenv(ENV_HEURISTIC_STUCK) or "").strip().lower()
    return raw in {"1", "true", "yes", "on"}


def resolve_auto_back_recover(value: bool | None = None) -> bool:
    """Whether a blind system BACK may be used to recover. Default ``False``."""
    if value is not None:
        return bool(value)
    raw = (os.getenv(ENV_AUTO_BACK_RECOVER) or "").strip().lower()
    return raw in {"1", "true", "yes", "on"}


def _split_labels(raw: str | list[str] | None) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, str):
        return [p.strip() for p in raw.split(",") if p.strip()]
    return [str(x).strip() for x in raw if str(x).strip()]


def cart_count_from_progress(progress: dict[str, Any] | None) -> int:
    if not isinstance(progress, dict):
        return 0
    world = progress.get("world")
    if isinstance(world, dict):
        try:
            return int(world.get("cart_count") or 0)
        except (TypeError, ValueError):
            return 0
    return 0


def _search_blob(*, summary: str, xml: str, labels: list[str] | None) -> str:
    parts = [summary or ""]
    if labels:
        parts.extend(str(x) for x in labels)
    if xml:
        # Prefer filtered label_index over full XML noise when available.
        try:
            idx = label_index(xml, max_labels=48)
            parts.extend(str(x) for x in (idx or []))
        except Exception:  # noqa: BLE001
            parts.append(xml[:8000])
    return "\n".join(parts)


# Cart-count / add goals only — NOT bare「已添加」/「去结算」(enter-store soft OR evidence).
_CART_COUNT_RE = re.compile(r"已添加\s*\d+\s*件|已添加\d")
_CART_ACT_NEEDLES = ("加入购物车", "加购", "选好了", "购物车")


def cart_stage_armed(
    *,
    success_check: Any = None,
    progress: dict[str, Any] | None = None,
) -> bool:
    """Progress gate when Host expects cart growth — not enter-store soft OR chrome."""
    if cart_count_from_progress(progress) > 0:
        return True
    if isinstance(progress, dict) and progress.get("cart_seen"):
        return True
    labels: list[str] = []
    if success_check is not None:
        if hasattr(success_check, "labels_any"):
            labels.extend(str(x) for x in (success_check.labels_any or []))
            labels.extend(str(x) for x in (success_check.labels_all or []))
        elif isinstance(success_check, dict):
            for key in ("labels_any", "labels_all"):
                raw = success_check.get(key) or []
                if isinstance(raw, str):
                    labels.append(raw)
                else:
                    labels.extend(str(x) for x in raw)
    for lab in labels:
        if _CART_COUNT_RE.search(lab):
            return True
        if any(n in lab for n in _CART_ACT_NEEDLES):
            return True
    return False


def context_violation(
    *,
    forbid_labels: list[str] | None,
    expect_any: list[str] | None,
    summary: str,
    xml: str = "",
    labels: list[str] | None = None,
) -> tuple[bool, str]:
    """Return (bad, reason). Empty constraints → not bad."""
    forbid = [x for x in (forbid_labels or []) if x]
    expect = [x for x in (expect_any or []) if x]
    if not forbid and not expect:
        return False, ""
    blob = _search_blob(summary=summary, xml=xml, labels=labels)
    for needle in forbid:
        if needle and needle in blob:
            return True, f"context_forbid hit {needle!r}"
    if expect and not any(n in blob for n in expect if n):
        return True, f"context_expect_any missing any of {expect!r}"
    return False, ""


@dataclass
class EarlyStopState:
    """Per-android_run mutable state for Phase S gates."""

    no_progress_k: int = DEFAULT_NO_PROGRESS_K
    auto_back_recover: bool = False
    heuristic_stuck: bool = False
    # Non-terminal stall signals surfaced to the Host as ``task_patch.warnings``.
    stall_warnings: list[str] = field(default_factory=list)
    no_progress_streak: int = 0
    context_bad_streak: int = 0
    early_recover_used: bool = False
    baseline_cart: int = 0
    progress_gate_armed: bool = False
    context_forbid: list[str] = field(default_factory=list)
    context_expect_any: list[str] = field(default_factory=list)
    pending_stop_reason: str = ""
    # A cart-relevant act ran and its result has not been observed yet.
    pending_act: bool = False

    @classmethod
    def fresh(
        cls,
        *,
        progress: dict[str, Any] | None = None,
        success_check: Any = None,
        no_progress_k: int | None = None,
        context_forbid_labels: str | list[str] | None = None,
        context_expect_any: str | list[str] | None = None,
        auto_back_recover: bool | None = None,
        heuristic_stuck: bool | None = None,
    ) -> "EarlyStopState":
        return cls(
            no_progress_k=resolve_no_progress_k(no_progress_k),
            auto_back_recover=resolve_auto_back_recover(auto_back_recover),
            heuristic_stuck=resolve_heuristic_stuck(heuristic_stuck),
            baseline_cart=cart_count_from_progress(progress),
            progress_gate_armed=cart_stage_armed(
                success_check=success_check, progress=progress
            ),
            context_forbid=_split_labels(context_forbid_labels),
            context_expect_any=_split_labels(context_expect_any),
        )

    def warn(self, code: str, detail: str = "") -> bool:
        """Record a non-terminal stall signal once per code. True if newly added."""
        text = f"{code}: {detail}" if detail else code
        if any(w == code or w.startswith(f"{code}:") for w in self.stall_warnings):
            return False
        self.stall_warnings.append(text)
        return True

    def note_world_progress(self, progress: dict[str, Any] | None) -> None:
        if isinstance(progress, dict) and progress.get("cart_seen"):
            self.progress_gate_armed = True
        cur = cart_count_from_progress(progress)
        if cur > 0:
            self.progress_gate_armed = True
        if cur > self.baseline_cart:
            self.baseline_cart = cur
            self.no_progress_streak = 0
            # The pending act is the one that grew the cart: it made progress.
            self.pending_act = False
            self.stall_warnings = [
                w
                for w in self.stall_warnings
                if not w.startswith(REASON_NO_PROGRESS)
            ]
            if self.pending_stop_reason == REASON_NO_PROGRESS:
                self.pending_stop_reason = ""

    def note_success(self) -> None:
        self.no_progress_streak = 0
        self.context_bad_streak = 0
        self.pending_stop_reason = ""
        self.pending_act = False

    def note_executed_act(self, *, act_class: str = "") -> None:
        """Record that a device act ran. The verdict waits for the next observe.

        Navigation classes (``NON_CART_ACT_CLASSES``) are not counted at all.
        """
        if self.no_progress_k <= 0 or not self.progress_gate_armed:
            return
        if (act_class or "") in NON_CART_ACT_CLASSES:
            return
        self.pending_act = True

    def settle_after_observe(self, *, sheet_open: bool = False) -> str | None:
        """Judge the pending act against the observe that followed it.

        Returns ``None`` (keep going), ``recover`` (one BACK allowed), or a
        stop reason. A spec sheet is never dismissed with BACK: when the
        threshold is hit on a sheet we stop with ``no_progress`` and leave the
        sheet open for the Host (Phase AF: no BACK on an open spec sheet).
        """
        if not self.pending_act:
            return None
        self.pending_act = False
        self.no_progress_streak += 1
        if self.no_progress_streak < self.no_progress_k:
            return None
        if not self.heuristic_stuck:
            # Inferred, not observed: tell the Host, keep running.
            self.warn(
                REASON_NO_PROGRESS,
                f"{self.no_progress_streak} executed acts without cart growth "
                f"(k={self.no_progress_k})",
            )
            return None
        if sheet_open:
            self.pending_stop_reason = REASON_NO_PROGRESS
            return REASON_NO_PROGRESS
        if self.auto_back_recover and not self.early_recover_used:
            self.early_recover_used = True
            self.pending_stop_reason = REASON_NO_PROGRESS
            return "recover"
        # Default: no blind BACK. Stop and leave the screen as it is for the Host.
        self.pending_stop_reason = REASON_NO_PROGRESS
        return REASON_NO_PROGRESS

    def note_context_observe(
        self, *, summary: str, xml: str = "", labels: list[str] | None = None
    ) -> str | None:
        """After observe. Return 'recover' | stop reason | None."""
        bad, _why = context_violation(
            forbid_labels=self.context_forbid,
            expect_any=self.context_expect_any,
            summary=summary,
            xml=xml,
            labels=labels,
        )
        if not bad:
            self.context_bad_streak = 0
            if self.pending_stop_reason == REASON_WRONG_CONTEXT:
                self.pending_stop_reason = ""
            return None
        self.context_bad_streak += 1
        # After BACK recover, one more bad observe → STUCK (do not wait for streak 2 again).
        if (
            self.early_recover_used
            and self.pending_stop_reason == REASON_WRONG_CONTEXT
        ):
            return REASON_WRONG_CONTEXT
        if self.context_bad_streak < CONTEXT_STREAK_NEED:
            return None
        if self.auto_back_recover and not self.early_recover_used:
            self.early_recover_used = True
            self.pending_stop_reason = REASON_WRONG_CONTEXT
            return "recover"
        self.pending_stop_reason = REASON_WRONG_CONTEXT
        return REASON_WRONG_CONTEXT
