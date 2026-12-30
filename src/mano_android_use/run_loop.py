"""B-path: bounded android_run(goal) loop without LangGraph.

Reuses DeviceSession + Grounder + SafetyGateway. Host/CLI passes a goal; the
service observes, proposes, guards, and acts until a terminal status.
"""

from __future__ import annotations

import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .apply_action import VIA_ANDROID_RUN, VIA_TREE_SHORTCUT, apply_action
from .explore_list import (
    STATUS_ABSENT as EXPLORE_ABSENT,
    STATUS_FOUND as EXPLORE_FOUND,
    explore_list,
    explore_targets_from_hints,
    should_embed_explore,
)
from .context_contract import guess_surface
from .trace_entry import attach_trace_ids, ensure_trace, note_android_run_inputs, note_android_run_model
from .trace_grounder import traced_propose
from .trace_ops import step_begin, step_bind, step_end, target_label, with_steps
from .context_gate import (
    REASON_NO_PROGRESS,
    REASON_WRONG_CONTEXT,
    EarlyStopState,
)
from .grounder import Grounder, GrounderResult, pixel_from_normalized
from .guard import filter_tree_candidates, guard_proposed_act
from .progress import (
    cart_or_fare_hold,
    normalize_progress,
    or_merge_progress,
    progress_prompt_lines,
)
from .session import DeviceSession
from .success_check import SuccessCheck, evaluate_success, progress_from_verdict
from .tips import build_tips
from .world_evidence import suggest_world_progress
from .trace_report import (
    build_step_span,
    cost_report_from_trace,
    trace_summary_from_doc,
    write_trace,
)
from .tree import compact_nodes

_DEFAULT_STUCK_SAME = 3
_SPARSE_TREE_MIN_NODES = 3
# After a successful type/click/swipe, skip unchanged→BACK for this many
# following steps so IME / sheet animations can settle without undoing the act.
_ACT_GRACE_STEPS = 2
_ACT_GRACE_KINDS = frozenset({"type", "click", "swipe"})
_QUOTED_LABEL_RE = re.compile(
    r"[「『\"“]([^」』\"”]{1,24})[」』\"”]"
)


def tree_is_sparse(obs: dict[str, Any], *, min_nodes: int = _SPARSE_TREE_MIN_NODES) -> bool:
    """True when a11y tree is too thin to gate on (typical WebView / empty dump)."""
    nodes = obs.get("tree_compact")
    if not isinstance(nodes, list):
        return True
    if len(nodes) < min_nodes:
        return True
    labeled = 0
    for n in nodes:
        if not isinstance(n, dict):
            continue
        if str(n.get("text") or n.get("desc") or "").strip():
            labeled += 1
    return labeled < 1


def _merge_observe_breakdown(
    acc: dict[str, Any] | None,
    obs: dict[str, Any],
) -> dict[str, Any]:
    """Accumulate Core observe breakdown across tree + upgrade captures."""
    out = dict(acc or {})
    bd = obs.get("observe_breakdown") if isinstance(obs.get("observe_breakdown"), dict) else {}
    mode = str(obs.get("capture_mode") or bd.get("capture_mode") or "")
    modes = list(out.get("modes") or [])
    if mode:
        modes.append(mode)
    out["modes"] = modes
    out["screenshot_ms"] = int(out.get("screenshot_ms") or 0) + int(bd.get("screenshot_ms") or 0)
    out["xml_ms"] = int(out.get("xml_ms") or 0) + int(bd.get("xml_ms") or 0)
    out["capture_attempt"] = int(out.get("capture_attempt") or 0) + int(
        bd.get("capture_attempt") or 0
    )
    out["final_mode"] = mode or str(out.get("final_mode") or "")
    backend = str(obs.get("observe_backend") or bd.get("observe_backend") or "")
    if backend:
        out["observe_backend"] = backend
        out["final_backend"] = backend
        backends = list(out.get("backends") or [])
        backends.append(backend)
        out["backends"] = backends
    return out


def ensure_observation_for_grounder(
    session: DeviceSession,
    obs: dict[str, Any],
) -> tuple[dict[str, Any], int, str]:
    """Upgrade tree-only observe to one full capture before VLM.

    Uses a single ``full`` (screenshot+XML) instead of tree-then-shot, so the
    Grounder pays one ADB window rather than two.
    """
    mode = str(obs.get("capture_mode") or "")
    shot = str(obs.get("screenshot_path") or "")
    if mode == "full" and shot and Path(shot).is_file():
        return obs, 0, ""
    t0 = time.perf_counter()
    upgraded = session.observe(detail="both", bump_step=False)
    reason = "full_sparse_tree" if tree_is_sparse(obs) else "full_for_vlm"
    ms = max(0, int((time.perf_counter() - t0) * 1000))
    return upgraded, ms, reason


TERMINAL_OK = "GOAL_REACHED"
TERMINAL_HUMAN = "NEED_HUMAN"
TERMINAL_BLOCKED = "BLOCKED_BY_POLICY"
TERMINAL_STUCK = "STUCK"
TERMINAL_BUDGET = "BUDGET_EXCEEDED"
TERMINAL_TIME_BUDGET = "TIME_BUDGET"
TERMINAL_ERROR = "ERROR"
TERMINAL_CONTEXT_MISMATCH = "CONTEXT_MISMATCH"


TASK_PATCH_SCHEMA = "mau.task_patch.v1"


def build_task_patch(
    *,
    status: str,
    goal: str = "",
    trace_id: str = "",
    trace_dir: str = "",
    progress: dict[str, Any] | None = None,
    plan_progress: dict[str, Any] | None = None,
    screen_digest: dict[str, Any] | None = None,
    resume: dict[str, Any] | None = None,
    plan_id: str = "",
    tree_hints: list[str] | None = None,
    success_check: dict[str, Any] | None = None,
    ui_dirty: bool = False,
    package: str = "",
    summary: str = "",
) -> dict[str, Any]:
    """Stable Host merge blob — mau does not persist TaskState for the Host.

    Host OR-merges ``progress`` / ``plan_progress``, replaces ``resume`` /
    ``screen_digest`` / ``status``, and on the next short ``android_run`` passes
    progress back via ``progress_json`` / ``initial_progress``.

    Phase W: also emits ``context={ui,task,stage}`` (roles contract).
    """
    from .context_contract import build_context_buckets
    from .task_ui_gate import cross_check_task_ui

    prog = or_merge_progress(progress, plan_progress)
    digest = screen_digest if isinstance(screen_digest, dict) else None
    if digest is None and isinstance(resume, dict):
        maybe = resume.get("screen_digest")
        digest = maybe if isinstance(maybe, dict) else None
    stage_hints = tree_hints
    stage_check = success_check
    if isinstance(resume, dict):
        do = resume.get("do") if isinstance(resume.get("do"), dict) else {}
        if stage_hints is None and isinstance(do.get("tree_hints"), list):
            stage_hints = list(do.get("tree_hints") or [])
        if stage_check is None and isinstance(do.get("success_check"), dict):
            stage_check = dict(do.get("success_check") or {})
    # Phase AB2: task ↔ ui cross before Host adopts progress.
    digest_labels = (
        list(digest.get("labels") or [])
        if isinstance(digest, dict) and isinstance(digest.get("labels"), list)
        else []
    )
    surface = None
    if isinstance(digest, dict):
        surface = digest.get("surface_guess")
    prog, gate_warnings = cross_check_task_ui(
        prog,
        summary=summary
        or (str(digest.get("summary") or "") if isinstance(digest, dict) else ""),
        labels=digest_labels,
        surface_guess=str(surface) if surface else None,
    )
    patch: dict[str, Any] = {
        "schema": TASK_PATCH_SCHEMA,
        "status": status,
        "goal": goal or "",
        "trace_id": trace_id or "",
        "trace_dir": trace_dir or "",
        "progress": prog,
        "context": build_context_buckets(
            progress=prog,
            screen_digest=digest,
            goal=goal or "",
            tree_hints=stage_hints,
            success_check=stage_check,
            ui_dirty=ui_dirty,
            package=package,
            summary=summary,
        ),
    }
    if gate_warnings:
        patch["warnings"] = list(gate_warnings)
        patch["needs_confirm"] = list(
            dict.fromkeys(
                list(prog.get("needs_confirm") or []) + ["store_arrive"]
            )
        )
    if plan_progress is not None:
        patch["plan_progress"] = dict(plan_progress)
    if plan_id:
        patch["plan_id"] = plan_id
    if digest is not None:
        patch["screen_digest"] = digest
        refs = digest.get("evidence_refs")
        if isinstance(refs, dict) and refs:
            patch["evidence_refs"] = dict(refs)
    if resume is not None:
        patch["resume"] = resume
    return patch


def merge_task_state(
    state: dict[str, Any] | None,
    patch: dict[str, Any] | None,
) -> dict[str, Any]:
    """Host-side helper: OR-merge progress; replace resume/digest/status from patch.

    Phase W: OR-merge ``context.task``; replace ``context.ui`` / ``context.stage``.
    """
    from .context_contract import build_task_bucket

    out: dict[str, Any] = dict(state or {})
    if not patch:
        return out
    prog = normalize_progress(out.get("progress") if isinstance(out.get("progress"), dict) else {})
    for src_key in ("progress", "plan_progress"):
        src = patch.get(src_key)
        if isinstance(src, dict):
            prog = or_merge_progress(prog, src)
    out["progress"] = prog
    if "plan_progress" in patch and isinstance(patch.get("plan_progress"), dict):
        out["plan_progress"] = normalize_progress(patch["plan_progress"])
    for key in ("status", "goal", "thread_id", "trace_id", "trace_dir", "plan_id", "resume", "screen_digest", "evidence_refs"):
        if key in patch and patch[key] is not None:
            out[key] = patch[key]
    # Phase W context buckets
    prev_ctx = out.get("context") if isinstance(out.get("context"), dict) else {}
    patch_ctx = patch.get("context") if isinstance(patch.get("context"), dict) else {}
    if patch_ctx or prev_ctx:
        merged_ctx: dict[str, Any] = dict(prev_ctx)
        if isinstance(patch_ctx.get("ui"), dict):
            merged_ctx["ui"] = dict(patch_ctx["ui"])
        if isinstance(patch_ctx.get("stage"), dict):
            merged_ctx["stage"] = dict(patch_ctx["stage"])
        prev_task = prev_ctx.get("task") if isinstance(prev_ctx.get("task"), dict) else {}
        patch_task = patch_ctx.get("task") if isinstance(patch_ctx.get("task"), dict) else {}
        # Prefer progress-derived task bucket after OR-merge.
        merged_ctx["task"] = build_task_bucket(prog) if prog else {
            **prev_task,
            **patch_task,
        }
        out["context"] = merged_ctx
    out["schema"] = TASK_PATCH_SCHEMA
    return out


def parse_progress_json(raw: str | dict[str, Any] | None) -> dict[str, Any]:
    """Parse Host-supplied progress JSON (MCP string or dict). Empty → {}.

    Normalizes M1 contract fields (``completed_slots`` / ``world`` / ``policy``).
    """
    if raw is None:
        return {}
    if isinstance(raw, dict):
        return normalize_progress({str(k): v for k, v in raw.items()})
    text = str(raw).strip()
    if not text:
        return {}
    import json

    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("progress_json must be a JSON object")
    return normalize_progress({str(k): v for k, v in data.items()})


