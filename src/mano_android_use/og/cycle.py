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

P4: the act is chosen by a ``Policy`` (policy.py) among the frame's candidates (candidates.py) and
passes the Validator (validator.py) before anything touches the device. ``RulePolicy`` reproduces
the pre-P4 behaviour. ``assess`` (obligation.py) runs next to ``Ledger.evaluate`` as a shadow: its
disagreements are journaled and decide nothing, unless ``strict_done`` is set.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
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
from mano_android_use.og.candidates import (
    ACTION_SWIPE,
    ACTION_TAP,
    ACTION_TYPE,
    RECOVER_PREFIX,
    ROLE_CART_PLUS,
    ROLE_ITEM_OPEN_SPEC,
    Candidate,
    CandidateSet,
    candidates_for,
)
from mano_android_use.og.ledger import EvalResult, Ledger
from mano_android_use.og.oas import KIND_SPEC_SHEET, ObjNode, project_screen
from mano_android_use.og.obligation import (
    STATUS_SATISFIED,
    Assessment,
    Progress,
    ProgressTracker,
    assess,
    evidence_from_facts,
    obligations_of,
    progress_of,
    screen_fingerprint,
)
from mano_android_use.og.policy import GiveUp, Policy, PolicyContext, RulePolicy
from mano_android_use.og.profile import Profile
from mano_android_use.og.project import Observation, StoreContext, entered_store, project_xml
from mano_android_use.og.readback import OptionReadback, option_readback
from mano_android_use.og.validator import (
    RULE_BUDGET_STEPS,
    RULE_BUDGET_WALL,
    ActRecord,
    BudgetState,
    Proposal,
    ValidationContext,
    Verdict,
    policy_event,
    validate,
)

_SLOT = re.compile(r"slot=(\w+)")


class Device(Protocol):
    """What the cycle needs. ``swipe(x1, y1, x2, y2)`` and ``type_text(text)`` are optional: a device
    without them cannot carry out a swipe or typing candidate, and the cycle escalates instead."""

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


def _clean(name: str | None) -> str:
    return re.sub(r"\s+", "", name or "")


def _cart_key(c: Candidate) -> tuple[tuple[str, str], int]:
    """Identity of the cart row a ``cart.plus`` candidate belongs to, plus its qty (same key as ingest)."""
    info = dict(c.info)
    return (_clean(c.label), info.get("spec") or ""), int(info.get("qty") or 0)


def _affordance(role: str) -> str:
    """Journal name of an act: what the pre-P4 cycle called it."""
    if role.startswith(RECOVER_PREFIX):
        return role[len(RECOVER_PREFIX):]
    return "increment_plus" if role == ROLE_CART_PLUS else role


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


MAX_POLICY_RETRIES = 2  # a refused proposal is returned to the policy this many times


@dataclass(frozen=True)
class _Outcome:
    kind: str  # "act" | "abstain" | "fail"
    verdict: Verdict | None = None
    status: str = ""
    reason: str = ""


def _deviations(a: Assessment) -> list[str]:
    return [f"{x.id}:{','.join(x.deviation)}" for x in a.walk() if x.deviation]


def _assess_frame(
    xml: str,
    obs: Observation,
    ledger: Ledger,
    facts: dict[str, Any],
    tracker: ProgressTracker,
    *,
    profile: Profile,
    density: float,
) -> tuple[Assessment, Progress, int, ObjNode]:
    root = obligations_of(ledger)
    a = assess(root, ledger, evidence_from_facts(facts), profile)
    progress = progress_of(a)
    tree = project_screen(xml, profile, density=density, obs=obs)
    return a, progress, tracker.observe(progress, screen_fingerprint(tree)), tree


def _sheet_options(
    tree: ObjNode | None, ledger: Ledger, open_items: tuple[str, ...], profile: Profile
) -> dict[str, OptionReadback]:
    """What the open spec sheet says about each open item (empty when no sheet is open)."""
    sheet = next((c for c in (tree.children if tree else ()) if c.kind == KIND_SPEC_SHEET), None)
    if sheet is None:
        return {}
    slots = {o.id: o.slot for o in obligations_of(ledger).children if o.slot}
    return {i: option_readback(sheet, ledger.bind.sku(slots[i]), profile) for i in open_items if i in slots}


