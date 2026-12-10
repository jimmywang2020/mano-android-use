"""P4 policy: who picks the next act (oas.md 3.4).

A ``Policy`` looks at one frame's ``PolicyContext`` and returns a ``Proposal`` (a candidate id, or
a point the Validator snaps to one) or ``None`` to abstain. It never touches the device and it has
no way to change an obligation's status: it can only change the screen. ``cycle.run_cycle`` hands
every proposal to the Validator before anything is executed; a refused proposal comes back as
``rejected`` on the next ``propose`` call of the same frame.

``RulePolicy`` is the policy that was written into the cycle before P4, moved here without a change
in behaviour:

- A recovery candidate (Guard said RECOVER) is taken as is.
- On a verified cart that belongs to the locked branch: the first cart row, top to bottom, that has
  a "+1" control, at least one unit and serves a still-open item.
- Otherwise it abstains.

Stdlib only. No App literals.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

from mano_android_use.og.candidates import RECOVER_PREFIX, ROLE_CART_PLUS, Candidate, CandidateSet
from mano_android_use.og.ledger import Ledger
from mano_android_use.og.obligation import Assessment, Obligation, Progress
from mano_android_use.og.validator import Proposal, Rejection

RULE_POLICY_ID = "rule"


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

    @property
    def rejected_ids(self) -> frozenset[str]:
        return frozenset(cid for cid, _ in self.rejected if cid)


@runtime_checkable
class Policy(Protocol):
    policy_id: str

    def propose(self, ctx: PolicyContext) -> Proposal | None: ...


def _qty(c: Candidate) -> int:
    v = dict(c.info).get("qty")
    return v if isinstance(v, int) and not isinstance(v, bool) else 0


def _open_items(ctx: PolicyContext) -> Collection[str]:
    return ctx.unsatisfied


class RulePolicy:
    """The pre-P4 behaviour of ``run_cycle`` as a policy (recovery tap, "+1" on a short cart row)."""

    policy_id = RULE_POLICY_ID

    def propose(self, ctx: PolicyContext) -> Proposal | None:
        tried = ctx.rejected_ids
        live = [c for c in ctx.candidates.candidates if c.id not in tried]
        for c in live:
            if c.role.startswith(RECOVER_PREFIX):
                return Proposal(candidate_id=c.id, rationale=f"recover: {c.label}", policy_id=self.policy_id)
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
