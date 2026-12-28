"""Phase AG8: surface verify (re-check done_when on live UI) for non-cart slots."""

from __future__ import annotations

from typing import Any

from .success_check import SuccessCheck, evaluate_success
from .trace_ops import traced_check

STATUS_VERIFIED = "VERIFIED"
STATUS_MISMATCH = "MISMATCH"


@traced_check("verify_surface", "success_check")
def verify_surface(
    session: Any,
    *,
    success_check: dict[str, Any] | SuccessCheck | None,
    observe: bool = True,
) -> dict[str, Any]:
    """Re-observe and evaluate SlotSpec ``done_when`` / success_check on screen.

    Used for enter/open-search slots where cart drawer verify does not apply.
    """
    if isinstance(success_check, SuccessCheck):
        check = success_check
    else:
        check = SuccessCheck.from_mapping(
            success_check if isinstance(success_check, dict) else None
        )
    if check is None or check.is_empty():
        return {
            "ok": False,
            "status": STATUS_MISMATCH,
            "code": "EMPTY_SPEC",
            "reason": "verify_surface requires a non-empty done_when / success_check",
            "matched": [],
            "reasons": [],
            "evidence_refs": {},
            "mode": "surface",
        }

    obs: dict[str, Any] = {}
    if observe:
        obs = session.observe(detail="both")
    else:
        obs = {
            "package": getattr(session, "last_package", "") or "",
            "summary": getattr(session, "last_summary", "") or "",
        }
    package = str(obs.get("package") or getattr(session, "last_package", "") or "")
    summary = str(obs.get("summary") or getattr(session, "last_summary", "") or "")
    xml = str(getattr(session, "last_xml", "") or "")
    verdict = evaluate_success(check, package=package, summary=summary, xml=xml)
    refs: dict[str, str] = {}
    shot = str(obs.get("screenshot_path") or "")
    xml_path = str(obs.get("xml_path") or "")
    if shot:
        refs["screenshot"] = shot
    if xml_path:
        refs["xml"] = xml_path
    if verdict.ok:
        return {
            "ok": True,
            "status": STATUS_VERIFIED,
            "matched": list(verdict.matched or []),
            "reasons": [],
            "evidence_refs": refs,
            "mode": "surface",
        }
    return {
        "ok": False,
        "status": STATUS_MISMATCH,
        "matched": list(verdict.matched or []),
        "reasons": list(verdict.reasons or []),
        "reason": "; ".join(verdict.reasons or []) or "surface mismatch",
        "evidence_refs": refs,
        "mode": "surface",
    }