def _negotiate(
    policy: Policy,
    base: PolicyContext,
    make_vctx: Callable[[], ValidationContext],
    emit: Callable[[dict[str, Any]], None],
) -> _Outcome:
    """Ask the policy until a proposal passes the Validator, it abstains, or the retries are spent."""
    rejected: list[tuple[str, tuple[Any, ...]]] = []
    for _ in range(1 + MAX_POLICY_RETRIES):
        ctx = replace(base, rejected=tuple(rejected))
        try:
            prop = policy.propose(ctx)
        except Exception as exc:  # a policy is untrusted code: its failure is an outcome, not a crash
            emit({"event": "og_policy_error", "step": base.step, "policy_id": getattr(policy, "policy_id", ""),
                  "error": f"{type(exc).__name__}: {exc}"})
            return _Outcome("fail", status="ESCALATE", reason=f"policy_error:{type(exc).__name__}: {exc}")
        if prop is None:
            emit({"event": "og_policy_abstain", "step": base.step, "policy_id": getattr(policy, "policy_id", ""),
                  "tried": [cid for cid, _ in rejected]})
            return _Outcome("abstain")
        if isinstance(prop, GiveUp):
            emit({"event": "og_policy_give_up", "step": base.step, "policy_id": getattr(policy, "policy_id", ""),
                  "reason": prop.reason})
            return _Outcome("fail", status="ESCALATE", reason=f"policy_gave_up:{prop.reason}")
        if not isinstance(prop, Proposal):
            return _Outcome("fail", status="ESCALATE", reason=f"policy_error:proposal is a {type(prop).__name__}")
        verdict = validate(prop, make_vctx())
        emit(policy_event(base.step, prop, verdict))
        if verdict.ok:
            return _Outcome("act", verdict)
        rules = [r.rule for r in verdict.rejections]
        if RULE_BUDGET_STEPS in rules or RULE_BUDGET_WALL in rules:
            return _Outcome("fail", status="BUDGET_EXHAUSTED", reason="; ".join(r.detail for r in verdict.rejections))
        cid = verdict.candidate.id if verdict.candidate else (prop.candidate_id or "")
        rejected.append((cid, verdict.rejections))
    seen = list(dict.fromkeys(r.rule for _, why in rejected for r in why))
    return _Outcome("fail", status="ESCALATE", reason="policy_rejected:" + ",".join(seen))


