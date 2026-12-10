"""P4 policy (og/policy.py) and the policy-driven cycle (og/cycle.py).

- RulePolicy is the pre-P4 cycle behaviour: a differential test compares it with the old decision
  (kept here as the oracle) on every cart frame of the replay corpus and on synthetic carts.
- A policy is untrusted: scripted bad policies must never reach the device, and a battery of
  mutants (one broken gate at a time) must be noticed.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path

import pytest

import mano_android_use.og.cycle as cycle_mod
import mano_android_use.og.policy as policy_mod
import test_og_cycle as T
import test_og_store_switch as S

from mano_android_use.og import Bind, BrandBind, Forbid, Ledger, Predicate, SkuBind, Stop, Target
from mano_android_use.og.candidates import ROLE_CART_PLUS, ROLE_SCROLL_DOWN, candidates_for
from mano_android_use.og.cycle import Limits, frame_facts, ingest, run_cycle
from mano_android_use.og.guard import VERDICT_PROCEED, VERDICT_RECOVER, guard
from mano_android_use.og.obligation import STATUS_SATISFIED, assess, evidence_from_facts, obligations_of
from mano_android_use.og.pick import pick
from mano_android_use.og.policy import Policy, PolicyContext, RulePolicy
from mano_android_use.og.project import StoreContext, project_xml
from mano_android_use.og.validator import Proposal, Verdict

ROOT = Path(__file__).resolve().parents[1]
PROFILE = T.PROFILE
BASELINE = ROOT / "docs" / "og" / "baseline" / "replay-baseline.json"
_SLOT = re.compile(r"slot=(\w+)")


# ---------------------------------------------------------------------------
# the pre-P4 decision, kept as the oracle of the differential test
# ---------------------------------------------------------------------------


def legacy_plus(obs, ledger, verified):
    """The cart row the pre-P4 cycle would tap "+1" on, or None."""
    if not verified:
        return None
    for pred in ledger.target.predicates:
        if pred.kind != "class_count":
            continue
        sku = ledger.bind.sku(_SLOT.search(pred.ref or "").group(1))
        matching = [line for line in obs.cart_lines if sku.matches(line.get("attrs") or {})]
        if sum(int(line.get("qty") or 0) for line in matching) >= (pred.n or 0):
            continue
        for line in matching:
            if line.get("plus") and int(line.get("qty") or 0) >= 1:
                return line
    return None


def count_ledger(brand: str, cls: dict, n: int) -> Ledger:
    bind = Bind(
        brand=BrandBind(brand, "nl_explicit", "hard", aliases=[brand, brand + "咖啡"]),
        skus=[SkuBind("sku1", cls, "nl_explicit", "hard")],
    )
    target = Target(
        predicates=[
            Predicate("p_store", "store", "brand_match", True, ref="bind.store.brand"),
            Predicate("p_sku1_n", "cart", "class_count", True, ref="bind.skus[slot=sku1].class_pred", n=n),
        ],
        forbid=[Forbid("f_brand", "brand_mismatch", "reject_no_bypass")],
        stop=Stop(),
    )
    return Ledger(bind=bind, target=target)


def new_decision(xml: str, ledger: Ledger, ctx: StoreContext, *, rejected=(), ingested=False):
    """RulePolicy's choice on one PROCEED frame: (candidate, set, context). Mirrors what run_cycle builds."""
    obs = project_xml(xml, PROFILE, density=480)
    if not ingested:
        ctx.observe(obs)
        ingest(obs, ledger, ctx)
    facts = frame_facts(obs, ledger, ctx)
    a = assess(obligations_of(ledger), ledger, evidence_from_facts(facts), PROFILE)
    unsat = tuple(x.id for x in a.children if x.kind == "item" and x.status != STATUS_SATISFIED)
    cs = candidates_for(xml, PROFILE, ledger, density=480, unsatisfied=unsat)
    pc = PolicyContext(
        1, obs.surface, cs, ledger, obligations_of(ledger), a, None, 0, bool(facts["verified"]), tuple(rejected), unsat
    )
    prop = RulePolicy().propose(pc)
    return (cs.get(prop.candidate_id) if prop else None), cs, pc


def _same_decision(xml: str, led_args: tuple) -> tuple:
    ledger = count_ledger(*led_args)
    ctx = StoreContext()
    obs = project_xml(xml, PROFILE, density=480)
    if guard(obs, ledger, reobserve_done=True).verdict != VERDICT_PROCEED:
        return None
    ctx.observe(obs)
    ingest(obs, ledger, ctx)
    facts = frame_facts(obs, ledger, ctx)
    if ledger.evaluate(facts).done:
        return None
    old = legacy_plus(obs, ledger, facts["verified"])
    cand, _, _ = new_decision(xml, ledger, ctx, ingested=True)
    return (old["plus"]["cx"], old["plus"]["cy"]) if old else None, cand.xy if cand else None


