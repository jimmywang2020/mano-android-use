"""Adapters of ModelPolicy that touch the outside world (og itself stays stdlib and offline).

- ``mark_candidates``  draws each candidate's number on a copy of the screenshot (PIL, optional).
- ``GrounderChooser``  asks the Grounder (gui-plus / glm family) one question about one screenshot.
- ``CachedChooser``    records every real answer on disk and replays it; refuses a real call once the
                       stage's call or money budget is spent. A model whose price is unknown is never
                       called for real.

Prices are CNY per million tokens, as quoted by the user on 2026-12-10 for the account in use
(no free quota left). Put a new model's price in ``PRICES_CNY_PER_M`` or in the environment
(``MAU_PRICE_IN_CNY_PER_M`` / ``MAU_PRICE_OUT_CNY_PER_M``) before using it.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from mano_android_use.og.candidates import Candidate
from mano_android_use.og.model_policy import Chooser, ChooserError, ChooserReply, Prompt, number_of

PRICES_CNY_PER_M: dict[str, tuple[float, float]] = {
    "gui-plus-2026-02-26": (1.5, 4.5),  # (input, output)
}

# Screens whose screenshot may be sent to a model. Everything else (checkout, captcha, another app, an
# empty or unknown tree, the home page with the delivery address) stays on the machine.
SEND_SURFACES = frozenset({
    "store_header", "store_menu", "store_search", "store_list", "global_search", "item_detail",
    "spec_sheet", "cart_panel",
})


def price_of(model: str) -> tuple[float, float] | None:
    env_in, env_out = os.getenv("MAU_PRICE_IN_CNY_PER_M"), os.getenv("MAU_PRICE_OUT_CNY_PER_M")
    if env_in and env_out:
        return float(env_in), float(env_out)
    return PRICES_CNY_PER_M.get(model)


def cost_cny(model: str, prompt_tokens: int, completion_tokens: int) -> float | None:
    price = price_of(model)
    if price is None:
        return None
    return (prompt_tokens * price[0] + completion_tokens * price[1]) / 1_000_000


# ---------------------------------------------------------------------------
# marks
# ---------------------------------------------------------------------------


def mark_candidates(image: str, shown: Sequence[Candidate], size: tuple[int, int] = (0, 0)) -> str:
    """A copy of ``image`` with each shown candidate's number drawn at its point; the original if it cannot.

    ``size`` is the screen size of the XML the candidates come from; the screenshot may have another size."""
    path = Path(image)
    points = [(c, c.xy) for c in shown if c.xy is not None]
    if not points or not path.is_file():
        return image
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        return image
    try:
        im = Image.open(path).convert("RGB")
    except OSError:
        return image
    draw = ImageDraw.Draw(im)
    font = ImageFont.load_default()
    sx = im.width / size[0] if size[0] else 1.0
    sy = im.height / size[1] if size[1] else 1.0
    for c, xy in points:
        x, y = int(xy[0] * sx), int(xy[1] * sy)
        r = 18
        draw.ellipse((x - r, y - r, x + r, y + r), outline=(255, 0, 0), width=3)
        label = str(number_of(c.id))
        draw.rectangle((x - r, y - r - 22, x + r, y - r), fill=(255, 0, 0))
        draw.text((x - 6, y - r - 20), label, fill=(255, 255, 255), font=font)
    out = path.with_name(f"{path.stem}-og{path.suffix or '.png'}")
    try:
        im.save(out)
    except OSError:
        return image
    return str(out)


# ---------------------------------------------------------------------------
# the Grounder as a chooser
# ---------------------------------------------------------------------------


class GrounderChooser:
    """Ask the Grounder. It needs an image; the Grounder's own system prompt is kept, ours goes in the instruction."""

    def __init__(self, grounder: Any = None, model: str | None = None) -> None:
        if grounder is None:
            from mano_android_use.grounder import Grounder

            grounder = Grounder(model)
        self.grounder = grounder
        self.model = getattr(grounder, "model", model or "")
        self.chooser_id = self.model

    def choose(self, prompt: Prompt, image: str | None, shown: Sequence[Candidate]) -> ChooserReply:
        if not image:
            raise ChooserError("this chooser needs a screenshot")
        res = self.grounder.propose(Path(image), f"{prompt.system}\n\n{prompt.user}")
        # The Grounder retries a reply it cannot parse, each retry a paid call; count every one of them.
        usage = (
            ("model", res.model), ("prompt_tokens", res.prompt_tokens),
            ("completion_tokens", res.completion_tokens), ("latency_ms", res.latency_ms),
            ("api_calls", max(1, int(getattr(res, "call_count", 0) or 0))),
        )
        if not res.ok:
            raise ChooserError(res.error or "the grounder returned no answer", usage)
        return ChooserReply(res.raw, res.action, usage)


