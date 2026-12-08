"""Post-act verification: did the device action actually land?

Phase AH: after ``type``, re-read the a11y tree and require the typed string to
appear in an input-like node. Prevents the false-progress path where AdbKeyboard
returns ok but the search box still shows a placeholder (no focus).
"""

from __future__ import annotations

from typing import Any

from .tree import _fold, compact_nodes, is_input_like


def type_text_landed(xml: str, text: str, *, package: str | None = None) -> bool:
    """True when an input-like node contains ``text`` (NFKC + whitespace-folded)."""
    want = _fold(text)
    if not want or not (xml or "").strip():
        return False
    for node in compact_nodes(xml, max_nodes=500, package=package):
        if not is_input_like(node):
            continue
        blob = _fold(
            " ".join(
                str(x)
                for x in (node.get("text"), node.get("desc"), node.get("resource_id"))
                if x
            )
        )
        if want in blob:
            return True
    return False


def verify_type_act(
    *,
    xml: str,
    text: str,
    package: str | None = None,
) -> dict[str, Any]:
    """Return ``{ok, kind, reason?, want?}`` for a completed type action."""
    typed = str(text or "").strip()
    if not typed:
        return {"ok": True, "kind": "type", "reason": "empty_text"}
    if not (xml or "").strip():
        # Dump failed — do not block the run on verify infrastructure.
        return {"ok": True, "kind": "type", "reason": "no_xml_skip"}
    if type_text_landed(xml, typed, package=package):
        return {"ok": True, "kind": "type"}
    return {
        "ok": False,
        "kind": "type",
        "reason": "text_not_in_field",
        "want": typed,
    }