CLASSES = ({"drink_family": "美式", "ice": True}, {"drink_family": "拿铁", "ice": True}, {"ice": True}, {"drink_family": "柠檬茶"})


# ---------------------------------------------------------------------------
# differential: RulePolicy == pre-P4 cycle
# ---------------------------------------------------------------------------


def test_rule_policy_matches_the_old_decision_on_synthetic_carts():
    rows = S._rows(S.ICE_AMERICANO, S.ICE_LATTE)
    frames = [
        S._cart(*rows, badge=2, brand=S.LOCK),
        S._cart(*S._rows(S.ICE_AMERICANO), badge=1, brand=S.LOCK),
        S._cart(*S._rows(S.ICE_AMERICANO, qty=2), badge=2, brand=S.LOCK),
        S._cart(*S._rows(S.ICE_LATTE), badge=1, brand=S.LOCK),
        S._cart(*S._rows(S.ICE_AMERICANO), badge=1),  # no store name: not attributable
    ]
    seen = Counter()
    for xml in frames:
        for cls in CLASSES:
            for n in (1, 2, 3):
                out = _same_decision(xml, ("瑞幸", cls, n))
                if out is None:
                    continue
                old, new = out
                assert old == new, (cls, n, old, new)
                seen["act" if old else "none"] += 1
    assert seen["act"] > 0 and seen["none"] > 0


def test_rule_policy_matches_the_old_decision_on_the_replay_corpus():
    if not BASELINE.exists():
        pytest.skip("replay baseline not present")
    steps = json.loads(BASELINE.read_text(encoding="utf8"))["steps"]
    frames = [ROOT / "runs" / s["step"] for s in steps if s.get("cart_panel") and (ROOT / "runs" / s["step"]).exists()]
    if len(frames) < 20:
        pytest.skip("runs/ corpus not on this machine")
    seen = Counter()
    for f in frames:
        xml = f.read_text(encoding="utf8", errors="replace")
        for brand in ("瑞幸", "库迪"):
            for cls in CLASSES:
                for n in (1, 2, 3):
                    out = _same_decision(xml, (brand, cls, n))
                    if out is None:
                        continue
                    assert out[0] == out[1], (str(f), brand, cls, n, out)
                    seen["act" if out[0] else "none"] += 1
    assert seen["act"] > 0


def test_rule_policy_takes_the_recovery_candidate_pick_would_tap():
    for xml in (T.ERROR, T.IMAGE_VIEWER):
        led = T._dual_ledger()
        obs = project_xml(xml, PROFILE, density=480)
        dec = guard(obs, led, reobserve_done=True)
        assert dec.verdict == VERDICT_RECOVER
        act = pick(xml, dec, PROFILE)
        cs = candidates_for(xml, PROFILE, led, density=480)
        pc = PolicyContext(1, obs.surface, cs, led, obligations_of(led))
        prop = RulePolicy().propose(pc)
        assert prop is not None and cs.get(prop.candidate_id).xy == (act.x, act.y)


# ---------------------------------------------------------------------------
# RulePolicy units
# ---------------------------------------------------------------------------


def _cart_ctx(*, cart_ready=True, rejected=()):
    xml = S._cart(*S._rows(S.ICE_AMERICANO), badge=1, brand=S.LOCK)
    led = S._count_ledger(2)
    cand, cs, pc = new_decision(xml, led, StoreContext(), rejected=rejected)
    return led, cs, pc, cand


def test_rule_policy_proposes_plus_on_the_short_row():
    _, cs, pc, cand = _cart_ctx()
    assert cand is not None and cand.role == ROLE_CART_PLUS and cand.xy == (975, 1000)


def test_rule_policy_abstains_when_the_cart_is_not_ready():
    import dataclasses

    _, _, pc, _ = _cart_ctx()
    assert RulePolicy().propose(dataclasses.replace(pc, cart_ready=False)) is None


def test_rule_policy_skips_a_candidate_the_validator_refused():
    _, cs, pc, cand = _cart_ctx()
    import dataclasses

    again = dataclasses.replace(pc, rejected=((cand.id, ()),))
    assert RulePolicy().propose(again) is None  # the only "+1" was refused: nothing else to offer


def test_policy_protocol_is_runtime_checkable():
    assert isinstance(RulePolicy(), Policy)


# ---------------------------------------------------------------------------
# the cycle with scripted policies
# ---------------------------------------------------------------------------


