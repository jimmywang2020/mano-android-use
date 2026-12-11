"""P5 ModelPolicy: a model chooses among the frame's candidates (oas.md 4).

The model never gets a free action space. It sees the user's request, the obligations with what is
still short, what the open spec sheet says, the last acts, why earlier tries were refused, and the
list of candidates; in ``id`` mode it also sees the screenshot with every candidate numbered. It
answers with one number. Whatever it answers goes through the Validator like any other proposal.

Modes:

- ``id``    the model picks a candidate number (``{"som": 7}``). No pixels.
- ``point`` the model points (``{"action":"click","coordinate":[x,y]}`` normalized 0..1000) and is
            told no candidates; the Validator snaps the point to a candidate or refuses it.

This module is stdlib only and never talks to a network: the model sits behind the ``Chooser``
protocol (adapters live outside ``og``). An unreadable or out-of-range answer becomes a proposal
with no target, so the Validator records it and the cycle's normal retry applies. A model that
cannot be reached becomes ``GiveUp``, and so does a surface that is not on ``send_surfaces``. A recovery candidate (Guard said RECOVER) is taken without
asking the model: there is only one and it is not a decision.

No App literals: every label in a prompt comes from the frame or the Ledger.
"""

from __future__ import annotations

import json
import re
import dataclasses
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

from mano_android_use.og.candidates import (
    ACTION_SWIPE,
    ACTION_TYPE,
    EFFECT_REMOVE,
    RECOVER_PREFIX,
    SCROLL_ROLES,
    Candidate,
)
from mano_android_use.og.obligation import KIND_ITEM, KIND_STORE
from mano_android_use.og.policy import GiveUp, PolicyContext
from mano_android_use.og.validator import Proposal

MODE_ID = "id"
MODE_POINT = "point"
RECENT_ACTS = 3

REPLY_ID = "id"
REPLY_POINT = "point"
REPLY_GIVE_UP = "give_up"
REPLY_INVALID = "invalid"

SYSTEM_ID = (
    "You choose the next action of an Android agent. You are given the user's request, what is still "
    "missing, and a numbered list of the only actions that are allowed on this screen. The same "
    "numbers are drawn on the screenshot. Answer with exactly one JSON object and nothing else:\n"
    '{"action": "click", "som": <number from the list>, "text": "<only when the action types text>", "why": "<short>"}\n'
    'or {"action": "terminate", "status": "failure", "why": "<short>"} when no listed action moves the request forward.\n'
    "Never invent a number and never answer with coordinates: the number is the answer, even when the "
    "target is a scroll or a text field. Payment and order submission are not "
    "in the list and are not yours to do."
)

SYSTEM_POINT = (
    "You choose the next tap of an Android agent. You are given the user's request and what is still "
    "missing. Answer with exactly one JSON object and nothing else:\n"
    '{"action":"click","coordinate":[x,y]}  // x,y normalized 0..1000\n'
    'or {"action":"terminate","status":"failure"} when nothing on this screen moves the request forward.\n'
    "Never tap payment or order submission."
)


@dataclass(frozen=True)
class Prompt:
    system: str
    user: str


@dataclass(frozen=True)
class ChooserReply:
    text: str  # the raw answer, kept for the journal
    action: dict[str, Any] | None = None  # the answer parsed by the adapter, when it can
    usage: tuple[tuple[str, Any], ...] = ()  # model, prompt_tokens, completion_tokens, latency_ms, cached


class ChooserError(Exception):
    """The model could not be asked or did not answer (network, budget, timeout).

    ``usage`` is what a call that reached the model before failing already cost, so a budget can still count it.
    """

    def __init__(self, message: str = "", usage: tuple = ()) -> None:
        super().__init__(message)
        self.usage = usage


class Chooser(Protocol):
    chooser_id: str

    def choose(self, prompt: Prompt, image: str | None, shown: Sequence[Candidate]) -> ChooserReply: ...


Marker = Callable[[str, Sequence[Candidate], tuple[int, int]], str]  # image, shown, XML screen size -> marked image


# ---------------------------------------------------------------------------
# numbering
# ---------------------------------------------------------------------------

_CID = re.compile(r"^c?0*(\d+)$", re.IGNORECASE)


def number_of(cid: str) -> int:
    m = _CID.match(cid)
    if m is None:
        raise ValueError(f"candidate id {cid!r} has no number")
    return int(m.group(1))


def id_from(value: Any, shown: Sequence[Candidate]) -> str | None:
    """The shown candidate a model's number or id names, or None. Never creates an id."""
    if isinstance(value, bool) or value is None:
        return None
    m = _CID.match(str(value).strip())
    if m is None:
        return None
    n = int(m.group(1))
    return next((c.id for c in shown if number_of(c.id) == n), None)