def _execute(device: Any, c: Candidate, text: str | None) -> str | None:
    """Carry out one validated candidate. Returns why the device cannot, or None when it did."""
    if c.action == ACTION_TAP and c.xy:
        device.tap(*c.xy)
        return None
    if c.action == ACTION_SWIPE and c.swipe:
        fn = getattr(device, "swipe", None)
        if fn is None:
            return "device has no swipe"
        fn(*c.swipe)
        return None
    if c.action == ACTION_TYPE and c.xy and text is not None:
        fn = getattr(device, "type_text", None)
        if fn is None:
            return "device has no type_text"
        device.tap(*c.xy)
        fn(text)
        return None
    return f"candidate {c.id} ({c.role}) has no executable form"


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
    policy: Policy | None = None,
    on_event: Callable[[dict[str, Any]], None] | None = None,
    strict_done: bool = False,
    intent: str = "",
) -> CycleResult:
    """Run until a terminal status or the budget in ``limits`` is spent.

    The wall budget is checked before each step (a step in flight is not interrupted).
    Exhausting either budget returns ``BUDGET_EXHAUSTED`` (taskspec §9), never a silent stop.

    ``ctx`` is the store context of the task. A caller that runs the cycle in several calls
    (the store header first, the cart later) passes the same object each time; it is mutated.

    ``on_transition`` (M3): optional sink for each bound act with
    ``before`` / ``after`` / ``delta`` / ``witness`` (channel always bound).

    ``policy`` (P4) picks the act among the frame's candidates; default ``RulePolicy``. Every
    proposal passes the Validator; a refused one is returned to the policy up to
    ``MAX_POLICY_RETRIES`` times, then the run escalates. ``on_event`` receives the policy, assess
    and candidate events (journal rows). ``intent`` is the user's request, shown to a model policy
    and read by no rule. ``strict_done`` (default off): DONE also needs
    ``assess`` to be complete; with it off, a disagreement is only journaled.
    """
    steps: list[dict[str, Any]] = []
    t0 = clock()
    if ctx is None:
        ctx = StoreContext()
    pol: Policy = policy if policy is not None else RulePolicy()
    pending: tuple[tuple[str, str], int] | None = None  # (row key, qty) before the last "+1" tap
    no_effect = 0
    tracker = ProgressTracker()
    recent: list[ActRecord] = []
    acts_done = 0
    sheet_for: tuple[str, ...] | None = None  # the items the open spec sheet was opened for

    def _event(row: dict[str, Any]) -> None:
        if on_event is not None:
            on_event(row)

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

    for step_no in range(1, limits.max_steps + 1):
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

        events: list[str] = []
        facts: dict[str, Any] = {}
        assessment: Assessment | None = None
        progress: Progress | None = None
        stalled = 0
        tree: ObjNode | None = None
        if dec.verdict == VERDICT_PROCEED:
            events = ingest(obs, ledger, ctx)
            facts = frame_facts(obs, ledger, ctx)
            res = ledger.evaluate(facts)
            try:  # shadow: an instrument must not change what the run does
                assessment, progress, stalled, tree = _assess_frame(
                    xml, obs, ledger, facts, tracker, profile=profile, density=density
                )
            except Exception as exc:
                _event({"event": "og_assess_error", "step": step_no, "error": f"{type(exc).__name__}: {exc}"})
            if assessment is not None and progress is not None:
                _event({
                    "event": "og_assess", "step": step_no, "surface": obs.surface,
                    "ledger_done": res.done, "assess_complete": progress.complete,
                    "agree": res.done == progress.complete, "deviations": _deviations(assessment),
                    "progress": {"satisfied": progress.satisfied, "leaves": progress.leaves,
                                 "units": f"{progress.units_have}/{progress.units_need}",
                                 "conflicts": progress.conflicts},
                    "stalled": stalled,
                })
            if res.done:
                if strict_done and progress is not None and not progress.complete:
                    return CycleResult(
                        "ESCALATE",
                        "strict_done: the Ledger is satisfied but assess is not: "
                        + "; ".join(_deviations(assessment) if assessment else []),
                        steps,
                    )
                _emit(
                    before=before,
                    after=_ledger_snap(ledger, obs),
                    delta={"verdict": dec.verdict, "ingest": events, "done": True},
                )
                return CycleResult("DONE", "target satisfied and cart verified on screen", steps)

        # Candidates are the only legal action space; the policy chooses, the Validator decides.
        unsatisfied: tuple[str, ...] = ()
        if assessment is not None:
            unsatisfied = tuple(x.id for x in assessment.children if x.kind == "item" and x.status != STATUS_SATISFIED)
        options = _sheet_options(tree, ledger, unsatisfied, profile) if assessment is not None else {}
        if not options:
            sheet_for = None
        cset: CandidateSet = candidates_for(
            xml, profile, ledger, density=density, unsatisfied=unsatisfied if assessment is not None else None
        )
        _event({
            "event": "og_candidates", "step": step_no, "surface": cset.surface, "verdict": cset.verdict,
            "n": len(cset.candidates), "blocked": cset.blocked, "withheld": list(cset.withheld),
        })
        store = entered_store(obs)
        base = PolicyContext(
            step=step_no, surface=obs.surface, candidates=cset, ledger=ledger,
            obligations=obligations_of(ledger), assessment=assessment, progress=progress, stalled=stalled,
            cart_ready=bool(facts.get("verified")), unsatisfied=unsatisfied,
            profile=profile, intent=intent, options=options, active_items=sheet_for if options else None,
            recent=tuple(recent), screenshot=device.screenshot,
        )

        def _vctx() -> ValidationContext:
            # ``elapsed`` is the reading taken at the top of the step: the clock is read once per step.
            return ValidationContext(
                candidates=cset, ledger=ledger,
                budget=BudgetState(limits.max_steps, limits.max_wall_s, acts_done, elapsed),
                brand=store["brand"] if store else None,
                progress=progress, stalled=stalled, recent=tuple(recent),
                active_items=base.active_items, options=options,
            )

        out = _negotiate(pol, base, _vctx, _event)
        if out.kind == "fail":
            return CycleResult(out.status, out.reason, steps)

        if out.kind == "abstain":
            if dec.verdict == VERDICT_PROCEED:
                steps.append({"surface": obs.surface, "verdict": dec.verdict, "ingest": events})
                return CycleResult("NO_ACTION", _no_action_reason(obs, ledger, ctx), steps)
            reason = cset.blocked or "no safe recovery act"
            ledger.record_act("none", "give_up", bound=True, note=reason)
            return CycleResult("ESCALATE", reason, steps)

        assert out.verdict is not None and out.verdict.candidate is not None
        cand = out.verdict.candidate
        row: dict[str, Any] = {}
        if cand.role == ROLE_CART_PLUS:
            key = _cart_key(cand)
            if pending == key:
                # The last "+1" on this row left its qty unchanged. Re-observe once (no second tap,
                # so a late first tap cannot overshoot); a second unchanged frame stops the run.
                if no_effect >= 1:
                    return CycleResult("ESCALATE", f"+1 on {key[0][0]!r} did not change its qty", steps)
                no_effect += 1
                _event({"event": "og_act_skipped", "step": step_no, "candidate_id": cand.id,
                        "reason": "+1 no effect; re-observe"})
                steps.append({"surface": obs.surface, "verdict": dec.verdict, "note": "+1 no effect; re-observe"})
                continue
            no_effect = 0
            pending = key
            row = {"row": key[0][0], "qty_before": key[1]}
        why_not = _execute(device, cand, out.verdict.text)
        if why_not is not None:
            return CycleResult("ESCALATE", why_not, steps)
        acts_done += 1
        recent.append(ActRecord(cand.role, cand.xy, progress, cand.label))
        if cand.role == ROLE_ITEM_OPEN_SPEC:
            sheet_for = cand.serves or None
        affordance = _affordance(cand.role)
        kind = {ACTION_TAP: "tap", ACTION_SWIPE: "swipe", ACTION_TYPE: "type"}[cand.action]
        ledger.record_act(kind, affordance, bound=True, note=obs.surface)
        xy = list(cand.xy) if cand.xy else None
        steps.append(
            {"surface": obs.surface, "verdict": dec.verdict, "act": affordance, "xy": xy, **row, "bound": True}
        )
        _emit(
            before=before,
            after=_ledger_snap(ledger, obs),
            delta={
                "verdict": dec.verdict,
                **({"ingest": events} if dec.verdict == VERDICT_PROCEED else {}),
                "act": affordance, "xy": xy, "bound": True,
            },
        )

    return CycleResult(
        "BUDGET_EXHAUSTED", f"no terminal state within {limits.max_steps} steps", steps
    )
