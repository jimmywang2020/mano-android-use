"""og.v0 Ledger: the object-graph contract for the 2.0 runtime.

M0 scope: pure data + rules. No device, no MCP, no LLM. stdlib only.

Covers:
- bind:      source/strength rules, brand alias matching, host_inferred hints
             (soft only, never overrides a hard bind), store lock on enter.
- target:    predicates / forbid / stop, validated against bind.
- witnesses: class predicates bound to concrete instances (class must match).
- repair:    Pick-only, must declare breaks, may not break a bound witness,
             budget <= REPAIR_BUDGET.
- unbound:   debug-channel acts are counted, never silent.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Callable

SCHEMA = "og.v0"

# --- bind -------------------------------------------------------------------

SOURCES = ("nl_explicit", "user_confirmed", "host_inferred", "memory_observed")
HARD = "hard"
SOFT = "soft"
HINT = "hint"

ALLOWED_STRENGTHS: dict[str, frozenset[str]] = {
    "nl_explicit": frozenset({HARD, SOFT}),
    "user_confirmed": frozenset({HARD, SOFT}),
    "host_inferred": frozenset({SOFT}),
    "memory_observed": frozenset({HINT}),
}

CLASS_PRED_KEYS = frozenset({"drink_family", "variant", "ice"})

HINT_STATUS_ACCEPTED = "accepted"
HINT_STATUS_REJECTED = "rejected_by_hard_bind"

# --- target -----------------------------------------------------------------

PREDICATE_KINDS = frozenset({"brand_match", "class_exists", "class_count", "distinct_witnesses", "state"})
FORBID_ACTIONS = frozenset({"halt_need_human", "reject_no_bypass"})

_REF_BRAND = "bind.store.brand"
_REF_SKU = re.compile(r"^bind\.skus\[slot=(\w+)\]\.class_pred$")

REPAIR_BUDGET = 2


def _norm(text: str) -> str:
    return re.sub(r"\s+", "", text).lower()


def _check_source_strength(source: str | None, strength: str | None) -> None:
    if source not in SOURCES:
        raise ValueError(f"unknown source: {source!r}")
    if strength not in ALLOWED_STRENGTHS[source]:
        raise ValueError(f"source={source} may not carry strength={strength!r}")


# ---------------------------------------------------------------------------
# bind
# ---------------------------------------------------------------------------


@dataclass
class BrandBind:
    value: str
    source: str
    strength: str
    aliases: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        _check_source_strength(self.source, self.strength)
        self.aliases = list(dict.fromkeys([self.value, *self.aliases]))

    def matches(self, observed: str | None) -> bool:
        """Brand-level match on normalized alias keys (never the full store name)."""
        if not observed:
            return False
        keys = {_norm(a) for a in self.aliases}
        return _norm(observed) in keys

    def to_dict(self) -> dict[str, Any]:
        return {
            "value": self.value,
            "aliases": list(self.aliases),
            "source": self.source,
            "strength": self.strength,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "BrandBind":
        return cls(value=d["value"], source=d["source"], strength=d["strength"], aliases=list(d.get("aliases", [])))


@dataclass
class BranchBind:
    value: str | None = None
    source: str | None = None
    strength: str = SOFT

    def __post_init__(self) -> None:
        if self.value is None:
            if self.strength != SOFT:
                raise ValueError("unset branch must be soft")
            return
        _check_source_strength(self.source, self.strength)

    def to_dict(self) -> dict[str, Any]:
        return {"value": self.value, "source": self.source, "strength": self.strength}

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "BranchBind":
        return cls(value=d.get("value"), source=d.get("source"), strength=d.get("strength", SOFT))


@dataclass
class StoreLock:
    store_id: str
    brand: str
    branch: str
    locked_at_seq: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "store_id": self.store_id,
            "brand": self.brand,
            "branch": self.branch,
            "locked_at_seq": self.locked_at_seq,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "StoreLock":
        return cls(**d)


@dataclass
class SkuBind:
    slot: str
    class_pred: dict[str, Any]
    source: str
    strength: str

    def __post_init__(self) -> None:
        _check_source_strength(self.source, self.strength)
        if not self.class_pred:
            raise ValueError(f"sku slot {self.slot}: empty class_pred")
        unknown = set(self.class_pred) - CLASS_PRED_KEYS
        if unknown:
            raise ValueError(f"sku slot {self.slot}: unknown class_pred keys {sorted(unknown)}")

    def matches(self, attrs: dict[str, Any]) -> bool:
        """Semantic class match: only keys named in class_pred are checked."""
        return all(attrs.get(k) == v for k, v in self.class_pred.items())

    def to_dict(self) -> dict[str, Any]:
        return {
            "slot": self.slot,
            "class_pred": dict(self.class_pred),
            "source": self.source,
            "strength": self.strength,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "SkuBind":
        return cls(slot=d["slot"], class_pred=dict(d["class_pred"]), source=d["source"], strength=d["strength"])


@dataclass
class InferredHint:
    field: str
    value: str
    source: str
    strength: str
    status: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "field": self.field,
            "value": self.value,
            "source": self.source,
            "strength": self.strength,
            "status": self.status,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "InferredHint":
        return cls(**d)


@dataclass
class Bind:
    brand: BrandBind
    branch: BranchBind = field(default_factory=BranchBind)
    locked: StoreLock | None = None
    skus: list[SkuBind] = field(default_factory=list)
    inferred_hints: list[InferredHint] = field(default_factory=list)

    def sku(self, slot: str) -> SkuBind:
        for s in self.skus:
            if s.slot == slot:
                return s
        raise KeyError(f"no sku slot {slot!r} in bind")

    def add_inferred(self, field_name: str, value: str, *, source: str = "host_inferred", strength: str = SOFT) -> InferredHint:
        """Record a Host hint. Hints never change a bind; they only get a status."""
        if source != "host_inferred" or strength != SOFT:
            raise ValueError("add_inferred only accepts host_inferred + soft hints")
        _check_source_strength(source, strength)
        if field_name == "store.brand" and self.brand.strength == HARD and not self.brand.matches(value):
            status = HINT_STATUS_REJECTED
        else:
            status = HINT_STATUS_ACCEPTED
        hint = InferredHint(field=field_name, value=value, source=source, strength=strength, status=status)
        self.inferred_hints.append(hint)
        return hint

    def lock_store(self, store: StoreLock) -> None:
        """Lock the store on first successful enter. Brand must already match."""
        if not self.brand.matches(store.brand):
            raise ValueError(f"cannot lock store with brand {store.brand!r}; hard brand is {self.brand.value!r}")
        if self.locked is not None and self.locked.store_id != store.store_id:
            raise ValueError(f"store already locked to {self.locked.store_id!r}")
        self.locked = store

    def to_dict(self) -> dict[str, Any]:
        return {
            "store": {
                "brand": self.brand.to_dict(),
                "branch": self.branch.to_dict(),
                "locked": self.locked.to_dict() if self.locked else None,
            },
            "skus": [s.to_dict() for s in self.skus],
            "inferred_hints": [h.to_dict() for h in self.inferred_hints],
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Bind":
        store = d["store"]
        return cls(
            brand=BrandBind.from_dict(store["brand"]),
            branch=BranchBind.from_dict(store["branch"]),
            locked=StoreLock.from_dict(store["locked"]) if store.get("locked") else None,
            skus=[SkuBind.from_dict(s) for s in d.get("skus", [])],
            inferred_hints=[InferredHint.from_dict(h) for h in d.get("inferred_hints", [])],
        )


# ---------------------------------------------------------------------------
# target
# ---------------------------------------------------------------------------


@dataclass
class Predicate:
    id: str
    on: str
    kind: str
    hard: bool
    ref: str | None = None
    refs: list[str] | None = None
    expr: str | None = None
    n: int | None = None  # class_count only: required units (>= 1)

    def validate_shape(self) -> None:
        if self.kind not in PREDICATE_KINDS:
            raise ValueError(f"predicate {self.id}: unknown kind {self.kind!r}")
        if self.kind == "class_exists" and not self.ref:
            raise ValueError(f"predicate {self.id}: class_exists needs ref")
        if self.kind == "class_count":
            if not self.ref:
                raise ValueError(f"predicate {self.id}: class_count needs ref")
            if isinstance(self.n, bool) or not isinstance(self.n, int) or self.n < 1:
                raise ValueError(f"predicate {self.id}: class_count needs integer n >= 1, got {self.n!r}")
        elif self.n is not None:
            raise ValueError(f"predicate {self.id}: n is only valid for class_count")
        if self.kind == "distinct_witnesses" and (not self.refs or len(self.refs) < 2):
            raise ValueError(f"predicate {self.id}: distinct_witnesses needs >= 2 refs")
        if self.kind == "state" and not self.expr:
            raise ValueError(f"predicate {self.id}: state needs expr")

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"id": self.id, "on": self.on, "kind": self.kind, "hard": self.hard}
        for k in ("ref", "refs", "expr", "n"):
            v = getattr(self, k)
            if v is not None:
                out[k] = v
        return out

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Predicate":
        # qty was removed in og.v0 (taskspec 10.2). Reject it loudly instead of ignoring it:
        # a stored "qty" means a count was intended, and silently dropping it would turn a
        # 2-cup request into a 1-cup one.
        if "qty" in d:
            raise ValueError(
                f"predicate {d.get('id')!r}: 'qty' is no longer supported; "
                "counting predicates (class_count) are not implemented yet, see taskspec 10.2"
            )
        return cls(**d)


@dataclass
class Forbid:
    id: str
    expr: str
    action: str

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "expr": self.expr, "action": self.action}

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Forbid":
        return cls(**d)


@dataclass
class Stop:
    expr: str = "all(predicates where hard) and not any(forbid)"
    require_verify: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {"expr": self.expr, "require_verify": self.require_verify}

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Stop":
        return cls(**d)


# Forbid expressions are named, not free-form strings: M0 must not eval text.
FORBID_EXPRS: dict[str, Callable[["Ledger", dict[str, Any]], bool]] = {
    "pay_submitted": lambda led, facts: bool(facts.get("pay_submitted")),
    "brand_mismatch": lambda led, facts: facts.get("store_brand") is not None
    and not led.bind.brand.matches(facts["store_brand"]),
}


@dataclass
class Target:
    predicates: list[Predicate]
    forbid: list[Forbid]
    stop: Stop = field(default_factory=Stop)

    def predicate(self, pid: str) -> Predicate:
        for p in self.predicates:
            if p.id == pid:
                return p
        raise KeyError(f"no predicate {pid!r}")

    def validate(self, bind: Bind) -> None:
        ids = [p.id for p in self.predicates]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate predicate id")
        class_ids = {p.id for p in self.predicates if p.kind == "class_exists"}

        for p in self.predicates:
            p.validate_shape()
            if p.kind == "brand_match" and p.ref != _REF_BRAND:
                raise ValueError(f"predicate {p.id}: brand_match ref must be {_REF_BRAND}")
            if p.kind in ("class_exists", "class_count"):
                m = _REF_SKU.match(p.ref or "")
                if not m:
                    raise ValueError(f"predicate {p.id}: bad class_exists ref {p.ref!r}")
                try:
                    bind.sku(m.group(1))
                except KeyError as exc:
                    raise ValueError(f"predicate {p.id}: {exc.args[0]}") from None
            if p.kind == "distinct_witnesses":
                missing = [r for r in p.refs or [] if r not in class_ids]
                if missing:
                    raise ValueError(f"predicate {p.id}: refs must be class_exists predicates, got {missing}")

        fids = [f.id for f in self.forbid]
        if len(fids) != len(set(fids)):
            raise ValueError("duplicate forbid id")
        for f in self.forbid:
            if f.action not in FORBID_ACTIONS:
                raise ValueError(f"forbid {f.id}: unknown action {f.action!r}")
            if f.expr not in FORBID_EXPRS:
                raise ValueError(f"forbid {f.id}: unknown expr {f.expr!r}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "predicates": [p.to_dict() for p in self.predicates],
            "forbid": [f.to_dict() for f in self.forbid],
            "stop": self.stop.to_dict(),
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Target":
        return cls(
            predicates=[Predicate.from_dict(p) for p in d["predicates"]],
            forbid=[Forbid.from_dict(f) for f in d.get("forbid", [])],
            stop=Stop.from_dict(d.get("stop", {})),
        )


# ---------------------------------------------------------------------------
# witnesses / repair / evaluation
# ---------------------------------------------------------------------------


@dataclass
class Witness:
    sku_id: str
    matched_pred: dict[str, Any]
    bound_at_seq: int

    def to_dict(self) -> dict[str, Any]:
        return {"sku_id": self.sku_id, "matched_pred": dict(self.matched_pred), "bound_at_seq": self.bound_at_seq}

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Witness":
        return cls(sku_id=d["sku_id"], matched_pred=dict(d["matched_pred"]), bound_at_seq=d["bound_at_seq"])


@dataclass
class RepairPermit:
    action: str
    target_obj: str
    breaks: list[str]
    reason: str
    issued_by: str = "pick"

    def validate(self) -> None:
        if self.issued_by != "pick":
            raise ValueError("only Pick may issue a repair")
        if not self.breaks:
            raise ValueError("repair must declare what it breaks")
        if not self.reason:
            raise ValueError("repair must carry a reason")


@dataclass
class EvalResult:
    predicates: dict[str, bool]
    forbid_triggered: list[str]
    hard_ok: bool
    done: bool
    halt: str | None


@dataclass
class Ledger:
    bind: Bind
    target: Target
    witnesses: dict[str, Witness] = field(default_factory=dict)
    seq: int = 0
    history: list[dict[str, Any]] = field(default_factory=list)
    unbound_count: int = 0
    unlicensed_repair_count: int = 0
    repairs_used: int = 0
    forbid_hits: list[dict[str, Any]] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.target.validate(self.bind)

    # -- sequencing -------------------------------------------------------

    def _next_seq(self) -> int:
        self.seq += 1
        return self.seq

    # -- bind / witnesses -------------------------------------------------

    def lock_store(self, store_id: str, brand: str, branch: str) -> StoreLock:
        # Validate before consuming a seq: a rejected lock must not change the ledger.
        lock = StoreLock(store_id=store_id, brand=brand, branch=branch, locked_at_seq=self.seq + 1)
        self.bind.lock_store(lock)  # raises on brand mismatch / re-lock to another store
        self._next_seq()
        self.history.append({"seq": lock.locked_at_seq, "event": "lock_store", "store": lock.to_dict()})
        return lock

    def bind_witness(self, pred_id: str, sku_id: str, attrs: dict[str, Any]) -> Witness:
        pred = self.target.predicate(pred_id)
        if pred.kind != "class_exists":
            raise ValueError(f"{pred_id} is not a class_exists predicate")
        if self.bind.locked is None:
            raise ValueError("witnesses can only be bound inside a locked store")
        if pred_id in self.witnesses:
            raise ValueError(f"{pred_id} already bound; witnesses are locked")
        slot = _REF_SKU.match(pred.ref or "").group(1)  # validated in Target.validate
        sku = self.bind.sku(slot)
        if not sku.matches(attrs):
            raise ValueError(f"{sku_id} does not satisfy {pred_id} class_pred {sku.class_pred}")
        w = Witness(sku_id=sku_id, matched_pred=dict(sku.class_pred), bound_at_seq=self._next_seq())
        self.witnesses[pred_id] = w
        self.history.append({"seq": w.bound_at_seq, "event": "bind_witness", "predicate": pred_id, "witness": w.to_dict()})
        return w

    # -- unbound / debug channel -----------------------------------------

    def record_unbound(self, note: str = "") -> None:
        self.unbound_count += 1
        self.history.append({"seq": self._next_seq(), "event": "unbound_act", "bound": False, "channel": "debug", "note": note})

    def record_act(self, kind: str, affordance: str, *, bound: bool = True, note: str = "") -> None:
        """Audit one device act. Pick-authorized acts are bound; anything else is counted as debug."""
        if not bound:
            self.record_unbound(note or f"{kind}:{affordance}")
            return
        self.history.append({"seq": self._next_seq(), "event": "act", "bound": True, "kind": kind, "affordance": affordance, "note": note})

    # -- forbid -----------------------------------------------------------

    def attempt_bypass(self, forbid_id: str) -> None:
        """Forbids are never bypassable in og.v0."""
        raise PermissionError(f"forbid {forbid_id} cannot be bypassed in {SCHEMA}")

    # -- repair -----------------------------------------------------------

    def issue_repair(self, permit: RepairPermit) -> dict[str, Any]:
        permit.validate()
        if any(b in self.witnesses for b in permit.breaks):
            status, why = "need_human", "repair would break a bound witness"
        elif self.repairs_used >= REPAIR_BUDGET:
            status, why = "need_human", f"repair budget {REPAIR_BUDGET} exhausted"
        else:
            self.repairs_used += 1
            status, why = "approved", "ok"
        entry = {
            "seq": self._next_seq(),
            "event": "repair",
            "status": status,
            "why": why,
            "permit": {
                "action": permit.action,
                "target_obj": permit.target_obj,
                "breaks": list(permit.breaks),
                "reason": permit.reason,
                "issued_by": permit.issued_by,
            },
        }
        self.history.append(entry)
        return {"status": status, "why": why}

    # -- evaluation -------------------------------------------------------

    def evaluate(self, facts: dict[str, Any]) -> EvalResult:
        """Evaluate target against current facts.

        facts: store_brand (observed brand or None), pay_submitted (bool),
               verified (bool), state (dict[str, bool]).
        """
        preds: dict[str, bool] = {}
        for p in self.target.predicates:
            if p.kind == "brand_match":
                ok = self.bind.brand.matches(facts.get("store_brand"))
            elif p.kind == "class_exists":
                ok = p.id in self.witnesses
            elif p.kind == "class_count":
                ok = self._class_count_ok(p, facts)
            elif p.kind == "distinct_witnesses":
                refs = p.refs or []
                ok = all(r in self.witnesses for r in refs) and len({self.witnesses[r].sku_id for r in refs}) == len(refs)
            else:  # state
                ok = bool((facts.get("state") or {}).get(p.expr, False))
            preds[p.id] = ok

        triggered = [f for f in self.target.forbid if FORBID_EXPRS[f.expr](self, facts)]
        hard_ok = all(preds[p.id] for p in self.target.predicates if p.hard)
        verified = bool(facts.get("verified"))
        done = hard_ok and not triggered and (verified or not self.target.stop.require_verify)
        halt = f"{triggered[0].id}:{triggered[0].action}" if triggered else None
        return EvalResult(
            predicates=preds,
            forbid_triggered=[f.id for f in triggered],
            hard_ok=hard_ok,
            done=done,
            halt=halt,
        )

    def _class_count_ok(self, p: Predicate, facts: dict[str, Any]) -> bool:
        """Recomputed on every evaluation from the same observation that sets ``verified``.

        Not latched and no snapshot is kept (taskspec 10.2). An observation that is not
        verified means "not yet decidable": False, never a fallback to an older count.
        """
        if not facts.get("verified"):
            return False
        sku = self.bind.sku(_REF_SKU.match(p.ref or "").group(1))
        units = 0
        for line in facts.get("cart_lines") or []:
            if sku.matches(line.get("attrs") or {}):
                units += int(line.get("qty") or 0)
        return units >= (p.n or 0)

    def record_forbid_hit(self, forbid_id: str, detail: dict[str, Any]) -> None:
        entry = {"seq": self._next_seq(), "event": "forbid", "forbid": forbid_id, "detail": detail}
        self.forbid_hits.append(entry)
        self.history.append(entry)

    # -- serialization ----------------------------------------------------

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": SCHEMA,
            "seq": self.seq,
            "bind": self.bind.to_dict(),
            "target": self.target.to_dict(),
            "witnesses": {k: w.to_dict() for k, w in self.witnesses.items()},
            "history": list(self.history),
            "violations": {
                "unbound_count": self.unbound_count,
                "unlicensed_repair_count": self.unlicensed_repair_count,
                "forbid_hits": len(self.forbid_hits),
                "repairs_used": self.repairs_used,
            },
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Ledger":
        if d.get("schema") != SCHEMA:
            raise ValueError(f"expected schema {SCHEMA}, got {d.get('schema')!r}")
        v = d.get("violations", {})
        led = cls(
            bind=Bind.from_dict(d["bind"]),
            target=Target.from_dict(d["target"]),
            witnesses={k: Witness.from_dict(w) for k, w in d.get("witnesses", {}).items()},
            seq=d.get("seq", 0),
            history=list(d.get("history", [])),
            unbound_count=v.get("unbound_count", 0),
            unlicensed_repair_count=v.get("unlicensed_repair_count", 0),
            repairs_used=v.get("repairs_used", 0),
        )
        led.forbid_hits = [h for h in led.history if h.get("event") == "forbid"]
        return led