# ---------------------------------------------------------------------------
# prompt
# ---------------------------------------------------------------------------

_ROLE_RANK = (
    ("option", 0), ("cart.confirm_add", 0), ("sheet", 1), ("item.open_spec", 2), ("item.plus", 2),
    ("cart.plus", 2), ("item.open", 3), ("store.enter", 3), ("search", 3), ("text", 3), ("cart", 4),
)


def _rank(c: Candidate) -> int:
    if c.role.startswith(RECOVER_PREFIX):
        return -1
    if c.role in SCROLL_ROLES:
        return 9
    base = next((r for prefix, r in _ROLE_RANK if c.role.startswith(prefix)), 5)
    return base - (1 if c.serves else 0)


def shown_candidates(cands: Sequence[Candidate], limit: int) -> tuple[list[Candidate], int]:
    """At most ``limit`` candidates, the most useful first kept; returns them in screen order and the number cut."""
    if len(cands) <= limit:
        return list(cands), 0
    keep = sorted(cands, key=lambda c: (_rank(c), c.id))[:limit]
    return sorted(keep, key=lambda c: c.id), len(cands) - limit


def _pairs(pairs: Sequence[tuple[str, Any]]) -> str:
    return ", ".join(f"{k}={v!r}" for k, v in pairs)


def _obligation_lines(ctx: PolicyContext) -> list[str]:
    status = {a.id: a for a in ctx.assessment.walk()} if ctx.assessment else {}
    out: list[str] = []
    for ob in ctx.obligations.children:
        a = status.get(ob.id)
        state = f"{a.status}" + (f" ({', '.join(a.deviation)})" if a and a.deviation else "") if a else "unknown"
        if ob.kind == KIND_ITEM:
            out.append(f"- item {ob.id}: {ob.n} x [{_pairs(ob.pattern)}] - {state}")
        elif ob.kind == KIND_STORE:
            out.append(f"- store: brand {ctx.ledger.bind.brand.value!r} - {state}")
        else:
            out.append(f"- {ob.kind} {ob.id} - {state}")
    return out


def _candidate_line(c: Candidate) -> str:
    parts = [str(number_of(c.id)), c.role]
    if c.label:
        parts.append(f"label={c.label!r}")
    if c.group:
        parts.append(f"group={c.group!r}")
    if c.serves:
        parts.append(f"serves={list(c.serves)}")
    if c.action == ACTION_TYPE:
        parts.append(f'types one of {list(c.text_options)} - put the exact text in "text"')
    if c.effect == EFFECT_REMOVE:
        parts.append("removes one unit; refused unless the cart holds a surplus or a wrong item")
    if c.action == ACTION_SWIPE:
        parts.append("scrolls the list")
    return " | ".join(parts)


_ADD_ROLES = ("cart.confirm_add", "item.plus", "cart.plus")
_READ_BACK_ROLE = "cart.open"


def _why(r: Any, chars: int = 110) -> str:
    """A refusal as the model sees it: the rule and, short, what was wrong (e.g. which texts were allowed)."""
    detail = " ".join(str(r.detail).split())
    return f"{r.rule} ({detail[:chars]})" if detail else r.rule


def _unread_add(ctx: PolicyContext, shown: Sequence[Candidate]) -> bool:
    """An add was made, the cart has not been read back (no ``cart.open`` since), and the cart can be opened now.

    P7a: after ``cart.confirm_add`` the model reopened the same drink, because a leaf that says
    ``cart_not_verified`` reads like "not done". The note is only shown when it is true and actionable.
    """
    if not any(c.role == _READ_BACK_ROLE for c in shown):
        return False
    for r in reversed(ctx.recent):
        if r.role == _READ_BACK_ROLE:
            return False
        if r.role in _ADD_ROLES:
            return True
    return False


