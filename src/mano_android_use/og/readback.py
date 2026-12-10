"""P2 readbacks: what the screen says about one SKU class (oas.md 3.6).

Three readbacks, one judging rule. Each compares a SkuBind class_pred with attributes that a
screen exposes, key by key, with three outcomes per key and per readback:

- match:    every key is present and equal.
- mismatch: at least one key is present and different.
- unknown:  no key differs, but at least one key could not be read. Unknown is never a pass.

Where each readback sits in the flow:

- ``row_readback``    a menu row, before opening it (name-derived attributes).
- ``option_readback`` the spec sheet, before confirming the add. Pre-commit evidence only: it can
                      refuse a wrong add, it never proves completion.
- ``line_readback``   cart lines. This is the completion evidence; Ledger and obligations use it.

``ice`` means "cold drink" (oas.md D1): a "no ice" option on a cold drink is still cold.
Temperature words come from the profile and a hot word wins over a cold word.

Stdlib only. No App literals: vocabulary lives in the profile.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from mano_android_use.og.ledger import SkuBind
from mano_android_use.og.oas import KIND_OPTION_GROUP, ObjNode, norm_label
from mano_android_use.og.profile import Profile

MATCH = "match"
MISMATCH = "mismatch"
UNKNOWN = "unknown"

REQUIRED_VOCAB = ("temp_cold", "temp_hot", "combo_marks", "combo_spec_marks")
REQUIRED_TOKENS = ("spec_temperature_headers",)


def check_readback_profile(profile: Profile) -> None:
    missing_v = [k for k in REQUIRED_VOCAB if k not in profile.attribute_vocab]
    missing_t = [k for k in REQUIRED_TOKENS if k not in profile.tokens]
    if missing_v or missing_t:
        raise ValueError(
            f"profile {profile.id!r} lacks entries needed by readbacks: "
            f"attribute_vocab={missing_v} tokens={missing_t}"
        )


# ---------------------------------------------------------------------------
# vocabulary rules
# ---------------------------------------------------------------------------


def temperature_of(label: str, profile: Profile) -> bool | None:
    """True for a cold label, False for a hot one, None when the label says neither.

    A hot word wins: a warm label that also contains a cold character is still not cold.
    """
    check_readback_profile(profile)
    text = norm_label(label)
    if any(w in text for w in profile.attribute_vocab["temp_hot"]):
        return False
    if any(w in text for w in profile.attribute_vocab["temp_cold"]):
        return True
    return None


def is_combo(name: str | None, spec: str | None, profile: Profile) -> bool:
    """A bundle or set. Its attributes are not those of one drink (oas.md F7), so it never binds."""
    check_readback_profile(profile)
    name = name or ""
    spec = spec or ""
    return any(m in name for m in profile.attribute_vocab["combo_marks"]) or any(
        m in spec for m in profile.attribute_vocab["combo_spec_marks"]
    )


# ---------------------------------------------------------------------------
# the judging rule
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class KeyCheck:
    key: str
    want: Any
    got: Any  # None means the screen did not say
    verdict: str


def judge(class_pred: Mapping[str, Any], attrs: Mapping[str, Any]) -> tuple[str, tuple[KeyCheck, ...]]:
    """Compare ``class_pred`` with ``attrs``. A key that reads None is unknown, never equal."""
    checks: list[KeyCheck] = []
    for key, want in class_pred.items():
        got = attrs.get(key)
        if got is None:
            verdict = UNKNOWN
        elif got == want:
            verdict = MATCH
        else:
            verdict = MISMATCH
        checks.append(KeyCheck(key, want, got, verdict))
    kinds = {c.verdict for c in checks}
    if MISMATCH in kinds:
        overall = MISMATCH
    elif UNKNOWN in kinds:
        overall = UNKNOWN
    else:
        overall = MATCH
    return overall, tuple(checks)


# ---------------------------------------------------------------------------
# row readback (before opening)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class RowReadback:
    verdict: str
    checks: tuple[KeyCheck, ...]
    excluded: str | None = None  # "combo" when the row is a set


def row_readback(row: ObjNode, sku: SkuBind) -> RowReadback:
    """Judge a menu row (project_item_rows). A combo row never matches."""
    if row.attrs.get("combo"):
        return RowReadback(MISMATCH, (), excluded="combo")
    verdict, checks = judge(sku.class_pred, row.attrs)
    return RowReadback(verdict, checks)


# ---------------------------------------------------------------------------
# option readback (before confirming the add)
# ---------------------------------------------------------------------------


def sheet_ice(sheet: ObjNode, profile: Profile) -> bool | None:
    """Cold/hot from the selected options of the temperature groups; None if absent or mixed."""
    check_readback_profile(profile)
    heads = set(profile.tokens["spec_temperature_headers"])
    seen: set[bool] = set()
    for group in sheet.children:
        if group.kind != KIND_OPTION_GROUP or group.label not in heads:
            continue
        for opt in group.children:
            if opt.state.get("selected"):
                t = temperature_of(opt.label, profile)
                if t is not None:
                    seen.add(t)
    return next(iter(seen)) if len(seen) == 1 else None


# Attributes a spec sheet can state. Anything else is left to the row and the cart readbacks.
SHEET_READABLE: dict[str, Callable[[ObjNode, Profile], Any]] = {"ice": sheet_ice}


@dataclass(frozen=True)
class OptionReadback:
    verdict: str
    checks: tuple[KeyCheck, ...]
    unchecked: tuple[str, ...]  # class_pred keys the sheet cannot state


def option_readback(sheet: ObjNode, sku: SkuBind, profile: Profile) -> OptionReadback:
    readable = {k: v for k, v in sku.class_pred.items() if k in SHEET_READABLE}
    unchecked = tuple(k for k in sku.class_pred if k not in SHEET_READABLE)
    if not readable:
        return OptionReadback(UNKNOWN, (), unchecked)
    got = {k: SHEET_READABLE[k](sheet, profile) for k in readable}
    verdict, checks = judge(readable, got)
    return OptionReadback(verdict, checks, unchecked)


# ---------------------------------------------------------------------------
# line readback (completion evidence)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class LineRef:
    """Row identity, the same as ingest uses: whitespace-free name plus the spec line."""

    name: str
    spec: str
    qty: int

    @property
    def key(self) -> tuple[str, str]:
        return (self.name, self.spec)


@dataclass(frozen=True)
class NearMiss:
    """A line that agrees with the class on every key but one."""

    line: LineRef
    key: str
    want: Any
    got: Any


@dataclass(frozen=True)
class LineReadback:
    units: int
    matched: tuple[LineRef, ...]
    near: tuple[NearMiss, ...]
    unreadable: tuple[LineRef, ...]  # no key differs but one could not be read
    excluded: tuple[LineRef, ...]  # combo lines


def _line_ref(line: Mapping[str, Any]) -> LineRef:
    return LineRef(
        re.sub(r"\s+", "", line.get("name") or ""),
        line.get("spec") or "",
        int(line.get("qty") or 0),
    )


def line_readback(lines: Iterable[Mapping[str, Any]], sku: SkuBind, profile: Profile) -> LineReadback:
    """Read the cart lines against one class. Lines with no unit are not in the cart and are skipped."""
    units = 0
    matched: list[LineRef] = []
    near: list[NearMiss] = []
    unreadable: list[LineRef] = []
    excluded: list[LineRef] = []
    for line in lines:
        ref = _line_ref(line)
        if not ref.name or ref.qty < 1:
            continue
        if is_combo(ref.name, ref.spec, profile):
            excluded.append(ref)
            continue
        verdict, checks = judge(sku.class_pred, line.get("attrs") or {})
        if verdict == MATCH:
            units += ref.qty
            matched.append(ref)
            continue
        bad = [c for c in checks if c.verdict == MISMATCH]
        if verdict == MISMATCH and len(bad) == 1 and len(checks) - 1 == sum(c.verdict == MATCH for c in checks):
            near.append(NearMiss(ref, bad[0].key, bad[0].want, bad[0].got))
        elif verdict == UNKNOWN:
            unreadable.append(ref)
    return LineReadback(units, tuple(matched), tuple(near), tuple(unreadable), tuple(excluded))
