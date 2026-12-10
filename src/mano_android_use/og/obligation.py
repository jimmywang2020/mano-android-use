"""P2 obligation tree and assessment (oas.md 3.2).

``Obligation`` is the static question: what must hold. It is derived from the Ledger target and
has no status field. ``assess`` is the only way to get a status: a pure function of the Ledger
and the evidence of one frame. A policy therefore cannot set a status, it can only change the
screen (and so the evidence).

Tree shape in v0: one ``collection`` root over leaves (``store``, ``item``, ``distinct``). ``children``
is a tuple so a deeper tree needs no new type (oas.md U3).

Status per leaf:
- satisfied:   the evidence meets the pattern.
- unsatisfied: not yet, nothing contradicts it. ``deviation`` says what is short.
- conflict:    the evidence contradicts the pattern: a cart line that matches on every key but one,
               more units than asked, or another brand. A policy has to repair this, not add more.

Evidence is the same ``facts`` that ``Ledger.evaluate`` takes (cycle.frame_facts). A cart that is
not verified and attributable (``verified`` false) is no evidence: ``cart_lines`` is then None and
only witnesses already bound in the Ledger count.

Counting differs from ``Ledger.evaluate`` in two deliberate ways, both stricter and both for P4 to
adopt: combo lines never count (oas.md F7), and more units than asked is a conflict. "More"
means units that no other item's class can claim, so overlapping classes do not raise false conflicts.

Stdlib only. No App literals.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from mano_android_use.og.ledger import _REF_SKU, Ledger
from mano_android_use.og.oas import ObjNode
from mano_android_use.og.profile import Profile
from mano_android_use.og.readback import LineReadback, LineRef, line_readback

STATUS_SATISFIED = "satisfied"
STATUS_UNSATISFIED = "unsatisfied"
STATUS_CONFLICT = "conflict"

KIND_COLLECTION = "collection"
KIND_STORE = "store"
KIND_ITEM = "item"
KIND_DISTINCT = "distinct"

SOURCE_CART = "cart"
SOURCE_WITNESS = "witness"
SOURCE_OBSERVED = "observed"
SOURCE_LOCK = "lock"
SOURCE_NONE = "none"


@dataclass(frozen=True)
class Obligation:
    id: str
    kind: str
    hard: bool = True
    slot: str | None = None  # item: the Ledger sku slot
    pattern: tuple[tuple[str, Any], ...] = ()  # item: the class_pred, as pairs
    n: int = 0  # item: units required
    refs: tuple[str, ...] = ()  # distinct: the item ids that must be told apart
    children: tuple["Obligation", ...] = ()

    def walk(self) -> Iterator["Obligation"]:
        yield self
        for c in self.children:
            yield from c.walk()


def obligations_of(ledger: Ledger) -> Obligation:
    """The obligation tree of a Ledger target. Raises on a predicate kind with no obligation form."""
    leaves: list[Obligation] = []
    for p in ledger.target.predicates:
        if p.kind == "brand_match":
            leaves.append(Obligation(p.id, KIND_STORE, p.hard))
        elif p.kind in ("class_exists", "class_count"):
            slot = _REF_SKU.match(p.ref or "").group(1)  # validated by Target.validate
            sku = ledger.bind.sku(slot)
            leaves.append(
                Obligation(
                    p.id, KIND_ITEM, p.hard, slot=slot,
                    pattern=tuple(sku.class_pred.items()), n=p.n or 1,
                )
            )
        elif p.kind == "distinct_witnesses":
            leaves.append(Obligation(p.id, KIND_DISTINCT, p.hard, refs=tuple(p.refs or ())))
        else:
            raise ValueError(f"predicate {p.id}: kind {p.kind!r} has no obligation form in v0")
    return Obligation("collection", KIND_COLLECTION, True, children=tuple(leaves))


# ---------------------------------------------------------------------------
# evidence and assessment
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Evidence:
    brand: str | None  # the brand the frame supports (observed, else the locked one)
    cart_lines: tuple[Mapping[str, Any], ...] | None  # None: no verified, attributable cart here


def evidence_from_facts(facts: Mapping[str, Any]) -> Evidence:
    lines = tuple(facts.get("cart_lines") or ()) if facts.get("verified") else None
    return Evidence(facts.get("store_brand"), lines)


@dataclass(frozen=True)
class Assessment:
    id: str
    kind: str
    status: str
    deviation: tuple[str, ...] = ()
    source: str = SOURCE_NONE
    have: int = 0  # item: units counted
    need: int = 0  # item: units required
    rows: tuple[LineRef, ...] = ()  # item: cart lines that count
    sku_ids: tuple[str, ...] = ()  # item: witness id when the status rests on a witness
    children: tuple["Assessment", ...] = ()

    def walk(self) -> Iterator["Assessment"]:
        yield self
        for c in self.children:
            yield from c.walk()

    def leaf(self, oid: str) -> "Assessment":
        return next(a for a in self.walk() if a.id == oid)


def _assess_store(ob: Obligation, ledger: Ledger, ev: Evidence) -> Assessment:
    if ev.brand is None:
        return Assessment(ob.id, ob.kind, STATUS_UNSATISFIED, ("brand_unobserved",))
    if ledger.bind.brand.matches(ev.brand):
        locked = ledger.bind.locked is not None
        return Assessment(ob.id, ob.kind, STATUS_SATISFIED, source=SOURCE_LOCK if locked else SOURCE_OBSERVED)
    return Assessment(ob.id, ob.kind, STATUS_CONFLICT, (f"brand_mismatch:{ev.brand}",), SOURCE_OBSERVED)


def _near_text(rb: LineReadback, claimed: set[tuple[str, str]]) -> tuple[tuple[str, ...], bool]:
    near = [m for m in rb.near if m.line.key not in claimed]
    return tuple(f"near:{m.key} want={m.want} got={m.got} row={m.line.name}" for m in near), bool(near)


def _assess_item(
    ob: Obligation, ledger: Ledger, ev: Evidence, rb: LineReadback | None, claimed: set[tuple[str, str]]
) -> Assessment:
    if rb is None:  # no verified cart in this frame: only a bound witness is evidence
        w = ledger.witnesses.get(ob.id)
        if w is not None and ob.n == 1:
            return Assessment(
                ob.id, ob.kind, STATUS_SATISFIED, source=SOURCE_WITNESS, have=1, need=ob.n, sku_ids=(w.sku_id,)
            )
        return Assessment(ob.id, ob.kind, STATUS_UNSATISFIED, ("cart_not_verified",), SOURCE_NONE, need=ob.n)
    have = rb.units
    near_text, has_near = _near_text(rb, claimed)
    common = {"source": SOURCE_CART, "have": have, "need": ob.n, "rows": rb.matched}
    # Classes may overlap (one row can serve two items), so only units no other item can claim
    # prove a surplus. Without overlap this is the plain count.
    own = sum(r.qty for r in rb.matched if r.key not in claimed)
    if own > ob.n:
        return Assessment(ob.id, ob.kind, STATUS_CONFLICT, (f"over:{have}/{ob.n}", *near_text), **common)
    if have >= ob.n:
        return Assessment(ob.id, ob.kind, STATUS_SATISFIED, near_text, **common)
    dev = (f"units:{have}/{ob.n}",)
    if has_near:
        return Assessment(ob.id, ob.kind, STATUS_CONFLICT, (*dev, *near_text), **common)
    unread = tuple(f"unreadable:{r.name}" for r in rb.unreadable)
    return Assessment(ob.id, ob.kind, STATUS_UNSATISFIED, (*dev, *unread), **common)


def _distinct_assignment(options: Sequence[Sequence[Any]]) -> bool:
    """Can each slot take its own item? Backtracking; slots are few."""

    def go(i: int, used: frozenset[Any]) -> bool:
        if i == len(options):
            return True
        return any(go(i + 1, used | {o}) for o in options[i] if o not in used)

    return go(0, frozenset())


def _assess_distinct(ob: Obligation, items: Mapping[str, Assessment]) -> Assessment:
    parts = [items.get(r) for r in ob.refs]
    if any(p is None for p in parts):
        return Assessment(ob.id, ob.kind, STATUS_UNSATISFIED, ("distinct:unknown_ref",))
    if any(p.status != STATUS_SATISFIED for p in parts):  # type: ignore[union-attr]
        return Assessment(ob.id, ob.kind, STATUS_UNSATISFIED, ("distinct:items_not_satisfied",))
    if all(p.source == SOURCE_CART for p in parts):  # type: ignore[union-attr]
        ok = _distinct_assignment([[r.key for r in p.rows] for p in parts])  # type: ignore[union-attr]
        source = SOURCE_CART
    else:
        ids = [p.sku_ids for p in parts]  # type: ignore[union-attr]
        ok = all(ids) and len({i for group in ids for i in group}) == len(ids)
        source = SOURCE_WITNESS
    if ok:
        return Assessment(ob.id, ob.kind, STATUS_SATISFIED, source=source)
    return Assessment(ob.id, ob.kind, STATUS_UNSATISFIED, ("distinct:row_shared",), source)


def _roll_up(statuses: Sequence[str]) -> str:
    if STATUS_CONFLICT in statuses:
        return STATUS_CONFLICT
    if all(s == STATUS_SATISFIED for s in statuses):
        return STATUS_SATISFIED
    return STATUS_UNSATISFIED


def assess(root: Obligation, ledger: Ledger, ev: Evidence, profile: Profile) -> Assessment:
    """Assess every leaf under ``root`` against one frame's evidence. Pure: nothing is stored."""
    items = [c for c in root.children if c.kind == KIND_ITEM]
    readbacks: dict[str, LineReadback | None] = {
        c.id: (
            line_readback(ev.cart_lines, ledger.bind.sku(c.slot or ""), profile)
            if ev.cart_lines is not None
            else None
        )
        for c in items
    }
    # A line that fully matches another item's class is that item's, not a near miss here.
    done: dict[str, Assessment] = {}
    for c in items:
        claimed = {
            r.key for oid, rb in readbacks.items() if oid != c.id and rb is not None for r in rb.matched
        }
        done[c.id] = _assess_item(c, ledger, ev, readbacks[c.id], claimed)
    out: list[Assessment] = []
    for c in root.children:
        if c.kind == KIND_STORE:
            out.append(_assess_store(c, ledger, ev))
        elif c.kind == KIND_ITEM:
            out.append(done[c.id])
        elif c.kind == KIND_DISTINCT:
            out.append(_assess_distinct(c, done))
        else:
            raise ValueError(f"obligation {c.id}: kind {c.kind!r} cannot be a leaf in v0")
    hard = [a for a, c in zip(out, root.children) if c.hard]
    status = _roll_up([a.status for a in hard])
    return Assessment(root.id, root.kind, status, children=tuple(out))


