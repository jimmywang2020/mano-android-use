"""Phase V: bounded list explore before claiming a row is absent.

Host/android_run must not rewrite goals from first-screen misses alone.
"""

from __future__ import annotations

from typing import Any

from .apply_action import VIA_ANDROID_RUN
from .tree import label_index
from .trace_ops import traced_check

STATUS_FOUND = "FOUND"
STATUS_ABSENT = "ABSENT_AFTER_EXPLORE"

# Hints that are CTAs / chrome — not explore targets.
# Arrive / channel success chrome must stay out of embed explore: Host often
# quotes done_when labels in the goal (「请输入商品名」) or wrongly puts them in
# tree_hints; exploring for them on a store-list page STUCKs before tree_shortcut
# can tap「瑞幸咖啡(».
DULL_EXPLORE_HINTS: frozenset[str] = frozenset(
    {
        "选规格",
        "加入购物车",
        "搜索",
        "外卖",
        "外送",
        "外送/自取",
        "自取",
        "去结算",
        "已添加",
        "点菜",
        "评价",
        "商家",
        "商家背景墙",
        "请输入商品名",
        "请输入商品",
        "请输入商家或商品名称",
        "请输入商家",
        "清空",
        "删除",
        "餐具",
        "无需餐具",
        "不要餐具",
        "必选",
        "马上抢",
    }
)

# Brand / store / channel names — OK as tree_hints for tap, NOT embed explore targets.
# Phase W3: enter-store「瑞幸」must not trigger homepage explore_list FOUND.
NON_SKU_EXPLORE_HINTS: frozenset[str] = frozenset(
    {
        "瑞幸",
        "瑞幸咖啡",
        "美团",
        "美团外卖",
        "霸王茶姬",
        "喜茶",
        "奈雪",
        "星巴克",
        "麦当劳",
        "肯德基",
        "LINLEE",
        "林里",
        "茶百道",
        "古茗",
        "蜜雪冰城",
        "库迪",
        "Manner",
        "MANNER",
    }
)


def normalize_needles(raw: list[str] | None) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for x in raw or []:
        s = str(x or "").strip()
        if not s or s in seen:
            continue
        seen.add(s)
        out.append(s)
    return out


def _looks_like_store_or_address(hint: str) -> bool:
    """Phase X2: door-plate / address / long store titles — not SKU explore needles."""
    import re

    h = str(hint or "").strip()
    if not h:
        return False
    # Explicit store / building / road markers (generic, not brand-specific).
    markers = ("店", "栋", "路", "街", "巷", "广场", "中心", "大厦", "商场", "门店")
    if any(m in h for m in markers):
        return True
    # Parenthetical branch names, e.g. 「瑞幸咖啡(创智云城 A4 栋店)」fragments.
    if "(" in h or "（" in h or ")" in h or "）" in h:
        return True
    # CJK place + building code, e.g. 「创智云城 A4」.
    if re.search(r"[\u4e00-\u9fff].*\d", h) or re.search(r"\d.*[\u4e00-\u9fff]", h):
        return True
    # Long proper-name blobs rarely are single-SKU row labels.
    if len(h) >= 8:
        return True
    return False


def explore_targets_from_hints(hints: list[str] | None) -> list[str]:
    """SKU-like needles for embed: drop dull CTA/chrome, brands, store/address."""
    out: list[str] = []
    for h in normalize_needles(hints):
        if h in DULL_EXPLORE_HINTS:
            continue
        if h in NON_SKU_EXPLORE_HINTS:
            continue
        if _looks_like_store_or_address(h):
            continue
        if h.startswith("已添加"):
            continue
        if len(h) < 2:
            continue
        out.append(h)
    return out


# Surfaces where android_run may embed explore (Phase X1).
EMBED_EXPLORE_SURFACES: frozenset[str] = frozenset({"list", "unknown"})
# Goal snippets that opt into explore even on menu-like chrome.
EXPLORE_INTENT_MARKERS: tuple[str, ...] = (
    "上滑",
    "下滑",
    "翻页",
    "滑动",
    "browse",
    "explore",
    "继续滑",
    "翻找",
)


def goal_requests_explore(goal: str = "") -> bool:
    g = str(goal or "")
    if not g:
        return False
    gl = g.lower()
    return any(m in g or m in gl for m in EXPLORE_INTENT_MARKERS)


def is_store_header_without_search(
    summary: str = "",
    labels: list[str] | None = None,
) -> bool:
    """Phase AC3: 商家背景墙店头且尚无「请输入商品名」— SKU explore is wrong surface."""
    blob = " ".join(
        [str(summary or "")] + [str(x) for x in (labels or []) if str(x).strip()]
    )
    if "商家背景墙" not in blob:
        return False
    if "请输入商品名" in blob or "请输入商品" in blob:
        return False
    return True


