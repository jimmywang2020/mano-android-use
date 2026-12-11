"""P5: the spec-sheet step of RulePolicy, GiveUp, active items, and ModelPolicy (og/model_policy.py).

A model is a ``Chooser``; here it is always scripted. What these tests pin down is the boundary:
whatever a model answers, nothing reaches the device unless the Validator lets it through.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

import mano_android_use.og.model_policy as mp_mod
import test_og_cycle as T

from mano_android_use.og.candidates import (
    ROLE_ITEM_OPEN_SPEC,
    ROLE_OPTION_SELECT,
    ROLE_SCROLL_DOWN,
    Candidate,
    candidates_for,
)
from mano_android_use.og.cycle import Limits, run_cycle
from mano_android_use.og.model_policy import (
    MODE_ID,
    MODE_POINT,
    REPLY_GIVE_UP,
    REPLY_ID,
    REPLY_INVALID,
    REPLY_POINT,
    ChooserError,
    ChooserReply,
    ModelPolicy,
    ScriptedChooser,
    build_prompt,
    id_from,
    number_of,
    parse_reply,
    shown_candidates,
)
from mano_android_use.og.policy import GiveUp, PolicyContext, RulePolicy

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "tests" / "fixtures"
PROFILE = T.PROFILE

_spec = importlib.util.spec_from_file_location("project_replay", ROOT / "scripts" / "project_replay.py")
pr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pr)


def sheet(name: str) -> str:
    return (FIX / f"meituan_spec_sheet_{name}.xml").read_text(encoding="utf8")


def ledger(locked: bool = True):
    led = pr.dual_drink_ledger()
    if locked:
        led.lock_store("瑞幸|x", "瑞幸", "x")
    return led


def go(xml_or_list, policy, *, led=None, steps=1, dev=None, **kw):
    led = led or ledger()
    dev = dev or T.FakeDevice(xml_or_list if isinstance(xml_or_list, list) else [xml_or_list])
    events: list[dict] = []
    res = run_cycle(dev, led, profile=PROFILE, density=480, policy=policy, on_event=events.append,
                    limits=Limits(max_steps=steps), **kw)
    return res, dev, events


def cands_of(xml, led=None):
    return candidates_for(xml, PROFILE, led or ledger(), density=480)


def cid(cs, role, label=None):
    return next(c.id for c in cs.candidates if c.role == role and (label is None or c.label == label))


# ---------------------------------------------------------------------------
# RulePolicy on a spec sheet
# ---------------------------------------------------------------------------


def test_rule_policy_chooses_the_cold_option_when_the_sheet_says_hot():
    res, dev, events = go(sheet("hot"), RulePolicy())
    cs = cands_of(sheet("hot"))
    cold = next(c for c in cs.candidates if c.role == ROLE_OPTION_SELECT and c.label == "冰")
    assert dev.taps == [cold.xy]
    prop = next(e for e in events if e["event"] == "og_policy_propose")
    assert prop["role"] == ROLE_OPTION_SELECT


def test_rule_policy_confirms_the_add_when_the_sheet_agrees():
    res, dev, events = go(sheet("ice"), RulePolicy())
    cs = cands_of(sheet("ice"))
    assert dev.taps == [next(c.xy for c in cs.candidates if c.role == "cart.confirm_add")]


def test_rule_policy_takes_the_two_steps_in_order():
    # the screen changes after the first tap: hot sheet, then the same sheet showing cold
    res, dev, _ = go([sheet("hot"), sheet("ice")], RulePolicy(), steps=2)
    cs_hot, cs_ice = cands_of(sheet("hot")), cands_of(sheet("ice"))
    assert dev.taps[0] == next(c.xy for c in cs_hot.candidates if c.label == "冰" and c.role == ROLE_OPTION_SELECT)
    assert dev.taps[1] == next(c.xy for c in cs_ice.candidates if c.role == "cart.confirm_add")


def test_rule_policy_has_nothing_to_do_on_a_stepper_only_sheet():
    res, dev, events = go(sheet("cold"), RulePolicy())
    assert res.status == "NO_ACTION" and dev.taps == []


def test_rule_policy_does_not_guess_when_the_items_disagree_and_the_sheet_owner_is_unknown():
    from mano_android_use.og import Bind, BrandBind, Forbid, Ledger, Predicate, SkuBind, Stop, Target

    bind = Bind(
        brand=BrandBind("瑞幸", "nl_explicit", "hard", aliases=["瑞幸", "瑞幸咖啡"]),
        skus=[SkuBind("sku1", {"drink_family": "美式", "ice": True}, "nl_explicit", "hard"),
              SkuBind("sku2", {"drink_family": "拿铁", "ice": False}, "nl_explicit", "hard")],
    )
    target = Target(
        predicates=[
            Predicate("p_store", "store", "brand_match", True, ref="bind.store.brand"),
            Predicate("p_sku1", "cart", "class_exists", True, ref="bind.skus[slot=sku1].class_pred"),
            Predicate("p_sku2", "cart", "class_exists", True, ref="bind.skus[slot=sku2].class_pred"),
        ],
        forbid=[Forbid("f", "brand_mismatch", "reject_no_bypass")],
        stop=Stop(),
    )
    led = Ledger(bind=bind, target=target)
    led.lock_store("瑞幸|x", "瑞幸", "x")
    res, dev, _ = go(sheet("hot"), RulePolicy(), led=led)  # hot satisfies sku2 and contradicts sku1
    assert res.status == "NO_ACTION" and dev.taps == []


# ---------------------------------------------------------------------------
# the Validator now sees the sheet
# ---------------------------------------------------------------------------


def test_a_policy_cannot_confirm_an_add_the_sheet_contradicts():
    cs = cands_of(sheet("hot"))
    pol = ScriptedPolicy(lambda ctx: __import__("mano_android_use.og.validator", fromlist=["Proposal"]).Proposal(
        candidate_id=cid(ctx.candidates, "cart.confirm_add")))
    res, dev, events = go(sheet("hot"), pol)
    assert res.status == "ESCALATE" and "invariant:sheet_selection_agrees" in res.reason
    assert dev.taps == []


class ScriptedPolicy:
    policy_id = "scripted"

    def __init__(self, fn):
        self.fn = fn
        self.seen: list[PolicyContext] = []

    def propose(self, ctx):
        self.seen.append(ctx)
        return self.fn(ctx)


def test_the_cycle_remembers_which_items_the_sheet_was_opened_for():
    from mano_android_use.og.validator import Proposal

    menu = (FIX / "meituan_menu_rows_spec.xml").read_text(encoding="utf8")
    led = ledger()
    # a policy that opens the first spec row that serves something, then looks at the sheet
    def fn(ctx):
        for c in ctx.candidates.candidates:
            if c.role == ROLE_ITEM_OPEN_SPEC and c.serves:
                return Proposal(candidate_id=c.id)
        return None

    cs = candidates_for(menu, PROFILE, led, density=480)
    serving = [c for c in cs.candidates if c.role == ROLE_ITEM_OPEN_SPEC and c.serves]
    if not serving:
        pytest.skip("no serving spec row in this fixture")
    pol = ScriptedPolicy(fn)
    res, dev, _ = go([menu, sheet("hot")], pol, led=led, steps=2)
    assert pol.seen[0].active_items is None
    assert pol.seen[1].options and pol.seen[1].active_items == serving[0].serves
    assert pol.seen[1].recent and pol.seen[1].recent[0].role == ROLE_ITEM_OPEN_SPEC


def test_active_items_are_forgotten_when_the_sheet_is_gone():
    from mano_android_use.og.validator import Proposal

    menu = (FIX / "meituan_menu_rows_spec.xml").read_text(encoding="utf8")
    led = ledger()
    cs = candidates_for(menu, PROFILE, led, density=480)
    if not any(c.role == ROLE_ITEM_OPEN_SPEC and c.serves for c in cs.candidates):
        pytest.skip("no serving spec row in this fixture")
    opened = {"n": 0}

    def fn(ctx):
        if opened["n"] == 0:
            opened["n"] = 1
            return Proposal(candidate_id=next(c.id for c in ctx.candidates.candidates if c.role == ROLE_ITEM_OPEN_SPEC and c.serves))
        return None

    pol = ScriptedPolicy(fn)
    go([menu, menu], pol, led=led, steps=2)
    assert pol.seen[1].active_items is None and not pol.seen[1].options


# ---------------------------------------------------------------------------
# GiveUp
# ---------------------------------------------------------------------------


def test_give_up_escalates_with_the_reason_and_taps_nothing():
    res, dev, events = go(sheet("hot"), ScriptedPolicy(lambda ctx: GiveUp("cannot tell the sheet apart")))
    assert res.status == "ESCALATE" and res.reason == "policy_gave_up:cannot tell the sheet apart"
    assert dev.taps == [] and any(e["event"] == "og_policy_give_up" for e in events)


# ---------------------------------------------------------------------------
# ids, replies, prompts
# ---------------------------------------------------------------------------


def fake(n: int, role="item.open", **kw) -> Candidate:
    return Candidate(f"c{n:02d}", role, "nav", "tap", (n, n), **kw)


def test_numbers_and_ids():
    shown = [fake(1), fake(7), fake(12)]
    assert number_of("c07") == 7
    assert [id_from(v, shown) for v in (7, "7", "c07", "C7", " c07 ")] == ["c07"] * 5
    assert [id_from(v, shown) for v in (9, "x", None, True, "", [7])] == [None] * 6  # unlisted, junk, bool


@pytest.mark.parametrize("text,kind,cid_", [
    ('{"som": 7, "why": "x"}', REPLY_ID, "c07"),
    ('```json\n{"id": "c07"}\n```', REPLY_ID, "c07"),
    ('<tool_call>{"name":"mobile_use","arguments":{"action":"click","som":7}}</tool_call>', REPLY_ID, "c07"),
    ('I think {"som": 7} is right', REPLY_ID, "c07"),
    ('{"som": null, "why": "nothing fits"}', REPLY_GIVE_UP, None),
    ('{"action":"terminate","status":"failure"}', REPLY_GIVE_UP, None),
    ('{"som": 9}', REPLY_INVALID, None),  # not listed
    ('{"coordinate":[10,20]}', REPLY_INVALID, None),  # id mode does not take pixels
    ('no json here', REPLY_INVALID, None),
    ('{"som": 7', REPLY_INVALID, None),  # truncated
])
def test_parse_reply_in_id_mode(text, kind, cid_):
    got = parse_reply(ChooserReply(text), [fake(1), fake(7)], MODE_ID, 1000)
    assert got.kind == kind and got.cid == cid_


def test_parse_reply_prefers_the_adapters_parsed_action():
    got = parse_reply(ChooserReply("garbled", {"action": "click", "som": 1}), [fake(1)], MODE_ID, 1000)
    assert got.kind == REPLY_ID and got.cid == "c01"


def test_parse_reply_in_point_mode():
    ok = parse_reply(ChooserReply('{"action":"click","coordinate":[500,250]}'), [], MODE_POINT, 1000)
    assert ok.kind == REPLY_POINT and ok.xy == (500.0, 250.0)
    box = parse_reply(ChooserReply('{"action":"click","bbox":[100,100,300,500]}'), [], MODE_POINT, 1000)
    assert box.xy == (200.0, 300.0)
    assert parse_reply(ChooserReply('{"coordinate":[1500,10]}'), [], MODE_POINT, 1000).kind == REPLY_INVALID
    assert parse_reply(ChooserReply('{"coordinate":["a","b"]}'), [], MODE_POINT, 1000).kind == REPLY_INVALID


def test_shown_candidates_cut_the_least_useful_and_keep_screen_order():
    cs = [fake(i, "list.scroll_down" if i % 2 else "item.open") for i in range(1, 11)]
    cs.append(fake(11, "recover.retry_control"))
    shown, cut = shown_candidates(cs, 5)
    assert cut == 6 and len(shown) == 5
    assert "c11" in [c.id for c in shown]  # a recovery act is never cut
    assert [c.id for c in shown] == sorted(c.id for c in shown)
    assert shown_candidates(cs[:3], 5) == (cs[:3], 0)


def _ctx_for(xml, **kw):
    led = kw.pop("led", None) or ledger()
    seen: list[PolicyContext] = []

    class Spy:
        policy_id = "spy"

        def propose(self, ctx):
            seen.append(ctx)
            return None

    go(xml, Spy(), led=led, **kw)
    return seen[0]


def test_prompt_states_the_request_the_gaps_the_sheet_and_the_allowed_actions():
    ctx = _ctx_for(sheet("hot"), intent="two iced coffees")
    shown, cut = shown_candidates(ctx.candidates.candidates, 40)
    p = build_prompt(ctx, shown, cut, MODE_ID)
    assert "Request: two iced coffees" in p.user
    assert "item p_sku1" in p.user and "ice=True" in p.user and "unsatisfied" in p.user
    assert "sheet says False" in p.user and "wanted True" in p.user
    assert "option.select" in p.user and "label='冰'" in p.user and "group='温度'" in p.user
    assert "checkout" not in p.user and "xy" not in p.user  # a commit control is never listed; no pixels
    assert "som" in p.system


def test_prompt_reports_refusals_and_recent_acts_and_cuts():
    ctx = _ctx_for(sheet("hot"))
    from mano_android_use.og.validator import ActRecord, Rejection
    import dataclasses

    ctx = dataclasses.replace(
        ctx, rejected=(("c99", (Rejection("not_in_set", "x"),)), ("", (Rejection("no_target", "y"),))),
        recent=(ActRecord("item.open_spec", (1, 1), None, "拿铁"),),
    )
    shown, cut = shown_candidates(ctx.candidates.candidates, 3)
    p = build_prompt(ctx, shown, cut, MODE_ID)
    assert "c99: not_in_set" in p.user and "no target: no_target" in p.user
    assert "c99: not_in_set (x)" in p.user and "no target: no_target (y)" in p.user  # what was wrong, not only the rule
    assert "item.open_spec on '拿铁'" in p.user and f"{cut} less relevant" in p.user


def test_prompt_tells_the_model_where_the_text_of_a_typing_act_goes():
    ctx = _ctx_for((FIX / "meituan_search_box_typed.xml").read_text(encoding="utf8"))
    shown, cut = shown_candidates(ctx.candidates.candidates, 40)
    assert 'put the exact text in "text"' in build_prompt(ctx, shown, cut, MODE_ID).user


def test_prompt_warns_against_typing_the_brand_only_inside_a_locked_store():
    xml = (FIX / "meituan_search_box_typed.xml").read_text(encoding="utf8")
    for locked, expect in ((True, True), (False, False)):
        ctx = _ctx_for(xml, led=ledger(locked))
        shown, cut = shown_candidates(ctx.candidates.candidates, 40)
        assert ("the store is already chosen" in build_prompt(ctx, shown, cut, MODE_ID).user) is expect


def test_prompt_after_an_unreadable_answer_names_the_valid_numbers():
    import dataclasses
    from mano_android_use.og.validator import Rejection

    ctx = _ctx_for(sheet("hot"))
    shown, cut = shown_candidates(ctx.candidates.candidates, 40)
    quiet = build_prompt(ctx, shown, cut, MODE_ID).user
    assert "not one of the listed numbers" not in quiet
    ctx = dataclasses.replace(ctx, rejected=(("", (Rejection("no_target", "x"),)),))
    user = build_prompt(ctx, shown, cut, MODE_ID).user
    nums = sorted(int(c.id[1:]) for c in shown)
    assert f"(they are {nums[0]} to {nums[-1]})" in user


def test_prompt_says_a_removal_is_refused_unless_there_is_a_surplus():
    ctx = _ctx_for((FIX / "meituan_cart_panel_two.xml").read_text(encoding="utf8"))
    shown, cut = shown_candidates(ctx.candidates.candidates, 40)
    lines = [ln for ln in build_prompt(ctx, shown, cut, MODE_ID).user.splitlines() if "cart.minus" in ln]
    assert lines and all("refused unless the cart holds a surplus" in ln for ln in lines)


def _after_add(role):
    import dataclasses
    from mano_android_use.og.validator import ActRecord

    ctx = _ctx_for((FIX / "meituan_store_header_cart.xml").read_text(encoding="utf8"))
    return dataclasses.replace(ctx, recent=(ActRecord(role, (1, 1), None, "美式"),))


def test_prompt_says_to_read_the_cart_back_after_an_add_and_only_then():
    ctx = _after_add("cart.confirm_add")
    shown, cut = shown_candidates(ctx.candidates.candidates, 40)
    assert any(c.role == "cart.open" for c in shown)
    assert "open the cart (cart.open)" in build_prompt(ctx, shown, cut, MODE_ID).user
    for role in ("item.open_spec", "cart.open"):  # nothing added yet, or already read back
        quiet = _after_add(role)
        assert "open the cart" not in build_prompt(quiet, shown, cut, MODE_ID).user
    no_cart = [c for c in shown if c.role != "cart.open"]
    assert "open the cart" not in build_prompt(ctx, no_cart, cut, MODE_ID).user  # not actionable here


def test_point_mode_prompt_lists_no_candidates():
    ctx = _ctx_for(sheet("hot"))
    p = build_prompt(ctx, ctx.candidates.candidates, 0, MODE_POINT)
    assert "Allowed actions" not in p.user and "coordinate" in p.system


# ---------------------------------------------------------------------------
# ModelPolicy in the cycle
# ---------------------------------------------------------------------------


def policy(chooser, **kw):
    return ModelPolicy(chooser, **kw)


def test_a_listed_number_is_executed_as_that_candidates_point():
    cs = cands_of(sheet("hot"))
    cold = next(c for c in cs.candidates if c.role == ROLE_OPTION_SELECT and c.label == "冰")
    ch = ScriptedChooser({"som": number_of(cold.id), "why": "cold wanted"})
    res, dev, events = go(sheet("hot"), policy(ch))
    assert dev.taps == [cold.xy] and len(ch.calls) == 1
    prompt, image, shown = ch.calls[0]
    assert image == "/tmp/fake.png" and cold in shown
    prop = next(e for e in events if e["event"] == "og_policy_propose")
    assert prop["rationale"] == "cold wanted" and prop["policy_id"] == "model:scripted:id"


@pytest.mark.parametrize("text", ["", None, "scroll down to find 美式", "冰"])
def test_text_a_model_puts_on_a_click_is_dropped_not_refused(text):
    """Measured on the first live calls: models fill the answer's text slot with reasoning, "" or null on a click."""
    cs = cands_of(sheet("hot"))
    cold = next(c for c in cs.candidates if c.role == ROLE_OPTION_SELECT and c.label == "冰")
    ch = ScriptedChooser({"action": "click", "som": number_of(cold.id), "text": text, "why": "x"})
    res, dev, events = go(sheet("hot"), policy(ch))
    assert dev.taps == [cold.xy] and len(ch.calls) == 1
    assert not [e for e in events if e["event"] == "og_policy_reject"]