# ---------------------------------------------------------------------------
# progress
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Progress:
    leaves: int
    satisfied: int
    units_have: int  # capped per item at what it needs
    units_need: int
    conflicts: int

    @property
    def complete(self) -> bool:
        return self.leaves > 0 and self.satisfied == self.leaves and self.conflicts == 0


def progress_of(a: Assessment) -> Progress:
    leaves = [x for x in a.walk() if x is not a]
    items = [x for x in leaves if x.kind == KIND_ITEM]
    return Progress(
        leaves=len(leaves),
        satisfied=sum(x.status == STATUS_SATISFIED for x in leaves),
        units_have=sum(min(x.have, x.need) for x in items),
        units_need=sum(x.need for x in items),
        conflicts=sum(x.status == STATUS_CONFLICT for x in leaves),
    )


def screen_fingerprint(node: ObjNode) -> str:
    """A hash of what is on the screen (kinds, labels, attrs, state), not where it is drawn."""

    def plain(n: ObjNode) -> Any:
        return [n.kind, n.label, n.attrs, n.state, [plain(c) for c in n.children]]

    blob = json.dumps(plain(node), sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha1(blob.encode("utf8")).hexdigest()


class ProgressTracker:
    """Counts consecutive frames with the same progress and the same screen."""

    def __init__(self) -> None:
        self._last: tuple[Progress, str] | None = None
        self.stalled = 0

    def observe(self, progress: Progress, fingerprint: str) -> int:
        key = (progress, fingerprint)
        self.stalled = self.stalled + 1 if key == self._last else 0
        self._last = key
        return self.stalled
