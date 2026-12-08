"""og cycle (M2): Sense -> Project -> Guard -> (Ingest) -> Pick -> Act -> ... until a terminal status.

Stdlib only. The device is injected (Protocol), so the loop is testable offline with
scripted XML. The cycle never sends system BACK/HOME: Pick only emits visible-control taps.

Store-switch rule (refactor-plan 2.0): cart evidence counts only when the cart is attributable
to the locked branch, i.e. the run's StoreContext is that branch. A cart drawer after a leave
surface (search or list) with no store header since, or on another branch, is not evidence.

Terminal statuses:
- DONE            Ledger target satisfied and cart verified on screen, attributed to the locked branch
- NEED_HUMAN      captcha / identity check
- HANDOFF         checkout surface reached (payment); the user taps pay themselves
- HALT            forbidden action or policy stop (no M2 guard rule produces it for checkout)
- REJECT          observed brand conflicts with bound brand (reject_no_bypass)
- NEED_SCREENSHOT xml empty twice, or unclassified surface: hand off to Grounder / screenshot
- ESCALATE        recovery found no safe affordance, or a "+1" tap did not change the row
- NO_ACTION       proceed, but no action is possible here (no pick rule, or cart not attributable,
                  or the count is short and no row can be incremented): return to Host
- BUDGET_EXHAUSTED  step or wall budget spent
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

from mano_android_use.og.guard import (
    VERDICT_HALT,
    VERDICT_HANDOFF,
    VERDICT_NEED_HUMAN,
    VERDICT_PROCEED,
    VERDICT_REJECT,
    VERDICT_REOBSERVE,
    VERDICT_SCREENSHOT,
    Decision,
    guard,
)
from mano_android_use.og.ledger import EvalResult, Ledger
from mano_android_use.og.pick import Action, pick, pick_increment
from mano_android_use.og.profile import Profile
from mano_android_use.og.project import Observation, StoreContext, entered_store, project_xml

_SLOT = re.compile(r"slot=(\w+)")


class Device(Protocol):
    def dump(self) -> str: ...

    def screenshot(self) -> str: ...

    def tap(self, x: int, y: int) -> None: ...


@dataclass(frozen=True)
class Limits:
    """Per-run budget (taskspec §6). Defaults are the agreed TaskSpec defaults.

    Host may lower these freely. Raising them above the defaults needs the user's
    say-so, which is the TaskSpec compiler's job (not enforced here).
    """

    max_steps: int = 10
    max_wall_s: float = 90.0

    def __post_init__(self) -> None:
        if isinstance(self.max_steps, bool) or not isinstance(self.max_steps, int) or self.max_steps <= 0:
            raise ValueError(f"limits.max_steps must be a positive int, got {self.max_steps!r}")
        if (
            isinstance(self.max_wall_s, bool)
            or not isinstance(self.max_wall_s, (int, float))
            or self.max_wall_s <= 0
        ):
            raise ValueError(f"limits.max_wall_s must be a positive number, got {self.max_wall_s!r}")


@dataclass
class CycleResult:
    status: str
    reason: str
    steps: list[dict[str, Any]] = field(default_factory=list)


@dataclass(frozen=True)
class FrameResult:
    """One frame judged offline (replay) with the same primitives as run_cycle."""

    decision: Decision
    events: list[str]
    done: bool
    predicates: dict[str, bool]


def sense(
    device: Device,
    ledger: Ledger,
    *,
    profile: Profile,
    density: float,
    reobserve_limit: int = 1,
) -> tuple[str, Observation, Decision]:
    """Dump + project + guard. Re-dumps while Guard asks for reobserve (bounded).

    ``density`` (dpi) is the device's effective density from its fingerprint (og 2i).
    """
    tries = 0
    while True:
        xml = device.dump()
        obs = project_xml(xml, profile, density=density)
        dec = guard(obs, ledger, reobserve_done=tries >= reobserve_limit)
        if dec.verdict == VERDICT_REOBSERVE:
            tries += 1
            continue
        return xml, obs, dec


def cart_attributable(ledger: Ledger, ctx: StoreContext) -> bool:
    """Is the cart on screen the locked branch's cart? Needs a lock and a known, same-branch context."""
    return ctx.same_store_as(ledger.bind.locked.branch if ledger.bind.locked else None)


