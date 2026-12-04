"""og Guard (M2): decide what the runtime may do with the current observation.

Stdlib only. Input is a projected Observation (see og/project.py) plus the Ledger.
Output is a Decision. Guard never touches the device and never mutates the Ledger.

Hard rules (confirmed):
- captcha     -> need_human (no action, ever)
- checkout    -> handoff_to_user (payment surface reached; user taps pay; never submit)
- xml_empty   -> reobserve once, then screenshot_fallback (do not update Ledger)
- brand mismatch vs locked/bound brand -> reject_no_bypass
- error       -> recover, Pick chooses the in-page retry control (never system BACK)
- image_viewer-> recover, Pick chooses the top-left icon (no repeated swipe, never BACK)
- unknown     -> screenshot_fallback (do not update Ledger)
- anything else -> proceed
"""

from __future__ import annotations

from dataclasses import dataclass

from mano_android_use.og.ledger import Ledger
from mano_android_use.og.project import Observation, entered_store

VERDICT_PROCEED = "proceed"
VERDICT_REOBSERVE = "reobserve"
VERDICT_SCREENSHOT = "screenshot_fallback"
VERDICT_NEED_HUMAN = "need_human"
VERDICT_HALT = "halt_need_human"
VERDICT_HANDOFF = "handoff_to_user"
VERDICT_REJECT = "reject_no_bypass"
VERDICT_RECOVER = "recover"

# Recovery affordance per surface. Pick maps affordance -> concrete tap target.
RECOVER_WITH = {
    "error": "retry_control",
    "image_viewer": "top_left_icon",
}


@dataclass(frozen=True)
class Decision:
    verdict: str
    surface: str
    reason: str
    recover_with: str | None = None

    @property
    def allows_action(self) -> bool:
        return self.verdict == VERDICT_RECOVER


def guard(obs: Observation, ledger: Ledger | None = None, *, reobserve_done: bool = False) -> Decision:
    surface = obs.surface

    if surface == "captcha":
        return Decision(VERDICT_NEED_HUMAN, surface, "captcha / identity check on screen")

    if surface == "checkout":
        return Decision(VERDICT_HANDOFF, surface, "payment / order-confirm surface reached: hand off to user before pay")

    if surface == "xml_empty":
        if not reobserve_done:
            return Decision(VERDICT_REOBSERVE, surface, "accessibility tree empty: re-dump once")
        return Decision(VERDICT_SCREENSHOT, surface, "accessibility tree still empty: screenshot fallback")

    # Brand reject only on the store the user is in. A different brand on a search or list
    # page is a result, not the store, so it must not halt the run (AF6 12-02 S01 false halt).
    store = entered_store(obs)
    if ledger is not None and store is not None:
        triggered = ledger.evaluate({"store_brand": store["brand"]}).forbid_triggered
        if triggered:
            return Decision(
                VERDICT_REJECT,
                surface,
                f"observed brand {store['brand']!r} conflicts with bound brand",
            )

    if surface in RECOVER_WITH:
        return Decision(VERDICT_RECOVER, surface, f"{surface}: recover in-page, no BACK", RECOVER_WITH[surface])

    if surface == "unknown":
        return Decision(VERDICT_SCREENSHOT, surface, "unclassified surface: screenshot fallback")

    return Decision(VERDICT_PROCEED, surface, "ok")
