"""P4/P5 policy: who picks the next act (oas.md 3.4).

A ``Policy`` looks at one frame's ``PolicyContext`` and returns a ``Proposal`` (a candidate id, or
a point the Validator snaps to one), ``GiveUp`` (it says it cannot go on) or ``None`` (it has nothing
to propose here). It never touches the device and it has no way to change an obligation's status:
it can only change the screen. ``cycle.run_cycle`` hands every proposal to the Validator before
anything is executed; a refused proposal comes back as ``rejected`` on the next ``propose`` call of
the same frame.

``RulePolicy`` is the policy that was written into the cycle before P4, plus (P5) the spec-sheet
step, which is driven by readbacks and obligations only:

- A recovery candidate (Guard said RECOVER) is taken as is.
- On a spec sheet: if the sheet states a wrong value for a key it can state, choose the option that
  states the wanted value; once no open item is contradicted, confirm the add.
- On a verified cart that belongs to the locked branch: the first cart row, top to bottom, that has
  a "+1" control, at least one unit and serves a still-open item.
- Otherwise it has nothing to propose.

Stdlib only. No App literals.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

from mano_android_use.og.candidates import (
    RECOVER_PREFIX,
    ROLE_CART_PLUS,
    ROLE_OPTION_SELECT,
    Candidate,
    CandidateSet,
)
from mano_android_use.og.invariants import ROLE_CONFIRM_ADD
from mano_android_use.og.ledger import Ledger
from mano_android_use.og.obligation import Assessment, Obligation, Progress
from mano_android_use.og.profile import Profile
from mano_android_use.og.readback import MISMATCH, OptionReadback, temperature_of
from mano_android_use.og.validator import ActRecord, Proposal, Rejection

RULE_POLICY_ID = "rule"


@dataclass(frozen=True)
class GiveUp:
    """A policy's own statement that it cannot go on. The cycle escalates with ``reason``."""

    reason: str


@dataclass(frozen=True)
class PolicyContext:
    """What a policy may read for one frame. Nothing here is writable by the policy."""

    step: int
    surface: str
    candidates: CandidateSet
    ledger: Ledger
    obligations: Obligation
    assessment: Assessment | None = None  # None on a RECOVER frame (nothing was assessed)
    progress: Progress | None = None
    stalled: int = 0
    cart_ready: bool = False  # the cart on screen is verified and belongs to the locked branch
    rejected: tuple[tuple[str, tuple[Rejection, ...]], ...] = ()  # (candidate id or "", why) of this frame's earlier tries
    unsatisfied: tuple[str, ...] = ()
    info: tuple[tuple[str, Any], ...] = field(default=())
    # P5
    profile: Profile | None = None
    intent: str = ""  # the user's request as the TaskSpec kept it; for a model, never read by a rule
    options: Mapping[str, OptionReadback] = field(default_factory=dict)  # spec sheet readback per open item
    active_items: tuple[str, ...] | None = None  # items the open sheet was opened for; None = unknown
    recent: tuple[ActRecord, ...] = ()  # the acts executed so far, oldest first
    screenshot: Callable[[], str] | None = None  # path of a fresh screenshot; taken only when called

    @property
    def rejected_ids(self) -> frozenset[str]:
        return frozenset(cid for cid, _ in self.rejected if cid)


@runtime_checkable
class Policy(Protocol):
    policy_id: str

    def propose(self, ctx: PolicyContext) -> Proposal | GiveUp | None: ...


def _qty(c: Candidate) -> int:
    v = dict(c.info).get("qty")
    return v if isinstance(v, int) and not isinstance(v, bool) else 0


def _open_items(ctx: PolicyContext) -> Collection[str]:
    return ctx.unsatisfied


def _temperature_option(live: list[Candidate], want: Any, profile: Profile) -> Candidate | None:
    heads = set(profile.tokens["spec_temperature_headers"])
    for c in live:
        if c.role == ROLE_OPTION_SELECT and c.group in heads and temperature_of(c.label, profile) == want:
            return c
    return None


# Sheet key -> how to find the option that states the wanted value.
_OPTION_FOR_KEY: dict[str, Callable[[list[Candidate], Any, Profile], Candidate | None]] = {"ice": _temperature_option}


class RulePolicy:
    """The pre-P4 behaviour of ``run_cycle`` plus the spec-sheet step (readback-driven)."""

    policy_id = RULE_POLICY_ID

    def propose(self, ctx: PolicyContext) -> Proposal | GiveUp | None:
        tried = ctx.rejected_ids
        live = [c for c in ctx.candidates.candidates if c.id not in tried]
        for c in live:
            if c.role.startswith(RECOVER_PREFIX):
                return Proposal(candidate_id=c.id, rationale=f"recover: {c.label}", policy_id=self.policy_id)
        if ctx.options:
            return self._sheet(ctx, live)
        if not ctx.cart_ready:
            return None
        open_items = set(_open_items(ctx))
        for c in live:
            if c.role == ROLE_CART_PLUS and _qty(c) >= 1 and open_items.intersection(c.serves):
                return Proposal(
                    candidate_id=c.id,
                    rationale=f"+1 on {c.label!r}: serves {sorted(open_items.intersection(c.serves))}",
                    policy_id=self.policy_id,
                )
        return None

    def _sheet(self, ctx: PolicyContext, live: list[Candidate]) -> Proposal | None:
        ids = [i for i in (ctx.active_items if ctx.active_items is not None else ctx.unsatisfied) if i in ctx.options]
        if not ids or ctx.profile is None:
            return None
        reads = [ctx.options[i] for i in ids]
        if ctx.active_items is None and len({r.verdict == MISMATCH for r in reads}) > 1:
            return None  # which item the sheet is for is unknown and the items disagree: not ours to guess
        if all(r.verdict == MISMATCH for r in reads):
            wrong = {(k.key, k.want) for r in reads for k in r.checks if k.verdict == MISMATCH}
            if len(wrong) != 1:
                return None
            key, want = next(iter(wrong))
            pick = _OPTION_FOR_KEY.get(key)
            c = pick(live, want, ctx.profile) if pick else None
            if c is None:
                return None
            return Proposal(
                candidate_id=c.id, policy_id=self.policy_id,
                rationale=f"the sheet states {key}!={want}: choose {c.label!r} in {c.group!r}",
            )
        for c in live:
            if c.role == ROLE_CONFIRM_ADD:
                return Proposal(
                    candidate_id=c.id, policy_id=self.policy_id,
                    rationale=f"the sheet does not contradict {ids}: confirm the add",
                )
        return None
