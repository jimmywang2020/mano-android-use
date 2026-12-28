"""Host/agent tips surfaced by ready / android_run (not Core concerns)."""

from __future__ import annotations

from typing import Any

# Short playbook echoed into MCP/CLI JSON so hosts see it without opening docs.
PLAYBOOK_LINES: tuple[str, ...] = (
    "Default path (Cursor): ready → N× short android_run (one slot/stage each). Prefer android_run(slot_id=, slots_path=) or echo slot_peek args.mcp_arguments — SlotSpec owns goal/hints/success. Prefer CLI mau run-plan for long plans — fat MCP android_run_plan often hits Host -32001. Do not chain propose_action for multi-step goals.",
    "Phase AG7/AG8 (hard): never handwrite completed_slots. Per gun: slot_peek → android_run(slot_id) → on needs_verify → commit_slot (surface re-checks done_when for A/A1; cart verify for B/C/D) VERIFIED → then next_slot. Luckin A: brand gate「瑞幸咖啡」+进店后点「外送」(勿停在自取/UF). OR-merge only world/policy/verified seeds; mau strips unverified completed_slots (+warnings) on ingest.",
    "MCP: keep each android_run short (default max_steps=10, ~90s soft budget). Phase AE+AF: first observe stage↔ui preflight — on CONTEXT_MISMATCH do NOT resend same goal; next gun MUST structure-echo resume.do (or host_slots.pick_affordance→build_stage). force_stage=true bypasses once after checking screenshot. On TIME_BUDGET/STUCK (incl. Phase S no_progress/wrong_context): find(done_when) or slot_peek → replace tree_hints if page wrong → in-store short resume (omit package=, cold_start=false). Honor dont[] reopen_search_enter / type_query_while_sheet / resend_same_goal / L0_main_loop. Do NOT recover STUCK with L0 tap/BACK/ui_dump chains (Phase Q/R/AF). After STUCK, Host L0 quota=1 then L0_BLOCKED_AFTER_STUCK — find→short android_run; force_l0=true at most once then stop. Cart-stage no-progress (K=3) is only a task_patch.warnings entry (STUCK only for evidence: wrong_package / absent / wrong_context / terminate / repeated action). On -32001: resume_from_trace → short resume. Never HOME/force_stop/rewrite_goal/L0 main loop.",
    "Goals: never include payment/submit button copy (e.g. 立即支付); stop-before-pay wording only. Phase AF Y-thin (API-enforced default): A→A1→B→C→verify_cart ≤5×android_run; Host gap ≪60s (merge task_patch → immediate next MCP). Per gun: next_slot → read context.ui (B→C default 0×find) → pick_affordance → build_stage (replace hints; never slot default type_replace while SKU2 visible). Meituan gates kept (AB/AC/AD/AE): A=外卖顶栏搜品牌→点店卡 (forbid 金刚/特价饮品/拼单) then strong arrive; A1=店内顶栏搜索; sheet blocks list/search GOAL unless confirm; dual-drink C/D need 已添加2件. C: sheet→dismiss/confirm; target SKU visible→list_tap; type_replace ONLY if that SKU ABSENT (P-c requires target on list — prior cup「选规格」alone ≠ ready). Phase AG: GOAL_REACHED ≠ completed_slots — if needs_verify/resume.do→commit_slot, open cart + verify_cart/commit_slot before next_slot (list chrome 已添加N ≠ sku_keys). Always pass progress_json. Luckin dual-drink: slot/candidate text per gun — no stage-name paraphrase. Wrong-store → leave+brand topbar search, not explore main recovery.",
    "Contract (hard): tree_hints /「quoted」= a11y to TAP (e.g. 瑞幸咖啡(); success_check/done_when = STOP gun (e.g. 请输入商品名/商家背景墙/已添加N件). Never swap; do not quote stop-only chrome in the goal (feeds explore). Every gun needs its success_check. observe(detail=screenshot) may set summary_stale=true — after L0 use detail=both/tree before trusting labels.",
    "Unchanged screen: mau skips VLM and waits, then warns (task_patch.warnings) and lets the grounder act; no automatic BACK (MAU_AUTO_BACK_RECOVER=1 to opt in) and no inferred STUCK (MAU_HEURISTIC_STUCK=1 restores unchanged/no_progress/progress_hold STUCK). Phase S: cart stages warn on no cart bump; optional context_forbid_labels (context_expect_any optional — avoid digest-fragile 选规格). tree_shortcut miss (no screen change / Guard NO_OP) falls through to VLM same step. Pass SKU-first tree_hints or「quoted」tap labels.",
    "Prefer package= (warm ensure) or launch_app (cold) when the app is installed; avoid browser+中文 type.",
    "Call ready before Chinese type_text; if text_backend.available is false, install OpenATX AdbKeyboard.",
    "APK install / ColorOS「继续安装」dialogs: use observe+tap or a human — not android_run.",
    "Keep the screen awake and unlocked; wireless ADB ports change — CLI: eval \"$(bash scripts/resolve-adb-serial.sh)\"; MCP: mau-mcp-with-mumu.sh (no pinned MANO_DEVICE_SERIAL) then Reload MCP.",
    "NEED_HUMAN / BLOCKED_BY_POLICY on payment UI is expected; do not force taps.",
    "Tracing: new_thread=true on a task's first call; echo task_patch.thread_id as thread_id afterwards; optional stage labels the call.",
    "Optional faster observe: uv sync --extra u2 and MAU_OBSERVE_BACKEND=u2 (ADB fallback if agent down). Default remains ADB.",
)


def build_tips(
    *,
    screen: dict[str, Any] | None = None,
    text_backend: dict[str, Any] | None = None,
    observe_backend: dict[str, Any] | None = None,
    include_playbook: bool = True,
) -> list[str]:
    tips: list[str] = []
    if include_playbook:
        tips.extend(PLAYBOOK_LINES)
    if screen and not screen.get("awake"):
        tips.insert(
            0,
            "Screen appears off/asleep. Wake the device (mau tries KEYCODE_WAKEUP once) "
            "and unlock before observe/android_run.",
        )
    if text_backend is not None and text_backend.get("available") is False:
        tips.insert(
            0,
            "Unicode IME unavailable — launch/tap/swipe OK; Chinese type_text will fail "
            "until OpenATX AdbKeyboard (com.github.uiautomator/.AdbKeyboard) is installed.",
        )
    if (
        observe_backend is not None
        and observe_backend.get("requested") == "u2"
        and observe_backend.get("available") is False
    ):
        reason = str(observe_backend.get("reason") or "U2 unavailable")
        tips.insert(
            0,
            f"MAU_OBSERVE_BACKEND=u2 but agent unavailable ({reason[:160]}). "
            "observe will fall back to ADB until uiautomator2/atx-agent is healthy.",
        )
    # Dedupe preserving order
    seen: set[str] = set()
    out: list[str] = []
    for t in tips:
        if t not in seen:
            seen.add(t)
            out.append(t)
    return out