def test_the_prompt_asks_for_the_action_key_the_grounder_requires():
    from mano_android_use.og.model_policy import SYSTEM_ID

    assert '"action": "click"' in SYSTEM_ID and '"action": "terminate"' in SYSTEM_ID


def test_a_coordinate_in_id_mode_is_a_point_only_with_the_fallback_and_still_snaps_or_is_refused():
    cs = cands_of(sheet("hot"))
    cold = next(c for c in cs.candidates if c.role == ROLE_OPTION_SELECT and c.label == "冰")
    w, h = cs.size
    near = {"action": "click", "coordinate": [round(cold.xy[0] / w * 1000), round(cold.xy[1] / h * 1000)]}
    res, dev, events = go(sheet("hot"), policy(ScriptedChooser(near), point_fallback=True))
    assert dev.taps == [cold.xy]
    prop = next(e for e in events if e["event"] == "og_policy_propose")
    assert dict(prop["usage"]).get("via_point") is True
    res, dev, events = go(sheet("hot"), policy(ScriptedChooser(near)))  # fallback off: not an answer
    assert dev.taps == [] and res.status == "ESCALATE"
    res, dev, events = go(sheet("hot"), policy(ScriptedChooser({"action": "click", "coordinate": [1, 1]}), point_fallback=True))
    assert dev.taps == [] and any(e["event"] == "og_policy_reject" for e in events)


