"""P2 invariants (oas.md 3.2): what must stay true while a policy acts.

Each invariant is a named pure function, like ``ledger.FORBID_EXPRS``: no eval, no state. It
returns a short reason when the proposed act would break it, else None. P3's Validator calls
``check_invariants`` for every candidate; the budget and the effect-class guard are Validator
rules and are not repeated here.

An invariant fires only on what is known. An unknown reading never violates (oas.md D2): the cart
readback after the add is the backstop, and a refused add is only justified by a stated mismatch.

Stdlib only. Role names are the profile's control roles (profile ``controls`` keys).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from mano_android_use.og.ledger import Ledger
from mano_android_use.og.oas import ROLE_STORE_ENTER
from mano_android_use.og.readback import MISMATCH, OptionReadback

EFFECT_ADD = "L0.add"
EFFECT_REMOVE = "L0.remove"
ROLE_CONFIRM_ADD = "cart.confirm_add"
ROLE_SHEET_PLUS = "sheet.plus"
ROLE_ITEM_PLUS = "item.plus"
ROLE_CART_PLUS = "cart.plus"
SHEET_ADD_ROLES = frozenset({ROLE_CONFIRM_ADD, ROLE_SHEET_PLUS})
# Every role that puts one more unit in the cart. Each must serve an obligation that is not done yet.
ADD_ROLES = SHEET_ADD_ROLES | {ROLE_ITEM_PLUS, ROLE_CART_PLUS}


@dataclass(frozen=True)
class Probe:
    """What is known about one proposed act."""

    brand: str | None = None  # brand the frame supports, if any
    effect: str | None = None  # effect class of the candidate
    role: str | None = None  # control role of the candidate
    option: OptionReadback | None = None  # readback of the open sheet against the item being added
    serves: tuple[str, ...] | None = None  # obligation ids this act can advance; None = not known
    target_brand: str | None = None  # brand of the store a store-entering act would open
    conflicts: int | None = None  # assessed leaves in conflict (surplus, wrong row, wrong brand); None = not assessed


@dataclass(frozen=True)
class Violation:
    invariant: str
    detail: str


def _brand_scope(ledger: Ledger, probe: Probe) -> str | None:
    if probe.brand is not None and not ledger.bind.brand.matches(probe.brand):
        return f"frame brand {probe.brand!r} is outside the bound brand {ledger.bind.brand.value!r}"
    return None


def _locked_before_add(ledger: Ledger, probe: Probe) -> str | None:
    if probe.effect == EFFECT_ADD and ledger.bind.locked is None:
        return "an add needs a locked store"
    return None


def _sheet_selection_agrees(ledger: Ledger, probe: Probe) -> str | None:
    if probe.role in SHEET_ADD_ROLES and probe.option is not None and probe.option.verdict == MISMATCH:
        bad = ", ".join(f"{c.key} want={c.want} got={c.got}" for c in probe.option.checks if c.verdict == MISMATCH)
        return f"the sheet selection disagrees with the obligation ({bad})"
    return None


def _add_serves_obligation(ledger: Ledger, probe: Probe) -> str | None:
    if probe.role in ADD_ROLES and probe.serves is not None and not probe.serves:
        return "an add must serve an obligation that is not satisfied yet"
    return None


def _remove_only_on_conflict(ledger: Ledger, probe: Probe) -> str | None:
    """A removal undoes work, so unlike the other invariants an unknown reading refuses it.

    The cart readback marks a surplus or a wrong row as a conflict. Without one (or without any assessment)
    there is nothing to clean up, and a removal can only take away what the request needs (P7a, F15).
    """
    if probe.effect == EFFECT_REMOVE and not probe.conflicts:
        what = "the frame was not assessed" if probe.conflicts is None else "no cart row is in conflict"
        return f"a removal needs a stated surplus or wrong row; {what}"
    return None


def _enter_in_scope(ledger: Ledger, probe: Probe) -> str | None:
    if probe.role == ROLE_STORE_ENTER and probe.target_brand is not None:
        if not ledger.bind.brand.matches(probe.target_brand):
            return f"store brand {probe.target_brand!r} is outside the bound brand {ledger.bind.brand.value!r}"
    return None


INVARIANTS: dict[str, Callable[[Ledger, Probe], str | None]] = {
    "brand_scope": _brand_scope,
    "locked_before_add": _locked_before_add,
    "sheet_selection_agrees": _sheet_selection_agrees,
    "add_serves_obligation": _add_serves_obligation,
    "remove_only_on_conflict": _remove_only_on_conflict,
    "enter_in_scope": _enter_in_scope,
}


def check_invariants(ledger: Ledger, probe: Probe) -> tuple[Violation, ...]:
    out: list[Violation] = []
    for name, fn in INVARIANTS.items():
        why = fn(ledger, probe)
        if why is not None:
            out.append(Violation(name, why))
    return tuple(out)