def should_embed_explore(
    *,
    surface_guess: str = "",
    goal: str = "",
    summary: str = "",
    labels: list[str] | None = None,
) -> bool:
    """Phase X1: skip embed on menu/cart/home unless goal asks to scroll/browse.

    Phase AC3: also skip on store-header chrome without in-store search box
    (AB6: surface often ``unknown`` while 商家背景墙 is up → SKU explore tax).
    """
    if goal_requests_explore(goal):
        return True
    if is_store_header_without_search(summary, labels):
        return False
    surface = str(surface_guess or "unknown").strip().lower() or "unknown"
    return surface in EMBED_EXPLORE_SURFACES


def _ui_payload(
    session: Any,
    *,
    obs: dict[str, Any] | None,
    summary: str,
    seen: list[str],
    dirty: bool,
) -> dict[str, Any]:
    from .context_contract import build_ui_bucket, guess_surface

    refs = _evidence(session, obs)
    pkg = str(getattr(session, "last_package", "") or "")
    surface = guess_surface(summary, seen)
    return build_ui_bucket(
        screen_digest={
            "package": pkg,
            "labels": seen[:32],
            "summary": (summary or "")[:400],
            "evidence_refs": refs,
        },
        package=pkg,
        summary=summary,
        dirty=dirty,
        surface_guess=surface,
    )


def _hit_blob(hit: dict[str, Any]) -> str:
    parts = [
        hit.get("text"),
        hit.get("desc"),
        hit.get("content_desc"),
        hit.get("resource_id"),
    ]
    return " ".join(str(p) for p in parts if p)


def _hit_allowed(hit: dict[str, Any], forbid: list[str]) -> bool:
    blob = _hit_blob(hit)
    if not blob.strip():
        return False
    for f in forbid:
        if f and f in blob:
            return False
    return True


def _gather_seen(session: Any, *, summary: str = "") -> list[str]:
    xml = str(getattr(session, "last_xml", "") or "")
    pkg = str(getattr(session, "last_package", "") or "") or None
    labels = label_index(xml, package=pkg, max_labels=64, per_band=24) if xml else []
    seen: list[str] = []
    bag: set[str] = set()
    for lab in list(labels) + [p.strip() for p in (summary or "").replace(";", " ").split() if p.strip()]:
        s = str(lab).strip()
        if not s or s in bag or len(s) > 40:
            continue
        bag.add(s)
        seen.append(s)
        if len(seen) >= 48:
            break
    return seen


def _evidence(session: Any, obs: dict[str, Any] | None) -> dict[str, str]:
    obs = obs or {}
    refs: dict[str, str] = {}
    shot = str(obs.get("screenshot_path") or "")
    xml_path = str(obs.get("xml_path") or "")
    if shot:
        refs["screenshot"] = shot
    if xml_path:
        refs["xml"] = xml_path
    return refs


def _screen_size(session: Any) -> tuple[int, int]:
    """Size of the last observed frame. No default: observe first (2i).

    The old code fell back to 1080x2400 and clamped (0,0) up to 200x400, so the
    swipe coordinates were a guess on any device that had not been observed yet.
    """
    size = getattr(session, "last_size", None)
    try:
        w, h = int(size[0]), int(size[1])
    except (TypeError, ValueError, IndexError) as exc:
        raise ValueError("screen size unknown: observe the screen before exploring") from exc
    if w <= 0 or h <= 0:
        raise ValueError(f"screen size unknown ({w}x{h}): observe the screen before exploring")
    return w, h


def _find_valid_hit(
    session: Any,
    targets: list[str],
    forbid: list[str],
) -> tuple[str, dict[str, Any]] | None:
    for target in targets:
        found = session.find(target, limit=8)
        hits = list(found.get("hits") or [])
        for hit in hits:
            if isinstance(hit, dict) and _hit_allowed(hit, forbid):
                return target, hit
    return None