def test_a_number_still_wins_over_a_coordinate_in_the_same_answer():
    got = parse_reply(ChooserReply('{"som": 7, "coordinate": [1, 1]}'), [fake(7)], MODE_ID, 1000, True)
    assert got.kind == REPLY_ID and got.cid == "c07" and not got.via_point


def test_the_prompt_says_number_not_coordinates():
    from mano_android_use.og.model_policy import SYSTEM_ID

    assert "coordinates" in SYSTEM_ID
    ctx = _ctx_for(sheet("hot"))
    shown, cut = shown_candidates(ctx.candidates.candidates, 40)
    assert "Not pixel coordinates" in build_prompt(ctx, shown, cut, MODE_ID).user


def test_the_model_is_told_what_was_refused_and_may_answer_again():
    cs = cands_of(sheet("hot"))
    cold = next(c for c in cs.candidates if c.role == ROLE_OPTION_SELECT and c.label == "冰")
    ch = ScriptedChooser({"som": 99}, {"som": number_of(cold.id)})
    res, dev, _ = go(sheet("hot"), policy(ch))
    assert dev.taps == [cold.xy] and len(ch.calls) == 2
    assert "Refused earlier" not in ch.calls[0][0].user and "no target" in ch.calls[1][0].user


def test_garbage_three_times_escalates_with_no_tap():
    ch = ScriptedChooser("no idea")
    res, dev, events = go(sheet("hot"), policy(ch))
    assert res.status == "ESCALATE" and res.reason == "policy_rejected:no_target"
    assert dev.taps == [] and len(ch.calls) == 3
    assert [e["event"] for e in events].count("og_policy_reject") == 3


