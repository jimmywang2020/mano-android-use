"""Host/agent tips surfaced by ready / android_run (not Core concerns)."""

from __future__ import annotations

from typing import Any

# Short playbook echoed into MCP/CLI JSON so hosts see it without opening docs.
PLAYBOOK_LINES: tuple[str, ...] = (
    "Default path (Cursor): ready → N× short android_run (one slot/stage each; host_slots). Prefer CLI mau run-plan for long plans — fat MCP android_run_plan often hits Host -32001. Do not chain propose_action for multi-step goals.",
    "MCP: keep each android_run short (default max_steps=10, ~90s soft budget). Phase AE: first observe stage↔ui preflight — on CONTEXT_MISMATCH do NOT resend same goal; call short android_run from resume.do (repaired). force_stage=true bypasses once after checking screenshot. On TIME_BUDGET/STUCK (incl. Phase S no_progress/wrong_context): find(done_when) or slot_peek → replace tree_hints if page wrong → in-store short resume (omit package=, cold_start=false). Honor dont[] reopen_search_enter / type_query_while_sheet / resend_same_goal. Do NOT recover STUCK with L0 tap/BACK chains (Phase Q/R). After STUCK, Host L0 quota=1 then L0_BLOCKED_AFTER_STUCK — find→short android_run or force_l0=true once. Cart-stage no-progress (K=3) → early STUCK. On -32001: resume_from_run → short resume. Never HOME/force_stop/rewrite_goal/L0 main loop.",
    "Goals: never include payment/submit button copy (e.g. 立即支付); stop-before-pay wording only. Meituan search-acquire (Phase AD): A DONE=strong arrive (请输入商品名 or 商家背景墙+(外送|自取)) — NOT 选规格 / NOT 堂食店 alone / NOT 便利店·超市 chrome; list chrome+选规格 without in-store proof ≠ DONE (Z1); bare 外送 on list ≠ arrive. Spec sheet (份量/杯型/已选规格) blocks list/search GOAL unless success is 加入购物车/已添加N件/份量 (AD3). Dual-drink C/D need 已添加2件. Acquire DONE needs sku or 已添加N件 — bare 已添加/去结算 residual ≠ GOAL (Phase U). Phase V: before claiming「没有」call explore_list (or rely on android_run embed); ABSENT_AFTER_EXPLORE must NOT rewrite goal to near-miss/forbid SKU. Embed explore respects wall_budget_ms; store-header without 请输入商品名 skips SKU embed (AC3). Before celebrating cart done call verify_cart(sku_keys, forbid, min_count). Phase W: ui / task / stage. Arrive → A1 顶栏搜索 → B type-in-run. After B: if sheet open dismiss then C list-tap 2nd SKU「选规格」(dont type_query_while_sheet / reopen_search); type-replace only if ABSENT. Shortest: A→A1→B→C→verify_cart (≤5 android_run, wall ≤100s); A2 skip; B→C 0×find; L0=0; same done_when ≤2 guns. Merge task_patch then immediately next android_run (gap KPI). Always pass progress_json. Wrong package → BACK/re-open short resume. Wrong-store → leave + brand search, not explore main recovery.",
    "Unchanged screen: mau skips VLM (recover BACK once, then STUCK). Phase S: cart stages early-stop on no cart bump; optional context_forbid_labels (context_expect_any optional — avoid digest-fragile 选规格). tree_shortcut miss (no screen change / Guard NO_OP) falls through to VLM same step. Pass SKU-first tree_hints or「quoted」labels.",
    "Prefer package= (warm ensure) or launch_app (cold) when the app is installed; avoid browser+中文 type.",
    "Call ready before Chinese type_text; if text_backend.available is false, install OpenATX AdbKeyboard.",
    "APK install / ColorOS「继续安装」dialogs: use observe+tap or a human — not android_run.",
    "Keep the screen awake and unlocked; wireless ADB ports change — refresh MANO_DEVICE_SERIAL.",
    "NEED_HUMAN / BLOCKED_BY_POLICY on payment UI is expected; do not force taps.",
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