class Scripted:
    """A policy that replays a list of ``Proposal`` / None / exception; remembers what it was told."""

    policy_id = "scripted"

    def __init__(self, *script):
        self.script = list(script)
        self.seen: list[PolicyContext] = []

    def propose(self, ctx):
        self.seen.append(ctx)
        item = self.script.pop(0) if len(self.script) > 1 else self.script[0]
        if isinstance(item, Exception):
            raise item
        if callable(item):
            return item(ctx)
        return item


class SwipeDevice(T.FakeDevice):
    def __init__(self, dumps):
        super().__init__(dumps)
        self.swipes: list[tuple] = []

    def swipe(self, x1, y1, x2, y2):
        self.swipes.append((x1, y1, x2, y2))


def _cart_dev(qty=1, n=2):
    led = S._count_ledger(n)
    xml = S._cart(*S._rows(S.ICE_AMERICANO, qty=qty), badge=qty, brand=S.LOCK)
    return led, T.FakeDevice([xml]), xml


def _plus_id(ctx):
    return next(c.id for c in ctx.candidates.candidates if c.role == ROLE_CART_PLUS)


def run(led, dev, policy, **kw):
    events: list[dict] = []
    res = run_cycle(dev, led, profile=PROFILE, density=480, policy=policy, on_event=events.append, **kw)
    return res, events


def test_default_policy_is_rule_policy_and_journals_the_frame():
    led = S._count_ledger(2)
    dev = T.FakeDevice([
        S._cart(*S._rows(S.ICE_AMERICANO), badge=1, brand=S.LOCK),
        S._cart(*S._rows(S.ICE_AMERICANO, qty=2), badge=2, brand=S.LOCK),
    ])
    events: list[dict] = []
    res = run_cycle(dev, led, profile=PROFILE, density=480, on_event=events.append)
    assert res.status == "DONE" and dev.taps == [(975, 1000)]
    kinds = [e["event"] for e in events]
    assert kinds.count("og_policy_propose") == 1 and "og_candidates" in kinds and "og_assess" in kinds
    prop = next(e for e in events if e["event"] == "og_policy_propose")
    assert prop["policy_id"] == "rule" and prop["role"] == ROLE_CART_PLUS and prop["candidate_id"]
    assert res.steps[0]["act"] == "increment_plus" and res.steps[0]["row"] == "标准美式" and res.steps[0]["qty_before"] == 1


def test_candidate_outside_the_set_is_refused_retried_then_escalated_with_no_tap():
    led, dev, _ = _cart_dev()
    pol = Scripted(Proposal(candidate_id="c99"))
    res, events = run(led, dev, pol)
    assert res.status == "ESCALATE" and res.reason == "policy_rejected:not_in_set"
    assert dev.taps == []
    assert len(pol.seen) == 3  # one try and two retries
    assert [e["event"] for e in events].count("og_policy_reject") == 3
    assert [len(c.rejected) for c in pol.seen] == [0, 1, 2]  # each retry is told what was refused


def test_a_point_far_from_every_candidate_is_refused():
    led, dev, _ = _cart_dev()
    res, _ = run(led, dev, Scripted(Proposal(xy=(5, 5))))
    assert res.status == "ESCALATE" and res.reason == "policy_rejected:snap_too_far"
    assert dev.taps == []


def test_a_point_near_a_candidate_is_snapped_to_it_and_the_tap_lands_on_the_candidate():
    led, dev, xml = _cart_dev()
    res, events = run(led, dev, Scripted(Proposal(xy=(970, 1010))), limits=Limits(max_steps=3))
    assert dev.taps[0] == (975, 1000)  # the candidate's point, not the proposed one
    assert next(e for e in events if e["event"] == "og_policy_propose")["snapped"] is True


def test_a_policy_that_fails_after_a_refusal_gets_the_retry_and_may_succeed():
    led = S._count_ledger(2)
    dev = T.FakeDevice([
        S._cart(*S._rows(S.ICE_AMERICANO), badge=1, brand=S.LOCK),
        S._cart(*S._rows(S.ICE_AMERICANO, qty=2), badge=2, brand=S.LOCK),
    ])
    pol = Scripted(Proposal(candidate_id="c99"), lambda ctx: Proposal(candidate_id=_plus_id(ctx)))
    res, _ = run(led, dev, pol)
    assert res.status == "DONE" and dev.taps == [(975, 1000)]