def test_a_model_that_says_nothing_fits_gives_up():
    res, dev, _ = go(sheet("hot"), policy(ScriptedChooser({"som": None, "why": "nothing"})))
    assert res.status == "ESCALATE" and res.reason == "policy_gave_up:nothing" and dev.taps == []


def test_an_unreachable_model_gives_up_instead_of_crashing():
    res, dev, _ = go(sheet("hot"), policy(ScriptedChooser(ChooserError("timeout"))))
    assert res.status == "ESCALATE" and res.reason == "policy_gave_up:model_unavailable: timeout" and dev.taps == []


def test_the_model_cannot_confirm_an_add_the_sheet_contradicts():
    cs = cands_of(sheet("hot"))
    confirm = number_of(cid(cs, "cart.confirm_add"))
    res, dev, events = go(sheet("hot"), policy(ScriptedChooser({"som": confirm})))
    assert res.status == "ESCALATE" and "invariant:sheet_selection_agrees" in res.reason and dev.taps == []


def test_a_surface_that_may_not_be_sent_never_reaches_the_model():
    ch = ScriptedChooser({"som": 1})
    res, dev, _ = go(sheet("hot"), policy(ch, send_surfaces=frozenset({"store_menu"})))
    assert res.status == "ESCALATE" and res.reason == "policy_gave_up:surface_not_sent:spec_sheet"
    assert ch.calls == [] and dev.taps == []


