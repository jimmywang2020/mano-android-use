"""P6: ChainPolicy (og/chain.py), the policy builder (og_model.build_policy) and the og_run wiring.

Every "model" here is scripted: no test reaches a network.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path
from types import SimpleNamespace

import pytest

import test_og_cycle as T
import test_og_mcp_v2 as MV
import test_og_model_policy as M

import mano_android_use.og.chain as chain_mod
from mano_android_use.og.candidates import ROLE_ITEM_OPEN_SPEC, ROLE_OPTION_SELECT, candidates_for
from mano_android_use.og.chain import TIER_MODEL, TIER_NONE, TIER_RULE, ChainPolicy
from mano_android_use.og.model_policy import ChooserError, ModelPolicy, ScriptedChooser, number_of
from mano_android_use.og.policy import GiveUp, RulePolicy
from mano_android_use.og.validator import Proposal
from mano_android_use.og_model import BuiltPolicy, build_policy

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "tests" / "fixtures"
MENU = (FIX / "meituan_menu_rows_spec.xml").read_text(encoding="utf8")


def chain(chooser, rule=None, **kw):
    events: list[dict] = []
    ch = ChainPolicy(rule or RulePolicy(), ModelPolicy(chooser, **kw.pop("model_kw", {})), on_event=events.append, **kw)
    return ch, events


def ev(events, kind):
    return [e for e in events if e["event"] == kind]


def open_spec_number():
    cs = M.cands_of(MENU)
    c = next(c for c in cs.candidates if c.role == ROLE_ITEM_OPEN_SPEC and c.serves)
    return c, number_of(c.id)


def ctx_of(xml, **replace):
    base = M._ctx_for(xml)
    return dataclasses.replace(base, **replace)


# --- who answers ---------------------------------------------------------------------------------


def test_a_rule_proposal_is_final_and_the_model_is_not_asked():
    cold = next(c for c in M.cands_of(M.sheet("hot")).candidates if c.role == ROLE_OPTION_SELECT and c.label == "冰")
    chooser = ScriptedChooser({"action": "click", "som": 1})
    c, events = chain(chooser)
    res, dev, _ = M.go(M.sheet("hot"), c)
    assert dev.taps == [cold.xy] and chooser.calls == []
    assert [e["tier"] for e in ev(events, "og_chain_pick")] == [TIER_RULE]
    assert c.summary()["model_calls"] == 0


def test_a_rule_that_abstains_hands_the_frame_to_the_model_whose_answer_is_still_validated():
    cand, num = open_spec_number()
    chooser = ScriptedChooser({"action": "click", "som": num, "text": "", "why": "open it"})
    c, events = chain(chooser)
    res, dev, _ = M.go(MENU, c)
    assert dev.taps == [cand.xy] and len(chooser.calls) == 1
    pick = ev(events, "og_chain_pick")[0]
    assert pick["tier"] == TIER_MODEL and pick["why"] == "rule_abstained"


def test_a_refused_rule_proposal_falls_to_the_model_which_is_told_why():
    cs = M.cands_of(M.sheet("hot"))
    confirm = M.cid(cs, "cart.confirm_add")  # the sheet says hot: the Validator refuses this add
    cold = next(c for c in cs.candidates if c.role == ROLE_OPTION_SELECT and c.label == "冰")
    asked = {"n": 0}

    def rule_fn(ctx):
        asked["n"] += 1
        return Proposal(candidate_id=confirm) if asked["n"] == 1 else None

    chooser = ScriptedChooser({"action": "click", "som": number_of(cold.id)})
    c, events = chain(chooser, rule=M.ScriptedPolicy(rule_fn))
    res, dev, _ = M.go(M.sheet("hot"), c)
    assert dev.taps == [cold.xy]
    assert "Refused earlier" in chooser.calls[0][0].user and "sheet_selection_agrees" in chooser.calls[0][0].user
    picks = [(e["tier"], e["why"]) for e in ev(events, "og_chain_pick")]
    assert picks == [(TIER_RULE, ""), (TIER_MODEL, "rule_refused")]


def test_a_stalled_rule_is_not_asked_again_and_the_model_is():
    rule = M.ScriptedPolicy(lambda ctx: None)
    chooser = ScriptedChooser({"action": "click", "som": open_spec_number()[1]})
    c = ChainPolicy(rule, ModelPolicy(chooser))
    c.propose(ctx_of(MENU, stalled=2))
    assert rule.seen == [] and len(chooser.calls) == 1
    c.propose(ctx_of(MENU, stalled=1))
    assert len(rule.seen) == 1


def test_no_progress_gives_up_naming_the_open_leaves_and_the_sheet():
    rule, model = M.ScriptedPolicy(lambda c: None), M.ScriptedPolicy(lambda c: None)
    c = ChainPolicy(rule, model)
    got = c.propose(ctx_of(M.sheet("hot"), stalled=4))
    assert isinstance(got, GiveUp) and got.reason.startswith("no_progress: stalled=4")
    assert "open=[" in got.reason and "sheet=" in got.reason and "wanted" in got.reason
    assert rule.seen == [] and model.seen == []


# --- the model cannot help: the chain abstains, the Host carries on -----------------------------


def abstains(chooser, **kw):
    c, events = chain(chooser, **kw)
    res, dev, _ = M.go(MENU, c)
    assert res.status == "NO_ACTION" and dev.taps == []
    return c, events


def test_garbage_twice_is_two_refusals_then_no_action_not_an_escalation():
    c, events = abstains(ScriptedChooser("??"))
    assert ev(events, "og_chain_abstain")[0]["reason"] == "refused_2_times"


def test_a_model_that_cannot_be_reached_ends_in_no_action_with_the_reason_in_the_journal():
    c, events = abstains(ScriptedChooser(ChooserError("timeout")))
    assert "model_gave_up:model_unavailable: timeout" in ev(events, "og_chain_abstain")[0]["reason"]


def test_a_model_that_says_nothing_fits_ends_in_no_action():
    abstains(ScriptedChooser({"action": "terminate", "status": "failure", "why": "no match"}))


def test_a_screen_that_may_not_be_sent_is_not_sent_and_ends_in_no_action():
    chooser = ScriptedChooser({"action": "click", "som": 1})
    c, events = abstains(chooser, model_kw={"send_surfaces": frozenset()})
    assert chooser.calls == [] and "surface_not_sent" in ev(events, "og_chain_abstain")[0]["reason"]


def test_the_model_call_cap_is_per_run():
    cand, num = open_spec_number()
    chooser = ScriptedChooser({"action": "click", "som": num})
    c, events = chain(chooser, max_model_calls=1)
    res, dev, _ = M.go([MENU, MENU], c, steps=2)
    assert len(chooser.calls) == 1 and res.status == "NO_ACTION"
    assert "model_calls_spent:1/1" in ev(events, "og_chain_abstain")[-1]["reason"]


def test_a_policy_that_raises_is_the_cycles_policy_error_not_swallowed():
    def boom(ctx):
        raise RuntimeError("bad rule")

    c = ChainPolicy(M.ScriptedPolicy(boom), ModelPolicy(ScriptedChooser("x")))
    res, dev, _ = M.go(MENU, c)
    assert res.status == "ESCALATE" and res.reason.startswith("policy_error:RuntimeError")
    c = ChainPolicy(M.ScriptedPolicy(lambda ctx: None), M.ScriptedPolicy(boom))
    res, dev, _ = M.go(MENU, c)
    assert res.status == "ESCALATE" and res.reason.startswith("policy_error:RuntimeError") and dev.taps == []


def test_config_is_checked():
    for kw in ({"stall_escalate": 0}, {"stall_escalate": 3, "stall_stop": 3}, {"max_model_calls": -1}, {"max_refusals": 0}):
        with pytest.raises(ValueError):
            ChainPolicy(RulePolicy(), RulePolicy(), **kw)


def test_summary_counts_the_tiers_and_keeps_the_notes():
    cand, num = open_spec_number()
    c, _ = chain(ScriptedChooser({"action": "click", "som": num}))
    M.go(MENU, c)
    s = c.summary()
    assert s["tiers"][TIER_MODEL] == 1 and s["tiers"][TIER_RULE] == 0 and s["model_calls"] == 1


# --- parity: with a model that never answers the chain is the rule -------------------------------


def _frames():
    names = sorted(p for p in (FIX / "candidates").glob("*.xml")) + [FIX / f"meituan_spec_sheet_{n}.xml" for n in ("hot", "cold", "ice", "warm", "std", "lin")]
    return names


@pytest.mark.parametrize("path", _frames(), ids=lambda p: p.stem)
def test_a_chain_with_a_silent_model_acts_exactly_like_the_rule_alone(path):
    xml = path.read_text(encoding="utf8")
    plain_res, plain_dev, _ = M.go(xml, RulePolicy())
    silent = M.ScriptedPolicy(lambda ctx: None)
    res, dev, _ = M.go(xml, ChainPolicy(RulePolicy(), silent))
    assert (res.status, dev.taps) == (plain_res.status, plain_dev.taps)


# --- a hostile model through the chain ---------------------------------------------------------


HOSTILE = [
    {"action": "click", "som": 99}, {"action": "click", "coordinate": [1, 1]}, {"action": "click", "coordinate": [999, 999]},
    {"action": "click", "som": 1, "text": "drop table"}, "not json", {"action": "terminate"},
]


@pytest.mark.parametrize("path", sorted((FIX / "candidates").glob("*.xml")), ids=lambda p: p.stem)
def test_a_hostile_model_never_taps_a_withheld_control(path):
    xml = path.read_text(encoding="utf8")
    cs = candidates_for(xml, M.PROFILE, M.ledger(), density=480)
    offered = {c.xy for c in cs.candidates if c.xy}
    c, _ = chain(ScriptedChooser(*HOSTILE), model_kw={"point_fallback": True})
    res, dev, _ = M.go(xml, c, steps=3)
    assert all(t in offered for t in dev.taps)
    assert all(t not in set(cs.withheld_xy) for t in dev.taps)


# --- the og_run wiring ---------------------------------------------------------------------------


class Session(MV._FakeSession):
    def __init__(self, dumps):
        super().__init__(dumps)
        self.swipes = []

    def swipe(self, x1, y1, x2, y2, *, duration_ms=700, semantic_hint="", via=None, force_l0=False):
        self.swipes.append((x1, y1, x2, y2, via))
        return {"ok": True}


def test_the_bound_device_forwards_scroll_and_text_through_the_session_on_the_bound_channel():
    from mano_android_use.og.mcp_v2 import SessionDevice

    s = Session(["<hierarchy/>"])
    d = SessionDevice(s)
    d.swipe(1, 2, 3, 4)
    assert s.swipes == [(1, 2, 3, 4, "og_run")]
    d.type_text("美式")  # no exception; the session answers


def test_og_run_reports_the_policy_and_uses_the_one_the_factory_builds():
    from mano_android_use.og.mcp_v2 import og_run, reset_runtime

    reset_runtime()
    seen = {}

    def factory(session):
        seen["session"] = session
        return SimpleNamespace(policy=None, summary=lambda: {"policy": "chain", "model_calls": 0})

    out = og_run(Session([T._store_header()]), taskspec_json=_taskspec(), policy_factory=factory, max_steps=1)
    assert seen["session"] is not None and out["policy"] == {"policy": "chain", "model_calls": 0}
    reset_runtime()
    out = og_run(Session([T._store_header()]), taskspec_json=_taskspec(), max_steps=1)
    assert "policy" not in out
    reset_runtime()


def _taskspec() -> str:
    import json

    return json.dumps(MV._doc_example_a())


# --- build_policy ----------------------------------------------------------------------------


class FakeGrounder:
    model = "gui-plus-2026-02-26"

    def propose(self, image, instruction):
        return SimpleNamespace(ok=True, model=self.model, action={"action": "click", "som": 1}, raw="", error=None,
                               latency_ms=1, prompt_tokens=1, completion_tokens=1, call_count=1)


def test_rule_means_no_policy_object_and_the_cycles_default():
    b = build_policy("rule", run_dir=None)
    assert b.policy is None and b.summary() == {"policy": "rule", "notes": []}


def test_chain_is_rule_first_and_capped_per_run(tmp_path):
    b = build_policy("chain", run_dir=tmp_path, max_model_calls=3, grounder=FakeGrounder())
    assert isinstance(b.policy, ChainPolicy) and b.policy.max_model_calls == 3
    assert isinstance(b.policy.rule, RulePolicy) and b.budget.max_calls == 3 and b.budget.max_cny <= 0.1
    assert b.summary()["policy"] == "chain" and b.summary()["model_api_calls"] == 0


def test_model_alone_is_the_model_policy(tmp_path):
    b = build_policy("model", run_dir=tmp_path, grounder=FakeGrounder())
    assert isinstance(b.policy, ModelPolicy) and b.chain is None


def test_a_model_without_a_price_leaves_the_run_on_the_rule_and_says_so(tmp_path):
    g = FakeGrounder()
    g.model = "unpriced-model"
    b = build_policy("chain", run_dir=tmp_path, grounder=g)
    assert b.policy is None and "no price" in b.summary()["notes"][0]


def test_a_grounder_that_cannot_be_built_does_not_stop_the_run(tmp_path, monkeypatch):
    import mano_android_use.og_model as om

    class Broken:
        def __init__(self, *a, **k):
            raise RuntimeError("no key")

    monkeypatch.setattr(om, "GrounderChooser", Broken)
    b = build_policy("chain", run_dir=tmp_path)
    assert b.policy is None and "model_unavailable" in b.summary()["notes"][0]


def test_an_unknown_policy_name_is_refused():
    with pytest.raises(ValueError):
        build_policy("magic", run_dir=None)


def test_the_mcp_tool_refuses_an_unknown_policy_before_touching_anything():
    pytest.importorskip("mcp")
    import json

    from mano_android_use import mcp_server

    out = json.loads(mcp_server.og_run(policy="magic"))
    assert out["ok"] is False and out["reason"].startswith("policy:")


# --- mutation battery ------------------------------------------------------------------------------


def _battery():
    # the rule answers: the model is not asked
    chooser = ScriptedChooser({"action": "click", "som": 1})
    c, _ = chain(chooser)
    M.go(M.sheet("hot"), c)
    assert chooser.calls == []
    # a stalled rule is skipped
    rule = M.ScriptedPolicy(lambda ctx: None)
    ChainPolicy(rule, ModelPolicy(ScriptedChooser({"action": "click", "som": open_spec_number()[1]}))).propose(ctx_of(MENU, stalled=2))
    assert rule.seen == []
    # no progress ends the run with the reason
    assert isinstance(ChainPolicy(RulePolicy(), RulePolicy()).propose(ctx_of(M.sheet("hot"), stalled=4)), GiveUp)
    # the call cap holds
    cand, num = open_spec_number()
    chooser = ScriptedChooser({"action": "click", "som": num})
    c, _ = chain(chooser, max_model_calls=1)
    M.go([MENU, MENU], c, steps=2)
    assert len(chooser.calls) == 1
    # a model that cannot help is NO_ACTION, never an escalation
    c, _ = chain(ScriptedChooser(ChooserError("down")))
    res, dev, _ = M.go(MENU, c)
    assert res.status == "NO_ACTION" and dev.taps == []
    # a refused answer twice is NO_ACTION as well
    c, _ = chain(ScriptedChooser("??"))
    res, dev, _ = M.go(MENU, c)
    assert res.status == "NO_ACTION"


def test_battery_passes_on_the_real_chain():
    _battery()


def _model_first(self, ctx):
    got = self.model.propose(ctx)
    return got if isinstance(got, Proposal) else self.rule.propose(ctx)


MUTANTS = {
    "model_asked_first": ("propose", lambda: _model_first),
    "stall_ignored": ("propose", None),
    "call_cap_ignored": ("_ask_model", lambda: _no_cap),
    "model_give_up_escalates": ("_abstain", lambda: _abstain_as_give_up),
}


def _no_cap(self, ctx, why):
    self.model_calls += 1
    got = self.model.propose(ctx)
    if isinstance(got, Proposal):
        self._pick(ctx, TIER_MODEL, why)
        return got
    return self._abstain(ctx, "x")


def _abstain_as_give_up(self, ctx, reason):
    return GiveUp(reason)


@pytest.mark.parametrize("name", sorted(MUTANTS))
def test_battery_catches_each_mutant(name, monkeypatch):
    attr, make = MUTANTS[name]
    if name == "stall_ignored":
        real = ChainPolicy.propose

        def mutant(self, ctx):
            return real(self, dataclasses.replace(ctx, stalled=min(ctx.stalled, self.stall_escalate - 1)) if ctx.stalled < self.stall_stop else ctx)

        monkeypatch.setattr(ChainPolicy, "propose", mutant)
    else:
        monkeypatch.setattr(ChainPolicy, attr, make())
    with pytest.raises(AssertionError):
        _battery()


def test_code_status_says_stale_when_a_source_file_is_newer_than_the_process():
    from mano_android_use import mcp_server

    t = mcp_server._STARTED_AT
    fresh = mcp_server.code_status([(t - 10, "a.py")])
    assert fresh["stale"] is False and fresh["newer_files"] == []
    stale = mcp_server.code_status([(t - 10, "a.py"), (t + 5, "og/b.py"), (t + 9, "og/c.py")])
    assert stale["stale"] is True and stale["newer_files"] == ["og/c.py", "og/b.py"]
    assert mcp_server.code_status()["started_at"]  # the real scan runs without error