def _verified(obs: Observation) -> bool:
    return bool(obs.cart_panel and obs.cart_consistent is True)


def frame_facts(obs: Observation, ledger: Ledger, ctx: StoreContext) -> dict[str, Any]:
    """Facts for Ledger.evaluate from one PROCEED frame. ``verified`` needs an attributable cart."""
    store = entered_store(obs)
    if store is not None:
        brand = store["brand"]
    else:
        brand = ledger.bind.locked.brand if ledger.bind.locked else None
    return {
        "store_brand": brand,
        # Same observation as class_count: class_count is recomputed from cart_lines (taskspec 10.2).
        "verified": _verified(obs) and cart_attributable(ledger, ctx),
        "cart_lines": obs.cart_lines,
    }


def ingest(obs: Observation, ledger: Ledger, ctx: StoreContext | None = None) -> list[str]:
    """Update Ledger from a PROCEED observation. Returns the list of ledger events made.

    ``ctx`` is the run's store context: pass the same object for every frame of a run. When it
    is omitted, the context comes from this frame alone (a cart frame with no store name then
    binds nothing).
    """
    if ctx is None:
        ctx = StoreContext()
        ctx.observe(obs)
    events: list[str] = []
    brand = ledger.bind.brand

    # Lock only on a store the user is in. A store name on a list or search page is not evidence.
    store = entered_store(obs)
    if ledger.bind.locked is None and store and store["complete"] and brand.matches(store["brand"]):
        ledger.lock_store(f"{store['brand']}|{store['branch']}", store["brand"], store["branch"])
        events.append("lock_store")

    if ledger.bind.locked is not None and obs.cart_panel and obs.cart_consistent is True:
        if not cart_attributable(ledger, ctx):
            events.append("cart_not_attributable")
            return events
        # Unit identity is the row, not the product name: same name with a different spec
        # line (deep roast vs Italian roast) is a different row and may bind another slot.
        # attrs only decide class matching; they cannot tell two same-attrs rows apart.
        used: set[tuple[str, str]] = set()
        for pred in ledger.target.predicates:
            if pred.kind != "class_exists" or pred.id in ledger.witnesses:
                continue
            slot = _SLOT.search(pred.ref or "").group(1)
            sku = ledger.bind.sku(slot)
            for line in obs.cart_lines:
                name = line["name"]
                if not name:
                    continue
                clean = re.sub(r"\s+", "", name)
                spec = line.get("spec") or ""
                row_key = (clean, spec)
                if row_key in used or not sku.matches(line["attrs"]):
                    continue
                sku_id = f"{ledger.bind.locked.brand}|{clean}" + (f"|{spec}" if spec else "")
                ledger.bind_witness(pred.id, sku_id, line["attrs"])
                used.add(row_key)
                events.append(f"bind_witness:{pred.id}")
                break
    return events


def step_frame(obs: Observation, ledger: Ledger, ctx: StoreContext) -> FrameResult:
    """Judge one frame without a device: observe, guard, and (on PROCEED) ingest + evaluate.

    Replay uses this so offline results follow the same rules as run_cycle. Non-PROCEED
    verdicts are returned unchanged and touch neither the Ledger nor the context's lock.
    """
    ctx.observe(obs)
    dec = guard(obs, ledger, reobserve_done=True)
    if dec.verdict != VERDICT_PROCEED:
        return FrameResult(dec, [], False, {})
    events = ingest(obs, ledger, ctx)
    res: EvalResult = ledger.evaluate(frame_facts(obs, ledger, ctx))
    return FrameResult(dec, events, res.done, dict(res.predicates))