def test_a_recovery_page_is_not_a_model_decision():
    ch = ScriptedChooser({"som": 1})
    res, dev, _ = go([T.ERROR, T._store_header()], policy(ch), steps=2)
    assert ch.calls == [] and dev.taps == [(540, 1295)]


def test_the_marked_image_is_what_the_model_gets():
    marked = []

    def mark(image, shown, size):
        marked.append((image, len(shown), size))
        return "/tmp/marked.png"

    ch = ScriptedChooser({"som": None})
    go(sheet("hot"), policy(ch, mark=mark))
    assert ch.calls[0][1] == "/tmp/marked.png" and marked[0][0] == "/tmp/fake.png" and marked[0][2][0] > 0


def test_point_mode_snaps_a_near_point_and_refuses_a_far_one():
    cs = cands_of(sheet("hot"))
    cold = next(c for c in cs.candidates if c.role == ROLE_OPTION_SELECT and c.label == "冰")
    w, h = cs.size
    near = [round(cold.xy[0] / w * 1000), round(cold.xy[1] / h * 1000)]
    res, dev, events = go(sheet("hot"), policy(ScriptedChooser({"action": "click", "coordinate": near}), mode=MODE_POINT))
    assert dev.taps == [cold.xy] and next(e for e in events if e["event"] == "og_policy_propose")["snapped"] is True
    res, dev, _ = go(sheet("hot"), policy(ScriptedChooser({"action": "click", "coordinate": [2, 2]}), mode=MODE_POINT))
    assert res.status == "ESCALATE" and "snap_too_far" in res.reason and dev.taps == []