def test_an_add_that_serves_no_open_obligation_is_refused_even_if_a_policy_wants_it():
    # the ledger asks for ice americano; the only row is a latte: its "+1" serves nothing
    led = S._count_ledger(2)
    xml = S._cart(*S._rows(S.ICE_LATTE), badge=1, brand=S.LOCK)
    dev = T.FakeDevice([xml])
    greedy = lambda ctx: Proposal(candidate_id=_plus_id(ctx))  # noqa: E731
    res, _ = run(led, dev, Scripted(greedy))
    assert res.status == "ESCALATE" and "invariant:add_serves_obligation" in res.reason
    assert dev.taps == []


def test_a_policy_that_raises_is_an_escalation_not_a_crash():
    led, dev, _ = _cart_dev()
    res, events = run(led, dev, Scripted(RuntimeError("boom")))
    assert res.status == "ESCALATE" and res.reason.startswith("policy_error:RuntimeError")
    assert dev.taps == [] and any(e["event"] == "og_policy_error" for e in events)


def test_a_policy_that_returns_the_wrong_type_is_an_escalation():
    led, dev, _ = _cart_dev()
    res, _ = run(led, dev, Scripted("tap 975 1000"))
    assert res.status == "ESCALATE" and res.reason.startswith("policy_error")
    assert dev.taps == []


def test_abstaining_on_a_proceed_frame_returns_no_action_with_the_old_reason():
    led, dev, _ = _cart_dev()
    res, events = run(led, dev, Scripted(None))
    assert res.status == "NO_ACTION" and dev.taps == []
    assert any(e["event"] == "og_policy_abstain" for e in events)


def test_abstaining_on_a_recovery_frame_escalates_and_records_the_give_up():
    led = T._dual_ledger()
    dev = T.FakeDevice([T.ERROR])
    res, _ = run(led, dev, Scripted(None))
    assert res.status == "ESCALATE" and dev.taps == []
    assert any(h.get("affordance") == "give_up" for h in led.history)


def test_a_scroll_loop_is_stopped_by_the_scroll_cap():
    led = S._count_ledger(2)
    xml = S._cart(*S._rows(S.ICE_AMERICANO), badge=1, brand=S.LOCK)
    dev = SwipeDevice([xml])
    scroll = lambda ctx: Proposal(candidate_id=next(c.id for c in ctx.candidates.candidates if c.role == ROLE_SCROLL_DOWN))  # noqa: E731
    res, _ = run(led, dev, Scripted(scroll), limits=Limits(max_steps=8))
    assert res.status == "ESCALATE" and "scroll_cap" in res.reason
    assert len(dev.swipes) == 2 and dev.taps == []


def test_a_swipe_on_a_device_that_cannot_swipe_escalates():
    led, dev, _ = _cart_dev()
    scroll = lambda ctx: Proposal(candidate_id=next(c.id for c in ctx.candidates.candidates if c.role == ROLE_SCROLL_DOWN))  # noqa: E731
    res, _ = run(led, dev, Scripted(scroll))
    assert res.status == "ESCALATE" and res.reason == "device has no swipe"


def test_every_executed_act_is_bound_and_recorded():
    led = S._count_ledger(2)
    dev = T.FakeDevice([
        S._cart(*S._rows(S.ICE_AMERICANO), badge=1, brand=S.LOCK),
        S._cart(*S._rows(S.ICE_AMERICANO, qty=2), badge=2, brand=S.LOCK),
    ])
    run(led, dev, RulePolicy())
    acts = [h for h in led.history if h["event"] == "act"]
    assert [a["affordance"] for a in acts] == ["increment_plus"] and led.unbound_count == 0


# ---------------------------------------------------------------------------
# shadow assess and strict_done
# ---------------------------------------------------------------------------


def _three_for_two():
    led = S._count_ledger(2)
    xml = S._cart(*S._rows(S.ICE_AMERICANO, qty=3), badge=3, brand=S.LOCK)
    return led, T.FakeDevice([xml])


def test_shadow_assess_journals_a_disagreement_and_decides_nothing():
    led, dev = _three_for_two()
    res, events = run(led, dev, RulePolicy())
    assert res.status == "DONE"  # the Ledger counts >= n
    a = next(e for e in events if e["event"] == "og_assess")
    assert a["ledger_done"] is True and a["assess_complete"] is False and a["agree"] is False
    assert any("over" in d for d in a["deviations"])


def test_strict_done_makes_the_disagreement_an_escalation():
    led, dev = _three_for_two()
    res, _ = run(led, dev, RulePolicy(), strict_done=True)
    assert res.status == "ESCALATE" and res.reason.startswith("strict_done")
    assert dev.taps == []


