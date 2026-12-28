"""MCP server: Host picks goal/plan; mau may orchestrate; Grounder sees shots; L0 executes."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer

from .apply_action import VIA_L0_DIRECT, VIA_PROPOSE_EXECUTE, apply_action
from .envfile import load_dotenv
from .grounder import Grounder, pixel_from_normalized
from .session import DeviceSession
from .trace_cost import live_propose_step
from .trace_entry import note_android_run_inputs, traced_mcp_tool
from .trace_report import (
    EVENT_PROPOSE_STEP,
    build_step_span,
    cost_report_from_doc,
)
from .tracing import resolve_legacy_root, resolve_traces_root

load_dotenv()

mcp = MCPServer("mano-android-use")

# Soft wall-clock budget for MCP so Host -32001 empty timeouts are less likely.
# CLI keeps larger max_steps and wall_budget_ms=0 by default.
_MCP_WALL_BUDGET_MS = 90_000
_MCP_DEFAULT_MAX_STEPS = 10

_SESSION: DeviceSession | None = None

_STARTED_AT = time.time()
_SRC_ROOT = Path(__file__).resolve().parent


def code_status(now_files: list[tuple[float, str]] | None = None) -> dict[str, Any]:
    """Is the code in this process the code on disk? Source files newer than the process start mean no.

    The server imports ``src/`` once at start, so an edit after the start is not running until the next
    restart. ``ready`` reports this so a host can check instead of guessing.
    """
    files = now_files
    if files is None:
        files = [(p.stat().st_mtime, str(p.relative_to(_SRC_ROOT))) for p in _SRC_ROOT.rglob("*.py")]
    newer = sorted((f for f in files if f[0] > _STARTED_AT), reverse=True)
    return {
        "started_at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(_STARTED_AT)),
        "stale": bool(newer),
        "newer_files": [name for _, name in newer[:8]],
    }


def _session() -> DeviceSession:
    global _SESSION
    if _SESSION is None:
        _SESSION = DeviceSession.open(
            os.getenv("MANO_DEVICE_SERIAL") or None,
            traces_root=resolve_traces_root(),
        )
    return _SESSION


def _og_session() -> DeviceSession:
    session = _session()
    if hasattr(session, "use_legacy_journal"):
        session.use_legacy_journal()
    return session


def _trace_session(name: str, args: dict[str, Any]) -> DeviceSession | None:
    """Session for tracing; never open one for a call that would not need it."""
    if _SESSION is not None:
        return _SESSION
    if name == "commit_slot" and (args.get("skip_verify") or not str(args.get("slot_id") or "").strip()):
        return None
    if name == "android_run" and not any(
        str(args.get(k) or "").strip() for k in ("goal", "slot_id", "slots_path")
    ):
        return None
    if name == "android_run_plan" and not any(
        str(args.get(k) or "").strip() for k in ("plan_path", "plan_json")
    ):
        return None
    return _session()


_traced = traced_mcp_tool(_trace_session)


def _dumps(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2)


def _propose_execute_allowed() -> bool:
    return os.getenv("MAU_ALLOW_PROPOSE_EXECUTE", "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


@mcp.tool()
def doctor() -> str:
    """Diagnose adb binary, serial, and device reachability (read-only).

    Agent tips: confirm serial matches the phone (wireless ports change). Call ready
    next for IME + screen + playbook tips. See docs/agent-playbook.md.
    """
    return _dumps(_session().doctor())


@mcp.tool()
def ready() -> str:
    """Doctor + screen wakefulness + Unicode IME preflight + agent tips.

    Returns JSON with screen, text_backend, tips[]. Chinese type_text needs OpenATX
    AdbKeyboard; launch/tap work without it. Prefer package=/launch_app over
    browser+中文. Keep screen awake/unlocked. Full playbook: docs/agent-playbook.md.
    """
    # Breadcrumb: Cursor often surfaces only "Error executing tool ready"; this
    # proves the handler was entered even when the host drops the body.
    try:
        breadcrumb = resolve_traces_root() / "_mcp_ready_entered.txt"
        breadcrumb.parent.mkdir(parents=True, exist_ok=True)
        breadcrumb.write_text(f"{time.time():.3f}\n", encoding="utf-8")
    except OSError:
        pass
    try:
        out = _session().ready()
        out["code"] = code_status()
        return _dumps(out)
    except Exception as exc:  # noqa: BLE001 — never let Python MCP hide the cause
        import traceback

        err = {
            "ok": False,
            "ready": False,
            "error": str(exc)[:800],
            "traceback": traceback.format_exc()[-2000:],
            "code": code_status(),
        }
        try:
            resolve_traces_root().joinpath("_mcp_ready_error.txt").write_text(
                _dumps(err), encoding="utf-8"
            )
        except OSError:
            pass
        return _dumps(err)


@mcp.tool()
@_traced
def observe(detail: str = "tree", max_nodes: int = 80) -> str:
    """Observe the device UI (on-demand capture).

    detail=tree (default): accessibility dump only (no PNG) + compact tree/summary.
    detail=screenshot: PNG only (keeps last XML in session). When xml is skipped,
    summary_stale=true — do not trust summary/labels for orchestration; use detail=both
    (or tree) after L0/act. Screenshot path is still valid evidence.
    detail=both: full capture (screenshot + XML). Prefer android_run for multi-step goals;
    it gates on tree and upgrades to shot/full only before VLM.
    """
    if detail not in {"tree", "screenshot", "both"}:
        detail = "tree"
    return _dumps(_session().observe(detail=detail, max_nodes=max_nodes))


@mcp.tool()
@_traced
def find(query: str, limit: int = 10, fresh: bool = True) -> str:
    """Find UI nodes by substring in text/content-desc/resource-id (no VLM).

    Correction/debug only — for multi-step goals prefer android_run / android_run_plan.
    fresh=True (default): refresh UI snapshot first (Phase Q2 TTL — dump if
    last_xml older than MAU_UI_REFRESH_MAX_AGE_MS). fresh=False: search the
    cached last_xml only (dump only when empty). After a human clears the cart,
    keep default fresh so find does not report a stale「已添加N件」.
    """
    return _dumps(_session().find(query, limit=limit, fresh=fresh))


@mcp.tool()
@_traced
def explore_list(
    targets: str,
    forbid: str = "",
    max_swipes: int = 5,
    dismiss_ime: bool = False,
) -> str:
    """Phase V/W: swipe a list/search sheet until a target row is FOUND (or ABSENT).

    targets/forbid: comma-separated. Call before claiming「没有」or rewriting the
    goal to a near-miss SKU. ABSENT_AFTER_EXPLORE includes seen_labels + evidence_refs
    + ui{dirty,surface_guess}. Phase W: default dismiss_ime=false (BACK often leaves
    Meituan store menus). After enter-store, prefer in-store search android_run to
    find SKUs; use explore only to justify ABSENT. If ui.dirty / surface=list|home,
    recover in-store — do not treat as true menu ABSENT. Do not treat ABSENT as
    license to add forbid items.
    """
    from .explore_list import explore_list as _explore

    def _split(raw: str) -> list[str]:
        return [p.strip() for p in (raw or "").split(",") if p.strip()]

    # via≠l0_direct so Phase R STUCK gate does not block Host explore.
    return _dumps(
        _explore(
            _session(),
            targets=_split(targets),
            forbid=_split(forbid),
            max_swipes=int(max_swipes),
            dismiss_ime=bool(dismiss_ime),
            via="explore_list",
        )
    )


@mcp.tool()
@_traced
def verify_cart(
    sku_keys: str,
    forbid: str = "",
    min_count: int = -1,
) -> str:
    """Phase V/AG: verify cart/world-state SKUs (and optional count) — not bare 已添加.

    sku_keys/forbid: comma-separated substrings. min_count=-1 means omit.
    Returns VERIFIED or MISMATCH (missing / forbidden_hits / cart_count). Call before
    commit_slot / advancing completed_slots. Prefer over wide labels_any.
    """
    from .verify_cart import verify_cart as _verify

    def _split(raw: str) -> list[str]:
        return [p.strip() for p in (raw or "").split(",") if p.strip()]

    mc = None if int(min_count) < 0 else int(min_count)
    out = _verify(
        _session(),
        sku_keys=_split(sku_keys),
        forbid=_split(forbid),
        min_count=mc,
    )
    if out.get("ok"):
        out["commit_hint"] = {
            "tool": "commit_slot",
            "note": "Phase AG: after VERIFIED, commit_slot(slot_id) before next_slot",
        }
    return _dumps(out)


@mcp.tool()
@_traced
def commit_slot(
    slot_id: str,
    slots_path: str = "",
    progress_json: str = "",
    sku_keys: str = "",
    min_count: int = -1,
    skip_verify: bool = False,
) -> str:
    """Phase AG/AG8: after GOAL_REACHED, verify then write completed_slots.

    Loads SlotSpec from slots_path (default luckin dual-drink). Cart slots run
    verify_cart; surface slots (enter/open-search) re-check done_when on live UI.
    skip_verify=true if Host already VERIFIED. On success merges completed_slots
    + verified_slots + forbid_when_done into progress.
    """
    from pathlib import Path

    from .host_slots import commit_slot as _commit
    from .host_slots import (
        load_slot_graph,
        slot_requires_verify,
        slot_verify_mode,
        slot_verify_spec,
    )
    from .run_loop import parse_progress_json
    from .verify_cart import verify_cart as _verify_cart
    from .verify_surface import verify_surface as _verify_surface

    def _split(raw: str) -> list[str]:
        return [p.strip() for p in (raw or "").split(",") if p.strip()]

    sid = str(slot_id or "").strip()
    if not sid:
        return _dumps({"ok": False, "status": "ERROR", "reason": "slot_id required"})
    path = (slots_path or "").strip() or str(
        Path(__file__).resolve().parents[2]
        / "docs"
        / "examples"
        / "slots"
        / "meituan-luckin-dual-drink.slots.json"
    )
    try:
        graph = load_slot_graph(path)
    except Exception as exc:  # noqa: BLE001
        return _dumps({"ok": False, "status": "ERROR", "reason": f"slots: {exc}"})
    slot = graph.by_id().get(sid)
    if slot is None:
        return _dumps(
            {
                "ok": False,
                "status": "ERROR",
                "reason": f"unknown slot_id={sid!r} in {path}",
            }
        )
    try:
        progress = parse_progress_json(progress_json) or {}
    except Exception as exc:  # noqa: BLE001
        return _dumps({"ok": False, "status": "ERROR", "reason": f"progress_json: {exc}"})

    spec = slot_verify_spec(slot) if slot_requires_verify(slot) else {
        "slot_id": sid,
        "sku_keys": [],
        "requires_verify": False,
        "verify_mode": "none",
    }
    mode = slot_verify_mode(slot) if slot_requires_verify(slot) else "none"
    keys = _split(sku_keys) or list(spec.get("sku_keys") or [])
    mc = None if int(min_count) < 0 else int(min_count)
    if mc is None and spec.get("min_count") is not None:
        mc = int(spec["min_count"])

    verify_out: dict = {"ok": True, "status": "SKIPPED", "skipped": True, "mode": mode}
    if slot_requires_verify(slot) and not skip_verify:
        if mode == "surface":
            verify_out = _verify_surface(
                _session(),
                success_check=slot.done_when,
            )
        else:
            if not keys and mc is None:
                return _dumps(
                    {
                        "ok": False,
                        "status": "ERROR",
                        "reason": (
                            "commit_slot cart verify requires sku_keys or "
                            "min_count (or host_notes.verify_mode=surface)"
                        ),
                    }
                )
            verify_out = _verify_cart(
                _session(),
                sku_keys=keys,
                forbid=[],
                min_count=mc,
            )
        if not verify_out.get("ok"):
            return _dumps(
                {
                    "ok": False,
                    "status": "MISMATCH",
                    "reason": verify_out.get("reason") or "verify failed",
                    "verify": verify_out,
                    "progress": progress,
                }
            )

    cart_count = verify_out.get("cart_count")
    if cart_count is None and mc is not None:
        cart_count = mc
    new_prog = _commit(
        progress,
        slot,
        sku_keys=keys or None if mode == "cart" else None,
        cart_count=int(cart_count) if cart_count is not None else None,
    )
    return _dumps(
        {
            "ok": True,
            "status": "COMMITTED",
            "slot_id": sid,
            "progress": new_prog,
            "verify": verify_out,
            "next_hint": "Pass progress as progress_json into next android_run / next_slot",
        }
    )


@mcp.tool()
@_traced
def launch_app(package: str) -> str:
    """Cold-start an Android package (force-stop then launch).

    Prefer this (or android_run package=) when the app is installed — e.g.
    tv.danmaku.bili for 哔哩哔哩 — instead of typing Chinese in a browser.
    """
    return _dumps(_session().launch(package))


@mcp.tool()
@_traced
def tap(x: int, y: int, semantic_hint: str = "", force_l0: bool = False) -> str:
    """L0 correction: tap pixel coordinates. Optional semantic_hint for safety.

    Prefer android_run / android_run_plan for multi-step goals. Use tap for install
    dialogs, known tree hits after find, or when the run loop needs a human/host nudge.

    After android_run STUCK, Host L0 has quota=1 then returns L0_BLOCKED_AFTER_STUCK
    unless force_l0=true (Phase R). Prefer find → short android_run over L0 chains.
    """
    return _dumps(
        _session().tap(
            int(x),
            int(y),
            semantic_hint=semantic_hint,
            via=VIA_L0_DIRECT,
            force_l0=bool(force_l0),
        )
    )


@mcp.tool()
@_traced
def swipe(
    x1: int,
    y1: int,
    x2: int,
    y2: int,
    duration_ms: int = 700,
    semantic_hint: str = "",
    force_l0: bool = False,
) -> str:
    """L0 correction: swipe from (x1,y1) to (x2,y2) in pixels.

    After STUCK, same Phase R L0 quota / force_l0 as tap.
    """
    return _dumps(
        _session().swipe(
            int(x1),
            int(y1),
            int(x2),
            int(y2),
            duration_ms=int(duration_ms),
            semantic_hint=semantic_hint,
            via=VIA_L0_DIRECT,
            force_l0=bool(force_l0),
        )
    )


@mcp.tool()
@_traced
def type_text(text: str, semantic_hint: str = "", force_l0: bool = False) -> str:
    """L0 correction: type text via IME (Unicode needs AdbKeyboard).

    After STUCK, same Phase R L0 quota / force_l0 as tap.
    """
    return _dumps(
        _session().type_text(
            text,
            semantic_hint=semantic_hint,
            via=VIA_L0_DIRECT,
            force_l0=bool(force_l0),
        )
    )


@mcp.tool()
@_traced
def press_button(button: str, force_l0: bool = False) -> str:
    """L0 correction: press BACK, HOME, ENTER, or CLEAR.

    After STUCK, same Phase R L0 quota / force_l0 as tap. Do not chain BACK to recover STUCK.
    """
    return _dumps(
        _session().press(button, via=VIA_L0_DIRECT, force_l0=bool(force_l0))
    )


@mcp.tool()
@_traced
def propose_action(instruction: str, model: str = "", execute: bool = False) -> str:
    """Debug/single-step: ask Grounder what to do next (does not replace android_run).

    Host should NOT look at screenshots; this tool sends the on-disk screenshot to
    the configured grounder and returns normalized action JSON + mapped pixels.

    Default path for goals: android_run or android_run_plan.
    execute=true is DEPRECATED — ignored unless MAU_ALLOW_PROPOSE_EXECUTE=1.
    Prefer android_run (orchestration) or L0 tap/swipe/type/press (correction).
    Returns timing + cost_fragment (from the propose_action trace).
    """
    session = _session()
    t0 = time.perf_counter()
    obs = session.observe(detail="tree")
    observe_ms = int((time.perf_counter() - t0) * 1000)
    image = Path(obs["screenshot_path"])

    grounder = Grounder(model or None)
    t1 = time.perf_counter()
    from .trace_grounder import traced_propose

    result = traced_propose(grounder, image, instruction)
    grounder_ms = int(result.latency_ms or ((time.perf_counter() - t1) * 1000))
    out = result.to_dict()
    out["observation_step"] = obs.get("step")
    out["package"] = obs.get("package")

    via = "propose"
    act_ms = 0
    action_name = ""
    if result.ok and result.action:
        action_name = str(result.action.get("action") or "")
        mapped = pixel_from_normalized(
            result.action, session.last_size[0], session.last_size[1]
        )
        out["mapped"] = mapped
        if execute:
            out["execute_deprecated"] = True
            if not _propose_execute_allowed():
                out["execution"] = {
                    "ok": False,
                    "code": "EXECUTE_DEPRECATED",
                    "reason": (
                        "propose_action(execute=true) is deprecated; use android_run or "
                        "L0 tap/swipe/type/press. Set MAU_ALLOW_PROPOSE_EXECUTE=1 to force."
                    ),
                    "via": VIA_PROPOSE_EXECUTE,
                }
            else:
                via = VIA_PROPOSE_EXECUTE
                t2 = time.perf_counter()
                out["execution"] = apply_action(
                    session,
                    result.action,
                    mapped,
                    semantic_hint=instruction[:120],
                    via=VIA_PROPOSE_EXECUTE,
                )
                act_ms = int((time.perf_counter() - t2) * 1000)

    timing = build_step_span(
        step=int(obs.get("step") or session.step or 0),
        model=grounder.model,
        observe_ms=observe_ms,
        grounder_ms=grounder_ms,
        act_ms=act_ms,
        prompt_tokens=int(result.prompt_tokens or 0),
        completion_tokens=int(result.completion_tokens or 0),
        grounder_calls=int(result.call_count or 1),
        action=action_name,
        via=via,
        event=EVENT_PROPOSE_STEP,
    )
    session.log_event(dict(timing))
    out["timing"] = timing
    out["cost_fragment"] = cost_report_from_doc(
        {"steps": [live_propose_step(session, timing)], "totals": None}
    )
    return _dumps(out)


@mcp.tool()
def journal_tail(n: int = 20) -> str:
    """Return the last N trace.jsonl records (runs and events) of the latest call."""
    return _dumps(_session().journal_tail(int(n)))


@mcp.tool()
def slot_peek(slots_path: str, progress_json: str = "") -> str:
    """Phase P4/O3/AG7: next SlotSpec + android_run args + suggested find needles.

    Read-only (no device). Sanitizes handwritten unverified completed_slots.
    Prefer android_run(**args.mcp_arguments) incl. slot_id/slots_path; after
    needs_verify call commit_slot before peeking the next slot. After
    STUCK/TIME_BUDGET: find(suggested_find) → replace tree_hints if page wrong
    → short resume. Example slots_path:
    docs/examples/slots/meituan-luckin-dual-drink.slots.json
    """
    from .host_slots import load_slot_graph, slot_peek as _peek

    path = (slots_path or "").strip()
    if not path:
        return _dumps({"ok": False, "code": "MISSING_SLOTS_PATH"})
    prog: dict = {}
    raw = (progress_json or "").strip()
    if raw:
        try:
            loaded = json.loads(raw)
            if isinstance(loaded, dict):
                prog = loaded
        except json.JSONDecodeError as exc:
            return _dumps({"ok": False, "code": "BAD_PROGRESS_JSON", "reason": str(exc)})
    try:
        graph = load_slot_graph(path)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        return _dumps({"ok": False, "code": "SLOT_LOAD_ERROR", "reason": str(exc)})
    out = _peek(graph, prog, slots_path=path)
    out["ok"] = True
    out["graph_id"] = graph.id
    return _dumps(out)


@mcp.tool()
def resume_from_trace(
    trace_id: str = "",
    slots_path: str = "",
    goal: str = "",
) -> str:
    """Phase O-B: after Cursor -32001 / empty timeout, draft TaskState from trace.jsonl.

    Does not touch the device. Prefer this before guessing goals. cart_count comes
    only from「已添加N件」a11y text — never from GOAL_REACHED event counts.
    Confirm needs_confirm fields, then short android_run with mcp_hint
    (omit package, cold_start=false, progress_json). Optional slots_path
    (e.g. docs/examples/slots/meituan-dual-drink.slots.json) suggests
    completed_slots heuristically. Empty trace_id → newest android_run/plan trace; a bare id or a dir path both work.
    Returns and adopts the trace's thread_id.
    """
    from .resume_from_trace import resume_from_trace as _resume

    session = _session()
    traces_root = Path(session.traces_root)
    target = trace_id.strip() or None
    out = _resume(
        target,
        traces_root=traces_root,
        legacy_root=resolve_legacy_root(traces_root),
        slots_path=slots_path.strip() or None,
        goal=goal or "",
    )
    if out.get("ok") and out.get("thread_id"):
        session.thread_id = str(out["thread_id"])
    return _dumps(out)


@mcp.tool()
def resume_from_run(
    run_id: str = "",
    slots_path: str = "",
    goal: str = "",
) -> str:
    """Deprecated alias of resume_from_trace. Pass run_id as the trace id."""
    return resume_from_trace(trace_id=run_id, slots_path=slots_path, goal=goal)


@mcp.tool()
@_traced
def android_run(
    goal: str = "",
    max_steps: int = _MCP_DEFAULT_MAX_STEPS,
    model: str = "",
    package: str = "",
    success_package: str = "",
    success_labels_any: str = "",
    success_labels_all: str = "",
    success_forbid_labels: str = "",
    tree_hints: str = "",
    stuck_same_summary: int = -1,
    cold_start: bool = False,
    progress_json: str = "",
    context_forbid_labels: str = "",
    context_expect_any: str = "",
    force_stage: bool = False,
    slots_path: str = "",
    slot_id: str = "",
) -> str:
    """PRIMARY: bounded observe→propose→act loop toward a natural-language goal.

    Host picks the goal; mau orchestrates the loop; Grounder sees screenshots; L0 acts.
    Tracing: new_thread=true on the first call of a task, then echo task_patch.thread_id;
    optional stage labels this call.
    Phase AG7: prefer slots_path + slot_id — SlotSpec overrides goal/tree_hints/
    success_*; seeds active_slot; sanitizes handwritten unverified completed_slots
    (strip + warnings, does not reject). Empty slots_path with slot_id → default
    luckin dual-drink JSON. After GOAL with needs_verify → commit_slot before next.
    MCP defaults: max_steps=10, wall soft-budget ~90s → may return TIME_BUDGET +
    cost_report + continue_hint/resume + **task_patch** (OR-merge world/policy/
    verified seeds only; completed_slots only via commit_slot; replace resume/
    screen_digest; re-call short android_run; do not switch to L0 loop).
    Unchanged screen (default): skip VLM, recover once (BACK) then STUCK — but not
    for a few steps after type (search IME grace).
    tree_hints: comma-separated labels for tree-first tap before VLM (also uses「quoted」in goal).
    package=: warm-ensure by default (no force-stop if already foreground). Set
    cold_start=true only for a true relaunch. On TIME_BUDGET resume, omit package=
    or keep cold_start=false, and pass progress_json from TaskState.progress
    (OR-seed; mau does not persist Host TaskState).
    STUCK only on evidence: wrong_package, absent_after_explore, Host
    context_forbid_labels / context_expect_any (comma-separated, wrong_context),
    non-success terminate, or the same action repeated. Inferred stalls (cart-stage
    no-progress K=3, unchanged screen, progress_hold) do NOT stop the run: they add
    task_patch.warnings and the run continues to max_steps/TIME_BUDGET (env
    MAU_HEURISTIC_STUCK=1 restores the old STUCK for them). No automatic BACK
    recovery by default (it can undo a result whose frame has not rendered); opt in
    with env MAU_AUTO_BACK_RECOVER=1. Separate from success_forbid_labels.
    Phase AE: first observe runs stage↔ui preflight. On CONTEXT_MISMATCH follow
    resume.do (do not resend same goal). force_stage=true bypasses once (journaled).
    Long jobs: multiple short MCP calls or CLI `mau run` / `mau run-plan`.
    Response includes cost_report: total_ms, tokens, by_phase, vlm_skipped, by_via,
    per_step, and narrative — always relay cost_report.narrative (+ dominant_phase) to the user.
    Playbook:
    - Known app → set package= (e.g. ctrip.android.view); avoid browser+中文 search.
    - Optional success_check: success_package + success_labels_any/all +
      success_forbid_labels (comma-separated; e.g. 请输入终点). Prefer labels_all
      for terminal stages. Early-stops when the screen matches; vetoes false terminate:success.
    - Long / multi-stage in Cursor → N× short android_run (slots); android_run_plan mainly CLI.
    - Tries KEYCODE_WAKEUP once if asleep; still off → NEED_HUMAN (unlock manually).
    - Chinese typing needs AdbKeyboard (see ready.tips); install dialogs are not this tool.
    - Stops on payment/submit (NEED_HUMAN / BLOCKED_BY_POLICY), stuck, budget, TIME_BUDGET,
      CONTEXT_MISMATCH, errors.
    See docs/agent-playbook.md and docs/examples/ctrip-beijing-homestay.md.
    """
    from .host_slots import prepare_slot_android_run
    from .run_loop import android_run as _android_run
    from .run_loop import parse_progress_json
    from .success_check import SuccessCheck

    def _split(raw: str) -> list[str]:
        return [p.strip() for p in (raw or "").split(",") if p.strip()]

    stuck_arg = None if int(stuck_same_summary) < 0 else int(stuck_same_summary)
    try:
        seeded = parse_progress_json(progress_json)
    except Exception as exc:  # noqa: BLE001 — surface bad Host JSON clearly
        return _dumps({"status": "ERROR", "reason": f"progress_json: {exc}"})

    sid = str(slot_id or "").strip()
    spath = str(slots_path or "").strip()
    sanitize_warnings: list[str] = []
    run_goal = goal
    run_hints = _split(tree_hints)
    run_package = package or None
    run_cold = bool(cold_start)
    check = SuccessCheck(
        package=success_package.strip() or None,
        labels_any=_split(success_labels_any),
        labels_all=_split(success_labels_all),
        forbid_labels=_split(success_forbid_labels),
    )
    if sid or spath:
        prepared = prepare_slot_android_run(
            slots_path=spath,
            slot_id=sid,
            progress=seeded or {},
        )
        if not prepared.get("ok"):
            return _dumps(
                {
                    "status": "ERROR",
                    "reason": prepared.get("reason") or "slot prepare failed",
                }
            )
        seeded = prepared.get("progress") or seeded
        sanitize_warnings = list(prepared.get("warnings") or [])
        note_android_run_inputs(slots_path=str(prepared.get("slots_path") or spath))
        args = prepared.get("args")
        if args is not None:
            # SlotSpec overrides Host paraphrase of goal/hints/success.
            run_goal = args.goal
            run_hints = list(args.tree_hints)
            run_package = args.package
            run_cold = bool(args.cold_start and not args.omit_package)
            max_steps = int(args.max_steps or max_steps)
            sc = SuccessCheck.from_mapping(args.success_check)
            check = sc if sc is not None else SuccessCheck()
            seeded = args.progress

    if not str(run_goal or "").strip():
        return _dumps(
            {
                "status": "ERROR",
                "reason": "goal required (or pass slot_id + slots_path)",
            }
        )

    result = _android_run(
        _session(),
        run_goal,
        max_steps=int(max_steps),
        model=model or None,
        package=run_package,
        success_check=None if check.is_empty() else check,
        wall_budget_ms=_MCP_WALL_BUDGET_MS,
        tree_hints=run_hints,
        stuck_same_summary=stuck_arg,
        cold_start=run_cold,
        initial_progress=seeded or None,
        context_forbid_labels=_split(context_forbid_labels) or None,
        context_expect_any=_split(context_expect_any) or None,
        force_stage=bool(force_stage),
    )
    out = result.to_dict()
    if sanitize_warnings:
        patch = out.get("task_patch")
        if isinstance(patch, dict):
            warn = list(patch.get("warnings") or [])
            patch["warnings"] = list(dict.fromkeys(warn + sanitize_warnings))
        out["ag7_warnings"] = sanitize_warnings
    return _dumps(out)


@mcp.tool()
@_traced
def android_run_plan(plan_path: str = "", plan_json: str = "", model: str = "") -> str:
    """Staged plan = sequential android_run + per-stage success_check.

    Cursor multi-stage (Meituan dual-drink, DiDi fare, …): prefer N× short android_run
    via SlotSpec (docs/examples/slots/) so each call stays under Host timeout — one fat
    MCP plan often hits -32001. Prefer this tool for CLI `mau run-plan` or already-short
    plans. App-agnostic — apps differ only by plan data. Provide plan_path or plan_json.
    Each stage uses ~90s MCP wall soft-budget; TIME_BUDGET stops later stages and returns
    partial cost_report + continue_hint. Always relay cost_report.narrative + per-stage
    dominant_phase. Examples: docs/examples/plans/ctrip-beijing-homestay.json,
    docs/examples/plans/meituan-dual-drink-cart.json (still better as short runs in Cursor).
    """
    import json
    from pathlib import Path

    from .run_loop import TERMINAL_OK
    from .run_plan import RunStage, android_run_plan, load_plan

    if plan_path.strip():
        path = Path(plan_path.strip())
        if not path.is_file():
            # Allow repo-relative paths when MCP cwd differs
            root = Path(__file__).resolve().parents[2]
            alt = root / plan_path.strip()
            path = alt if alt.is_file() else path
        plan_id, stages = load_plan(path)
    elif plan_json.strip():
        data = json.loads(plan_json)
        plan_id = str(data.get("id") or data.get("name") or "plan")
        stages = [RunStage.from_mapping(s) for s in (data.get("stages") or [])]
    else:
        return _dumps(
            {
                "status": "ERROR",
                "reason": "provide plan_path or plan_json",
            }
        )

    result = android_run_plan(
        _session(),
        stages,
        plan_id=plan_id,
        model=model or None,
        wall_budget_ms=_MCP_WALL_BUDGET_MS,
    )
    out = result.to_dict()
    out["ok"] = result.status == TERMINAL_OK
    return _dumps(out)


@mcp.tool()
def og_inspect(taskspec_json: str = "", taskspec_path: str = "") -> str:
    """2.0 (M3) read-only: dump → project → guard → optional Ledger evaluate.

    Load a TaskSpec once (taskspec_json or taskspec_path); later calls reuse the
    in-process Ledger. Prefer this before og_run to see surface/verdict. Does not
    tap. See docs/og/taskspec.md and .cursor/rules/mau-og-agent.mdc.
    """
    from .og.mcp_v2 import og_inspect as _og_inspect

    return _dumps(
        _og_inspect(
            _og_session(),
            taskspec_json=taskspec_json,
            taskspec_path=taskspec_path,
        )
    )


@mcp.tool()
def og_run(
    taskspec_json: str = "",
    taskspec_path: str = "",
    max_steps: int = 0,
    max_wall_s: float = 0,
    new_run: bool = False,
    policy: str = "rule",
    max_model_calls: int = 12,
) -> str:
    """2.0 (M3) PRIMARY bound channel: compile TaskSpec → og cycle (Pick taps only).

    Every device act is bound:true and journaled as og_transition
    (before/after/delta/witness). policy=rule (default) does not use a VLM. Reuses Ledger across calls
    unless a new taskspec is passed. max_steps/max_wall_s 0 → TaskSpec limits.
    new_run=true opens a fresh run_dir. M4 hard line: unbound_count must stay 0
    on this channel. Dual-channel: use debug_act only for explicit Host L0.

    policy: "rule" (default, no model) | "chain" (rule first; on abstain / refusal /
    stall ask the VLM for one numbered candidate, every answer still passes the
    Validator; if the model cannot help the run ends NO_ACTION as before) |
    "model" (VLM only). max_model_calls caps real VLM calls for this run (default 12,
    also capped at 0.1 CNY). Result["policy"] reports tiers, calls and cost: quote it.
    """
    from .og.mcp_v2 import og_run as _og_run
    from .og_model import POLICY_NAMES, build_policy

    if policy not in POLICY_NAMES:
        return _dumps({"ok": False, "status": "ERROR", "reason": f"policy:{policy!r} not in {list(POLICY_NAMES)}"})
    sess = _og_session()

    def _factory(session):
        return build_policy(
            policy, run_dir=getattr(session, "run_dir", None), max_model_calls=max(0, int(max_model_calls)),
            on_event=session.log_event,
        )

    return _dumps(
        _og_run(
            sess,
            policy_factory=_factory if policy != "rule" else None,
            taskspec_json=taskspec_json,
            taskspec_path=taskspec_path,
            max_steps=int(max_steps) if int(max_steps) > 0 else None,
            max_wall_s=float(max_wall_s) if float(max_wall_s) > 0 else None,
            new_run=bool(new_run),
        )
    )


@mcp.tool()
def debug_act(
    kind: str = "tap",
    x: int = 0,
    y: int = 0,
    text: str = "",
    note: str = "",
) -> str:
    """2.0 (M3) DEBUG channel: Host L0 that MUST mark unbound:true on the Ledger.

    Counts toward violations.unbound_count (M4 requires unbound_count==0 for a
    clean live). Prefer og_run for task progress. kind=tap|type|back|home|enter.
    Requires a prior og_inspect/og_run that loaded a TaskSpec.
    """
    from .og.mcp_v2 import debug_act as _debug_act

    return _dumps(
        _debug_act(
            _og_session(),
            kind=kind,
            x=int(x),
            y=int(y),
            text=text,
            note=note,
        )
    )


def main() -> None:
    # stdio transport for Cursor / Codex MCP hosts.
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
