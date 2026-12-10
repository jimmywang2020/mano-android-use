"""P6 ChainPolicy: the rule asks first, the model is the fallback (oas.md 4).

``ChainPolicy(rule, model)`` is itself a ``Policy``. The cycle does not know it is a chain: every
proposal, whichever tier made it, goes through the same Validator.

For one frame:

1. ``stalled >= stall_stop``: nothing the chain has tried moves the request. It gives up, and the
   reason names the leaf obligations still open and the last sheet readback (oas.md 3.8).
2. The rule is asked first, unless ``stalled >= stall_escalate`` (the rule keeps acting and nothing
   changes). A rule proposal is final: the model is never asked about a frame the rule answered.
3. Otherwise the model is asked. The reasons it is asked are (E1) the rule abstained, (E2) the
   rule's proposal was refused by the Validator (the rule does not repeat a refused candidate, so it
   abstains on the next ask of the same frame), (E3) the rule is stalled.
4. When the model cannot help (it gives up, its calls are spent, or two proposals of this frame were
   already refused) the chain abstains. The cycle then returns ``NO_ACTION`` and the Host carries
   on, exactly as it did before the model existed. The reason goes to the journal.

The chain keeps only run bookkeeping (how many times the model was asked, who answered each step);
which tier answers is a function of the context.

Stdlib only. No App literals.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from mano_android_use.og.policy import GiveUp, Policy, PolicyContext
from mano_android_use.og.readback import MISMATCH
from mano_android_use.og.validator import Proposal

TIER_RULE = "rule"
TIER_MODEL = "model"
TIER_NONE = "none"


@dataclass
class ChainPolicy:
    rule: Policy
    model: Policy
    stall_escalate: int = 2  # frames without any change after which the rule is not asked again
    stall_stop: int = 4  # frames without any change after which the chain gives up
    max_model_calls: int = 12  # how many times the model may be asked in one run
    max_refusals: int = 2  # proposals of one frame that may be refused before the chain abstains
    on_event: Callable[[dict[str, Any]], None] | None = None
    policy_id: str = "chain"
    model_calls: int = 0
    picks: list[tuple[int, str]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.stall_escalate < 1 or self.stall_stop <= self.stall_escalate:
            raise ValueError("need 1 <= stall_escalate < stall_stop")
        if self.max_model_calls < 0 or self.max_refusals < 1:
            raise ValueError("max_model_calls >= 0 and max_refusals >= 1")
        self.policy_id = f"chain:{getattr(self.rule, 'policy_id', 'rule')}+{getattr(self.model, 'policy_id', 'model')}"

    # -- the decision ---------------------------------------------------------------------------

    def propose(self, ctx: PolicyContext) -> Proposal | GiveUp | None:
        if ctx.stalled >= self.stall_stop:
            reason = self._no_progress(ctx)
            self._pick(ctx, TIER_NONE, reason)
            return GiveUp(reason)
        skip_rule = ctx.stalled >= self.stall_escalate
        if not skip_rule:
            got = self.rule.propose(ctx)
            if isinstance(got, Proposal):
                self._pick(ctx, TIER_RULE, "")
                return got
            # A rule that gave up is treated like a rule that abstained: the model may still help.
        why_model = "rule_stalled" if skip_rule else ("rule_refused" if ctx.rejected else "rule_abstained")
        return self._ask_model(ctx, why_model)

    def _ask_model(self, ctx: PolicyContext, why: str) -> Proposal | GiveUp | None:
        if len(ctx.rejected) >= self.max_refusals:
            return self._abstain(ctx, f"refused_{len(ctx.rejected)}_times")
        if self.model_calls >= self.max_model_calls:
            return self._abstain(ctx, f"model_calls_spent:{self.model_calls}/{self.max_model_calls}")
        self.model_calls += 1
        got = self.model.propose(ctx)  # an exception is the cycle's policy_error, not ours to hide
        if isinstance(got, Proposal):
            self._pick(ctx, TIER_MODEL, why)
            return got
        if isinstance(got, GiveUp):
            return self._abstain(ctx, f"model_gave_up:{got.reason}")
        return self._abstain(ctx, "model_abstained")

    def _abstain(self, ctx: PolicyContext, reason: str) -> None:
        self.notes.append(f"step {ctx.step}: {reason}")
        if self.on_event is not None:
            self.on_event({"event": "og_chain_abstain", "step": ctx.step, "policy_id": self.policy_id, "reason": reason})
        self._pick(ctx, TIER_NONE, reason)
        return None

    def _pick(self, ctx: PolicyContext, tier: str, why: str) -> None:
        self.picks.append((ctx.step, tier))
        if self.on_event is not None and tier != TIER_NONE:
            self.on_event({"event": "og_chain_pick", "step": ctx.step, "policy_id": self.policy_id,
                           "tier": tier, "why": why, "stalled": ctx.stalled, "model_calls": self.model_calls})

    @staticmethod
    def _no_progress(ctx: PolicyContext) -> str:
        open_leaves = list(ctx.unsatisfied)
        sheet = [
            f"{item}: {rb.verdict}" + ("".join(
                f" ({k.key}: wanted {k.want!r}, sheet says {k.got!r})" for k in rb.checks if k.verdict == MISMATCH
            ))
            for item, rb in ctx.options.items()
        ]
        return f"no_progress: stalled={ctx.stalled}; open={open_leaves}" + (f"; sheet={sheet}" if sheet else "")

    # -- what the run reports ---------------------------------------------------------------------

    def summary(self) -> dict[str, Any]:
        tiers = Counter(t for _, t in self.picks)
        return {
            "policy": "chain", "policy_id": self.policy_id, "model_calls": self.model_calls,
            "tiers": {TIER_RULE: tiers[TIER_RULE], TIER_MODEL: tiers[TIER_MODEL], TIER_NONE: tiers[TIER_NONE]},
            "notes": list(self.notes),
        }