# ---------------------------------------------------------------------------
# record, replay, budget
# ---------------------------------------------------------------------------


@dataclass
class Budget:
    """Hard caps of one stage. ``spend`` is persisted so a second process cannot start over."""

    stage: str
    max_calls: int
    max_cny: float
    path: Path | None = None
    calls: int = 0
    cny: float = 0.0
    unpriced: int = 0
    extra: dict[str, Any] = field(default_factory=dict)

    def load(self) -> "Budget":
        if self.path and self.path.is_file():
            d = json.loads(self.path.read_text(encoding="utf8"))
            self.calls, self.cny, self.unpriced = int(d.get("calls", 0)), float(d.get("cny", 0.0)), int(d.get("unpriced", 0))
        return self

    def save(self) -> None:
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(
                json.dumps({"stage": self.stage, "calls": self.calls, "cny": round(self.cny, 6), "unpriced": self.unpriced,
                            "max_calls": self.max_calls, "max_cny": self.max_cny}, indent=1) + "\n",
                encoding="utf8",
            )

    def refusal(self) -> str | None:
        if self.calls >= self.max_calls:
            return f"stage {self.stage!r}: {self.calls}/{self.max_calls} real calls used"
        if self.cny >= self.max_cny:
            return f"stage {self.stage!r}: {self.cny:.4f}/{self.max_cny:.2f} CNY used"
        return None


def _digest(model: str, prompt: Prompt, image: str | None) -> str:
    h = hashlib.sha256()
    for part in (model, prompt.system, prompt.user):
        h.update(part.encode("utf8"))
        h.update(b"\0")
    if image and Path(image).is_file():
        h.update(Path(image).read_bytes())
    return h.hexdigest()


class CachedChooser:
    """Replay an earlier answer, or make one real call if the budget allows. Never calls an unpriced model."""

    def __init__(self, inner: Chooser | None, cache_dir: Path, budget: Budget, *, model: str | None = None) -> None:
        self.inner = inner
        self.cache_dir = Path(cache_dir)
        self.budget = budget.load()
        self.model = model or getattr(inner, "model", "") or getattr(inner, "chooser_id", "")
        self.chooser_id = self.model
        self.hits = 0
        self.misses = 0

    def _charge(self, usage: dict[str, Any]) -> float | None:
        if not usage:
            return 0.0
        cost = cost_cny(self.model, int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0))
        self.budget.calls += int(usage.get("api_calls") or 1)
        self.budget.cny += cost or 0.0
        self.budget.unpriced += cost is None
        self.budget.save()
        return cost

    def choose(self, prompt: Prompt, image: str | None, shown: Sequence[Candidate]) -> ChooserReply:
        key = _digest(self.model, prompt, image)
        file = self.cache_dir / f"{key}.json"
        if file.is_file():
            d = json.loads(file.read_text(encoding="utf8"))
            self.hits += 1
            return ChooserReply(d["text"], d.get("action"), (*(tuple(u) for u in d.get("usage", [])), ("cached", True)))
        if self.inner is None:
            raise ChooserError("not in the cache and no model is attached")
        if price_of(self.model) is None:
            raise ChooserError(f"no price for model {self.model!r}: refusing a real call")
        why = self.budget.refusal()
        if why:
            raise ChooserError(f"budget: {why}")
        self.misses += 1
        try:
            reply = self.inner.choose(prompt, image, shown)
        except ChooserError as exc:
            self._charge(dict(getattr(exc, "usage", ()) or ()))  # a call that failed after reaching the model still cost money
            raise  # ... but it is not cached
        usage = dict(reply.usage)
        cost = self._charge(usage)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        file.write_text(
            json.dumps({"model": self.model, "text": reply.text, "action": reply.action,
                        "usage": [list(u) for u in reply.usage]}, ensure_ascii=False) + "\n",
            encoding="utf8",
        )
        return ChooserReply(reply.text, reply.action, (*reply.usage, ("cached", False), ("cost_cny", cost)))


