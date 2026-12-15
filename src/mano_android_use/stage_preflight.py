"""Phase AE: stage↔ui preflight (hard Context closed loop).

Classify Host stage intent from goal/hints/success_check, compare to live UI
chrome predicates, and either OK, early-GOAL, or CONTEXT_MISMATCH + repair.
No hard-coded brand/SKU product names — needles come from Host goal/hints or
shared chrome tokens.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from .explore_list import is_store_header_without_search
from .success_check import is_spec_sheet_open, wrong_store_chrome

# Terminal status for Host (must follow resume.do; do not resend same goal).
STATUS_CONTEXT_MISMATCH = "CONTEXT_MISMATCH"

INTENT_OPEN_SEARCH = "open_search"
INTENT_TYPE_SEARCH = "type_search"
INTENT_OPEN_SPEC = "open_spec"
INTENT_CONFIRM_ADD = "confirm_add"
INTENT_ENTER_STORE = "enter_store"
INTENT_DISMISS_SHEET = "dismiss_sheet"
INTENT_OTHER = "other"

CODE_SHEET_VS_OPEN_SPEC = "P-sheet:open_spec_while_sheet"
CODE_SHEET_VS_TYPE = "P-sheet:type_while_sheet"
CODE_SHEET_VS_OPEN_SEARCH = "P-sheet:open_search_while_sheet"
CODE_SEARCHBOX_VS_OPEN_SEARCH = "P-searchbox:open_search_while_box"
CODE_ENTER_VS_LIST = "P-enter:search_while_shop_cards"
CODE_WRONG_STORE = "P-enter:wrong_store_chrome"
# Phase AF: type_replace / 改搜 while *target* SKU row already shows 选规格 after cart≥1.
CODE_TYPE_WHILE_LIST = "P-c:type_while_list_ready"

# Non-product chrome / stage verbs — never treat as "target SKU visible".
_PC_NON_TARGET: frozenset[str] = frozenset(
    {
        "选规格",
        "加入购物车",
        "选好了",
        "请输入商品名",
        "请输入商家或商品名称",
        "搜索",
        "已添加",
        "已添加1件",
        "已添加2件",
        "已添加 1 件",
        "已添加 2 件",
        "去结算",
        "关闭",
        "外送",
        "自取",
        "ABSENT",
        "改搜",
        "清空搜索",
        "type_replace",
        "list_tap",
        "confirm_add",
    }
)
_PC_QUOTE_RE = re.compile(r"[「\"']([^」\"']{2,24})[」\"']")

_LIST_SHOP_MARKERS: tuple[str, ...] = (
    "综合排序",
    "30分钟送达",
    "减配送费",
    "0元起送",
)
_REENTER_MARKERS: tuple[str, ...] = ("另一家", "换店", "离开", "退出当前", "不要悦方", "非悦方")


@dataclass
class PreflightVerdict:
    ok: bool
    code: str = ""
    intent: str = INTENT_OTHER
    early_goal: bool = False
    reason: str = ""
    repair_goal: str = ""
    repair_hints: list[str] = field(default_factory=list)
    repair_success_check: dict[str, Any] = field(default_factory=dict)
    dont: list[str] = field(default_factory=list)
    suggestion: str = ""

    def repair_do(self) -> dict[str, Any]:
        return {
            "tool": "android_run",
            "goal": self.repair_goal,
            "omit_package": True,
            "cold_start": False,
            "max_steps": 8,
            "tree_hints": list(self.repair_hints),
            "success_check": dict(self.repair_success_check),
        }


def _blob(summary: str = "", labels: list[str] | None = None) -> str:
    parts = [str(summary or "")]
    if labels:
        parts.extend(str(x) for x in labels if str(x).strip())
    return " ".join(parts)


def _success_labels(success_check: dict[str, Any] | None) -> list[str]:
    if not isinstance(success_check, dict):
        return []
    out: list[str] = []
    for key in ("labels_any", "labels_all"):
        raw = success_check.get(key) or []
        if isinstance(raw, str):
            out.extend(p.strip() for p in raw.split(",") if p.strip())
        else:
            out.extend(str(x).strip() for x in raw if str(x).strip())
    return out


def _text_bag(
    goal: str,
    tree_hints: list[str] | None,
    success_check: dict[str, Any] | None,
) -> str:
    parts = [str(goal or "")]
    if tree_hints:
        parts.extend(str(h) for h in tree_hints)
    parts.extend(_success_labels(success_check))
    return " ".join(parts)


def _mentions_add(bag: str) -> bool:
    """True if Host wants confirm_add — ignore negated「不要加入购物车」."""
    if any(x in bag for x in ("已添加1件", "已添加2件", "已添加 1", "已添加 2", "选好了")):
        return True
    if "加入购物车" not in bag:
        return False
    # Negations common in Host goals.
    for neg in ("不要加入购物车", "勿加入购物车", "别加入购物车", "先不要点加入", "不要加购"):
        if neg in bag:
            return False
    return True


def classify_stage_intent(
    goal: str = "",
    tree_hints: list[str] | None = None,
    success_check: dict[str, Any] | None = None,
) -> str:
    """Map Host stage text → coarse intent (frozen AE1 set)."""
    bag = _text_bag(goal, tree_hints, success_check)
    labs = _success_labels(success_check)
    g = str(goal or "")

    # More specific intents first.
    if any(x in bag for x in ("关掉弹层", "关闭弹层", "关掉规格", "先关掉", "关闭规格")):
        return INTENT_DISMISS_SHEET
    # Enter-store before open_search: success often OR's 请输入商品名 for arrive.
    # f3o/f3p: bare「进入」+「外卖」matched「点外卖进入频道」→ false P-enter on home
    # 小象超市 / 金刚「超市便利」tiles. Channel entry is NOT enter_store.
    _channel_entry = any(
        x in g
        for x in (
            "进入外卖",
            "外卖频道",
            "进入频道",
            "点首页外卖",
            "点外卖图标",
            "功能区外卖",
        )
    )
    if not _channel_entry and any(
        x in g for x in ("进入", "进店", "门店", "点进")
    ) and any(x in g for x in ("打开", "搜索", "外卖", "进一家")):
        return INTENT_ENTER_STORE
    if any(x in g for x in ("进入「", "进入门店", "进一家", "点进一家")):
        return INTENT_ENTER_STORE
    if any(x in bag for x in ("顶栏「搜索」", "顶栏搜索", "点顶栏", "放大镜")) and (
        "请输入商品名" in bag or "直到" in bag or "开搜" in bag
    ):
        return INTENT_OPEN_SEARCH
    if ("请输入商品名" in labs or any("请输入商品名" in x for x in labs)) and (
        "选规格" not in bag and not _mentions_add(bag) and "已添加" not in bag
    ):
        # Success is search-box only → open_search stage (not enter).
        if any(x in bag for x in ("搜索", "放大镜", "顶栏")) and "进入" not in g:
            return INTENT_OPEN_SEARCH
    if any(
        x in bag
        for x in (
            "输入「",
            "输入\"",
            "改搜",
            "清空搜索",
            "type-in-run",
            "并搜索",
            "并点搜索",
            "历史搜索",
        )
    ):
        return INTENT_TYPE_SEARCH
    if _mentions_add(bag):
        return INTENT_CONFIRM_ADD
    if "选规格" in bag:
        return INTENT_OPEN_SPEC
    return INTENT_OTHER


def list_shop_cards_visible(blob: str) -> bool:
    """Waimai shop-list chrome without in-store search box."""
    b = blob or ""
    if "请输入商品名" in b or "请输入商品" in b:
        return False
    if is_spec_sheet_open(b):
        return False
    return any(m in b for m in _LIST_SHOP_MARKERS)


def searchbox_open(blob: str) -> bool:
    return "请输入商品名" in (blob or "") or "请输入商品" in (blob or "")


def _reenter_allowed(goal: str) -> bool:
    g = goal or ""
    return any(m in g for m in _REENTER_MARKERS)


def _cart_success_from_goal(goal: str, success_check: dict[str, Any] | None) -> dict[str, Any]:
    labs = _success_labels(success_check)
    cart = next((x for x in labs if "已添加" in x and any(ch.isdigit() for ch in x)), None)
    if cart:
        any_labs = [cart]
    elif "已添加2件" in (goal or "") or "已添加 2" in (goal or ""):
        any_labs = ["已添加2件", "已添加 2 件"]
    else:
        any_labs = ["已添加1件", "已添加 1 件"]
    out: dict[str, Any] = {
        "labels_any": any_labs,
        "forbid_labels": ["立即支付", "确认支付"],
    }
    if isinstance(success_check, dict) and success_check.get("package"):
        out["package"] = success_check["package"]
    return out


def _progress_cart_count(progress: dict[str, Any] | None) -> int:
    if not isinstance(progress, dict):
        return 0
    world = progress.get("world") or {}
    if isinstance(world, dict) and world.get("cart_count") is not None:
        try:
            return int(world["cart_count"])
        except (TypeError, ValueError):
            pass
    try:
        return int(progress.get("cart_count") or 0)
    except (TypeError, ValueError):
        return 0


def _is_type_replace_goal(goal: str, tree_hints: list[str] | None) -> bool:
    """True when Host stage is clearly 改搜 / type_replace (not first-cup type-in-run)."""
    bag = f"{goal or ''} {' '.join(tree_hints or [])}"
    if any(x in bag for x in ("改搜", "清空搜索", "ABSENT", "仅当", "type_replace")):
        return True
    if "第2" in bag or "第二" in bag or "下一杯" in bag:
        if any(x in bag for x in ("输入", "搜索", "type-in-run", "并搜索")):
            return True
    return False


def _type_target_needles(goal: str, tree_hints: list[str] | None) -> list[str]:
    """Product needles Host intends to type/find — from quotes + non-chrome hints.

    Used by P-c so「选规格」on an *other* SKU row (e.g. 标准美式 after B) does not
    block type_replace for an ABSENT second cup.
    """
    out: list[str] = []
    seen: set[str] = set()

    def _add(raw: str) -> None:
        s = str(raw or "").strip()
        if len(s) < 2 or s in _PC_NON_TARGET or s in seen:
            return
        if any(ch.isdigit() for ch in s) and s.startswith("已添加"):
            return
        seen.add(s)
        out.append(s)

    for m in _PC_QUOTE_RE.findall(str(goal or "")):
        _add(m)
    for h in tree_hints or []:
        _add(str(h))
    return out


def _target_sku_on_list(blob: str, needles: list[str]) -> bool:
    """True when at least one type-target needle is already visible on the list."""
    if not needles or not blob:
        return False
    return any(n in blob for n in needles)


def preflight_stage(
    *,
    goal: str = "",
    tree_hints: list[str] | None = None,
    success_check: dict[str, Any] | None = None,
    summary: str = "",
    labels: list[str] | None = None,
    progress: dict[str, Any] | None = None,
) -> PreflightVerdict:
    """Compare Host stage intent to live UI. ``other`` / unknown → ok."""
    intent = classify_stage_intent(goal, tree_hints, success_check)
    blob = _blob(summary, labels)
    sheet = is_spec_sheet_open(blob)
    box = searchbox_open(blob)
    header = is_store_header_without_search(summary, labels)
    wrong = wrong_store_chrome(blob)
    shop_list = list_shop_cards_visible(blob)
    cart_n = _progress_cart_count(progress)

    if intent == INTENT_OTHER:
        return PreflightVerdict(ok=True, intent=intent)

    # --- P-sheet ---
    if sheet and intent == INTENT_OPEN_SPEC:
        return PreflightVerdict(
            ok=False,
            code=CODE_SHEET_VS_OPEN_SPEC,
            intent=intent,
            reason="spec sheet already open — do not open_spec again",
            repair_goal=(
                "规格弹层已开：点「加入购物车」或「选好了」，直到出现「已添加」件数。"
                "不要点选规格、不要改搜、不要去结算。"
            ),
            repair_hints=["加入购物车", "选好了"],
            repair_success_check=_cart_success_from_goal(goal, success_check),
            dont=["type_query_while_sheet", "reopen_search_enter", "L0_main_loop"],
            suggestion=(
                "Phase AE P-sheet: sheet open — next gun confirm_add only; "
                "honor resume.do; do not resend open_spec goal."
            ),
        )
    if sheet and intent == INTENT_TYPE_SEARCH:
        return PreflightVerdict(
            ok=False,
            code=CODE_SHEET_VS_TYPE,
            intent=intent,
            reason="spec sheet open — type_query_while_sheet blocked",
            repair_goal=(
                "规格弹层仍开：若本杯未加购则点「加入购物车」；若已加购则先关掉弹层（勿点去结算），"
                "再在列表点下一杯「选规格」。不要在弹层上改搜。"
            ),
            repair_hints=["加入购物车", "选规格"],
            repair_success_check=_cart_success_from_goal(goal, success_check),
            dont=["type_query_while_sheet", "reopen_search_enter", "L0_main_loop"],
            suggestion=(
                "Phase AE P-sheet: dismiss or confirm_add before type-replace; "
                "use resume.do."
            ),
        )
    if sheet and intent == INTENT_OPEN_SEARCH:
        return PreflightVerdict(
            ok=False,
            code=CODE_SHEET_VS_OPEN_SEARCH,
            intent=intent,
            reason="spec sheet open — not open_search",
            repair_goal=(
                "规格弹层仍开：点「加入购物车」完成加购，或关掉弹层后再点顶栏搜索。"
                "不要去结算。"
            ),
            repair_hints=["加入购物车", "选好了"],
            repair_success_check=_cart_success_from_goal(goal, success_check),
            dont=["type_query_while_sheet", "L0_main_loop"],
            suggestion="Phase AE P-sheet: sheet blocks open_search; follow resume.do.",
        )

    # --- P-c (Phase AF): type_replace while *target* SKU already on list after ≥1 add ---
    # Bare「选规格」on the previous cup's rows is not list-ready for cup 2.
    type_targets = _type_target_needles(goal, tree_hints)
    if (
        intent == INTENT_TYPE_SEARCH
        and not sheet
        and cart_n >= 1
        and "选规格" in blob
        and _is_type_replace_goal(goal, tree_hints)
        and _target_sku_on_list(blob, type_targets)
    ):
        repair_hints = [n for n in type_targets[:2]] + ["选规格", "加入购物车"]
        return PreflightVerdict(
            ok=False,
            code=CODE_TYPE_WHILE_LIST,
            intent=intent,
            reason=(
                "target SKU already on list with 选规格 after cart≥1 — "
                "list_tap, not type_replace"
            ),
            repair_goal=(
                "店内列表已露出目标杯「选规格」：直接点该行「选规格」→「加入购物车」。"
                "不要改搜、不要回搜重进。成功须「已添加2件」。不要支付。"
            ),
            repair_hints=repair_hints,
            repair_success_check=_cart_success_from_goal(goal, success_check),
            dont=[
                "type_query_while_sheet",
                "reopen_search_enter",
                "L0_main_loop",
                "type_replace_while_list",
            ],
            suggestion=(
                "Phase AF P-c: target SKU visible — echo resume.do list_tap; "
                "do not resend type_replace/改搜. (Other rows' 选规格 alone ≠ ready.)"
            ),
        )

    # --- P-searchbox ---
    if box and intent == INTENT_OPEN_SEARCH:
        # Early GOAL when success is already the search box.
        labs = _success_labels(success_check)
        if any("请输入商品名" in x or x == "请输入商品" for x in labs) or not labs:
            return PreflightVerdict(
                ok=True,
                code=CODE_SEARCHBOX_VS_OPEN_SEARCH,
                intent=intent,
                early_goal=True,
                reason="search box already open — open_search stage done",
                suggestion=(
                    "Phase AE P-searchbox: 请输入商品名 already visible — "
                    "treat as GOAL; next gun type SKU immediately."
                ),
            )
        return PreflightVerdict(
            ok=False,
            code=CODE_SEARCHBOX_VS_OPEN_SEARCH,
            intent=intent,
            reason="search box open — skip open_search",
            repair_goal=(
                "店内搜框已开（可见「请输入商品名」）：直接输入目标商品并搜索，"
                "不要再点顶栏搜索。不要支付。"
            ),
            repair_hints=["请输入商品名", "搜索"],
            repair_success_check={
                "labels_any": ["选规格", "请输入商品名"],
                "forbid_labels": ["立即支付", "确认支付"],
            },
            dont=["L0_main_loop"],
            suggestion="Phase AE P-searchbox: type next; do not resend open_search.",
        )

    # --- P-enter ---
    if wrong and intent == INTENT_ENTER_STORE and not _reenter_allowed(goal):
        return PreflightVerdict(
            ok=False,
            code=CODE_WRONG_STORE,
            intent=intent,
            reason="wrong_store_chrome on enter_store stage",
            repair_goal=(
                "当前像便利店/超市页：返回外卖，搜索目标品牌并进入正确门店"
                "（须「请输入商品名」或「商家背景墙」+「外送/自取」）。不要 explore 当主恢复。"
            ),
            repair_hints=["外卖", "搜索"],
            repair_success_check={
                "labels_any": ["请输入商品名", "商家背景墙", "外送", "自取"],
                "forbid_labels": ["立即支付", "确认支付"],
            },
            dont=["explore_as_main_recovery", "L0_main_loop"],
            suggestion="Phase AE P-enter: leave wrong store; follow resume.do.",
        )
    if (
        shop_list
        and intent == INTENT_ENTER_STORE
        and not _reenter_allowed(goal)
        and not header
        and not box
    ):
        # Shop cards already on list — stop "keep searching brand" churn.
        if any(x in (goal or "") for x in ("再搜", "重新搜索", "继续搜")) or (
            "搜索" in (goal or "") and "进入" in (goal or "")
        ):
            # Only mismatch when goal still emphasizes searching rather than tapping a card.
            # Heuristic: many enter goals include 搜索 — require list markers + no arrive yet.
            if "商家背景墙" not in blob:
                return PreflightVerdict(
                    ok=False,
                    code=CODE_ENTER_VS_LIST,
                    intent=intent,
                    reason="shop list visible — tap store card, do not keep searching",
                    repair_goal=(
                        "外卖列表已出目标店卡片：直接点店名进入门店"
                        "（须见「请输入商品名」或「商家背景墙」且「外送/自取」）。"
                        "不要再改搜关键词。不要支付。"
                    ),
                    repair_hints=["自取", "外送"],
                    repair_success_check={
                        "labels_any": ["请输入商品名", "商家背景墙", "外送", "自取"],
                        "forbid_labels": ["立即支付", "确认支付"],
                    },
                    dont=["L0_main_loop", "reopen_search_enter"],
                    suggestion=(
                        "Phase AE P-enter: tap shop card on current list; "
                        "do not resend search-heavy enter goal."
                    ),
                )

    return PreflightVerdict(ok=True, intent=intent)


def absent_resume_suggestion(reason: str = "", last_summary: str = "") -> str:
    """Phase AE4: after STUCK when acquire search may have missed SKU."""
    blob = f"{reason} {last_summary}"
    if "absent_after_explore" in blob.lower():
        return (
            " Phase AE: ABSENT proven — record missing sku in task.world if needed, "
            "then advance next slot (e.g. C); do not reopen A1."
        )
    if "no_progress" in blob.lower() and any(
        x in blob for x in ("搜索", "选规格", "金烘", "输入")
    ):
        return (
            " Phase AE P-absent: if target row not visible, swipe/explore_list once "
            "to prove ABSENT before switching slot; do not L0; do not rewrite to near-miss."
        )
    return ""
