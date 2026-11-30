"""Phase V: bounded list explore before claiming a row is absent.

Host/android_run must not rewrite goals from first-screen misses alone.
"""

from __future__ import annotations

from typing import Any

from .apply_action import VIA_ANDROID_RUN
from .tree import label_index

STATUS_FOUND = "FOUND"
STATUS_ABSENT = "ABSENT_AFTER_EXPLORE"

# Hints that are CTAs / chrome — not explore targets.
DULL_EXPLORE_HINTS: frozenset[str] = frozenset(
    {
        "选规格",
        "加入购物车",
        "搜索",
        "外卖",
        "外送",
        "去结算",
        "已添加",
        "点菜",
        "评价",
        "商家",
        "清空",
        "删除",
        "餐具",
        "无需餐具",
        "不要餐具",
        "必选",
        "马上抢",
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


def explore_targets_from_hints(hints: list[str] | None) -> list[str]:
    """SKU-like needles for embed: drop dull CTA/chrome hints."""
    out: list[str] = []
    for h in normalize_needles(hints):
        if h in DULL_EXPLORE_HINTS:
            continue
        if h.startswith("已添加"):
            continue
        if len(h) < 2:
            continue
        out.append(h)
    return out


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
    size = getattr(session, "last_size", None) or (1080, 2400)
    try:
        w, h = int(size[0]), int(size[1])
    except (TypeError, ValueError, IndexError):
        w, h = 1080, 2400
    return max(w, 200), max(h, 400)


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


def explore_list(
    session: Any,
    *,
    targets: list[str],
    forbid: list[str] | None = None,
    max_swipes: int = 5,
    dismiss_ime: bool = True,
    via: str = VIA_ANDROID_RUN,
) -> dict[str, Any]:
    """Swipe a list/search sheet until a target row is found or budget ends.

    Returns ``status`` FOUND | ABSENT_AFTER_EXPLORE. Does **not** rewrite goals
    or pick near-miss SKUs from ``forbid``.
    """
    targets = normalize_needles(targets)
    forbid = normalize_needles(forbid)
    max_swipes = max(0, min(int(max_swipes), 20))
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
        }

    obs = session.observe(detail="both")
    summary = str(obs.get("summary") or "")
    seen = _gather_seen(session, summary=summary)
    actions: list[dict[str, Any]] = []

    if dismiss_ime:
        # Best-effort IME dismiss; may no-op if no keyboard.
        press = session.press("BACK", via=via)
        actions.append({"action": "press_BACK_ime", "result": press})
        obs = session.observe(detail="both")
        summary = str(obs.get("summary") or "")
        for lab in _gather_seen(session, summary=summary):
            if lab not in seen:
                seen.append(lab)

    hit = _find_valid_hit(session, targets, forbid)
    if hit is not None:
        target, node = hit
        out = {
            "ok": True,
            "status": STATUS_FOUND,
            "hit": target,
            "node": node,
            "targets": targets,
            "forbid": forbid,
            "swipes": 0,
            "seen_labels": seen[:48],
            "evidence_refs": _evidence(session, obs),
            "actions": actions,
        }
        session.log_event({"event": "explore_list", **{k: out[k] for k in out if k != "actions"}})
        return out

    w, h = _screen_size(session)
    # Upward list scroll: finger moves up (content moves down → reveals lower rows).
    x = w // 2
    y1 = int(h * 0.72)
    y2 = int(h * 0.32)
    swipes_done = 0
    for i in range(max_swipes):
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
        actions.append({"action": "swipe", "i": i, "result": swipe})
        obs = session.observe(detail="both")
        summary = str(obs.get("summary") or "")
        for lab in _gather_seen(session, summary=summary):
            if lab not in seen:
                seen.append(lab)
        hit = _find_valid_hit(session, targets, forbid)
        if hit is not None:
            target, node = hit
            out = {
                "ok": True,
                "status": STATUS_FOUND,
                "hit": target,
                "node": node,
                "targets": targets,
                "forbid": forbid,
                "swipes": swipes_done,
                "seen_labels": seen[:48],
                "evidence_refs": _evidence(session, obs),
                "actions": actions,
            }
            session.log_event(
                {"event": "explore_list", **{k: out[k] for k in out if k != "actions"}}
            )
            return out

    out = {
        "ok": True,
        "status": STATUS_ABSENT,
        "hit": None,
        "node": None,
        "targets": targets,
        "forbid": forbid,
        "swipes": swipes_done,
        "seen_labels": seen[:48],
        "evidence_refs": _evidence(session, obs),
        "actions": actions,
        "reason": "targets not found after explore",
    }
    session.log_event({"event": "explore_list", **{k: out[k] for k in out if k != "actions"}})
    return out