@traced_check("explore_list", "targets", "forbid", "max_swipes", "dismiss_ime")
def explore_list(
    session: Any,
    *,
    targets: list[str],
    forbid: list[str] | None = None,
    max_swipes: int = 5,
    dismiss_ime: bool = False,
    via: str = VIA_ANDROID_RUN,
    wall_budget_ms: int = 0,
    t0: float | None = None,
) -> dict[str, Any]:
    """Swipe a list/search sheet until a target row is found or budget ends.

    Returns ``status`` FOUND | ABSENT_AFTER_EXPLORE. Does **not** rewrite goals
    or pick near-miss SKUs from ``forbid``.

    Phase W: default ``dismiss_ime=False`` — BACK often pops Meituan store menus.
    Every return includes ``ui`` (dirty/surface_guess) for Host context roles.

    Phase AB3: optional ``wall_budget_ms`` + ``t0`` (perf_counter) — stop swiping
    early so MCP Host does not hit -32001 while explore runs inside one step.
    """
    import time as _time

    targets = normalize_needles(targets)
    forbid = normalize_needles(forbid)
    max_swipes = max(0, min(int(max_swipes), 20))
    budget = max(0, int(wall_budget_ms or 0))
    start = float(t0) if t0 is not None else _time.perf_counter()
    if not targets:
        return {
            "ok": False,
            "status": STATUS_ABSENT,
            "code": "EMPTY_TARGETS",
            "reason": "explore_list requires non-empty targets",
            "targets": [],
            "forbid": forbid,
            "swipes": 0,
            "seen_labels": [],
            "evidence_refs": {},
            "ui": {
                "package": "",
                "summary": "",
                "labels": [],
                "evidence_refs": {},
                "dirty": False,
                "surface_guess": "unknown",
            },
        }

    obs = session.observe(detail="both")
    summary = str(obs.get("summary") or "")
    seen = _gather_seen(session, summary=summary)
    actions: list[dict[str, Any]] = []
    dirty = False

    if dismiss_ime:
        # Best-effort IME dismiss; may no-op if no keyboard — can also leave store.
        press = session.press("BACK", via=via)
        actions.append({"action": "press_BACK_ime", "result": press})
        dirty = True
        obs = session.observe(detail="both")
        summary = str(obs.get("summary") or "")
        for lab in _gather_seen(session, summary=summary):
            if lab not in seen:
                seen.append(lab)

    def _finish(
        *,
        status: str,
        hit: str | None,
        node: dict[str, Any] | None,
        swipes: int,
        reason: str | None = None,
        dirty_flag: bool,
    ) -> dict[str, Any]:
        ui = _ui_payload(
            session,
            obs=obs,
            summary=summary,
            seen=seen,
            dirty=dirty_flag,
        )
        out: dict[str, Any] = {
            "ok": True,
            "status": status,
            "hit": hit,
            "node": node,
            "targets": targets,
            "forbid": forbid,
            "swipes": swipes,
            "seen_labels": seen[:48],
            "evidence_refs": ui.get("evidence_refs") or _evidence(session, obs),
            "actions": actions,
            "ui": ui,
            "dirty": bool(dirty_flag),
            "surface_guess": ui.get("surface_guess") or "unknown",
        }
        if reason:
            out["reason"] = reason
        session.log_event(
            {"event": "explore_list", **{k: out[k] for k in out if k != "actions"}}
        )
        return out

    hit = _find_valid_hit(session, targets, forbid)
    if hit is not None:
        target, node = hit
        return _finish(
            status=STATUS_FOUND,
            hit=target,
            node=node,
            swipes=0,
            dirty_flag=dirty,
        )

    w, h = _screen_size(session)
    # Upward list scroll: finger moves up (content moves down → reveals lower rows).
    x = w // 2
    y1 = int(h * 0.72)
    y2 = int(h * 0.32)
    swipes_done = 0
    for i in range(max_swipes):
        if budget > 0:
            elapsed = int((_time.perf_counter() - start) * 1000)
            if elapsed >= budget:
                return _finish(
                    status=STATUS_ABSENT,
                    hit=None,
                    node=None,
                    swipes=swipes_done,
                    reason=f"wall_budget_ms during explore elapsed_ms={elapsed}",
                    dirty_flag=dirty or swipes_done > 0,
                )
        swipe = session.swipe(
            x,
            y1,
            x,
            y2,
            duration_ms=450,
            semantic_hint="explore_list swipe",
            via=via,
        )
        swipes_done = i + 1
        dirty = True
        actions.append({"action": "swipe", "i": i, "result": swipe})
        obs = session.observe(detail="both")
        summary = str(obs.get("summary") or "")
        for lab in _gather_seen(session, summary=summary):
            if lab not in seen:
                seen.append(lab)
        hit = _find_valid_hit(session, targets, forbid)
        if hit is not None:
            target, node = hit
            return _finish(
                status=STATUS_FOUND,
                hit=target,
                node=node,
                swipes=swipes_done,
                dirty_flag=dirty,
            )

    return _finish(
        status=STATUS_ABSENT,
        hit=None,
        node=None,
        swipes=swipes_done,
        reason="targets not found after explore",
        dirty_flag=dirty or swipes_done > 0,
    )