def build_prompt(ctx: PolicyContext, shown: Sequence[Candidate], cut: int, mode: str) -> Prompt:
    lines = [f"Request: {ctx.intent or '(not given)'}", "", "Still required:"]
    lines += _obligation_lines(ctx)
    lines += ["", f"Screen: {ctx.surface}"]
    if ctx.options:
        lines.append("What the open spec sheet says about each item:")
        for item, rb in ctx.options.items():
            said = ", ".join(f"{k.key}: wanted {k.want!r}, sheet says {k.got!r}" for k in rb.checks) or "nothing it can state"
            lines.append(f"- {item}: {rb.verdict} ({said})")
    if ctx.recent:
        lines.append("Last acts: " + "; ".join(
            f"{r.role}" + (f" on {r.label!r}" if r.label else "") for r in ctx.recent[-RECENT_ACTS:]
        ))
    if _unread_add(ctx, shown):
        lines.append(
            "Note: an add is listed in the last acts but the cart has not been read back yet. "
            "Do not add the same item again; open the cart (cart.open) to read it back before adding anything else."
        )
    if ctx.ledger.bind.locked is not None and any(c.action == ACTION_TYPE for c in shown):
        lines.append(
            f"Note: the store is already chosen. In its own search, typing the brand ({ctx.ledger.bind.brand.value!r}) "
            "only lists the whole menu; type a drink word to find the item."
        )
    if any(r.rule == "no_target" for _, why in ctx.rejected for r in why):
        nums = sorted(n for n in (number_of(c.id) for c in shown) if n is not None)
        if nums:
            lines.append(
                f"Your last answer was not one of the listed numbers (they are {nums[0]} to {nums[-1]}). "
                "Answer with a listed number only; a pixel position is not a number from the list."
            )
    if ctx.rejected:
        lines.append("Refused earlier on this screen (do not repeat): " + "; ".join(
            f"{cid or 'no target'}: " + ", ".join(_why(r) for r in why) for cid, why in ctx.rejected
        ))
    if mode == MODE_ID:
        lines += ["", "Allowed actions:"]
        lines += [_candidate_line(c) for c in shown]
        if cut:
            lines.append(f"({cut} less relevant actions are not listed)")
        lines += ["", 'Reply with the number of one allowed action: {"action": "click", "som": <number>}. '
                      "Not pixel coordinates, not a description."]
        return Prompt(SYSTEM_ID, "\n".join(lines))
    return Prompt(SYSTEM_POINT, "\n".join(lines))


# ---------------------------------------------------------------------------
# reply
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Parsed:
    kind: str
    cid: str | None = None  # a shown candidate id
    xy: tuple[float, float] | None = None  # on the model's grid, 0..grid
    text: str | None = None
    why: str = ""
    detail: str = ""
    via_point: bool = False  # a coordinate answered an id-mode question


def _objects(text: str) -> list[dict[str, Any]]:
    dec = json.JSONDecoder()
    out: list[dict[str, Any]] = []
    i = 0
    while True:
        i = text.find("{", i)
        if i < 0:
            return out
        try:
            obj, end = dec.raw_decode(text[i:])
        except ValueError:
            i += 1
            continue
        if isinstance(obj, dict):
            out.append(obj)
        i += max(end, 1)


def _first_action(reply: ChooserReply) -> dict[str, Any] | None:
    if reply.action:
        return reply.action
    for obj in _objects(reply.text):
        inner = obj.get("arguments")
        return inner if isinstance(inner, dict) else obj
    return None


def _point(raw: Any, grid: int) -> tuple[float, float] | None:
    try:
        x, y = (float(v) for v in raw)
    except (TypeError, ValueError):
        return None
    return (x, y) if 0 <= x <= grid and 0 <= y <= grid else None


def parse_reply(reply: ChooserReply, shown: Sequence[Candidate], mode: str, grid: int, fallback: bool = False) -> Parsed:
    act = _first_action(reply)
    if act is None:
        return Parsed(REPLY_INVALID, detail="no JSON object in the answer")
    why = str(act.get("why") or act.get("reason") or "")[:300]
    if str(act.get("action") or "") in ("terminate", "give_up"):
        return Parsed(REPLY_GIVE_UP, why=why or str(act.get("status") or "terminate"))
    if mode == MODE_POINT:
        raw = act.get("coordinate")
        if raw is None and isinstance(act.get("bbox"), list) and len(act["bbox"]) == 4:
            x1, y1, x2, y2 = act["bbox"]
            raw = [(float(x1) + float(x2)) / 2, (float(y1) + float(y2)) / 2]
        xy = _point(raw, grid)
        if xy is None:
            return Parsed(REPLY_INVALID, detail="no usable coordinate")
        return Parsed(REPLY_POINT, xy=xy, why=why)
    key = next((k for k in ("som", "id", "target_id", "candidate") if k in act), None)
    if key is None and fallback and ("coordinate" in act or "bbox" in act):
        # The Grounder's own system prompt pulls models to pixels. The point still goes through the Validator
        # (snap to the nearest candidate or refuse), so nothing new can be done with it.
        got = parse_reply(reply, shown, MODE_POINT, grid)
        return dataclasses.replace(got, via_point=True) if got.kind == REPLY_POINT else got
    if key is None:
        return Parsed(REPLY_INVALID, detail="no candidate number in the answer")
    if act[key] is None:
        return Parsed(REPLY_GIVE_UP, why=why or "no listed action fits")
    cid = id_from(act[key], shown)
    text = act.get("text")
    if cid is None:
        return Parsed(REPLY_INVALID, detail=f"{act[key]!r} is not a listed number")
    return Parsed(REPLY_ID, cid=cid, text=text if isinstance(text, str) else None, why=why)


