"""P3 Validator: every proposal passes here before anything touches the device (oas.md 3.5).

A policy returns a ``Proposal``: a candidate id (or, for a model that can only point, a screen
point) and, for a typing act, a text. ``validate`` answers with a ``Verdict``. Rejections are
returned, never raised, and ``policy_event`` turns each verdict into a journal event, so a refused
proposal is on the record.

Order of checks:

1. Resolve the proposal. A point is snapped to the nearest tap candidate; beyond the tolerance it
   is refused. An id outside the frame's candidate set is refused and nothing else is checked.
   A point at least as close to a withheld (commit) control as to the candidate it would snap to is refused.
2. ``commit`` is refused outright (it is never generated; this is the second lock).
3. Typing: the text must be one of the candidate's ``text_options``; other acts carry no text.
4. Invariants (invariants.py). Unknown readings never violate, except for a removal (it needs a stated conflict).
5. Budget: steps, wall clock, at most ``MAX_SCROLLS_IN_ROW`` scrolls in a row once the progress and
   the screen have stopped changing, and at most ``MAX_REPEAT`` identical acts at the same (known) progress.

Checks 2 to 5 all run and all their rejections are reported together.

Stdlib only. No App literals.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from mano_android_use.og.candidates import (
    ACTION_TYPE,
    EFFECT_COMMIT,
    SCROLL_ROLES,
    Candidate,
    CandidateSet,
)
from mano_android_use.og.invariants import ADD_ROLES, SHEET_ADD_ROLES, Probe, check_invariants
from mano_android_use.og.ledger import Ledger
from mano_android_use.og.obligation import Progress
from mano_android_use.og.readback import MISMATCH, OptionReadback

MAX_SCROLLS_IN_ROW = 2
MAX_REPEAT = 2
SNAP_FRAC = 0.05  # a proposed point must be within 5% of the screen width of a candidate

RULE_NOT_IN_SET = "not_in_set"
RULE_NO_TARGET = "no_target"
RULE_SNAP_TOO_FAR = "snap_too_far"
RULE_COMMIT = "commit_refused"
RULE_NEAR_COMMIT = "near_commit"
RULE_TEXT_NOT_ALLOWED = "text_not_allowed"
RULE_TEXT_UNEXPECTED = "text_unexpected"
RULE_BUDGET_STEPS = "budget_steps"
RULE_BUDGET_WALL = "budget_wall"
RULE_SCROLL_CAP = "scroll_cap"
RULE_REPEAT_CAP = "repeat_cap"
RULE_INVARIANT = "invariant:"


@dataclass(frozen=True)
class Proposal:
    candidate_id: str | None = None
    xy: tuple[int, int] | None = None  # used only when there is no candidate_id
    text: str | None = None
    rationale: str = ""  # journal only; never read by a rule
    policy_id: str = ""
    usage: tuple[tuple[str, Any], ...] = ()  # model id, tokens, latency


@dataclass(frozen=True)
class ActRecord:
    """One executed act, as the Validator needs to remember it."""

    role: str
    xy: tuple[int, int] | None
    progress: Progress | None
    label: str = ""  # what the screen called the target; journals and prompts only


@dataclass(frozen=True)
class BudgetState:
    max_steps: int
    max_wall_s: float
    steps_used: int = 0
    elapsed_s: float = 0.0


@dataclass(frozen=True)
class ValidationContext:
    candidates: CandidateSet
    ledger: Ledger
    budget: BudgetState
    brand: str | None = None  # the brand the frame supports, if any
    progress: Progress | None = None
    stalled: int = 0  # ProgressTracker.stalled for this frame
    recent: tuple[ActRecord, ...] = ()
    active_items: tuple[str, ...] | None = None  # item obligations the open sheet is for; None = unknown
    options: Mapping[str, OptionReadback] = field(default_factory=dict)  # sheet readback per item id


@dataclass(frozen=True)
class Rejection:
    rule: str
    detail: str


@dataclass(frozen=True)
class Verdict:
    ok: bool
    candidate: Candidate | None
    rejections: tuple[Rejection, ...] = ()
    text: str | None = None
    snapped: bool = False


def snap(cset: CandidateSet, xy: tuple[int, int], *, tolerance_frac: float | None = None) -> Candidate | None:
    """The nearest candidate that has a point, if it is within the tolerance (a fraction of the width)."""
    tolerance = SNAP_FRAC if tolerance_frac is None else tolerance_frac
    width = cset.size[0]
    best: tuple[float, str, Candidate] | None = None
    for c in cset.candidates:
        if c.xy is None:
            continue
        d = math.dist(c.xy, xy)
        if best is None or (d, c.id) < (best[0], best[1]):
            best = (d, c.id, c)
    if best is None or not width or best[0] > tolerance * width:
        return None
    return best[2]


def _resolve(p: Proposal, ctx: ValidationContext) -> tuple[Candidate | None, bool, Rejection | None]:
    cset = ctx.candidates
    if p.candidate_id is not None:
        c = cset.get(p.candidate_id)
        if c is None:
            where = cset.blocked or f"{len(cset.candidates)} candidates"
            return None, False, Rejection(RULE_NOT_IN_SET, f"{p.candidate_id!r} is not in this frame's set ({where})")
        return c, False, None
    if p.xy is None:
        return None, False, Rejection(RULE_NO_TARGET, "a proposal needs a candidate id or a point")
    c = snap(cset, p.xy)
    if c is None:
        return None, False, Rejection(RULE_SNAP_TOO_FAR, f"{list(p.xy)} is not near any candidate")
    if c.xy is not None and any(math.dist(w, p.xy) <= math.dist(c.xy, p.xy) for w in cset.withheld_xy):
        # The point is at least as close to a control that is never offered (checkout) as to the candidate
        # it would snap to: that is not an aim at the candidate.
        return None, False, Rejection(RULE_NEAR_COMMIT, f"{list(p.xy)} is nearer to a withheld control than to {c.role}")
    return c, True, None


def _option_for(c: Candidate, ctx: ValidationContext) -> OptionReadback | None:
    if c.role not in SHEET_ADD_ROLES or not ctx.options:
        return None
    ids = ctx.active_items if ctx.active_items is not None else tuple(ctx.options)
    reads = [ctx.options[i] for i in ids if i in ctx.options]
    if not reads:
        return None
    bad = [r for r in reads if r.verdict == MISMATCH]
    return bad[0] if len(bad) == len(reads) else next(r for r in reads if r.verdict != MISMATCH)


def _serves(c: Candidate, ctx: ValidationContext) -> tuple[str, ...] | None:
    if c.role in SHEET_ADD_ROLES:
        return ctx.active_items
    if c.role in ADD_ROLES:
        return c.serves
    return None


def _budget(c: Candidate, ctx: ValidationContext) -> list[Rejection]:
    out: list[Rejection] = []
    b = ctx.budget
    if b.steps_used >= b.max_steps:
        out.append(Rejection(RULE_BUDGET_STEPS, f"{b.steps_used}/{b.max_steps} steps used"))
    if b.elapsed_s >= b.max_wall_s:
        out.append(Rejection(RULE_BUDGET_WALL, f"{b.elapsed_s:.0f}s of {b.max_wall_s:.0f}s used"))
    if c.role in SCROLL_ROLES:
        run = 0
        for r in reversed(ctx.recent):
            if r.role not in SCROLL_ROLES:
                break
            run += 1
        if run >= MAX_SCROLLS_IN_ROW and ctx.stalled >= MAX_SCROLLS_IN_ROW:
            out.append(Rejection(RULE_SCROLL_CAP, f"{run} scrolls in a row and the screen has not changed"))
    # Only where progress is known: on a frame that was not assessed (a recovery page) the step budget bounds repeats.
    same = sum(1 for r in ctx.recent if r.role == c.role and r.xy == c.xy and r.progress == ctx.progress)
    if ctx.progress is not None and same >= MAX_REPEAT:
        out.append(Rejection(RULE_REPEAT_CAP, f"{same} identical acts without progress"))
    return out


def validate(p: Proposal, ctx: ValidationContext) -> Verdict:
    c, snapped, bad = _resolve(p, ctx)
    if bad is not None or c is None:
        return Verdict(False, None, (bad,) if bad else ())
    rej: list[Rejection] = []
    if c.effect == EFFECT_COMMIT:
        rej.append(Rejection(RULE_COMMIT, f"{c.role} commits; the user does that step"))
    if c.action == ACTION_TYPE:
        if p.text is None or p.text not in c.text_options:
            rej.append(Rejection(RULE_TEXT_NOT_ALLOWED, f"text {p.text!r} is not one of {list(c.text_options)}"))
    elif p.text is not None:
        rej.append(Rejection(RULE_TEXT_UNEXPECTED, f"{c.role} takes no text"))
    probe = Probe(
        brand=ctx.brand, effect=c.effect, role=c.role, option=_option_for(c, ctx),
        serves=_serves(c, ctx), target_brand=c.target_brand,
        conflicts=None if ctx.progress is None else ctx.progress.conflicts,
    )
    rej.extend(Rejection(RULE_INVARIANT + v.invariant, v.detail) for v in check_invariants(ctx.ledger, probe))
    rej.extend(_budget(c, ctx))
    return Verdict(not rej, c, tuple(rej), text=p.text if c.action == ACTION_TYPE else None, snapped=snapped)


def policy_event(step: int, proposal: Proposal, verdict: Verdict) -> dict[str, Any]:
    """The journal event of one proposal. Field set is final in P4; the names are stable now."""
    c = verdict.candidate
    return {
        "event": "og_policy_propose" if verdict.ok else "og_policy_reject",
        "step": step,
        "policy_id": proposal.policy_id,
        "candidate_id": c.id if c else proposal.candidate_id,
        "role": c.role if c else None,
        "effect": c.effect if c else None,
        "snapped": verdict.snapped,
        "text": verdict.text,
        "rules": [r.rule for r in verdict.rejections],
        "details": [r.detail for r in verdict.rejections],
        "rationale": proposal.rationale,
        "usage": dict(proposal.usage),
    }