def test_strict_done_does_not_change_a_clean_done():
    led = S._count_ledger(2)
    dev = T.FakeDevice([S._cart(*S._rows(S.ICE_AMERICANO, qty=2), badge=2, brand=S.LOCK)])
    res, events = run(led, dev, RulePolicy(), strict_done=True)
    assert res.status == "DONE"
    assert next(e for e in events if e["event"] == "og_assess")["agree"] is True


def test_a_failing_assess_is_journaled_and_does_not_stop_the_run(monkeypatch):
    def boom(*a, **k):
        raise ValueError("shadow broke")

    monkeypatch.setattr(cycle_mod, "assess", boom)
    led = S._count_ledger(2)
    dev = T.FakeDevice([S._cart(*S._rows(S.ICE_AMERICANO, qty=2), badge=2, brand=S.LOCK)])
    res, events = run(led, dev, RulePolicy())
    assert res.status == "DONE"
    assert any(e["event"] == "og_assess_error" for e in events)


def test_terminal_surfaces_never_reach_the_policy():
    for xml, status in ((T.CAPTCHA, "NEED_HUMAN"), (T.CHECKOUT, "HANDOFF")):
        pol = Scripted(Proposal(candidate_id="c01"))
        res, _ = run(T._dual_ledger(), T.FakeDevice([xml]), pol)
        assert res.status == status and pol.seen == []


# ---------------------------------------------------------------------------
# mutation battery: break one gate of the cycle at a time
# ---------------------------------------------------------------------------


def _battery():
    # 1. a refused candidate never reaches the device, and each retry is told what was refused
    led, dev, _ = _cart_dev()
    pol = Scripted(Proposal(candidate_id="c99"))
    res, _ = run(led, dev, pol)
    assert res.status == "ESCALATE" and dev.taps == []
    assert [len(c.rejected) for c in pol.seen] == [0, 1, 2]
    # 2. an add that serves nothing never reaches the device
    led = S._count_ledger(2)
    dev = T.FakeDevice([S._cart(*S._rows(S.ICE_LATTE), badge=1, brand=S.LOCK)])
    res, _ = run(led, dev, Scripted(lambda ctx: Proposal(candidate_id=_plus_id(ctx))))
    assert res.status == "ESCALATE" and dev.taps == []
    # 3. a refusal is fed back and the retry may succeed
    led = S._count_ledger(2)
    dev = T.FakeDevice([
        S._cart(*S._rows(S.ICE_AMERICANO), badge=1, brand=S.LOCK),
        S._cart(*S._rows(S.ICE_AMERICANO, qty=2), badge=2, brand=S.LOCK),
    ])
    res, _ = run(led, dev, Scripted(Proposal(candidate_id="c99"), lambda ctx: Proposal(candidate_id=_plus_id(ctx))))
    assert res.status == "DONE" and dev.taps == [(975, 1000)]
    # 4. a raising policy is an outcome, not a crash
    led, dev, _ = _cart_dev()
    res, _ = run(led, dev, Scripted(RuntimeError("x")))
    assert res.status == "ESCALATE" and dev.taps == []
    # 5. strict_done holds back a DONE that assess contradicts
    led, dev = _three_for_two()
    res, _ = run(led, dev, RulePolicy(), strict_done=True)
    assert res.status == "ESCALATE"
    # 6. a scroll loop stops
    led = S._count_ledger(2)
    sd = SwipeDevice([S._cart(*S._rows(S.ICE_AMERICANO), badge=1, brand=S.LOCK)])
    scroll = lambda ctx: Proposal(candidate_id=next(c.id for c in ctx.candidates.candidates if c.role == ROLE_SCROLL_DOWN))  # noqa: E731
    run(led, sd, Scripted(scroll), limits=Limits(max_steps=8))
    assert len(sd.swipes) == 2


def test_battery_passes_on_the_real_cycle():
    _battery()


def _validate_everything(p, c):
    return Verdict(True, c.candidates.candidates[0] if c.candidates.candidates else None)


MUTANTS = {
    "validator_bypassed": (cycle_mod, "validate", lambda: _validate_everything),
    "no_retries": (cycle_mod, "MAX_POLICY_RETRIES", lambda: 0),
    "refusals_not_fed_back": (cycle_mod, "replace", lambda: (lambda base, **kw: base)),
    "strict_done_ignored": (cycle_mod, "progress_of", lambda: (lambda a: type("P", (), {"complete": True, "satisfied": 0, "leaves": 0, "units_have": 0, "units_need": 0, "conflicts": 0})())),
}


@pytest.mark.parametrize("name", sorted(MUTANTS))
def test_battery_catches_each_mutant(name, monkeypatch):
    module, attr, make = MUTANTS[name]
    monkeypatch.setattr(module, attr, make())
    with pytest.raises(AssertionError):
        _battery()