# ---------------------------------------------------------------------------
# the policy a run asks for (og_run policy=rule|chain|model)
# ---------------------------------------------------------------------------

POLICY_NAMES = ("rule", "chain", "model")
RUN_MAX_MODEL_CALLS = 12
RUN_MAX_CNY = 0.1


@dataclass
class BuiltPolicy:
    """What ``og_run`` hands to ``run_cycle`` and what it reports afterwards."""

    name: str
    policy: Any = None  # None: the cycle's own RulePolicy
    chain: Any = None
    budget: Budget | None = None
    notes: list[str] = field(default_factory=list)

    def summary(self) -> dict[str, Any]:
        out: dict[str, Any] = {"policy": self.name, "notes": list(self.notes)}
        if self.chain is not None:
            out.update(self.chain.summary())
            out["policy"] = self.name
            out["notes"] = [*self.notes, *self.chain.notes]
        if self.budget is not None:
            out["model_api_calls"] = self.budget.calls
            out["model_cost_cny"] = round(self.budget.cny, 4)
            out["model_unpriced_calls"] = self.budget.unpriced
        return out


def build_policy(
    name: str,
    *,
    run_dir: str | Path | None,
    max_model_calls: int = RUN_MAX_MODEL_CALLS,
    max_cny: float = RUN_MAX_CNY,
    on_event: Any = None,
    model: str | None = None,
    grounder: Any = None,
) -> BuiltPolicy:
    """``rule``: the cycle's default. ``chain``: rule first, the model as fallback. ``model``: the model alone.

    A model that cannot be set up (no key, no price) leaves ``chain`` as the rule alone and says so in
    ``notes``; ``model`` alone then has nothing to run and the cycle's default rule is used instead.
    """
    from mano_android_use.og.chain import ChainPolicy
    from mano_android_use.og.model_policy import ModelPolicy
    from mano_android_use.og.policy import RulePolicy

    if name not in POLICY_NAMES:
        raise ValueError(f"unknown policy {name!r}; one of {POLICY_NAMES}")
    if name == "rule":
        return BuiltPolicy("rule")
    built = BuiltPolicy(name)
    try:
        inner = GrounderChooser(grounder, model=model)
        model_id = inner.model or model or "gui-plus-2026-02-26"
        if price_of(model_id) is None:
            raise ChooserError(f"no price for model {model_id!r}")
        built.budget = Budget("og_run", max_model_calls, max_cny)
        cache = Path(run_dir) / "og_model_cache" if run_dir else Path("runs") / "og_model_cache"
        chooser = CachedChooser(inner, cache / model_id, built.budget, model=model_id)
        mp = ModelPolicy(chooser, mark=mark_candidates, send_surfaces=SEND_SURFACES, point_fallback=True)
    except Exception as exc:  # no key, no price, a missing package: the run goes on without a model
        built.notes.append(f"model_unavailable: {type(exc).__name__}: {exc}"[:300])
        built.budget = None
        return built
    if name == "model":
        built.policy = mp
        return built
    built.chain = ChainPolicy(RulePolicy(), mp, max_model_calls=max_model_calls, on_event=on_event)
    built.policy = built.chain
    return built