def _increment_target(obs: Observation, ledger: Ledger, verified: bool) -> dict[str, Any] | None:
    """A cart row whose "+1" would close a short class_count, or None.

    Only on a verified, attributable cart. A row must already exist (qty >= 1) and carry a
    clickable increment control. Adding a new row (qty 0) is the spec path, not this one.
    """
    if not verified:
        return None
    for pred in ledger.target.predicates:
        if pred.kind != "class_count":
            continue
        sku = ledger.bind.sku(_SLOT.search(pred.ref or "").group(1))
        matching = [line for line in obs.cart_lines if sku.matches(line.get("attrs") or {})]
        units = sum(int(line.get("qty") or 0) for line in matching)
        if units >= (pred.n or 0):
            continue
        for line in matching:
            if line.get("plus") and int(line.get("qty") or 0) >= 1:
                return line
    return None


def _row_key(line: dict[str, Any]) -> tuple[str, str]:
    # Same identity as ingest: name + normalized spec line.
    return (re.sub(r"\s+", "", line.get("name") or ""), line.get("spec") or "")


def _no_action_reason(obs: Observation, ledger: Ledger, ctx: StoreContext) -> str:
    if obs.cart_panel and obs.cart_consistent is True and not cart_attributable(ledger, ctx):
        locked = ledger.bind.locked.branch if ledger.bind.locked else None
        return (
            f"cart on screen is not attributable to the locked branch {locked!r} "
            f"(store context {ctx.branch!r}); return to Host"
        )
    if obs.cart_panel and obs.cart_consistent is True:
        return "class_count short and no matching cart row has a clickable +1; return to Host"
    return f"surface {obs.surface!r} has no M2 pick rule; return to Host"


def _ledger_snap(ledger: Ledger, obs: Observation | None = None) -> dict[str, Any]:
    """Compact before/after payload for journal transitions (M3)."""
    out: dict[str, Any] = {
        "seq": ledger.seq,
        "locked": ledger.bind.locked.to_dict() if ledger.bind.locked else None,
        "witness_ids": sorted(ledger.witnesses),
        "unbound_count": ledger.unbound_count,
    }
    if obs is not None:
        out["surface"] = obs.surface
        out["cart_panel"] = bool(obs.cart_panel)
        out["cart_consistent"] = obs.cart_consistent
    return out


