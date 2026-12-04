"""og cycle (M2): Sense -> Project -> Guard -> (Ingest) -> Pick -> Act -> ... until a terminal status.

Stdlib only. The device is injected (Protocol), so the loop is testable offline with
scripted XML. The cycle never sends system BACK/HOME: Pick only emits visible-control taps.

Terminal statuses:
- DONE            Ledger target satisfied and cart verified on screen (cart panel consistent)
- NEED_HUMAN      captcha / identity check
- HANDOFF         checkout surface reached (payment); the user taps pay themselves
- HALT            forbidden action or policy stop (no M2 guard rule produces it for checkout)
- REJECT          observed brand conflicts with bound brand (reject_no_bypass)
- NEED_SCREENSHOT xml empty twice, or unclassified surface: hand off to Grounder / screenshot
- ESCALATE        recovery found no safe affordance
- NO_ACTION       proceed, but this runtime (M2) has no Pick rule for this surface: return to Host
- MAX_STEPS       step budget exhausted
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
from mano_android_use.og.ledger import Ledger
from mano_android_use.og.pick import Action, pick
from mano_android_use.og.profile import Profile
from mano_android_use.og.project import Observation, entered_store, project_xml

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


def ingest(obs: Observation, ledger: Ledger) -> list[str]:
    """Update Ledger from a PROCEED observation. Returns the list of ledger events made."""
    events: list[str] = []
    brand = ledger.bind.brand

    # Lock only on a store the user is in. A store name on a list or search page is not evidence.
    store = entered_store(obs)
    if ledger.bind.locked is None and store and store["complete"] and brand.matches(store["brand"]):
        ledger.lock_store(f"{store['brand']}|{store['branch']}", store["brand"], store["branch"])
        events.append("lock_store")

    if ledger.bind.locked is not None and obs.cart_panel and obs.cart_consistent is True:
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


def _verified(obs: Observation) -> bool:
    return bool(obs.cart_panel and obs.cart_consistent is True)


def run_cycle(
    device: Device,
    ledger: Ledger,
    *,
    profile: Profile,
    density: float,
    limits: Limits = Limits(),
    reobserve_limit: int = 1,
    clock: Callable[[], float] = time.monotonic,
) -> CycleResult:
    """Run until a terminal status or the budget in ``limits`` is spent.

    The wall budget is checked before each step (a step in flight is not interrupted).
    Exhausting either budget returns ``BUDGET_EXHAUSTED`` (taskspec §9), never a silent stop.
    """
    steps: list[dict[str, Any]] = []
    t0 = clock()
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
            events = ingest(obs, ledger)
            facts = {
                "store_brand": (
                    entered_store(obs)["brand"] if entered_store(obs)
                    else (ledger.bind.locked.brand if ledger.bind.locked else None)
                ),
                "verified": _verified(obs),
                # Same observation as "verified": class_count is recomputed from it (taskspec 10.2).
                "cart_lines": obs.cart_lines,
            }
            res = ledger.evaluate(facts)
            if res.done:
                return CycleResult("DONE", "target satisfied and cart verified on screen", steps)
            steps.append({"surface": obs.surface, "verdict": dec.verdict, "ingest": events})
            return CycleResult("NO_ACTION", f"surface {obs.surface!r} has no M2 pick rule; return to Host", steps)

        # RECOVER: Pick chooses a visible control
        act: Action = pick(xml, dec, profile)
        if act.kind == "give_up":
            ledger.record_act("none", "give_up", bound=True, note=act.reason)
            return CycleResult("ESCALATE", act.reason, steps)
        if act.kind == "tap":
            device.tap(act.x, act.y)
            ledger.record_act("tap", act.affordance or "unknown", bound=True, note=dec.surface)
            steps.append({"surface": dec.surface, "verdict": dec.verdict, "act": act.affordance, "xy": [act.x, act.y]})
            continue
        return CycleResult("NO_ACTION", act.reason, steps)

    return CycleResult(
        "BUDGET_EXHAUSTED", f"no terminal state within {limits.max_steps} steps", steps
    )
