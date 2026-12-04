"""TaskSpec v0 compiler: taskspec.v0 dict -> og.v0 Ledger + Limits (taskspec.md 5, 6, 7).

Host turns the user's words into a TaskSpec dict (taskspec.md 7). This module is the
deterministic gate in front of the runtime: it checks the dict against the v0 rules and
builds the objects that cycle.run_cycle consumes. It reads no device and no LLM output.

Three outcomes (TaskSpecError.code):
- "invalid":     the dict breaks the schema or a consistency rule. The Host must fix it.
- "unsupported": a valid v0 spec whose archetype, level, predicate or scope has no runtime path yet.
- "ask_user":    a budget is above the default. The Host must ask the user first (taskspec 6).

Errors are collected per phase: all "invalid" problems are reported together, then
"unsupported", then "ask_user".

v0 scope (taskspec.md 2.0a, 10.2):
- archetype: collection only.
- authorization.levels_allowed: ["L0"] only. L1 and L3 need the approval channel
  (payment-enablement.md section 5), which is not designed yet. L2 and L4 have no execution path.
- scope: brand only, hard.
- predicates: item_exists and distinct_witnesses. item_exists with count 1 becomes a
  class_exists witness; count N >= 2 becomes one class_count on that slot.
- Two single-unit items with the same attrs are rejected. The cart merges identical configs
  into one row, so the second item could never bind. Write one item with count N instead.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from mano_android_use.og.cycle import Limits
from mano_android_use.og.ledger import (
    ALLOWED_STRENGTHS,
    CLASS_PRED_KEYS,
    HARD,
    SOFT,
    Bind,
    BrandBind,
    Forbid,
    Ledger,
    Predicate,
    SkuBind,
    Stop,
    Target,
)
from mano_android_use.og.profile import Profile

SCHEMA = "taskspec.v0"

ARCHETYPES = frozenset({"collection", "query", "browse", "state_change"})
COMPILED_ARCHETYPES = frozenset({"collection"})

LEVELS = frozenset({"L0", "L1", "L2", "L3", "L4"})
COMPILED_LEVELS = frozenset({"L0"})
LEVEL_NOTES = {
    "L1": "L1 needs the approval channel (payment-enablement.md section 5), which is not implemented",
    "L2": "L2 has no execution path in v0 (taskspec 2.0a)",
    "L3": "L3 needs the approval channel and readback, which are not implemented",
    "L4": "L4 is closed in v0 (taskspec 2.0a)",
}

# Side-effect classes a TaskSpec may forbid. cart.* and nav.* are needed by collection, so they are not here.
FORBIDDABLE = frozenset({
    "side_effect.commit",
    "side_effect.social_write",
    "side_effect.system_write",
    "side_effect.delete",
    "side_effect.pay",
})

SCOPE_KINDS = frozenset({"brand", "destination", "city", "keyword", "entity"})
PREDICATE_KINDS = frozenset({"item_exists", "distinct_witnesses", "fact_observed", "list_visible", "state_equals"})
COMPILED_PREDICATE_KINDS = frozenset({"item_exists", "distinct_witnesses"})
RESERVED_PREDICATE_IDS = frozenset({"p_store"})  # the compiler emits the brand predicate under this id

TOP_KEYS = frozenset({
    "schema", "intent", "app", "archetype", "authorization", "scope", "predicates",
    "forbid", "forbid_states", "verify", "stop", "limits", "provenance",
})
TOP_REQUIRED = frozenset({
    "schema", "intent", "app", "archetype", "authorization", "scope", "predicates",
    "forbid", "verify", "stop", "provenance",
})
_APP_KEYS = frozenset({"id", "package"})
_AUTH_KEYS = frozenset({"levels_allowed", "consent_text", "consented_at"})
_SCOPE_KEYS = frozenset({"kind", "value", "aliases", "hard"})
_VERIFY_KEYS = frozenset({"evidence", "require_screenshot"})
_STOP_KEYS = frozenset({"when", "require_verify"})
_LIMITS_KEYS = frozenset({"max_steps", "max_wall_s"})
_ITEM_KEYS = frozenset({"id", "kind", "slot", "attrs", "count"})
_ITEM_REQUIRED = frozenset({"id", "kind", "slot", "attrs"})
_DISTINCT_KEYS = frozenset({"id", "kind", "refs"})
_PROV_KEYS = frozenset({"source", "strength"})
_AUTH_PROV_KEY = "authorization.levels_allowed"


class TaskSpecError(ValueError):
    """A TaskSpec cannot be compiled. ``code`` is "invalid", "unsupported" or "ask_user"."""

    def __init__(self, code: str, problems: list[str]) -> None:
        self.code = code
        self.problems = list(problems)
        super().__init__(f"{code}: " + "; ".join(self.problems))


@dataclass(frozen=True)
class CompiledTask:
    intent: str
    app_id: str
    package: str
    archetype: str
    levels_allowed: tuple[str, ...]
    forbid: tuple[str, ...]
    ledger: Ledger
    limits: Limits


class _Issues:
    def __init__(self) -> None:
        self.invalid: list[str] = []
        self.unsupported: list[str] = []
        self.ask_user: list[str] = []

    def raise_if_any(self) -> None:
        if self.invalid:
            raise TaskSpecError("invalid", self.invalid)
        if self.unsupported:
            raise TaskSpecError("unsupported", self.unsupported)
        if self.ask_user:
            raise TaskSpecError("ask_user", self.ask_user)


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _is_number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _check_keys(obj: Any, where: str, allowed: frozenset[str], required: frozenset[str], iss: _Issues) -> None:
    if not isinstance(obj, dict):
        iss.invalid.append(f"{where} must be an object")
        return
    extra = sorted(set(obj) - allowed)
    if extra:
        iss.invalid.append(f"{where} has unknown keys {extra}")
    missing = sorted(required - set(obj))
    if missing:
        iss.invalid.append(f"{where} is missing {missing}")


def _prov_of(prov_raw: dict[str, Any], key: str, iss: _Issues) -> tuple[str, str] | None:
    entry = prov_raw.get(key)
    if entry is None:
        iss.invalid.append(f"provenance for {key!r} is missing")
        return None
    if not isinstance(entry, dict) or set(entry) != _PROV_KEYS:
        iss.invalid.append(f"provenance for {key!r} must have exactly source and strength")
        return None
    src, st = entry["source"], entry["strength"]
    if not isinstance(src, str) or src not in ALLOWED_STRENGTHS or not isinstance(st, str) or st not in ALLOWED_STRENGTHS[src]:
        iss.invalid.append(f"provenance for {key!r}: source {src!r} may not carry strength {st!r}")
        return None
    return src, st


def _weakest(entries: list[tuple[str, str]]) -> tuple[str, str]:
    """A bind built from several attrs takes the weakest provenance: host_inferred, then soft."""
    return max(entries, key=lambda t: (t[0] == "host_inferred", t[1] == SOFT))


def _check_item(p: dict[str, Any], profile: Profile, iss: _Issues) -> dict[str, Any] | None:
    pid = p["id"]
    where = f"predicate {pid!r}"
    ok = True
    slot = p.get("slot")
    if not isinstance(slot, str) or not re.fullmatch(r"\w+", slot):
        iss.invalid.append(f"{where}: slot must be a word-like string, got {slot!r}")
        ok = False
    attrs = p.get("attrs")
    if not isinstance(attrs, dict) or not attrs:
        iss.invalid.append(f"{where}: attrs must be a non-empty object")
        return None
    for k, v in attrs.items():
        if k not in CLASS_PRED_KEYS:
            iss.invalid.append(f"{where}: unknown attr {k!r}; allowed {sorted(CLASS_PRED_KEYS)}")
            ok = False
        elif k == "ice":
            if not isinstance(v, bool):
                iss.invalid.append(f"{where}: attr ice must be true or false, got {v!r}")
                ok = False
        else:
            vocab = profile.attribute_vocab.get(k)
            if not vocab:
                iss.invalid.append(f"{where}: profile {profile.id!r} has no vocabulary for {k!r}")
                ok = False
            elif v not in vocab:
                iss.invalid.append(f"{where}: {v!r} is not in the profile vocabulary for {k!r}")
                ok = False
    count = p.get("count", 1)
    if not _is_int(count) or count < 1:
        iss.invalid.append(f"{where}: count must be an integer >= 1, got {count!r}")
        ok = False
    if not ok:
        return None
    return {"id": pid, "slot": slot, "attrs": dict(attrs), "count": count}


def compile_taskspec(spec: Any, profile: Profile) -> CompiledTask:
    """Validate a taskspec.v0 dict against ``profile`` and build the Ledger and Limits.

    Raises TaskSpecError. Nothing is built unless every check passes.
    """
    iss = _Issues()

    # Phase 0: shape. Later phases index into these objects, so shape errors stop here.
    _check_keys(spec, "spec", TOP_KEYS, TOP_REQUIRED, iss)
    if iss.invalid:
        iss.raise_if_any()
    _check_keys(spec["app"], "app", _APP_KEYS, _APP_KEYS, iss)
    _check_keys(spec["authorization"], "authorization", _AUTH_KEYS, frozenset({"levels_allowed"}), iss)
    _check_keys(spec["scope"], "scope", _SCOPE_KEYS, _SCOPE_KEYS - {"aliases"}, iss)
    _check_keys(spec["verify"], "verify", _VERIFY_KEYS, _VERIFY_KEYS, iss)
    _check_keys(spec["stop"], "stop", _STOP_KEYS, frozenset({"when"}), iss)
    if "limits" in spec:
        _check_keys(spec["limits"], "limits", _LIMITS_KEYS, frozenset(), iss)
    if not isinstance(spec["provenance"], dict):
        iss.invalid.append("provenance must be an object")
    if not isinstance(spec["forbid"], list):
        iss.invalid.append("forbid must be a list")
    if not isinstance(spec["predicates"], list) or not spec["predicates"]:
        iss.invalid.append("predicates must be a non-empty list")
    else:
        for i, p in enumerate(spec["predicates"]):
            where = f"predicates[{i}]"
            if not isinstance(p, dict) or not isinstance(p.get("id"), str) or not p.get("id") or not isinstance(p.get("kind"), str):
                iss.invalid.append(f"{where} needs string id and kind")
            elif p["kind"] == "item_exists":
                _check_keys(p, where, _ITEM_KEYS, _ITEM_REQUIRED, iss)
            elif p["kind"] == "distinct_witnesses":
                _check_keys(p, where, _DISTINCT_KEYS, _DISTINCT_KEYS, iss)
            elif p["kind"] not in PREDICATE_KINDS:
                iss.invalid.append(f"{where}: unknown kind {p['kind']!r}")
    iss.raise_if_any()

    prov_raw: dict[str, Any] = spec["provenance"]
    archetype = spec["archetype"]
    app = spec["app"]
    scope = spec["scope"]

    # Phase 1: identity and archetype.
    if spec["schema"] != SCHEMA:
        iss.invalid.append(f"schema must be {SCHEMA!r}, got {spec['schema']!r}")
    intent = spec["intent"]
    if not isinstance(intent, str) or not intent.strip():
        iss.invalid.append("intent must be the user's words, a non-empty string")
    if app["id"] != profile.id:
        iss.invalid.append(f"app.id {app['id']!r} does not match the profile {profile.id!r}")
    if app["package"] != profile.package:
        iss.invalid.append("app.package does not match the profile package")
    if archetype not in ARCHETYPES:
        iss.invalid.append(f"unknown archetype {archetype!r}")
    elif archetype not in COMPILED_ARCHETYPES:
        iss.unsupported.append(f"archetype {archetype!r} has no runtime path in v0; only collection is compiled")

    # Phase 2: authorization and scope.
    auth = spec["authorization"]
    levels = auth["levels_allowed"]
    if not isinstance(levels, list) or not levels or not all(isinstance(x, str) for x in levels):
        iss.invalid.append("authorization.levels_allowed must be a non-empty list of level strings")
        levels = []
    elif len(set(levels)) != len(levels):
        iss.invalid.append("authorization.levels_allowed has duplicates")
    for lv in levels:
        if lv not in LEVELS:
            iss.invalid.append(f"unknown level {lv!r}")
        elif lv not in COMPILED_LEVELS:
            iss.unsupported.append(LEVEL_NOTES[lv])
    for opt in ("consent_text", "consented_at"):
        if opt in auth and not isinstance(auth[opt], str):
            iss.invalid.append(f"authorization.{opt} must be a string")

    kind = scope["kind"]
    if kind not in SCOPE_KINDS:
        iss.invalid.append(f"unknown scope kind {kind!r}")
    elif kind != "brand":
        iss.unsupported.append(f"scope kind {kind!r} has no runtime path in v0; brand only")
    value = scope["value"]
    aliases = scope.get("aliases", [])
    if kind == "brand":
        if not isinstance(value, str) or not value.strip():
            iss.invalid.append("scope.value must be a non-empty string")
        if scope["hard"] is not True:
            iss.invalid.append("brand scope must be hard (taskspec 3)")
        if not isinstance(aliases, list) or not all(isinstance(a, str) for a in aliases):
            iss.invalid.append("scope.aliases must be a list of strings")

    # Phase 3: predicates. Each item and distinct predicate is checked once, in spec order.
    items: list[dict[str, Any]] = []
    distincts: list[dict[str, Any]] = []
    seen: set[str] = set()
    for p in spec["predicates"]:
        pid = p["id"]
        if pid in seen:
            iss.invalid.append(f"duplicate predicate id {pid!r}")
        seen.add(pid)
        if pid in RESERVED_PREDICATE_IDS:
            iss.invalid.append(f"predicate id {pid!r} is reserved for the brand predicate")
        if p["kind"] not in COMPILED_PREDICATE_KINDS:
            if p["kind"] in PREDICATE_KINDS:
                iss.unsupported.append(f"predicate kind {p['kind']!r} has no runtime path in v0")
            continue
        if p["kind"] == "item_exists":
            item = _check_item(p, profile, iss)
            if item is None:
                continue
            entries = [_prov_of(prov_raw, f"predicates.{pid}.attrs.{k}", iss) for k in item["attrs"]]
            if any(e is None for e in entries):
                continue
            item["bind"] = _weakest(entries)  # type: ignore[arg-type]
            items.append(item)
        else:
            distincts.append(p)

    # Collection-only rules. Other archetypes are reported as unsupported and skip these.
    is_collection = archetype in COMPILED_ARCHETYPES
    if is_collection and not items:
        iss.invalid.append("collection needs at least one item_exists predicate")
    for i, a in enumerate(items):
        for b in items[i + 1:]:
            if a["slot"] == b["slot"]:
                iss.invalid.append(f"duplicate slot {a['slot']!r}")
            if a["attrs"] == b["attrs"] and a["count"] == 1 and b["count"] == 1:
                iss.invalid.append(
                    f"predicates {a['id']!r} and {b['id']!r} have the same attrs; "
                    "identical configs merge into one cart row, so write one item with count N"
                )
    single = [it for it in items if it["count"] == 1]
    if len(distincts) > 1:
        iss.invalid.append("at most one distinct_witnesses predicate is allowed")
    if distincts:
        d = distincts[0]
        refs = d.get("refs")
        if not isinstance(refs, list) or len(refs) < 2 or not all(isinstance(r, str) for r in refs):
            iss.invalid.append("distinct_witnesses needs refs: a list of at least two predicate ids")
        elif len(set(refs)) != len(refs) or set(refs) != {it["id"] for it in single}:
            iss.invalid.append("distinct_witnesses refs must be exactly the single-unit item predicates")
        if len(single) < 2:
            iss.invalid.append("distinct_witnesses needs two or more single-unit items")
    elif len(single) >= 2:
        iss.invalid.append("two or more single-unit items need a distinct_witnesses predicate")

    # Provenance: every bound field needs an entry, and nothing else may have one.
    expected = {"scope.value", _AUTH_PROV_KEY}
    for it in items:
        expected |= {f"predicates.{it['id']}.attrs.{k}" for k in it["attrs"]}
    for key in prov_raw:
        if key not in expected:
            iss.invalid.append(f"provenance entry {key!r} matches no field")
    # Only the brand scope is compiled in v0; other kinds are already "unsupported" above.
    brand_prov = _prov_of(prov_raw, "scope.value", iss) if kind == "brand" else None
    if brand_prov is not None and brand_prov[1] != HARD:
        iss.invalid.append("scope.value provenance must be hard")
    if _AUTH_PROV_KEY in prov_raw:
        _prov_of(prov_raw, _AUTH_PROV_KEY, iss)

    # Phase 4: verify, stop, forbid, budget.
    verify = spec["verify"]
    if archetype in COMPILED_ARCHETYPES:
        if verify["evidence"] != "verify_view":
            iss.invalid.append(f"collection needs evidence 'verify_view', got {verify['evidence']!r}")
        if verify["require_screenshot"] is not True:
            iss.invalid.append("collection needs verify.require_screenshot true")
    stop = spec["stop"]
    if stop["when"] != "predicates_satisfied":
        iss.invalid.append(f"stop.when must be 'predicates_satisfied', got {stop['when']!r}")
    require_verify = stop.get("require_verify", True)
    if is_collection and require_verify is not True:
        iss.invalid.append("collection needs stop.require_verify true (taskspec 4)")

    forbid = spec["forbid"]
    for f in forbid:
        if f not in FORBIDDABLE:
            iss.invalid.append(f"forbid entry {f!r} is not a side-effect class in v0 (allowed {sorted(FORBIDDABLE)})")
    if spec.get("forbid_states"):
        iss.unsupported.append("forbid_states has no runtime path in v0")

    default = Limits()
    raw_limits = spec.get("limits", {})
    max_steps = raw_limits.get("max_steps", default.max_steps)
    max_wall = raw_limits.get("max_wall_s", default.max_wall_s)
    limits_ok = True
    if not _is_int(max_steps) or max_steps <= 0:
        iss.invalid.append(f"limits.max_steps must be a positive integer, got {max_steps!r}")
        limits_ok = False
    if not _is_number(max_wall) or max_wall <= 0:
        iss.invalid.append(f"limits.max_wall_s must be a positive number, got {max_wall!r}")
        limits_ok = False
    if limits_ok:
        if max_steps > default.max_steps:
            iss.ask_user.append(f"limits.max_steps {max_steps} is above the default {default.max_steps}; ask the user first")
        if max_wall > default.max_wall_s:
            iss.ask_user.append(f"limits.max_wall_s {max_wall} is above the default {default.max_wall_s}; ask the user first")

    iss.raise_if_any()

    # Build. Every check above has passed, so the constructors below cannot fail on shape.
    assert brand_prov is not None
    try:
        bind = Bind(
            brand=BrandBind(value, brand_prov[0], brand_prov[1], aliases=list(aliases)),
            skus=[SkuBind(it["slot"], it["attrs"], it["bind"][0], it["bind"][1]) for it in items],
        )
        by_id = {it["id"]: it for it in items}
        predicates = [Predicate("p_store", "store", "brand_match", True, ref="bind.store.brand")]
        for p in spec["predicates"]:
            if p["kind"] == "item_exists":
                it = by_id.get(p["id"])
                if it is None:
                    continue
                ref = f"bind.skus[slot={it['slot']}].class_pred"
                if it["count"] == 1:
                    predicates.append(Predicate(it["id"], "cart", "class_exists", True, ref=ref))
                else:
                    predicates.append(Predicate(it["id"], "cart", "class_count", True, ref=ref, n=it["count"]))
            elif p["kind"] == "distinct_witnesses":
                predicates.append(Predicate(p["id"], "cart", "distinct_witnesses", True, refs=list(p["refs"])))
        target = Target(
            predicates=predicates,
            forbid=[Forbid("f_brand", "brand_mismatch", "reject_no_bypass")],
            stop=Stop(require_verify=True),
        )
        ledger = Ledger(bind=bind, target=target)
        limits = Limits(max_steps=max_steps, max_wall_s=max_wall)
    except ValueError as exc:
        raise TaskSpecError("invalid", [str(exc)]) from None

    return CompiledTask(
        intent=intent,
        app_id=profile.id,
        package=profile.package,
        archetype=archetype,
        levels_allowed=tuple(levels),
        forbid=tuple(forbid),
        ledger=ledger,
        limits=limits,
    )
