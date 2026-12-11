"""P3 candidates: the only legal action space of a policy (oas.md 3.3).

``candidates_for`` turns one frame into a ``CandidateSet``. A policy proposes a candidate id; it
never proposes coordinates the harness has not generated (a proposed point is snapped to the
nearest candidate, see validator.py). Everything here is read from the frame and the profile.

Rules of generation:

- Guard first. Only a PROCEED frame yields the full set; a RECOVER frame yields the one recovery
  act that ``pick`` chooses; every other verdict yields an empty set with ``blocked`` set.
- A spec sheet and the cart drawer are modal: only their own objects are offered.
- ``commit`` controls (checkout) are never offered. Their roles are listed in ``withheld`` so the
  journal can show that they were seen.
- Scrolling is offered when the screen has any object, in both directions. The cap on repeated
  scrolls is a Validator budget rule, not a generation rule.
- ``serves`` is a hint, not a gate: the unsatisfied item obligations a row or cart line could
  advance (row/line readback is not a mismatch). ``text_options`` bound what a typing act may
  type: the brand and the drink words of the obligations.

Stdlib only. No App literals.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from typing import Any

from mano_android_use.og.guard import VERDICT_PROCEED, VERDICT_RECOVER, guard
from mano_android_use.og.ledger import Ledger
from mano_android_use.og.oas import (
    KIND_CART_LINE,
    KIND_CONTROL,
    KIND_ITEM_ROW,
    KIND_OPTION_GROUP,
    KIND_SEARCH_BOX,
    KIND_SPEC_SHEET,
    KIND_STORE_CARD,
    ROLE_OPEN_SET,
    ROLE_OPEN_SPEC,
    ROLE_PLUS,
    ObjNode,
    project_screen,
)
from mano_android_use.og.obligation import KIND_ITEM, Obligation, obligations_of
from mano_android_use.og.pick import pick, screen_size
from mano_android_use.og.profile import Profile
from mano_android_use.og.project import project_xml
from mano_android_use.og.readback import MATCH, MISMATCH, is_combo, judge, row_readback

EFFECT_OBSERVE = "observe"
EFFECT_NAV = "nav"
EFFECT_ADD = "L0.add"
EFFECT_REMOVE = "L0.remove"
EFFECT_COMMIT = "commit"

ACTION_TAP = "tap"
ACTION_TYPE = "type"
ACTION_SWIPE = "swipe"

ROLE_OPTION_SELECT = "option.select"
ROLE_ITEM_OPEN = "item.open"
ROLE_ITEM_OPEN_SPEC = "item.open_spec"
ROLE_ITEM_OPEN_SET = "item.open_set"
ROLE_ITEM_PLUS = "item.plus"
ROLE_CART_PLUS = "cart.plus"
ROLE_TEXT_TYPE = "text.type"
ROLE_SCROLL_DOWN = "list.scroll_down"
ROLE_SCROLL_UP = "list.scroll_up"
SCROLL_ROLES = frozenset({ROLE_SCROLL_DOWN, ROLE_SCROLL_UP})
RECOVER_PREFIX = "recover."

# Frames of another app: nothing on them is ours to act on.
NO_CANDIDATE_SURFACES = frozenset({"non_target_app"})

SWIPE_X_FRAC = 0.5
SWIPE_NEAR_FRAC = 0.7
SWIPE_FAR_FRAC = 0.3

_ROW_BUTTON_ROLES = {
    ROLE_OPEN_SPEC: ROLE_ITEM_OPEN_SPEC,
    ROLE_OPEN_SET: ROLE_ITEM_OPEN_SET,
    ROLE_PLUS: ROLE_ITEM_PLUS,
}


@dataclass(frozen=True)
class Candidate:
    id: str
    role: str
    effect: str
    action: str
    xy: tuple[int, int] | None
    label: str = ""  # what the screen calls it; for journals and prompts, never for matching
    group: str = ""  # option.select: the option group's label
    swipe: tuple[int, int, int, int] | None = None
    text_options: tuple[str, ...] = ()
    serves: tuple[str, ...] = ()
    target_brand: str | None = None  # store.enter: the brand on the card
    info: tuple[tuple[str, Any], ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id, "role": self.role, "effect": self.effect, "action": self.action,
            "xy": list(self.xy) if self.xy else None, "label": self.label, "group": self.group,
            "swipe": list(self.swipe) if self.swipe else None,
            "text_options": list(self.text_options), "serves": list(self.serves),
            "target_brand": self.target_brand, "info": dict(self.info),
        }


@dataclass(frozen=True)
class CandidateSet:
    surface: str
    verdict: str  # Guard's verdict for the frame
    candidates: tuple[Candidate, ...]
    blocked: str | None = None  # why the set is empty, when it is
    withheld: tuple[str, ...] = ()  # roles seen but never offered (commit)
    size: tuple[int, int] = (0, 0)  # screen width and height
    withheld_xy: tuple[tuple[int, int], ...] = ()  # where the withheld controls are; for the Validator, not in to_dict

    def get(self, cid: str) -> Candidate | None:
        return next((c for c in self.candidates if c.id == cid), None)

    def to_dict(self) -> dict[str, Any]:
        return {
            "surface": self.surface, "verdict": self.verdict, "blocked": self.blocked,
            "withheld": list(self.withheld), "size": list(self.size),
            "candidates": [c.to_dict() for c in self.candidates],
        }


def _text_options(ledger: Ledger) -> tuple[str, ...]:
    """The words a typing act may use: the obligations' drink words, then the brand.

    The set is the same before and after the store lock (legality is not narrowed). Order is a hint for
    policies: once the store is locked the brand is listed last, because typing it in the store's own search
    lists the whole menu (P7a live finding); a policy decides, the Validator does not.
    """
    words: list[str] = []
    for sku in ledger.bind.skus:
        for key in ("drink_family", "variant"):
            v = sku.class_pred.get(key)
            if isinstance(v, str) and v:
                words.append(v)
    drinks = sorted(dict.fromkeys(words))
    brand = ledger.bind.brand.value
    if ledger.bind.locked is not None:
        return tuple(drinks + [w for w in [brand] if w not in drinks])
    return tuple(sorted(dict.fromkeys(drinks + [brand])))


def _items(ledger: Ledger, unsatisfied: Collection[str] | None) -> list[Obligation]:
    items = [c for c in obligations_of(ledger).children if c.kind == KIND_ITEM]
    return [c for c in items if unsatisfied is None or c.id in unsatisfied]


def _row_serves(row: ObjNode, items: list[Obligation], ledger: Ledger) -> tuple[str, ...]:
    """Items a row could be: no key contradicts the class and at least one key supports it."""
    out: list[str] = []
    for c in items:
        rb = row_readback(row, ledger.bind.sku(c.slot or ""))
        if rb.verdict != MISMATCH and any(k.verdict == MATCH for k in rb.checks):
            out.append(c.id)
    return tuple(out)


def _line_serves(line: ObjNode, items: list[Obligation], ledger: Ledger, profile: Profile) -> tuple[str, ...]:
    if is_combo(line.label, line.attrs.get("spec"), profile):
        return ()  # a set's attributes are not those of one drink (oas.md F7)
    return tuple(
        c.id for c in items
        if judge(ledger.bind.sku(c.slot or "").class_pred, line.attrs)[0] == MATCH
    )


def _swipes(width: int, height: int) -> list[tuple[str, tuple[int, int, int, int]]]:
    x = int(width * SWIPE_X_FRAC)
    near, far = int(height * SWIPE_NEAR_FRAC), int(height * SWIPE_FAR_FRAC)
    return [(ROLE_SCROLL_DOWN, (x, near, x, far)), (ROLE_SCROLL_UP, (x, far, x, near))]


def _raw(
    role: str, effect: str, action: str, xy: tuple[int, int] | None, **kw: Any
) -> dict[str, Any]:
    return {"role": role, "effect": effect, "action": action, "xy": xy, **kw}


def _from_tree(
    tree: ObjNode, ledger: Ledger, profile: Profile, items: list[Obligation], options: tuple[str, ...]
) -> tuple[list[dict[str, Any]], list[str], list[tuple[int, int]]]:
    raws: list[dict[str, Any]] = []
    withheld: list[str] = []
    withheld_xy: list[tuple[int, int]] = []

    def control(n: ObjNode) -> None:
        role, effect = n.attrs["role"], n.attrs["effect"]
        if effect == EFFECT_COMMIT:
            withheld.append(role)
            withheld_xy.append((n.cx, n.cy))
            return
        raws.append(_raw(role, effect, ACTION_TAP, (n.cx, n.cy), label=n.label))

    for n in tree.children:
        if n.kind == KIND_SPEC_SHEET:
            for g in n.children:
                if g.kind != KIND_OPTION_GROUP:
                    continue
                for o in g.children:
                    if not o.state.get("selected"):
                        raws.append(_raw(ROLE_OPTION_SELECT, EFFECT_NAV, ACTION_TAP, (o.cx, o.cy), label=o.label, group=g.label))
        elif n.kind == KIND_CONTROL:
            control(n)
        elif n.kind == KIND_SEARCH_BOX:
            if n.state.get("editable"):
                raws.append(_raw(ROLE_TEXT_TYPE, EFFECT_NAV, ACTION_TYPE, (n.cx, n.cy), label=n.label, text_options=options))
        elif n.kind == KIND_STORE_CARD:
            raws.append(_raw(n.attrs["role"], EFFECT_NAV, ACTION_TAP, (n.cx, n.cy), label=n.label, target_brand=n.attrs["brand"]))
        elif n.kind == KIND_ITEM_ROW:
            serves = _row_serves(n, items, ledger)
            info = (("price", n.attrs.get("price")), ("combo", bool(n.attrs.get("combo"))), ("qty", n.state.get("qty")))
            if n.cx and n.cy:  # the card itself opens the item's page
                raws.append(_raw(ROLE_ITEM_OPEN, EFFECT_NAV, ACTION_TAP, (n.cx, n.cy), label=n.label, info=info,
                                 serves=() if n.attrs.get("combo") else serves))
            for b in n.children:
                role = _ROW_BUTTON_ROLES[b.attrs["role"]]
                effect = EFFECT_ADD if role == ROLE_ITEM_PLUS else EFFECT_NAV
                raws.append(_raw(
                    role, effect, ACTION_TAP, (b.cx, b.cy), label=n.label, info=info,
                    serves=serves if role != ROLE_ITEM_OPEN_SET else (),
                ))
        elif n.kind == KIND_CART_LINE:
            for b in n.children:
                raws.append(_raw(
                    ROLE_CART_PLUS, EFFECT_ADD, ACTION_TAP, (b.cx, b.cy), label=n.label,
                    serves=_line_serves(n, items, ledger, profile),
                    info=(("qty", n.state.get("qty")), ("spec", n.attrs.get("spec"))),
                ))
    return raws, withheld, withheld_xy


def candidates_for(
    xml_text: str,
    profile: Profile,
    ledger: Ledger,
    *,
    density: float,
    unsatisfied: Collection[str] | None = None,
) -> CandidateSet:
    """Candidates of one frame. ``unsatisfied`` lists the item obligations still open (None: all)."""
    obs = project_xml(xml_text, profile, density=density)
    dec = guard(obs, ledger, reobserve_done=True)
    size = screen_size(xml_text)
    if dec.verdict == VERDICT_RECOVER:
        act = pick(xml_text, dec, profile)
        if act.kind != "tap":
            return CandidateSet(obs.surface, dec.verdict, (), blocked=act.reason, size=size)
        c = Candidate(
            "c01", RECOVER_PREFIX + (act.affordance or "unknown"), EFFECT_NAV, ACTION_TAP,
            (act.x or 0, act.y or 0), label=act.reason,
        )
        return CandidateSet(obs.surface, dec.verdict, (c,), size=size)
    if dec.verdict != VERDICT_PROCEED:
        return CandidateSet(obs.surface, dec.verdict, (), blocked=dec.reason, size=size)
    if obs.surface in NO_CANDIDATE_SURFACES:
        return CandidateSet(obs.surface, dec.verdict, (), blocked="not the target app", size=size)

    tree = project_screen(xml_text, profile, density=density, obs=obs)
    raws, withheld, withheld_xy = _from_tree(tree, ledger, profile, _items(ledger, unsatisfied), _text_options(ledger))
    raws.sort(key=lambda r: ((r["xy"][1], r["xy"][0]) if r["xy"] else (0, 0), r["role"]))
    if tree.children and size[0] and size[1]:
        for role, swipe in _swipes(*size):
            raws.append(_raw(role, EFFECT_NAV, ACTION_SWIPE, (swipe[0], swipe[1]), swipe=swipe))
    cands = tuple(Candidate(id=f"c{i:02d}", **raw) for i, raw in enumerate(raws, start=1))
    return CandidateSet(
        obs.surface, dec.verdict, cands, withheld=tuple(sorted(withheld)), size=size, withheld_xy=tuple(sorted(withheld_xy))
    )