def run_cycle(
    device: Device,
    ledger: Ledger,
    *,
    profile: Profile,
    density: float,
    limits: Limits = Limits(),
    reobserve_limit: int = 1,
    clock: Callable[[], float] = time.monotonic,
    ctx: StoreContext | None = None,
    on_transition: Callable[[dict[str, Any]], None] | None = None,
) -> CycleResult:
    """Run until a terminal status or the budget in ``limits`` is spent.

    The wall budget is checked before each step (a step in flight is not interrupted).
    Exhausting either budget returns ``BUDGET_EXHAUSTED`` (taskspec §9), never a silent stop.

    ``ctx`` is the store context of the task. A caller that runs the cycle in several calls
    (the store header first, the cart later) passes the same object each time; it is mutated.

    ``on_transition`` (M3): optional sink for each bound act with
    ``before`` / ``after`` / ``delta`` / ``witness`` (channel always bound).
    """
    steps: list[dict[str, Any]] = []
    t0 = clock()
    if ctx is None:
        ctx = StoreContext()
    pending: tuple[tuple[str, str], int] | None = None  # (row key, qty) before the last "+1" tap
    no_effect = 0

    def _emit(
        *,
        before: dict[str, Any],
        after: dict[str, Any],
        delta: dict[str, Any],
    ) -> None:
        if on_transition is None:
            return
        on_transition(
            {
                "bound": True,
                "channel": "og_run",
                "before": before,
                "after": after,
                "delta": delta,
                "witness": {k: w.to_dict() for k, w in ledger.witnesses.items()},
            }
        )

    for _ in range(limits.max_steps):
        elapsed = clock() - t0
        if elapsed >= limits.max_wall_s:
            return CycleResult(
                "BUDGET_EXHAUSTED",
                f"wall budget {limits.max_wall_s}s exhausted after {elapsed:.1f}s",
                steps,
            )
        xml, obs, dec = sense(
            device, ledger, profile=profile, density=density, reobserve_limit=reobserve_limit
        )
        ctx.observe(obs)
        before = _ledger_snap(ledger, obs)

        if dec.verdict == VERDICT_NEED_HUMAN:
            return CycleResult("NEED_HUMAN", dec.reason, steps)
        if dec.verdict == VERDICT_HANDOFF:
            return CycleResult("HANDOFF", dec.reason, steps)
        if dec.verdict == VERDICT_HALT:
            return CycleResult("HALT", dec.reason, steps)
        if dec.verdict == VERDICT_REJECT:
            return CycleResult("REJECT", dec.reason, steps)
        if dec.verdict == VERDICT_SCREENSHOT:
            shot = device.screenshot()
            return CycleResult("NEED_SCREENSHOT", f"{dec.reason} ({shot})", steps)

        if dec.verdict == VERDICT_PROCEED:
            events = ingest(obs, ledger, ctx)
            facts = frame_facts(obs, ledger, ctx)
            res = ledger.evaluate(facts)
            if res.done:
                _emit(
                    before=before,
                    after=_ledger_snap(ledger, obs),
                    delta={"verdict": dec.verdict, "ingest": events, "done": True},
                )
                return CycleResult("DONE", "target satisfied and cart verified on screen", steps)

            line = _increment_target(obs, ledger, facts["verified"])
            if line is None:
                steps.append({"surface": obs.surface, "verdict": dec.verdict, "ingest": events})
                return CycleResult("NO_ACTION", _no_action_reason(obs, ledger, ctx), steps)

            key = (_row_key(line), int(line["qty"]))
            if pending == key:
                # The last "+1" on this row left its qty unchanged. Re-observe once (no second tap,
                # so a late first tap cannot overshoot); a second unchanged frame stops the run.
                if no_effect >= 1:
                    return CycleResult("ESCALATE", f"+1 on {key[0][0]!r} did not change its qty", steps)
                no_effect += 1
                steps.append({"surface": obs.surface, "verdict": dec.verdict, "note": "+1 no effect; re-observe"})
                continue
            no_effect = 0
            act: Action = pick_increment(line, profile)
            if act.kind != "tap":
                return CycleResult("ESCALATE", act.reason, steps)
            device.tap(act.x, act.y)
            ledger.record_act("tap", act.affordance or "increment_plus", bound=True, note=obs.surface)
            pending = key
            step_row = {
                "surface": obs.surface,
                "verdict": dec.verdict,
                "act": act.affordance,
                "xy": [act.x, act.y],
                "row": key[0][0],
                "qty_before": key[1],
                "bound": True,
            }
            steps.append(step_row)
            _emit(
                before=before,
                after=_ledger_snap(ledger, obs),
                delta={
                    "verdict": dec.verdict,
                    "ingest": events,
                    "act": act.affordance,
                    "xy": [act.x, act.y],
                    "bound": True,
                },
            )
            continue

        # RECOVER: Pick chooses a visible control
        act = pick(xml, dec, profile)
        if act.kind == "give_up":
            ledger.record_act("none", "give_up", bound=True, note=act.reason)
            return CycleResult("ESCALATE", act.reason, steps)
        if act.kind == "tap":
            device.tap(act.x, act.y)
            ledger.record_act("tap", act.affordance or "unknown", bound=True, note=dec.surface)
            steps.append(
                {
                    "surface": dec.surface,
                    "verdict": dec.verdict,
                    "act": act.affordance,
                    "xy": [act.x, act.y],
                    "bound": True,
                }
            )
            _emit(
                before=before,
                after=_ledger_snap(ledger, obs),
                delta={
                    "verdict": dec.verdict,
                    "act": act.affordance,
                    "xy": [act.x, act.y],
                    "bound": True,
                },
            )
            continue
        return CycleResult("NO_ACTION", act.reason, steps)

    return CycleResult(
        "BUDGET_EXHAUSTED", f"no terminal state within {limits.max_steps} steps", steps
    )
