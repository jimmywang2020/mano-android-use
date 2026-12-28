"""Phase V: cart world-state verify (sku / forbid / count) separate from acquire GOAL."""

from __future__ import annotations

from typing import Any

from .explore_list import normalize_needles
from .tree import label_index
from .world_evidence import extract_cart_count
from .trace_ops import traced_check

STATUS_VERIFIED = "VERIFIED"
STATUS_MISMATCH = "MISMATCH"


def _search_blob(session: Any, obs: dict[str, Any]) -> str:
    summary = str(obs.get("summary") or "")
    xml = str(getattr(session, "last_xml", "") or "")
    pkg = str(obs.get("package") or getattr(session, "last_package", "") or "") or None
    labels: list[str] = []
    if xml:
        needles: list[str] = []
        labels = label_index(
            xml,
            package=pkg,
            max_labels=96,
            per_band=36,
            needles=needles,
        )
    return "\n".join([summary, xml, " ".join(labels)])


def _evidence(obs: dict[str, Any]) -> dict[str, str]:
    refs: dict[str, str] = {}
    shot = str(obs.get("screenshot_path") or "")
    xml_path = str(obs.get("xml_path") or "")
    if shot:
        refs["screenshot"] = shot
    if xml_path:
        refs["xml"] = xml_path
    return refs


@traced_check("verify_cart", "sku_keys", "forbid", "min_count")
def verify_cart(
    session: Any,
    *,
    sku_keys: list[str],
    forbid: list[str] | None = None,
    min_count: int | None = None,
    observe: bool = True,
) -> dict[str, Any]:
    """Check cart/world blob for required SKUs substrings and forbidden near-misses.

    ``min_count`` uses a11y「已添加N件」when present; missing count with min_count
    set yields MISMATCH (do not invent).
    """
    skus = normalize_needles(sku_keys)
    forbid_l = normalize_needles(forbid)
    if min_count is not None:
        try:
            min_count_i = int(min_count)
        except (TypeError, ValueError):
            min_count_i = None
    else:
        min_count_i = None

    if not skus and min_count_i is None and not forbid_l:
        return {
            "ok": False,
            "status": STATUS_MISMATCH,
            "code": "EMPTY_SPEC",
            "reason": "verify_cart requires sku_keys, forbid, and/or min_count",
            "matched": [],
            "missing": [],
            "forbidden_hits": [],
            "cart_count": None,
            "evidence_refs": {},
        }

    if observe:
        obs = session.observe(detail="both")
    else:
        obs = {
            "summary": "",
            "package": getattr(session, "last_package", "") or "",
            "screenshot_path": "",
            "xml_path": "",
        }
    blob = _search_blob(session, obs)
    blob_ns = "".join(blob.split())

    def _sku_hit(needle: str) -> bool:
        if needle in blob:
            return True
        # AF6: UI often has「标准 美式」while Host passes「标准美式」
        n2 = "".join(needle.split())
        return bool(n2) and n2 in blob_ns

    matched = [s for s in skus if _sku_hit(s)]
    missing = [s for s in skus if not _sku_hit(s)]
    forbidden_hits = [f for f in forbid_l if f in blob or "".join(f.split()) in blob_ns]
    cart_count = extract_cart_count(
        str(obs.get("summary") or ""),
        str(getattr(session, "last_xml", "") or ""),
        blob,
    )

    reasons: list[str] = []
    if missing:
        reasons.append("missing sku_keys=" + ",".join(repr(x) for x in missing))
    if forbidden_hits:
        reasons.append(
            "forbid present=" + ",".join(repr(x) for x in forbidden_hits)
        )
    if min_count_i is not None:
        if cart_count is None:
            reasons.append(f"cart_count missing (want>={min_count_i})")
        elif cart_count < min_count_i:
            reasons.append(f"cart_count={cart_count} < min_count={min_count_i}")

    ok = not reasons
    status = STATUS_VERIFIED if ok else STATUS_MISMATCH
    out: dict[str, Any] = {
        "ok": ok,
        "status": status,
        "matched": matched,
        "missing": missing,
        "forbidden_hits": forbidden_hits,
        "cart_count": cart_count,
        "sku_keys": skus,
        "forbid": forbid_l,
        "min_count": min_count_i,
        "evidence_refs": _evidence(obs),
        "reasons": reasons,
    }
    if reasons:
        out["reason"] = "; ".join(reasons)
    try:
        session.log_event({"event": "verify_cart", **{k: out[k] for k in out if k != "reasons"}})
    except Exception:  # noqa: BLE001 — verify must not fail on journal
        pass
    return out