def continue_hint_for_run(
    *,
    goal: str,
    package: str = "",
    last_summary: str = "",
    status: str = "",
    reason: str = "",
    progress: dict[str, Any] | None = None,
    screen_digest: dict[str, Any] | None = None,
    tree_hints: list[str] | None = None,
    success_check: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Host ResumeSpec — emitted on every android_run terminal status.

    Keeps legacy keys (``action``, ``goal``, …) and adds structured ``do`` /
    ``dont`` / ``progress``. On ``GOAL_REACHED``, ``next_actor=done`` (Host may
    still read progress/digest); otherwise Host fills ``do.*`` and honors dont[].
    """
    digest = screen_digest if isinstance(screen_digest, dict) else {}
    prog = dict(progress or {})
    hints = [str(h).strip() for h in (tree_hints or []) if str(h).strip()]
    check = success_check if isinstance(success_check, dict) else None
    done = status == TERMINAL_OK
    reason_l = f"{status} {reason}".lower()
    early_stuck = (not done) and (
        status == "STUCK"
        or "no_progress" in reason_l
        or "wrong_context" in reason_l
    )
    summary_blob = (
        f"{last_summary} "
        f"{' '.join(str(x) for x in (digest.get('labels') or [])[:24])}"
    )
    # Store-header chrome (Y1/Z2). Do not treat in-menu「点菜 已选中」as header.
    _HEADER_MARKERS = ("外送", "堂食店", "商家背景墙", "自取")
    headerish = (
        ("选规格" not in summary_blob)
        and any(m in summary_blob for m in _HEADER_MARKERS)
        and ("点菜 已选中" not in summary_blob)
        and ("请输入商品名" not in summary_blob)
    )
    store_header_resume = (
        (not done)
        and headerish
        and status
        in {
            TERMINAL_STUCK,
            TERMINAL_BUDGET,
            TERMINAL_TIME_BUDGET,
            "BUDGET_EXCEEDED",
            "TIME_BUDGET",
            "STUCK",
            "ERROR",  # e.g. VLM parse fail while still on store header
        }
    )
    world = prog.get("world") if isinstance(prog.get("world"), dict) else {}
    cart_n = world.get("cart_count")
    cart_count_ge1 = isinstance(cart_n, int) and cart_n >= 1
    if not cart_count_ge1:
        # Also accept counted chrome in digest/summary (Host may lag world).
        cart_count_ge1 = bool(re.search(r"已添加\s*\d+\s*件", summary_blob))
    from .success_check import is_spec_sheet_open, wrong_store_chrome

    sheet_open = is_spec_sheet_open(summary_blob)
    wrong_storeish = wrong_store_chrome(summary_blob)
    # Phase Z2: after successful add, store-header → type-in-run, not 外送.
    post_add_header = bool(done and cart_count_ge1 and headerish and not sheet_open)
    # Phase AD: after add (or mid-C) with spec sheet still up — dismiss then list-tap.
    post_add_sheet = bool(cart_count_ge1 and sheet_open)
    if done:
        suggestion = (
            "Goal reached. Before advancing the next slot, open "
            "evidence_refs.screenshot (or observe detail=screenshot) and confirm "
            "world-state (SKU in cart / price), not bare 已添加. Carry "
            "progress/screen_digest; do not HOME/force-stop. Optional follow-up: "
            "short android_run with omit_package= and cold_start=false only if "
            "refining the same screen. Merge task_patch then immediately next run "
            "(Phase AD gap: no long recap)."
        )
        if post_add_sheet:
            suggestion += (
                " Phase AD/AF: spec sheet still open after add — next gun dismiss "
                "sheet (not 去结算), then if 2nd SKU row is already on the list "
                "tap its「选规格」→「加入购物车」; do NOT type_query_while_sheet / "
                "reopen_search / L0 main loop. type-replace only if find shows ABSENT."
            )
            if not hints or hints == ["外送", "选规格"] or hints == ["请输入商品名"]:
                hints = ["选规格", "加入购物车"]
        elif cart_count_ge1 and "选规格" in summary_blob and not sheet_open:
            suggestion += (
                " Phase AF Y-thin: after add, list already shows「选规格」— next gun "
                "list_tap 2nd SKU「选规格」→「加入购物车」; do NOT default type_replace/改搜 "
                "(P-c); B→C 0×find; honor dont L0_main_loop."
            )
            if not hints or hints == ["外送", "选规格"] or hints == ["请输入商品名"]:
                hints = ["选规格", "加入购物车"]
        elif post_add_header:
            suggestion += (
                " Phase Z: after add, UI looks like store header — next gun "
                "type-in-run: tap「请输入商品名」then search next SKU; "
                "do NOT tap_外送_after_add / l0_swipe_menu / A2 外送."
            )
            if not hints or hints == ["外送", "选规格"]:
                hints = ["请输入商品名"]
        next_actor = "done"
    else:
        suggestion = (
            "Resume with a short android_run from the current screen; "
            "omit package= (or cold_start=false) so mau does not force-stop; "
            "avoid L0 as the main loop. Prefer resume.do fields; honor dont[]. "
            "Phase U: open evidence_refs.screenshot before rewriting the goal. "
            "Phase AD: after STUCK use ≤1 find or replace hints — no L0 chain."
        )
        if early_stuck:
            suggestion += (
                " Phase T: find → replace tree_hints → in-store short run; "
                "do NOT reopen_search_enter (search results → re-enter store) "
                "unless find shows you left the store package/chrome."
            )
        if post_add_sheet or (sheet_open and early_stuck):
            suggestion += (
                " Phase AD: spec sheet open — dismiss first, then list-tap next "
                "SKU「选规格」; dont type_query_while_sheet / reopen_search_enter."
            )
            if not hints or "请输入商品名" in hints:
                hints = [h for h in hints if h != "请输入商品名"] or [
                    "选规格",
                    "加入购物车",
                ]
        if wrong_storeish:
            suggestion += (
                " Phase AD: wrong-store chrome (便利店/超市) — leave shop, "
                "waimai-search the brand; do NOT explore_list as main recovery / L0."
            )
        from .stage_preflight import STATUS_CONTEXT_MISMATCH, absent_resume_suggestion

        if status == STATUS_CONTEXT_MISMATCH or status == "CONTEXT_MISMATCH":
            suggestion = (
                "Phase AE CONTEXT_MISMATCH: do NOT resend the same goal. "
                "Call short android_run from resume.do (already repaired for live ui). "
                "Override only with force_stage=true after checking evidence_refs.screenshot."
            )
            next_actor = "host"
        else:
            absent_bit = absent_resume_suggestion(reason, last_summary)
            if absent_bit:
                suggestion += absent_bit
        if "wrong_package" in reason_l or "package want" in reason_l:
            suggestion += (
                " Wrong app/package after launch (e.g. SMS ad): press BACK or "
                "re-open target package, then short android_run cold_start=false."
            )
        if "absent_after_explore" in reason_l:
            suggestion += (
                " Phase V: explore_list returned ABSENT_AFTER_EXPLORE — do NOT "
                "rewrite goal to a near-miss/forbid SKU; change targets/query and "
                "re-explore, or confirm with human. Open evidence_refs; honor seen_labels."
            )
            # Phase X3: dirty explore on menu/cart → in-store search, not re-explore.
            surface = guess_surface(
                last_summary,
                list((digest.get("labels") or [])[:24])
                if isinstance(digest.get("labels"), list)
                else [],
            )
            if surface in {"menu", "cart"}:
                suggestion += (
                    " Phase X: ui looks like menu/cart after explore — prefer "
                    "in-store search android_run (type query + 选规格); do NOT "
                    "explore_again_same_surface."
                )
        if store_header_resume:
            suggestion += (
                " Phase AC: store header — next gun tap顶栏「搜索」(magnifier) until「请输入商品名」;"
                " then type-in-run SKU. Do NOT put SKU/选规格 in tree_hints on header;"
                " do NOT tap_外送_before_search / l0_swipe_menu / A2 露菜单 / explore_sku_on_header."
            )
            if not hints or hints == ["外送", "选规格"]:
                hints = ["搜索"]
            elif "请输入商品名" in hints and "搜索" not in hints:
                # Prefer open-search affordance on header before SKU needles.
                hints = ["搜索"] + [h for h in hints if h != "请输入商品名"]
        next_actor = "host"
    policy = prog.get("policy") if isinstance(prog.get("policy"), dict) else {}
    bans = [str(x) for x in (policy.get("banned_hint_labels") or [])]
    if any(("已添加" in b) or (b == "去结算") for b in bans):
        suggestion += (
            " Warn: policy.banned_hint_labels includes 已添加/去结算 — "
            "drops Guard-deny + progress_hold on cart chrome; ban SKU/马上抢 only "
            "while still acquiring."
        )
    dont = [
        "HOME",
        "force_stop",
        "launch_app",
        "rewrite_goal_from_scratch",
        "propose_action_loop",
    ]
    if early_stuck:
        dont.append("reopen_search_enter")
        if "L0_main_loop" not in dont:
            dont.append("L0_main_loop")
    if status in {"STUCK", TERMINAL_STUCK, "TIME_BUDGET", "BUDGET_EXCEEDED"}:
        if "L0_main_loop" not in dont:
            dont.append("L0_main_loop")
    if "absent_after_explore" in reason_l:
        surface = guess_surface(
            last_summary,
            list((digest.get("labels") or [])[:24])
            if isinstance(digest.get("labels"), list)
            else [],
        )
        if surface in {"menu", "cart"}:
            dont.append("explore_again_same_surface")
    if store_header_resume:
        dont.append("l0_swipe_menu")
        dont.append("tap_外送_before_search")
        dont.append("explore_sku_on_header")
    if post_add_header:
        dont.append("l0_swipe_menu")
        dont.append("tap_外送_after_add")
    if post_add_sheet or (sheet_open and (done or early_stuck)):
        dont.append("type_query_while_sheet")
        dont.append("reopen_search_enter")
        if "L0_main_loop" not in dont:
            dont.append("L0_main_loop")
    if wrong_storeish and not done:
        dont.append("explore_as_main_recovery")
        dont.append("L0_main_loop")
    if status in {"CONTEXT_MISMATCH", TERMINAL_CONTEXT_MISMATCH}:
        for d in ("resend_same_goal", "L0_main_loop"):
            if d not in dont:
                dont.append(d)
    # Phase AF: after B-like add with list chrome, bias resume.do toward list_tap
    # so Host echo does not re-fire type_replace.
    do_goal = goal
    if (
        done
        and cart_count_ge1
        and "选规格" in summary_blob
        and not sheet_open
        and not post_add_header
    ):
        do_goal = (
            "同一店内列表已见下一杯：直接点其「选规格」→「加入购物车」。"
            "不要改搜、不要回搜重进。成功须「已添加2件」。不要支付。"
        )
        if "L0_main_loop" not in dont:
            dont.append("L0_main_loop")
        if "type_replace_while_list" not in dont:
            dont.append("type_replace_while_list")
    elif post_add_sheet and done:
        do_goal = (
            "规格弹层仍开：先关掉弹层（勿点去结算），再在列表点下一杯「选规格」。"
            "不要改搜。"
        )
    return {
        # Legacy keys (compat)
        "action": "android_run",
        "suggestion": suggestion,
        "goal": do_goal if done else goal,
        "package": package or "",
        "last_summary": (last_summary or "")[:300],
        "recommended_max_steps": 8,
        "cold_start": False,
        "reason": status or "",
        # ResumeSpec (structured)
        "next_actor": next_actor,
        "do": {
            "tool": "android_run",
            "goal": do_goal if (done or post_add_sheet) else goal,
            "omit_package": True,
            "cold_start": False,
            "max_steps": 8,
            "tree_hints": hints,
            "success_check": check or {},
        },
        "dont": dont,
        "progress": prog,
        "screen_digest": digest,
    }


@dataclass
class RunResult:
    status: str
    goal: str
    steps: int
    model: str
    trace_id: str
    trace_dir: str
    last_summary: str = ""
    package: str = ""
    reason: str = ""
    history: list[dict[str, Any]] = field(default_factory=list)
    tips: list[str] = field(default_factory=list)
    screen: dict[str, Any] | None = None
    success_check: dict[str, Any] | None = None
    success_verdict: dict[str, Any] | None = None
    trace_summary: dict[str, Any] | None = None
    cost_report: dict[str, Any] | None = None
    continue_hint: dict[str, Any] | None = None
    progress: dict[str, Any] | None = None
    screen_digest: dict[str, Any] | None = None
    # Non-terminal stall signals (no_progress / unchanged_screen): Host warnings, not STUCK.
    stall_warnings: list[str] = field(default_factory=list)
    thread_id: str = ""

    def to_dict(self) -> dict[str, Any]:
        out = {
            "status": self.status,
            "goal": self.goal,
            "steps": self.steps,
            "model": self.model,
            "trace_id": self.trace_id,
            "trace_dir": self.trace_dir,
            "last_summary": self.last_summary,
            "package": self.package,
            "reason": self.reason,
            "history": self.history,
        }
        if self.tips:
            out["tips"] = self.tips
        if self.screen is not None:
            out["screen"] = self.screen
        if self.success_check is not None:
            out["success_check"] = self.success_check
        if self.success_verdict is not None:
            out["success_verdict"] = self.success_verdict
        if self.trace_summary is not None:
            out["trace_summary"] = self.trace_summary
        if self.cost_report is not None:
            out["cost_report"] = self.cost_report
        if self.continue_hint is not None:
            out["continue_hint"] = self.continue_hint
            # Alias for Host TaskState consumers
            out["resume"] = self.continue_hint
        progress = dict(self.progress) if isinstance(self.progress, dict) else self.progress
        needs_verify = None
        try:
            from .host_slots import apply_goal_verify_gate

            progress, needs_verify = apply_goal_verify_gate(
                progress, status=self.status
            )
        except Exception:  # noqa: BLE001 — never break run result
            needs_verify = None
        if progress:
            out["progress"] = progress
        if needs_verify:
            out["needs_verify"] = needs_verify
        if self.screen_digest is not None:
            out["screen_digest"] = self.screen_digest
        digest = self.screen_digest if isinstance(self.screen_digest, dict) else {}
        resume = self.continue_hint
        if needs_verify:
            resume = dict(resume) if isinstance(resume, dict) else {}
            resume["needs_verify"] = needs_verify
            do = dict(resume.get("do") or {})
            do["tool"] = "commit_slot"
            do["slot_id"] = needs_verify.get("slot_id")
            do["sku_keys"] = list(needs_verify.get("sku_keys") or [])
            if needs_verify.get("min_count") is not None:
                do["min_count"] = needs_verify["min_count"]
            resume["do"] = do
            mode = str(needs_verify.get("verify_mode") or "")
            if mode == "surface":
                resume["suggestion"] = (
                    "Phase AG8: GOAL_REACHED ≠ completed_slots. "
                    "commit_slot re-checks done_when on live UI (surface); "
                    "then next_slot."
                )
                do.pop("sku_keys", None)
            else:
                resume["suggestion"] = (
                    "Phase AG: GOAL_REACHED ≠ completed_slots. Open cart if needed, "
                    "then commit_slot / verify_cart until VERIFIED before next_slot."
                )
            if needs_verify.get("verify_mode"):
                do["verify_mode"] = needs_verify.get("verify_mode")
            out["continue_hint"] = resume
            out["resume"] = resume
        out["task_patch"] = build_task_patch(
            status=self.status,
            goal=self.goal,
            trace_id=self.trace_id,
            trace_dir=self.trace_dir,
            progress=progress,
            screen_digest=self.screen_digest,
            resume=resume if isinstance(resume, dict) else self.continue_hint,
            package=str(digest.get("package") or self.package or ""),
            summary=str(self.last_summary or ""),
        )
        if needs_verify:
            patch = out["task_patch"]
            patch["needs_verify"] = needs_verify
            warn = list(patch.get("warnings") or [])
            warn.append("needs_verify: do not append completed_slots until commit_slot")
            patch["warnings"] = list(dict.fromkeys(warn))
        if self.stall_warnings:
            out["stall_warnings"] = list(self.stall_warnings)
            patch = out["task_patch"]
            patch["warnings"] = list(
                dict.fromkeys(list(patch.get("warnings") or []) + self.stall_warnings)
            )
        return attach_trace_ids(out, self.thread_id, self.trace_id)


def _action_name(action: dict[str, Any] | None, proposed: GrounderResult | None = None) -> str:
    if action and action.get("action"):
        return str(action.get("action"))
    if proposed and proposed.action and proposed.action.get("action"):
        return str(proposed.action.get("action"))
    return ""


def _record_step_timing(
    session: DeviceSession,
    entry: dict[str, Any],
    *,
    step: int,
    model: str,
    observe_ms: int,
    grounder_ms: int = 0,
    act_ms: int = 0,
    proposed: GrounderResult | None = None,
    action: dict[str, Any] | None = None,
    via: str = VIA_ANDROID_RUN,
    vlm_skipped: bool = False,
    skip_reason: str = "",
    observe_breakdown: dict[str, Any] | None = None,
) -> dict[str, Any]:
    # Phase ms from perf_counter; tokens/calls from GrounderResult when present.
    bd = observe_breakdown if isinstance(observe_breakdown, dict) else entry.get("observe_breakdown")
    span = build_step_span(
        step=step,
        model=model,
        observe_ms=observe_ms,
        grounder_ms=grounder_ms,
        act_ms=act_ms,
        prompt_tokens=int(proposed.prompt_tokens) if proposed else 0,
        completion_tokens=int(proposed.completion_tokens) if proposed else 0,
        grounder_calls=int(proposed.call_count) if proposed else 0,
        action=_action_name(action, proposed),
        via=via,
        vlm_skipped=vlm_skipped,
        skip_reason=skip_reason,
        observe_breakdown=bd if isinstance(bd, dict) else None,
    )
    guard = entry.get("guard") if isinstance(entry.get("guard"), dict) else None
    if guard:
        if guard.get("act_class"):
            span["act_class"] = str(guard.get("act_class") or "")
        if guard.get("target_key"):
            span["target_key"] = str(guard.get("target_key") or "")
        if guard.get("code"):
            span["guard_code"] = str(guard.get("code") or "")
    if entry.get("action_fp"):
        span["action_fp"] = str(entry["action_fp"])
    entry["timing"] = span
    if vlm_skipped:
        entry["vlm_skipped"] = True
    if skip_reason:
        entry["skip_reason"] = skip_reason
    session.log_event(dict(span))
    return span


def _action_fingerprint(action: dict[str, Any] | None, mapped: dict[str, Any] | None) -> str:
    if not action:
        return "none"
    kind = str(action.get("action") or "")
    if mapped and "pixel" in mapped:
        return f"{kind}:{mapped.get('pixel')}:{mapped.get('pixel2')}"
    return f"{kind}:{action.get('coordinate')}:{action.get('text')}:{action.get('button')}"


def _normalize_summary(summary: str) -> str:
    return re.sub(r"\s+", " ", (summary or "").strip())


def screen_signature(
    *,
    package: str,
    summary: str,
    xml: str = "",
) -> str:
    """Stable-ish screen id for unchanged detection (no image hash required).

    Always folds in a systemui-filtered foreground tree fingerprint so ColorOS
    status-bar noise cannot pin the signature across real UI changes.
    """
    from .tree import screen_digest_labels

    pkg = (package or "").strip()
    summ = _normalize_summary(summary)
    labels = screen_digest_labels(xml or "", package=pkg or None, max_labels=16, max_nodes=80)
    tree_fp = "|".join(labels) if labels else ""
    # Prefer digest when summary is empty/thin; always append fingerprint when present.
    if tree_fp:
        return f"{pkg}::{summ}::{tree_fp}"
    return f"{pkg}::{summ}"


def screen_digest_dict(
    *,
    package: str,
    summary: str,
    xml: str = "",
    screenshot_path: str = "",
    xml_path: str = "",
) -> dict[str, Any]:
    """Host-facing digest: filtered labels + signature + evidence paths (no full XML)."""
    from .tree import screen_digest_labels

    pkg = (package or "").strip()
    labels = screen_digest_labels(xml or "", package=pkg or None, max_labels=24, max_nodes=120)
    out: dict[str, Any] = {
        "package": pkg,
        "labels": labels,
        "summary": _normalize_summary(summary)[:240],
        "signature": screen_signature(package=pkg, summary=summary, xml=xml),
    }
    refs: dict[str, str] = {}
    if screenshot_path:
        refs["screenshot"] = str(screenshot_path)
    if xml_path:
        refs["xml"] = str(xml_path)
    if refs:
        out["evidence_refs"] = refs
    return out


def resolve_stuck_same_summary(value: int | None = None) -> int:
    """Default 3; ``0`` disables. Env ``MAU_STUCK_SAME_SUMMARY`` overrides when value is None."""
    if value is not None:
        return max(0, int(value))
    raw = os.getenv("MAU_STUCK_SAME_SUMMARY", "").strip()
    if raw:
        try:
            return max(0, int(raw))
        except ValueError:
            pass
    return _DEFAULT_STUCK_SAME


# 「X」 right after 搜/换搜/搜索/输入 is text to TYPE, not a control to tap. As a tap
# hint it substring-matches unrelated chips (「拿铁」 → hot-search 花生拿铁, which then
# runs the wrong search and pollutes the search history). 「历史搜索里的「X」」 is a
# real chip and stays a hint.
_TYPED_KEYWORD_PREFIX_RE = re.compile(r"(?:搜索?|输入|键入)\s*$")
# 「X」 in 若「X」高亮 / 落在「X」 names a condition to check, not a control to tap.
# The waimai channel has a real 「自取」 tab, so treating that quote as a tap hint
# leaves the delivery path before the store is even opened. 「点「自取」」 stays a hint.
_CONDITION_PREFIX_RE = re.compile(r"(?:若|如果|当|落在|处于)\s*$")
_CONDITION_SUFFIX_RE = re.compile(r"^\s*(?:高亮|选中|已选)")


def _is_typed_keyword(goal: str, start: int) -> bool:
    window = goal[max(0, start - 6) : start]
    return bool(_TYPED_KEYWORD_PREFIX_RE.search(window)) and "历史" not in window


def _is_condition_quote(goal: str, start: int, end: int) -> bool:
    left = goal[max(0, start - 8) : start]
    right = goal[end : end + 4]
    return bool(_CONDITION_PREFIX_RE.search(left) or _CONDITION_SUFFIX_RE.search(right))


def extract_quoted_labels(goal: str, *, max_labels: int = 4) -> list[str]:
    """Pull short quoted labels from goal for tree-first find.

    Quoted text that the goal says to type (搜「X」/ 换搜「X」/ 输入「X」) is skipped:
    it is a search keyword, not something to tap.
    Quoted text that only names a condition (若「X」高亮 / 落在「X」) is skipped too.
    """
    out: list[str] = []
    seen: set[str] = set()
    for m in _QUOTED_LABEL_RE.finditer(goal or ""):
        if _is_typed_keyword(goal or "", m.start()):
            continue
        if _is_condition_quote(goal or "", m.start(), m.end()):
            continue
        lab = (m.group(1) or "").strip()
        if not lab or lab in seen:
            continue
        seen.add(lab)
        out.append(lab)
        if len(out) >= max_labels:
            break
    return out


def collect_tree_candidates(
    goal: str,
    tree_hints: list[str] | None = None,
) -> list[str]:
    cands: list[str] = []
    seen: set[str] = set()
    for raw in list(tree_hints or []) + extract_quoted_labels(goal):
        lab = str(raw or "").strip()
        if not lab or lab in seen:
            continue
        seen.add(lab)
        cands.append(lab)
    return cands


def try_tree_shortcut(
    session: DeviceSession,
    candidates: list[str],
) -> dict[str, Any] | None:
    """Resolve a safe tap for the first usable tree hint.

    Uses :func:`mano_android_use.tree.resolve_tap_target` (clickable / ancestor,
    reject bottom overlays that do not own the hint) on the last XML dump.
    Falls back to legacy "exactly one find center" only when XML is empty.
    """
    if not candidates:
        return None
    from .tree import resolve_tap_target

    xml = getattr(session, "last_xml", "") or ""
    pkg = getattr(session, "last_package", None) or None
    if xml.strip():
        for query in candidates:
            hit = resolve_tap_target(xml, query, package=pkg, limit=8)
            if hit:
                return hit
        # Fall through: unit fakes / sparse dumps may only populate session.find.

    for query in candidates:
        found = session.find(query, limit=5)
        hits = list(found.get("hits") or [])
        with_center = [
            h for h in hits if isinstance(h.get("center"), list) and len(h["center"]) >= 2
        ]
        if len(with_center) == 1:
            c = with_center[0]["center"]
            return {
                "query": query,
                "x": int(c[0]),
                "y": int(c[1]),
                "hit": with_center[0],
            }
    return None


def _instruction(
    goal: str,
    summary: str,
    step: int,
    max_steps: int,
    *,
    success_check: SuccessCheck | None = None,
    check_feedback: str = "",
    goal_context: str = "",
    progress: dict[str, Any] | None = None,
    digest_labels: list[str] | None = None,
    som_block: str = "",
) -> str:
    parts: list[str] = []
    if goal_context.strip():
        parts.append(goal_context.strip())
    # Phase AH: VLM terminate:success is never a DONE path (observe success_check is).
    terminate_line = (
        "Propose the single next UI action toward the goal. "
        "Do NOT return terminate:success — mau detects success only when Host "
        "success_check labels appear on screen after an observe. "
        "Never pay, confirm payment, or submit an order."
    )
    parts.extend(
        [
            f"User goal: {goal}",
            f"Step {step}/{max_steps}. Current screen summary: {summary}",
            terminate_line,
        ]
    )
    # Short RunMemory view for Grounder (format on demand; keep token-light).
    parts.extend(progress_prompt_lines(progress))
    labels = [str(x).strip() for x in (digest_labels or []) if str(x).strip()]
    if labels:
        parts.append("Screen digest labels: " + ", ".join(labels[:16]) + ".")
    if som_block.strip():
        parts.append(som_block.strip())
    if success_check and not success_check.is_empty():
        parts.append(
            "External success_check (must hold before success is accepted): "
            + str(success_check.to_dict())
        )
    if check_feedback:
        parts.append(f"Previous terminate rejected: {check_feedback}. Continue toward the goal.")
    return "\n".join(parts)


@ensure_trace("android_run")
@with_steps
def android_run(
    session: DeviceSession,
    goal: str,
    *,
    max_steps: int = 25,
    model: str | None = None,
    package: str | None = None,
    stuck_repeat: int = 3,
    stuck_same_summary: int | None = None,
    success_check: SuccessCheck | dict[str, Any] | None = None,
    goal_context: str = "",
    wall_budget_ms: int = 0,
    tree_hints: list[str] | None = None,
    cold_start: bool = False,
    new_trace: bool = True,
    initial_progress: dict[str, Any] | None = None,
    context_forbid_labels: list[str] | str | None = None,
    context_expect_any: list[str] | str | None = None,
    no_progress_k: int | None = None,
    force_stage: bool = False,
    auto_back_recover: bool | None = None,
    heuristic_stuck: bool | None = None,
) -> RunResult:
    """Run a bounded observe→propose→act loop toward ``goal``.

    Optional ``success_check`` (package / labels_any / labels_all) is an external
    verifier: early-stop when the screen matches; veto model ``terminate:success``
    when it does not.

    ``stuck_same_summary``: if > 0, skip VLM on unchanged screen (wait, then
    STUCK). Default 3; ``0`` disables; ``None`` reads ``MAU_STUCK_SAME_SUMMARY``.
    After a successful ``type`` / ``click`` / ``swipe``, the next
    ``_ACT_GRACE_STEPS`` steps are not treated as unchanged so IME / sheets can settle.

    ``auto_back_recover``: whether a *blind* system BACK may be used to recover
    (unchanged screen, ``no_progress``, ``wrong_context``). Default off
    (``None`` reads ``MAU_AUTO_BACK_RECOVER``): a BACK after a confirm can undo a
    result whose frame has not rendered yet. Off means wait / stop and leave the
    screen untouched for the Host. BACK chosen on purpose by the grounder is unaffected.

    ``heuristic_stuck``: whether *inferred* stalls may end the run as ``STUCK``
    (``no_progress`` K, ``progress_hold``, ``unchanged_screen``). Default off
    (``None`` reads ``MAU_HEURISTIC_STUCK``): they only add ``stall_warnings`` /
    ``task_patch.warnings`` and the run continues (an unchanged screen stops
    skipping the VLM and lets the grounder act). ``STUCK`` stays for evidence-based
    stops: ``wrong_package``, ``absent_after_explore``, ``wrong_context``,
    ``terminate`` (non-success) and repeated identical actions.

    ``tree_hints``: optional labels for tree-first find before VLM (also uses
    quoted labels inside ``goal``). Unique hit → tap with ``via=tree_shortcut``.

    ``wall_budget_ms``: if > 0, stop with TIME_BUDGET before the next observe once
    elapsed wall time reaches the budget (MCP soft timeout avoidance).

    ``package`` + ``cold_start=False`` (default): warm ensure (skip force-stop when
    already foreground). Pass ``cold_start=True`` only for a true relaunch.

    ``new_trace``: when True (default), rotate to a fresh ``trace_id``/``trace_dir`` so
    Host ``cost_report`` is scoped to this call. Plan stages pass False.

    ``initial_progress``: OR-seed from prior plan stage / Host TaskState (merge-only).

    Phase S: cart-stage no-progress streak (``MAU_NO_PROGRESS_K``, default 3) and
    optional Host ``context_forbid_labels`` / ``context_expect_any`` → ``STUCK``
    (``no_progress`` / ``wrong_context``) instead of burning the budget; with
    ``auto_back_recover`` on, one BACK is tried first. ``no_progress`` is only a
    warning unless ``heuristic_stuck`` is on; ``wrong_context`` always stops.

    Phase AE: first-step stage_preflight vs live ui → CONTEXT_MISMATCH + repair
    resume.do unless ``force_stage=true`` (journal bypass).
    """
    if new_trace and hasattr(session, "begin_trace"):
        session.begin_trace()
    elif hasattr(session, "note_android_run_begin"):
        # Plan stages (new_trace=False) still disarm STUCK→L0 gate.
        session.note_android_run_begin()
    goal = (goal or "").strip()
    force_stage = bool(force_stage)
    stuck_same_summary = resolve_stuck_same_summary(stuck_same_summary)
    tree_candidates = collect_tree_candidates(goal, tree_hints)
    if isinstance(success_check, dict):
        success_check = SuccessCheck.from_mapping(success_check)
    check_dict = success_check.to_dict() if isinstance(success_check, SuccessCheck) else None
    note_android_run_inputs(
        goal=goal,
        tree_hints=list(tree_hints or []),
        success_check=check_dict,
        max_steps=max_steps,
        wall_budget_ms=wall_budget_ms,
        package=package or "",
        cold_start=cold_start,
        context_forbid_labels=context_forbid_labels or [],
        context_expect_any=context_expect_any or [],
        force_stage=force_stage,
        progress=initial_progress,
    )

    if not goal:
        return RunResult(
            status=TERMINAL_ERROR,
            goal=goal,
            steps=0,
            model=model or "",
            trace_id=session.trace_id,
            trace_dir=str(session.trace_dir),
            reason="empty goal",
            tips=build_tips(include_playbook=True),
            success_check=check_dict,
        )

    # Consumer preflight: try one wake; still off → NEED_HUMAN (no Core change).
    screen = session.ensure_awake(auto_wake=True)
    if not screen.get("awake"):
        tips = build_tips(screen=screen, include_playbook=True)
        session.log_event(
            {"event": "android_run_stop", "status": TERMINAL_HUMAN, "reason": "screen_off"}
        )
        return RunResult(
            status=TERMINAL_HUMAN,
            goal=goal,
            steps=0,
            model=model or "",
            trace_id=session.trace_id,
            trace_dir=str(session.trace_dir),
            reason="screen off or not awake after KEYCODE_WAKEUP; unlock device and retry",
            tips=tips,
            screen=screen,
            history=[{"event": "screen_preflight", **screen}],
        )

    if package:
        launched = session.launch(package, cold=bool(cold_start))
        if not launched.get("ok"):
            return RunResult(
                status=TERMINAL_BLOCKED if launched.get("code") == "BLOCKED_BY_POLICY" else TERMINAL_ERROR,
                goal=goal,
                steps=0,
                model=model or "",
                trace_id=session.trace_id,
                trace_dir=str(session.trace_dir),
                reason=str(launched.get("reason") or launched),
                history=[{"event": "launch", **launched}],
            )

    grounder = Grounder(model)
    note_android_run_model(getattr(grounder, "model", None) or model)
    history: list[dict[str, Any]] = []
    recent: list[str] = []
    last_summary = ""
    last_package = ""
    check_feedback = ""
    prev_screen_sig = ""
    unchanged_streak = 0
    act_grace_remaining = 0
    # Grace arms at most once per screen signature so repeated no-op clicks
    # cannot refresh the window forever and block unchanged→STUCK.
    act_grace_sig = ""
    progress: dict[str, Any] = {}
    last_digest: dict[str, Any] = {}
    t_run0 = time.perf_counter()
    wall_budget_ms = max(0, int(wall_budget_ms or 0))
    explore_embedded = False

    def _merge_progress(extra: dict[str, Any] | None) -> None:
        nonlocal progress
        progress = or_merge_progress(progress, extra)

    # explore_embedded is mutated in the step loop (Phase V3).

    _merge_progress(initial_progress)
    # Host policy.banned_hint_labels drops success/payment CTAs from tree-first taps.
    tree_candidates = filter_tree_candidates(tree_candidates, progress)
    early = EarlyStopState.fresh(
        progress=progress,
        success_check=success_check,
        no_progress_k=no_progress_k,
        context_forbid_labels=context_forbid_labels,
        context_expect_any=context_expect_any,
        auto_back_recover=auto_back_recover,
        heuristic_stuck=heuristic_stuck,
    )

    def _result(
        status: str,
        *,
        steps: int,
        reason: str,
        verdict: dict[str, Any] | None = None,
        with_continue_hint: bool = False,
    ) -> RunResult:
        del with_continue_hint  # ResumeSpec is always attached now.
        step_end()
        trace_doc = write_trace(
            session.trace_dir,
            trace_id=session.trace_id,
            goal=goal,
            status=status,
            model=grounder.model,
            history=history,
        )
        hint = continue_hint_for_run(
            goal=goal,
            package=last_package,
            last_summary=last_summary,
            status=status,
            reason=reason,
            progress=progress,
            screen_digest=last_digest,
            tree_hints=tree_candidates,
            success_check=check_dict,
        )
        return RunResult(
            status=status,
            goal=goal,
            steps=steps,
            model=grounder.model,
            trace_id=session.trace_id,
            trace_dir=str(session.trace_dir),
            last_summary=last_summary,
            package=last_package,
            reason=reason,
            history=history,
            success_check=check_dict,
            success_verdict=verdict,
            # Host cost is scoped to this android_run history (not prior MCP
            # tasks that may share a long-lived DeviceSession before begin_trace).
            trace_summary=trace_summary_from_doc(trace_doc),
            cost_report=cost_report_from_trace(session, history),
            continue_hint=hint,
            progress=dict(progress) if progress else None,
            screen_digest=dict(last_digest) if last_digest else None,
            stall_warnings=list(early.stall_warnings),
        )

    def _early_stop_or_recover(
        entry: dict[str, Any],
        *,
        step: int,
        observe_ms: int,
        grounder_ms: int = 0,
        act_ms: int = 0,
        proposed: Any = None,
        action: dict[str, Any] | None = None,
        via: str = VIA_ANDROID_RUN,
        decision: str | None,
    ) -> RunResult | str | None:
        """Handle Phase S decision. Returns RunResult (STUCK), ``\"continue\"``, or None."""
        if not decision:
            return None
        if decision == "recover":
            t0 = time.perf_counter()
            exec_result = session.press("BACK", via=VIA_ANDROID_RUN)
            recover_ms = max(0, int((time.perf_counter() - t0) * 1000))
            entry["early_stop_recover"] = True
            entry["early_stop_reason"] = early.pending_stop_reason or "early_stop"
            entry["execution_recover"] = exec_result
            session.log_event(
                {
                    "event": "early_stop_recover",
                    "step": step,
                    "via": early.pending_stop_reason or "early_stop",
                    "reason": early.pending_stop_reason or "early_stop",
                }
            )
            _record_step_timing(
                session,
                entry,
                step=step,
                model=grounder.model,
                observe_ms=observe_ms,
                grounder_ms=grounder_ms,
                act_ms=act_ms + recover_ms,
                proposed=proposed,
                action=action or {"action": "system_button", "button": "BACK"},
                via=via,
                vlm_skipped=grounder_ms == 0 and proposed is None,
                skip_reason="early_stop_recover",
            )
            history.append(entry)
            return "continue"
        # STUCK: no_progress / wrong_context
        reason_code = decision
        entry["early_stop"] = reason_code
        _record_step_timing(
            session,
            entry,
            step=step,
            model=grounder.model,
            observe_ms=observe_ms,
            grounder_ms=grounder_ms,
            act_ms=act_ms,
            proposed=proposed,
            action=action,
            via=via,
            vlm_skipped=grounder_ms == 0 and proposed is None,
            skip_reason=reason_code,
        )
        entry["stop"] = TERMINAL_STUCK
        history.append(entry)
        session.log_event(
            {
                "event": "android_run_stop",
                "status": TERMINAL_STUCK,
                "step": step,
                "via": reason_code,
                "reason": reason_code,
            }
        )
        label = (
            "no progress (cart stage)"
            if reason_code == REASON_NO_PROGRESS
            else "wrong context"
        )
        return _result(
            TERMINAL_STUCK,
            steps=step,
            reason=f"{label} ({reason_code})",
            with_continue_hint=True,
        )

    for step in range(1, max_steps + 1):
        step_end()
        if wall_budget_ms > 0:
            elapsed_ms = max(0, int((time.perf_counter() - t_run0) * 1000))
            if elapsed_ms >= wall_budget_ms:
                session.log_event(
                    {
                        "event": "android_run_stop",
                        "status": TERMINAL_TIME_BUDGET,
                        "step": max(0, step - 1),
                        "via": VIA_ANDROID_RUN,
                        "reason": "wall_budget_ms",
                        "wall_budget_ms": wall_budget_ms,
                        "elapsed_ms": elapsed_ms,
                    }
                )
                return _result(
                    TERMINAL_TIME_BUDGET,
                    steps=max(0, step - 1),
                    reason=f"wall_budget_ms={wall_budget_ms} elapsed_ms={elapsed_ms}",
                    with_continue_hint=True,
                )

        step_begin(step)
        t_obs0 = time.perf_counter()
        try:
            # Every step: one full capture (screenshot+XML). Tree gate / VLM skip
            # still apply on the same observe — no tree→full double tax.
            obs = session.observe(detail="both")
        except Exception as exc:  # noqa: BLE001 — fail fast; do not burn MCP wall
            observe_ms = max(0, int((time.perf_counter() - t_obs0) * 1000))
            session.log_event(
                {
                    "event": "android_run_stop",
                    "status": TERMINAL_ERROR,
                    "step": step,
                    "via": VIA_ANDROID_RUN,
                    "reason": "observe_failed",
                    "error": str(exc)[:300],
                    "observe_ms": observe_ms,
                }
            )
            return _result(
                TERMINAL_ERROR,
                steps=max(0, step - 1),
                reason=f"observe failed: {exc}",
                with_continue_hint=True,
            )
        observe_ms = max(0, int((time.perf_counter() - t_obs0) * 1000))
        observe_bd = _merge_observe_breakdown(None, obs)
        last_summary = str(obs.get("summary") or "")
        last_package = str(obs.get("package") or "")
        safety = obs.get("safety") or {}
        last_digest = screen_digest_dict(
            package=last_package,
            summary=last_summary,
            xml=session.last_xml or "",
            screenshot_path=str(obs.get("screenshot_path") or ""),
            xml_path=str(obs.get("xml_path") or ""),
        )
        # M4: suggest world.cart_count from a11y (Host OR-merges via task_patch).
        world_prog = suggest_world_progress(
            summary=last_summary,
            xml=session.last_xml or "",
            labels=list(last_digest.get("labels") or []),
        )
        if world_prog:
            _merge_progress(world_prog)
        early.note_world_progress(progress)
        sig = str(last_digest.get("signature") or "")
        entry: dict[str, Any] = {
            "step": step,
            "summary": last_summary,
            "package": last_package,
            "observe_safety": safety,
            "screen_sig": sig,
            "screen_digest": last_digest,
            "observe_breakdown": observe_bd,
            "capture_mode": obs.get("capture_mode") or "full",
        }
        step_bind(entry)
        if world_prog:
            entry["world_evidence"] = world_prog

        # Phase AE: stage↔ui preflight on first frame (no extra observe).
        if step == 1:
            from .stage_preflight import preflight_stage

            pf = preflight_stage(
                goal=goal,
                tree_hints=list(tree_hints or []) or tree_candidates,
                success_check=check_dict,
                summary=last_summary,
                labels=list(last_digest.get("labels") or []),
                progress=progress,
            )
            pf_event = {
                "event": "stage_preflight",
                "ok": pf.ok,
                "code": pf.code,
                "intent": pf.intent,
                "early_goal": pf.early_goal,
                "bypassed": bool(force_stage and not pf.ok and not pf.early_goal),
                "reason": pf.reason,
            }
            session.log_event(pf_event)
            entry["stage_preflight"] = pf_event
            if pf.early_goal:
                _record_step_timing(
                    session,
                    entry,
                    step=step,
                    model=grounder.model,
                    observe_ms=observe_ms,
                    vlm_skipped=True,
                    skip_reason="stage_preflight_early_goal",
                )
                entry["stop"] = TERMINAL_OK
                history.append(entry)
                session.log_event(
                    {
                        "event": "android_run_stop",
                        "status": TERMINAL_OK,
                        "step": step,
                        "reason": pf.reason or pf.code,
                    }
                )
                return _result(
                    TERMINAL_OK,
                    steps=step,
                    reason=pf.reason or pf.code or "stage_preflight_early_goal",
                )
            if not pf.ok:
                if force_stage:
                    session.log_event(
                        {
                            "event": "stage_preflight_bypassed",
                            "code": pf.code,
                            "reason": pf.reason,
                        }
                    )
                else:
                    _record_step_timing(
                        session,
                        entry,
                        step=step,
                        model=grounder.model,
                        observe_ms=observe_ms,
                        vlm_skipped=True,
                        skip_reason="stage_preflight_mismatch",
                    )
                    entry["stop"] = TERMINAL_CONTEXT_MISMATCH
                    history.append(entry)
                    session.log_event(
                        {
                            "event": "android_run_stop",
                            "status": TERMINAL_CONTEXT_MISMATCH,
                            "step": step,
                            "reason": pf.code or pf.reason,
                        }
                    )
                    result = _result(
                        TERMINAL_CONTEXT_MISMATCH,
                        steps=step,
                        reason=pf.code or pf.reason or "stage_ui_mismatch",
                    )
                    # Overlay repair onto ResumeSpec so Host can one-shot resume.
                    hint = dict(result.continue_hint or {})
                    if pf.suggestion:
                        hint["suggestion"] = pf.suggestion
                    hint["do"] = pf.repair_do()
                    hint["goal"] = pf.repair_goal or hint.get("goal") or goal
                    extra_dont = list(pf.dont or [])
                    base_dont = list(hint.get("dont") or [])
                    for d in extra_dont:
                        if d not in base_dont:
                            base_dont.append(d)
                    if "resend_same_goal" not in base_dont:
                        base_dont.append("resend_same_goal")
                    hint["dont"] = base_dont
                    hint["next_actor"] = "host"
                    hint["reason"] = TERMINAL_CONTEXT_MISMATCH
                    result.continue_hint = hint
                    result.reason = pf.code or result.reason
                    return result

        if safety.get("code") == "NEED_HUMAN" or safety.get("allow") is False:
            _record_step_timing(
                session,
                entry,
                step=step,
                model=grounder.model,
                observe_ms=observe_ms,
            )
            entry["stop"] = TERMINAL_HUMAN
            history.append(entry)
            session.log_event({"event": "android_run_stop", "status": TERMINAL_HUMAN, "step": step})
            return _result(
                TERMINAL_HUMAN,
                steps=step,
                reason=str(safety.get("reason") or "payment/submit UI"),
            )

        # Phase U3: after package= launch, first frame in another app (SMS ad,
        # etc.) → STUCK immediately — do not burn BUDGET grounding the wrong UI.
        if package and step == 1:
            want_pkg = str(package).strip()
            got_pkg = (last_package or "").strip()
            if want_pkg and got_pkg and got_pkg != want_pkg:
                reason = (
                    f"wrong_package after launch: want={want_pkg!r} got={got_pkg!r}"
                )
                _record_step_timing(
                    session,
                    entry,
                    step=step,
                    model=grounder.model,
                    observe_ms=observe_ms,
                )
                entry["stop"] = TERMINAL_STUCK
                entry["early_stop"] = "wrong_package"
                history.append(entry)
                session.log_event(
                    {
                        "event": "android_run_stop",
                        "status": TERMINAL_STUCK,
                        "step": step,
                        "via": VIA_ANDROID_RUN,
                        "reason": reason,
                        "want_package": want_pkg,
                        "got_package": got_pkg,
                    }
                )
                return _result(
                    TERMINAL_STUCK,
                    steps=step,
                    reason=reason,
                    with_continue_hint=True,
                )

        # Phase V3/X1: once per run, if SKU-like tree_hints miss on first frames,
        # embed explore_list before burning VLM — ABSENT → STUCK (no near-miss rewrite).
        # Phase X: skip embed on menu/cart/home unless goal asks to scroll/browse.
        if (
            not explore_embedded
            and step <= 2
            and tree_candidates
        ):
            targets = explore_targets_from_hints(tree_candidates)
            xml_now = session.last_xml or ""
            blob_now = f"{last_summary}\n{xml_now}"
            digest_labels = (
                list((last_digest or {}).get("labels") or [])
                if isinstance(last_digest, dict)
                else []
            )
            surface_now = guess_surface(last_summary, digest_labels)
            allow_embed = should_embed_explore(
                surface_guess=surface_now,
                goal=goal,
                summary=last_summary,
                labels=digest_labels,
            )
            need_explore = (
                bool(targets)
                and not any(t in blob_now for t in targets)
                and allow_embed
            )
            if bool(targets) and not any(t in blob_now for t in targets) and not allow_embed:
                explore_embedded = True  # noqa: PLW2901 — do not retry gate this run
                from .explore_list import is_store_header_without_search

                skip_reason = (
                    "store_header_sku_gate"
                    if is_store_header_without_search(last_summary, digest_labels)
                    else "surface_gate"
                )
                entry["explore_skipped"] = {
                    "reason": skip_reason,
                    "surface_guess": surface_now,
                    "targets": targets,
                }
                session.log_event(
                    {
                        "event": "explore_embed_skipped",
                        "reason": skip_reason,
                        "surface_guess": surface_now,
                        "targets": targets,
                        "step": step,
                    }
                )
            if need_explore:
                explore_embedded = True  # noqa: PLW2901 — flag for this run
                t_ex0 = time.perf_counter()
                # Phase AB3: leave headroom so Host MCP soft timeout is not eaten by swipes.
                explore_budget = 0
                if wall_budget_ms > 0:
                    elapsed0 = int((t_ex0 - t_run0) * 1000)
                    explore_budget = max(0, wall_budget_ms - elapsed0 - 8_000)
                explored = explore_list(
                    session,
                    targets=targets,
                    max_swipes=5,
                    dismiss_ime=False,
                    via=VIA_ANDROID_RUN,
                    wall_budget_ms=explore_budget,
                    t0=t_ex0 if explore_budget > 0 else None,
                )
                explore_ms = max(0, int((time.perf_counter() - t_ex0) * 1000))
                entry["explore_list"] = {
                    k: explored.get(k)
                    for k in (
                        "status",
                        "hit",
                        "targets",
                        "swipes",
                        "seen_labels",
                        "evidence_refs",
                        "reason",
                    )
                    if k in explored
                }
                entry["explore_ms"] = explore_ms
                # Refresh summary/digest after explore observes.
                last_summary = str(
                    (explored.get("actions") and last_summary) or last_summary
                )
                try:
                    obs2 = session.observe(detail="both")
                    observe_ms += max(
                        0, int((time.perf_counter() - t_ex0) * 1000) - explore_ms
                    )
                    last_summary = str(obs2.get("summary") or last_summary)
                    last_package = str(obs2.get("package") or last_package)
                    last_digest = screen_digest_dict(
                        package=last_package,
                        summary=last_summary,
                        xml=session.last_xml or "",
                        screenshot_path=str(obs2.get("screenshot_path") or ""),
                        xml_path=str(obs2.get("xml_path") or ""),
                    )
                    entry["summary"] = last_summary
                    entry["package"] = last_package
                    entry["screen_digest"] = last_digest
                except Exception:  # noqa: BLE001
                    pass
                if explored.get("status") == EXPLORE_ABSENT:
                    reason = (
                        "absent_after_explore targets="
                        + ",".join(repr(t) for t in targets)
                        + (
                            f" seen={explored.get('seen_labels')[:12]!r}"
                            if explored.get("seen_labels")
                            else ""
                        )
                    )
                    _record_step_timing(
                        session,
                        entry,
                        step=step,
                        model=grounder.model,
                        observe_ms=observe_ms,
                        act_ms=explore_ms,
                        vlm_skipped=True,
                        skip_reason="absent_after_explore",
                    )
                    entry["stop"] = TERMINAL_STUCK
                    entry["early_stop"] = "absent_after_explore"
                    history.append(entry)
                    session.log_event(
                        {
                            "event": "android_run_stop",
                            "status": TERMINAL_STUCK,
                            "step": step,
                            "via": VIA_ANDROID_RUN,
                            "reason": reason,
                            "explore_list": entry.get("explore_list"),
                        }
                    )
                    return _result(
                        TERMINAL_STUCK,
                        steps=step,
                        reason=reason,
                        with_continue_hint=True,
                    )
                if explored.get("status") == EXPLORE_FOUND:
                    entry["explore_hit"] = explored.get("hit")

        # External verifier BEFORE unchanged recover — so fare/cart screens are
        # not undone by a false-identical dirty signature (U2/ColorOS).
        if success_check and not success_check.is_empty():
            verdict = evaluate_success(
                success_check,
                package=last_package,
                summary=last_summary,
                xml=session.last_xml or "",
            )
            entry["success_check"] = verdict.to_dict()
            _merge_progress(progress_from_verdict(success_check, verdict))
            entry["progress"] = dict(progress)
            if verdict.ok:
                early.note_success()
                _record_step_timing(
                    session,
                    entry,
                    step=step,
                    model=grounder.model,
                    observe_ms=observe_ms,
                    vlm_skipped=True,
                    skip_reason="success_check",
                )
                entry["stop"] = TERMINAL_OK
                history.append(entry)
                session.log_event(
                    {"event": "android_run_stop", "status": TERMINAL_OK, "step": step, "via": "success_check"}
                )
                return _result(
                    TERMINAL_OK,
                    steps=step,
                    reason="success_check satisfied",
                    verdict=verdict.to_dict(),
                )

        # Phase S1 (fixed): judge the previous cart-relevant act against this observe.
        # Sheet-aware: a spec sheet is never dismissed with BACK (see settle_after_observe).
        from .success_check import is_spec_sheet_open as _sheet_open_np

        np_decision = early.settle_after_observe(
            sheet_open=_sheet_open_np(last_summary or ""),
        )
        if np_decision:
            entry["no_progress_streak"] = early.no_progress_streak
            handled = _early_stop_or_recover(
                entry,
                step=step,
                observe_ms=observe_ms,
                decision=np_decision,
            )
            if handled == "continue":
                continue
            if handled is not None:
                return handled

        # Phase S2: Host context expect/forbid (before unchanged / VLM).
        ctx_decision = early.note_context_observe(
            summary=last_summary,
            xml=session.last_xml or "",
            labels=list(last_digest.get("labels") or []),
        )
        if ctx_decision:
            entry["context_gate"] = {
                "decision": ctx_decision,
                "forbid": list(early.context_forbid),
                "expect_any": list(early.context_expect_any),
                "bad_streak": early.context_bad_streak,
            }
            handled = _early_stop_or_recover(
                entry,
                step=step,
                observe_ms=observe_ms,
                decision=ctx_decision,
            )
            if handled == "continue":
                continue
            if handled is not None:
                return handled

        if stuck_same_summary > 0 and prev_screen_sig and sig == prev_screen_sig:
            if act_grace_remaining > 0:
                # Recent type/click/swipe: do not BACK; let tree_shortcut / VLM continue.
                act_grace_remaining -= 1
                entry["act_grace"] = True
                entry["act_grace_remaining"] = act_grace_remaining
                # Keep type_grace_* aliases for older journals / tests.
                entry["type_grace"] = True
                entry["type_grace_remaining"] = act_grace_remaining
                unchanged_streak = 0
                prev_screen_sig = sig
                session.log_event(
                    {
                        "event": "act_grace_skip_unchanged",
                        "step": step,
                        "act_grace_remaining": act_grace_remaining,
                    }
                )
            elif early.heuristic_stuck and cart_or_fare_hold(progress):
                # Saw fare/cart labels but full success_check not yet ok — hold
                # the screen (no BACK) and hand Host a ResumeSpec with progress.
                _record_step_timing(
                    session,
                    entry,
                    step=step,
                    model=grounder.model,
                    observe_ms=observe_ms,
                    vlm_skipped=True,
                    skip_reason="progress_hold",
                    via=VIA_ANDROID_RUN,
                )
                entry["stop"] = TERMINAL_STUCK
                history.append(entry)
                session.log_event(
                    {
                        "event": "android_run_stop",
                        "status": TERMINAL_STUCK,
                        "step": step,
                        "via": "progress_hold",
                        "progress": dict(progress),
                    }
                )
                return _result(
                    TERMINAL_STUCK,
                    steps=step,
                    reason="progress hold (skip unchanged BACK; Host resume)",
                    with_continue_hint=True,
                )
            else:
                unchanged_streak += 1
                entry["unchanged_streak"] = unchanged_streak
                unchanged_fallthrough = False
                if (
                    unchanged_streak >= stuck_same_summary
                    and not early.heuristic_stuck
                ):
                    unchanged_fallthrough = True
                    # Inferred stall, not evidence: warn and let the grounder act on
                    # this frame instead of skipping the VLM or ending the run. A truly
                    # dead loop still ends via repeated-action STUCK / the budgets.
                    early.warn(
                        "unchanged_screen",
                        f"screen unchanged x{unchanged_streak}"
                        + (
                            " with cart/fare labels but success_check unmet"
                            if cart_or_fare_hold(progress)
                            else ""
                        ),
                    )
                    entry["unchanged_warn"] = unchanged_streak
                    session.log_event(
                        {
                            "event": "stall_warning",
                            "step": step,
                            "code": "unchanged_screen",
                            "unchanged_streak": unchanged_streak,
                        }
                    )
                elif unchanged_streak >= stuck_same_summary:
                    _record_step_timing(
                        session,
                        entry,
                        step=step,
                        model=grounder.model,
                        observe_ms=observe_ms,
                        vlm_skipped=True,
                        skip_reason="unchanged_stuck",
                        via=VIA_ANDROID_RUN,
                    )
                    entry["stop"] = TERMINAL_STUCK
                    history.append(entry)
                    session.log_event(
                        {
                            "event": "android_run_stop",
                            "status": TERMINAL_STUCK,
                            "step": step,
                            "via": VIA_ANDROID_RUN,
                            "reason": "unchanged_screen",
                            "unchanged_streak": unchanged_streak,
                        }
                    )
                    return _result(
                        TERMINAL_STUCK,
                        steps=step,
                        reason=f"unchanged screen x{unchanged_streak}",
                        with_continue_hint=True,
                    )
                if not unchanged_fallthrough:
                    # Graded recover: first unchanged → BACK; later → short wait. No VLM.
                    # Phase AF: never BACK-dismiss an open spec sheet while acquiring
                    # (suicide path); wait / STUCK instead so Host can confirm_add.
                    t_act0 = time.perf_counter()
                    from .success_check import is_spec_sheet_open as _sheet_open_af

                    sheet_block_back = _sheet_open_af(last_summary or "")
                    if unchanged_streak == 1 and not sheet_block_back and early.auto_back_recover:
                        exec_result = session.press("BACK", via=VIA_ANDROID_RUN)
                        recover_action = "system_button"
                        skip_reason = "unchanged_recover"
                    else:
                        time.sleep(0.4)
                        exec_result = {"ok": True, "waited": True, "via": VIA_ANDROID_RUN}
                        recover_action = "wait"
                        skip_reason = (
                            "unchanged_wait_sheet"
                            if sheet_block_back
                            else "unchanged_wait"
                        )
                    act_ms = max(0, int((time.perf_counter() - t_act0) * 1000))
                    entry["execution"] = exec_result
                    entry["unchanged_recover"] = skip_reason
                    session.log_event(
                        {
                            "event": "unchanged_recover",
                            "step": step,
                            "streak": unchanged_streak,
                            "action": recover_action,
                            "skip_reason": skip_reason,
                        }
                    )
                    _record_step_timing(
                        session,
                        entry,
                        step=step,
                        model=grounder.model,
                        observe_ms=observe_ms,
                        act_ms=act_ms,
                        action={"action": recover_action},
                        via="unchanged_recover",
                        vlm_skipped=True,
                        skip_reason=skip_reason,
                    )
                    history.append(entry)
                    # Keep prev_screen_sig so next observe can extend the streak.
                    continue
        else:
            unchanged_streak = 0
            prev_screen_sig = sig

        # Tree-first: unique find hit → Guard → tap without VLM.
        # Phase P3: Guard NO_OP / tap with no screen change → fall through to VLM
        # same step (do not count as progress / white-tap loop).
        tree_hit = try_tree_shortcut(session, tree_candidates)
        if tree_hit:
            used = str(tree_hit.get("query") or "")
            entry["tree_shortcut"] = {
                "query": tree_hit.get("query"),
                "xy": [tree_hit["x"], tree_hit["y"]],
            }
            guard_d = guard_proposed_act(
                progress=progress,
                kind="click",
                hint=used,
                goal=goal,
                action={"action": "click", "text": used},
            )
            entry["guard"] = guard_d.to_dict()
            if not guard_d.allow:
                entry["execution"] = {
                    "ok": guard_d.code == "GUARD_NOOP",
                    "code": guard_d.code,
                    "reason": guard_d.reason,
                    "via": VIA_TREE_SHORTCUT,
                    "guard": True,
                }
                entry["tree_shortcut_miss"] = True
                entry["tree_shortcut_miss_reason"] = guard_d.skip_reason or "guard_deny"
                tree_candidates = [c for c in tree_candidates if c != used]
                session.log_event(
                    {
                        "event": "tree_shortcut_miss",
                        "step": step,
                        "query": used,
                        "reason": entry["tree_shortcut_miss_reason"],
                    }
                )
                # Fall through to VLM below (same observe / PNG).
            else:
                t_act0 = time.perf_counter()
                exec_result = session.tap(
                    int(tree_hit["x"]),
                    int(tree_hit["y"]),
                    semantic_hint=used or goal,
                    via=VIA_TREE_SHORTCUT,
                )
                act_ms = max(0, int((time.perf_counter() - t_act0) * 1000))
                entry["execution"] = exec_result
                if not exec_result.get("ok"):
                    _record_step_timing(
                        session,
                        entry,
                        step=step,
                        model=grounder.model,
                        observe_ms=observe_ms,
                        act_ms=act_ms,
                        action={"action": "click", "text": used},
                        via=VIA_TREE_SHORTCUT,
                        vlm_skipped=True,
                        skip_reason="tree_shortcut",
                    )
                    history.append(entry)
                    code = str(exec_result.get("code") or "")
                    if code == "BLOCKED_BY_POLICY":
                        return _result(
                            TERMINAL_BLOCKED,
                            steps=step,
                            reason=str(exec_result.get("reason") or code),
                        )
                    if code == "NEED_HUMAN":
                        return _result(
                            TERMINAL_HUMAN,
                            steps=step,
                            reason=str(exec_result.get("reason") or code),
                        )
                    return _result(
                        TERMINAL_ERROR,
                        steps=step,
                        reason=str(exec_result.get("reason") or exec_result),
                    )

                # Post-tap screen check (cheap tree observe, same logical step).
                post_sig = ""
                try:
                    time.sleep(0.2)
                    post_obs = session.observe(
                        detail="tree",
                        max_nodes=80,
                        bump_step=False,
                        capture_mode="tree",
                    )
                    post_pkg = str(post_obs.get("package") or last_package)
                    post_sum = str(post_obs.get("summary") or last_summary)
                    post_sig = screen_signature(
                        package=post_pkg,
                        summary=post_sum,
                        xml=getattr(session, "last_xml", "") or "",
                    )
                    entry["tree_shortcut_post_sig"] = post_sig
                except Exception as exc:  # noqa: BLE001 — miss-open; prefer VLM
                    entry["tree_shortcut_post_error"] = str(exc)[:160]
                    post_sig = ""

                if post_sig and post_sig == sig:
                    # White / no-op tap: drop hint, fall through to VLM same step.
                    entry["tree_shortcut_miss"] = True
                    entry["tree_shortcut_miss_reason"] = "no_screen_change"
                    tree_candidates = [c for c in tree_candidates if c != used]
                    session.log_event(
                        {
                            "event": "tree_shortcut_miss",
                            "step": step,
                            "query": used,
                            "reason": "no_screen_change",
                            "act_ms": act_ms,
                        }
                    )
                    # The tap DID run; "no change" is only a tree-signature verdict
                    # (a spec sheet is often missing from the a11y tree, so a tap that
                    # closed it still looks unchanged). The screenshot taken before the
                    # tap is therefore stale: re-capture before the VLM acts on it,
                    # otherwise it can "tap 加入购物车" on a sheet that is already gone.
                    try:
                        t_ref0 = time.perf_counter()
                        fresh = session.observe(detail="both", bump_step=False)
                        refresh_ms = max(0, int((time.perf_counter() - t_ref0) * 1000))
                        obs = fresh
                        observe_ms += refresh_ms
                        last_summary = str(fresh.get("summary") or last_summary)
                        last_package = str(fresh.get("package") or last_package)
                        entry["summary"] = last_summary
                        entry["package"] = last_package
                        entry["stale_frame_refresh_ms"] = refresh_ms
                        session.log_event(
                            {
                                "event": "stale_frame_refresh",
                                "step": step,
                                "after": "tree_shortcut_miss",
                                "query": used,
                                "refresh_ms": refresh_ms,
                            }
                        )
                    except Exception as exc:  # noqa: BLE001 — keep the old frame
                        entry["stale_frame_refresh_error"] = str(exc)[:160]
                else:
                    if act_grace_sig != sig:
                        act_grace_remaining = _ACT_GRACE_STEPS
                        act_grace_sig = sig
                        entry["act_grace_armed"] = act_grace_remaining
                    # Drop the used hint so we do not re-tap the same label forever.
                    tree_candidates = [c for c in tree_candidates if c != used]
                    # Phase S1 (fixed): record only; the verdict is settled after the
                    # next observe (see settle_after_observe) so the act's result counts.
                    early.note_executed_act(act_class=str(guard_d.act_class or ""))
                    _record_step_timing(
                        session,
                        entry,
                        step=step,
                        model=grounder.model,
                        observe_ms=observe_ms,
                        act_ms=act_ms,
                        action={"action": "click", "text": used},
                        via=VIA_TREE_SHORTCUT,
                        vlm_skipped=True,
                        skip_reason="tree_shortcut",
                    )
                    history.append(entry)
                    continue

        # Fallback if full observe somehow lacked a PNG (should be no-op normally).
        obs, upgrade_ms, upgrade_reason = ensure_observation_for_grounder(session, obs)
        if upgrade_reason:
            observe_ms += upgrade_ms
            observe_bd = _merge_observe_breakdown(observe_bd, obs)
            entry["observe_breakdown"] = observe_bd
            entry["observe_upgrade"] = upgrade_reason
            entry["capture_mode"] = obs.get("capture_mode") or entry.get("capture_mode")
            last_summary = str(obs.get("summary") or last_summary)
            last_package = str(obs.get("package") or last_package)
            entry["summary"] = last_summary
            entry["package"] = last_package
        image = Path(str(obs.get("screenshot_path") or ""))
        if not image.is_file():
            _record_step_timing(
                session,
                entry,
                step=step,
                model=grounder.model,
                observe_ms=observe_ms,
            )
            entry["stop"] = TERMINAL_ERROR
            history.append(entry)
            return _result(
                TERMINAL_ERROR,
                steps=step,
                reason="observe upgrade produced no screenshot for grounder",
            )
        # Phase AG SoM: when tree_hints remain on the a11y tree, number them so
        # the VLM can return {"action":"click","som":k} instead of free pixels.
        som_targets: list[dict[str, Any]] = []
        som_block = ""
        if tree_candidates and (session.last_xml or "").strip():
            from .som import (
                build_som_targets,
                format_som_instruction,
                overlay_som,
            )

            som_targets = build_som_targets(
                session.last_xml or "",
                list(tree_candidates),
                package=last_package or None,
            )
            if som_targets:
                som_block = format_som_instruction(som_targets)
                entry["som"] = [
                    {"id": t["id"], "query": t["query"], "xy": [t["x"], t["y"]]}
                    for t in som_targets
                ]
                image = overlay_som(image, som_targets)
        t_g0 = time.perf_counter()
        proposed = traced_propose(
            grounder,
            image,
            _instruction(
                goal,
                last_summary,
                step,
                max_steps,
                success_check=success_check if isinstance(success_check, SuccessCheck) else None,
                check_feedback=check_feedback,
                goal_context=goal_context,
                progress=progress,
                digest_labels=list(last_digest.get("labels") or []),
                som_block=som_block,
            ),
        )
        grounder_ms = max(0, int((time.perf_counter() - t_g0) * 1000))
        check_feedback = ""
        entry["propose"] = {
            "ok": proposed.ok,
            "model": proposed.model,
            "action": proposed.action,
            "error": proposed.error,
            "latency_ms": proposed.latency_ms,
            "prompt_tokens": proposed.prompt_tokens,
            "completion_tokens": proposed.completion_tokens,
            "call_count": proposed.call_count,
        }
        if not proposed.ok or not proposed.action:
            _record_step_timing(
                session,
                entry,
                step=step,
                model=grounder.model,
                observe_ms=observe_ms,
                grounder_ms=grounder_ms,
                proposed=proposed,
            )
            entry["stop"] = TERMINAL_ERROR
            history.append(entry)
            return _result(
                TERMINAL_ERROR,
                steps=step,
                reason=proposed.error or "propose failed",
            )

        action = proposed.action
        if action.get("action") == "terminate":
            # gui-plus sometimes emits {"success": true} instead of status=success.
            want_ok = (
                str(action.get("status") or "").lower() == "success"
                or action.get("success") is True
            )
            # Phase AH: terminate:success is never a DONE path. Host success_check
            # on the next/current observe is the only GOAL_REACHED source (long
            # multi-step goals used to end on a premature VLM terminate).
            if want_ok:
                check_feedback = (
                    "terminate:success rejected — mau only accepts DONE via "
                    "Host success_check on observe; keep acting"
                )
                entry["terminate_vetoed"] = True
                entry["terminate_veto_reason"] = "terminate_not_success_path"
                _record_step_timing(
                    session,
                    entry,
                    step=step,
                    model=grounder.model,
                    observe_ms=observe_ms,
                    grounder_ms=grounder_ms,
                    proposed=proposed,
                    action=action,
                )
                history.append(entry)
                continue
            _record_step_timing(
                session,
                entry,
                step=step,
                model=grounder.model,
                observe_ms=observe_ms,
                grounder_ms=grounder_ms,
                proposed=proposed,
                action=action,
            )
            entry["stop"] = TERMINAL_STUCK
            history.append(entry)
            session.log_event(
                {"event": "android_run_stop", "status": TERMINAL_STUCK, "step": step}
            )
            return _result(
                TERMINAL_STUCK,
                steps=step,
                reason=f"terminate:{action.get('status')}",
            )

        if som_targets:
            from .som import resolve_som_action

            som_act = resolve_som_action(action, som_targets)
            if som_act is not None:
                action = som_act
                entry["som_resolved"] = som_act.get("som")

        w, h = session.last_size
        mapped = pixel_from_normalized(action, w, h) if w > 0 and h > 0 else dict(action)
        # SoM already supplies pixel; keep it if normalize left it untouched.
        if (
            som_targets
            and isinstance(action.get("pixel"), list)
            and len(action["pixel"]) >= 2
            and not mapped.get("pixel")
        ):
            mapped["pixel"] = [int(action["pixel"][0]), int(action["pixel"][1])]
        entry["mapped"] = {k: mapped.get(k) for k in ("action", "pixel", "pixel2", "text", "button") if k in mapped or k == "action"}
        fp = _action_fingerprint(action, mapped)
        entry["action_fp"] = fp  # coordinates for offline replay of repeated-action stops
        recent.append(fp)
        if len(recent) >= stuck_repeat and len(set(recent[-stuck_repeat:])) == 1:
            _record_step_timing(
                session,
                entry,
                step=step,
                model=grounder.model,
                observe_ms=observe_ms,
                grounder_ms=grounder_ms,
                proposed=proposed,
                action=action,
            )
            entry["stop"] = TERMINAL_STUCK
            history.append(entry)
            return _result(
                TERMINAL_STUCK,
                steps=step,
                reason=f"repeated action {fp}",
            )

        kind = str(action.get("action") or "")
        # Classify a VLM click by what it actually landed on, never by the whole
        # goal (goal「去结算」 made a spec-sheet close X look like checkout).
        click_hint = str(action.get("text") or "")
        if kind == "click" and not click_hint:
            px_g = mapped.get("pixel")
            if px_g and session.last_xml:
                from .tree import label_at_point as _label_at_point_g

                click_hint = _label_at_point_g(
                    session.last_xml, int(px_g[0]), int(px_g[1])
                )
        guard_d = guard_proposed_act(
            progress=progress,
            kind=kind,
            hint=click_hint,
            goal=goal,
            action=action,
        )
        entry["guard"] = guard_d.to_dict()
        if not guard_d.allow:
            entry["execution"] = {
                "ok": guard_d.code == "GUARD_NOOP",
                "code": guard_d.code,
                "reason": guard_d.reason,
                "via": VIA_ANDROID_RUN,
                "guard": True,
            }
            _record_step_timing(
                session,
                entry,
                step=step,
                model=grounder.model,
                observe_ms=observe_ms,
                grounder_ms=grounder_ms,
                act_ms=0,
                proposed=proposed,
                action=action,
                via=VIA_ANDROID_RUN,
                vlm_skipped=False,
                skip_reason=guard_d.skip_reason or "guard_deny",
            )
            history.append(entry)
            continue

        t_act0 = time.perf_counter()
        with target_label(click_hint if kind == "click" else ""):
            exec_result = apply_action(
                session,
                action,
                mapped,
                semantic_hint=goal,
                via=VIA_ANDROID_RUN,
            )
        act_ms = max(0, int((time.perf_counter() - t_act0) * 1000))

        entry["execution"] = exec_result

        # Phase AH: after type, confirm the string landed in an input field.
        if exec_result.get("ok") and kind == "type":
            from .act_verify import verify_type_act

            typed = str(mapped.get("text") or action.get("text") or "")
            post_xml = session.last_xml or ""
            try:
                time.sleep(0.15)
                post_obs = session.observe(
                    detail="tree",
                    max_nodes=80,
                    bump_step=False,
                    capture_mode="tree",
                )
                post_xml = getattr(session, "last_xml", "") or post_xml
                last_package = str(post_obs.get("package") or last_package)
            except Exception as exc:  # noqa: BLE001 — dump flake: skip verify
                entry["act_verify"] = {
                    "ok": True,
                    "kind": "type",
                    "reason": "observe_skip",
                    "error": str(exc)[:120],
                }
            else:
                v = verify_type_act(
                    xml=post_xml,
                    text=typed,
                    package=last_package or None,
                )
                entry["act_verify"] = v
                if not v.get("ok"):
                    check_feedback = (
                        f"type did not land in an input field "
                        f"(want {typed!r}); tap/focus the box first"
                    )
                    session.log_event(
                        {
                            "event": "act_verify_failed",
                            "step": step,
                            "kind": "type",
                            "want": typed,
                            "reason": v.get("reason"),
                        }
                    )
                    _record_step_timing(
                        session,
                        entry,
                        step=step,
                        model=grounder.model,
                        observe_ms=observe_ms,
                        grounder_ms=grounder_ms,
                        act_ms=act_ms,
                        proposed=proposed,
                        action=action,
                        via=VIA_ANDROID_RUN,
                        skip_reason="act_verify_type",
                    )
                    history.append(entry)
                    continue

        if exec_result.get("ok") and kind in _ACT_GRACE_KINDS and act_grace_sig != sig:
            act_grace_remaining = _ACT_GRACE_STEPS
            act_grace_sig = sig
            entry["act_grace_armed"] = act_grace_remaining
            if kind == "type":
                entry["type_grace_armed"] = act_grace_remaining

        if not exec_result.get("ok"):
            _record_step_timing(
                session,
                entry,
                step=step,
                model=grounder.model,
                observe_ms=observe_ms,
                grounder_ms=grounder_ms,
                act_ms=act_ms,
                proposed=proposed,
                action=action,
            )
            history.append(entry)
            code = str(exec_result.get("code") or "")
            if code == "BLOCKED_BY_POLICY":
                return _result(
                    TERMINAL_BLOCKED,
                    steps=step,
                    reason=str(exec_result.get("reason") or code),
                )
            if code == "NEED_HUMAN":
                return _result(
                    TERMINAL_HUMAN,
                    steps=step,
                    reason=str(exec_result.get("reason") or code),
                )
            # Malformed VLM actions (e.g. click without coordinates) used to
            # abort the whole stage as ERROR; skip and let the next observe retry.
            if code == "UNSUPPORTED" or exec_result.get("retryable"):
                reason = str(exec_result.get("reason") or code or "unsupported action")
                check_feedback = f"previous action rejected: {reason}"
                entry["action_skipped"] = True
                entry["skip_reason"] = "unsupported_action"
                session.log_event(
                    {
                        "event": "action_skipped",
                        "step": step,
                        "reason": reason,
                        "code": code,
                    }
                )
                continue
            return _result(
                TERMINAL_ERROR,
                steps=step,
                reason=str(exec_result.get("reason") or exec_result),
            )

        # Phase S1: cart-stage no-progress streak after a real device act.
        if kind in _ACT_GRACE_KINDS or kind in {"system_button", "press"}:
            # Count by what the tap landed on (label under the pixel), not by the goal
            # text: VLM clicks carry no text, so Guard's goal-level class is too coarse.
            count_cls = str(guard_d.act_class or "")
            if kind == "click":
                from .act_class import classify_act_class as _classify_landed
                from .tree import label_at_point as _label_at_point

                px = mapped.get("pixel") or [None, None]
                landed = _label_at_point(session.last_xml or "", px[0], px[1])
                count_cls = _classify_landed(kind="click", hint=landed, text=landed)
            early.note_executed_act(act_class=count_cls)

        _record_step_timing(
            session,
            entry,
            step=step,
            model=grounder.model,
            observe_ms=observe_ms,
            grounder_ms=grounder_ms,
            act_ms=act_ms,
            proposed=proposed,
            action=action,
        )
        history.append(entry)

    step_end()
    session.log_event({"event": "android_run_stop", "status": TERMINAL_BUDGET, "steps": max_steps})
    final_verdict = None
    if success_check and not success_check.is_empty():
        final_verdict = evaluate_success(
            success_check,
            package=last_package,
            summary=last_summary,
            xml=session.last_xml or "",
        ).to_dict()
    return _result(
        TERMINAL_BUDGET,
        steps=max_steps,
        reason=f"exceeded max_steps={max_steps}",
        verdict=final_verdict,
    )
