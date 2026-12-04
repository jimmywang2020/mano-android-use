"""og Pick (M2): choose a concrete recovery act for a Guard RECOVER decision.

Stdlib only. Pick reads the raw XML (for node coordinates) and returns one Action.
App data (package, retry/back labels, counter text) comes from the Profile.

Rules:
- Pick never emits system BACK / HOME. Recovery uses visible in-page controls only.
- error:        tap the in-page retry control (profile roles.retry); else the in-page
                back control (profile roles.back); else give_up.
- image_viewer: tap the unlabeled clickable icon that sits on the page-counter row,
                left of the counter. Geometry is relative to the screen (no fixed pixels).
                Without a counter anchor, fall back to the top-left band (15% H, 25% W).
                Ambiguous (0 or >1 candidates) -> give_up.
- No repeated swipes. One tap per decision; the next cycle re-senses.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from mano_android_use.og.guard import Decision, VERDICT_RECOVER
from mano_android_use.og.profile import Profile
from mano_android_use.og.project import _parse_nodes

COUNTER_ROW_TOL_FRAC = 0.04  # |cy - counter.cy| <= 4% of screen height
BAND_MAX_Y_FRAC = 0.15  # fallback: top 15% of screen height
BAND_MAX_X_FRAC = 0.25  # fallback: left 25% of screen width

_BOUNDS = re.compile(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]")


def screen_size(xml_text: str) -> tuple[int, int]:
    """Screen size inferred from the largest node bounds (no hardcoded resolution)."""
    w = h = 0
    for m in _BOUNDS.finditer(xml_text):
        w = max(w, int(m.group(3)))
        h = max(h, int(m.group(4)))
    return w, h


def viewer_icon(xml_text: str, nodes: list, profile: Profile) -> tuple[int, int] | None:
    """Return the unique viewer back-icon center, or None if not unambiguous."""
    w, h = screen_size(xml_text)
    if w == 0 or h == 0:
        return None
    icons = [n for n in nodes if n.clickable and n.cls == "ImageView" and not n.text and not n.desc]
    counter_words = profile.tokens["image_counter"]
    counter = next((n for n in nodes if n.text in counter_words), None)
    if counter is not None:
        row = [
            n for n in icons
            if abs(n.cy - counter.cy) <= COUNTER_ROW_TOL_FRAC * h and n.cx < counter.cx
        ]
    else:
        row = [
            n for n in icons
            if n.cy <= BAND_MAX_Y_FRAC * h and n.cx <= BAND_MAX_X_FRAC * w
        ]
    if len(row) != 1:
        return None
    return row[0].cx, row[0].cy


@dataclass(frozen=True)
class Action:
    kind: str  # "tap" | "give_up" | "none"
    x: int | None = None
    y: int | None = None
    affordance: str | None = None
    reason: str = ""


def pick_increment(line: dict, profile: Profile) -> Action:
    """Tap "+1" on one cart row (taskspec 10.2 item 6). The row must carry a clickable increment control.

    Only the cart drawer's own stepper is used; it never adds a row (rows with qty 0 are not here).
    """
    plus = line.get("plus")
    if not plus:
        return Action("give_up", reason="cart row has no clickable increment control")
    label = profile.roles.get("stepper_plus", ("",))[0]
    return Action("tap", plus["cx"], plus["cy"], "increment_plus", f"tap {label} on matching cart row")


def pick(xml_text: str, decision: Decision, profile: Profile) -> Action:
    if decision.verdict != VERDICT_RECOVER:
        return Action("none", reason="no recovery needed")

    nodes = [n for n in _parse_nodes(xml_text) if n.package in (profile.package, "")]
    retry_labels = profile.roles["retry"]
    back_labels = profile.roles["back"]

    if decision.recover_with == "retry_control":
        retry = next(
            (n for n in nodes if n.clickable and any(t in n.text for t in retry_labels)),
            None,
        )
        if retry is not None:
            return Action("tap", retry.cx, retry.cy, "retry_control", f"tap {retry_labels[0]}")
        back = next((n for n in nodes if n.clickable and n.desc in back_labels), None)
        if back is not None:
            return Action(
                "tap", back.cx, back.cy, "top_back_desc",
                f"tap in-page {back.desc} (not system BACK)",
            )
        return Action("give_up", reason="error page: no retry or in-page back control")

    if decision.recover_with == "top_left_icon":
        xy = viewer_icon(xml_text, nodes, profile)
        if xy is not None:
            return Action("tap", xy[0], xy[1], "top_left_icon", "tap viewer back icon (not system BACK)")
        return Action("give_up", reason="image viewer: back icon not unique or not found")

    return Action("give_up", reason=f"unknown recovery affordance {decision.recover_with!r}")