# ---------------------------------------------------------------------------
# policy
# ---------------------------------------------------------------------------


@dataclass
class ModelPolicy:
    chooser: Chooser
    mode: str = MODE_ID
    max_candidates: int = 40  # listed to the model at most; the rest are cut by usefulness
    grid: int = 1000  # a pointing model answers on a 0..grid square over the screen
    use_image: bool = True
    mark: Marker | None = None  # draws the candidate numbers on the screenshot (adapter, outside og)
    point_fallback: bool = False  # id mode: take a coordinate answer as a point for the Validator to snap
    send_surfaces: frozenset[str] | None = None  # surfaces whose screenshot may leave the machine; None = any
    policy_id: str = field(default="")

    def __post_init__(self) -> None:
        if self.mode not in (MODE_ID, MODE_POINT):
            raise ValueError(f"unknown ModelPolicy mode {self.mode!r}")
        if not self.policy_id:
            self.policy_id = f"model:{getattr(self.chooser, 'chooser_id', 'chooser')}:{self.mode}"

    def propose(self, ctx: PolicyContext) -> Proposal | GiveUp | None:
        cset = ctx.candidates
        for c in cset.candidates:
            if c.role.startswith(RECOVER_PREFIX) and c.id not in ctx.rejected_ids:
                return Proposal(candidate_id=c.id, rationale=f"recover: {c.label}", policy_id=self.policy_id)
        if not cset.candidates:
            return None
        if self.send_surfaces is not None and ctx.surface not in self.send_surfaces:
            return GiveUp(f"surface_not_sent:{ctx.surface}")  # nothing is sent: the screen may show private data
        shown, cut = shown_candidates(cset.candidates, self.max_candidates)
        prompt = build_prompt(ctx, shown, cut, self.mode)
        image: str | None = None
        if self.use_image and ctx.screenshot is not None:
            image = ctx.screenshot()
            if self.mode == MODE_ID and self.mark is not None and image:
                image = self.mark(image, shown, cset.size)
        try:
            reply = self.chooser.choose(prompt, image, shown if self.mode == MODE_ID else ())
        except ChooserError as exc:
            return GiveUp(f"model_unavailable: {exc}")
        usage = (*reply.usage, ("candidates_cut", cut))
        got = parse_reply(reply, shown, self.mode, self.grid, self.point_fallback)
        if got.via_point:
            usage = (*usage, ("via_point", True))
        if got.kind == REPLY_GIVE_UP:
            return GiveUp(got.why or "the model gave up")
        if got.kind == REPLY_ID:
            # A click carries no text. The answer schema has a text slot and models put their reasoning, "" or null
            # in it; only a candidate that types can take text, and the Validator still checks it against text_options.
            chosen = next((c for c in shown if c.id == got.cid), None)
            text = got.text if chosen is not None and chosen.text_options else None
            return Proposal(
                candidate_id=got.cid, text=text, rationale=got.why, policy_id=self.policy_id, usage=usage
            )
        if got.kind == REPLY_POINT and got.xy is not None:
            w, h = cset.size
            xy = (round(got.xy[0] / self.grid * w), round(got.xy[1] / self.grid * h))
            return Proposal(xy=xy, rationale=got.why, policy_id=self.policy_id, usage=usage)
        return Proposal(rationale=f"unreadable answer: {got.detail}", policy_id=self.policy_id, usage=usage)


# ---------------------------------------------------------------------------
# a chooser for tests
# ---------------------------------------------------------------------------


class ScriptedChooser:
    """Answers from a list (the last answer repeats). An ``Exception`` item is raised. Records every call."""

    chooser_id = "scripted"

    def __init__(self, *replies: Any) -> None:
        self.replies = list(replies)
        self.calls: list[tuple[Prompt, str | None, tuple[Candidate, ...]]] = []

    def choose(self, prompt: Prompt, image: str | None, shown: Sequence[Candidate]) -> ChooserReply:
        self.calls.append((prompt, image, tuple(shown)))
        item = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        if isinstance(item, Exception):
            raise item
        if isinstance(item, ChooserReply):
            return item
        if isinstance(item, dict):
            return ChooserReply(json.dumps(item), usage=(("model", "scripted"),))
        return ChooserReply(str(item), usage=(("model", "scripted"),))