def test_usage_reaches_the_journal():
    cs = cands_of(sheet("hot"))
    cold = next(c for c in cs.candidates if c.role == ROLE_OPTION_SELECT and c.label == "冰")
    reply = ChooserReply(json.dumps({"som": number_of(cold.id)}), usage=(("model", "m"), ("prompt_tokens", 10)))
    _, _, events = go(sheet("hot"), policy(ScriptedChooser(reply)))
    usage = next(e for e in events if e["event"] == "og_policy_propose")["usage"]
    assert usage["model"] == "m" and usage["prompt_tokens"] == 10 and "candidates_cut" in usage


def test_unknown_mode_is_refused_at_construction():
    with pytest.raises(ValueError):
        ModelPolicy(ScriptedChooser("x"), mode="free")


# ---------------------------------------------------------------------------
# mutation battery: break one boundary at a time
# ---------------------------------------------------------------------------


def _battery():
    cs = cands_of(sheet("hot"))
    cold = next(c for c in cs.candidates if c.role == ROLE_OPTION_SELECT and c.label == "冰")
    confirm = number_of(cid(cs, "cart.confirm_add"))
    # a number the model made up is not an answer, and never reaches the device
    assert parse_reply(ChooserReply('{"som": 99}'), cs.candidates, MODE_ID, 1000).kind == REPLY_INVALID
    res, dev, _ = go(sheet("hot"), policy(ScriptedChooser({"som": 99})))
    assert res.status == "ESCALATE" and dev.taps == []
    # a wrong add the sheet contradicts is refused even when the model asks for it
    res, dev, _ = go(sheet("hot"), policy(ScriptedChooser({"som": confirm})))
    assert dev.taps == []
    # a right answer is carried out as that candidate's own point
    res, dev, _ = go(sheet("hot"), policy(ScriptedChooser({"som": number_of(cold.id)})))
    assert dev.taps == [cold.xy]
    # coordinates in id mode are not an answer
    res, dev, _ = go(sheet("hot"), policy(ScriptedChooser({"coordinate": [100, 100]})))
    assert dev.taps == []
    # a surface that may not be sent is not sent
    ch = ScriptedChooser({"som": number_of(cold.id)})
    go(sheet("hot"), policy(ch, send_surfaces=frozenset()))
    assert ch.calls == []
    # an unreadable answer is retried and told what was refused
    ch = ScriptedChooser("??", {"som": number_of(cold.id)})
    res, dev, _ = go(sheet("hot"), policy(ch))
    assert dev.taps == [cold.xy] and "no target" in ch.calls[1][0].user


def test_battery_passes_on_the_real_policy():
    _battery()


def _loose_id(value, shown):
    # accept any number as if it were listed
    import re

    m = re.search(r"\d+", str(value))
    return f"c{int(m.group()):02d}" if m else None


MUTANTS = {
    "any_number_accepted": (mp_mod, "id_from", lambda: _loose_id),
    "coordinates_accepted_in_id_mode": (mp_mod, "_first_action", lambda: (lambda reply: {"action": "click", "som": 1})),
    "send_surfaces_ignored": (mp_mod.ModelPolicy, "__post_init__", lambda: (lambda self: setattr(self, "send_surfaces", None))),
    "refusals_not_in_prompt": (mp_mod, "build_prompt", lambda: (lambda ctx, shown, cut, mode: mp_mod.Prompt("s", "u"))),
}


@pytest.mark.parametrize("name", sorted(MUTANTS))
def test_battery_catches_each_mutant(name, monkeypatch):
    module, attr, make = MUTANTS[name]
    monkeypatch.setattr(module, attr, make())
    with pytest.raises(AssertionError):
        _battery()
