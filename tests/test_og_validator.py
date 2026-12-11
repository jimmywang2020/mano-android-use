"""P3 Validator (og/validator.py): nothing a policy proposes reaches the device unchecked.

Mutation tests at the end break one rule at a time; the battery must notice every one.
"""

from __future__ import annotations

import dataclasses
import importlib.util
from pathlib import Path

import pytest

import mano_android_use.og.invariants as inv_mod
import mano_android_use.og.validator as val_mod
from mano_android_use.og.candidates import Candidate, CandidateSet, candidates_for
from mano_android_use.og.obligation import Progress
from mano_android_use.og.profile import load_profile
from mano_android_use.og.readback import option_readback
from mano_android_use.og.oas import project_spec_sheet
from mano_android_use.og.validator import (
    ActRecord,
    BudgetState,
    Proposal,
    ValidationContext,
    policy_event,
    snap,
    validate,
)

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "tests" / "fixtures"
PROFILE = load_profile(ROOT / "profiles" / "meituan.json")
DENSITY = 480.0

_spec = importlib.util.spec_from_file_location("project_replay", ROOT / "scripts" / "project_replay.py")
pr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pr)

BRAND = "瑞幸"
BUDGET = BudgetState(max_steps=10, max_wall_s=90.0)
PROGRESS = Progress(leaves=4, satisfied=1, units_have=0, units_need=2, conflicts=0)


def locked():
    led = pr.dual_drink_ledger()
    led.lock_store("s1", BRAND, "branch")
    return led


def cset(name: str, ledger=None) -> CandidateSet:
    return candidates_for((FIX / name).read_text(encoding="utf8"), PROFILE, ledger or locked(), density=DENSITY)


def pick(cs: CandidateSet, role: str, label: str | None = None) -> Candidate:
    return next(c for c in cs.candidates if c.role == role and (label is None or c.label == label))


def ctx(cs, ledger=None, **kw) -> ValidationContext:
    return ValidationContext(candidates=cs, ledger=ledger or locked(), budget=kw.pop("budget", BUDGET), **kw)


def rules(v) -> list[str]:
    return [r.rule for r in v.rejections]


def sheet_options(name: str, ledger):
    sheet = project_spec_sheet((FIX / name).read_text(encoding="utf8"), PROFILE)
    return {"p_sku1": option_readback(sheet, ledger.bind.sku("sku1"), PROFILE)}


# ---------------------------------------------------------------------------
# resolving the proposal
# ---------------------------------------------------------------------------


def test_a_candidate_in_the_set_passes():
    cs = cset("meituan_store_header_cart.xml")
    c = pick(cs, "search.press")
    v = validate(Proposal(candidate_id=c.id), ctx(cs))
    assert v.ok and v.candidate == c and not v.snapped


def test_an_id_outside_the_set_is_refused_and_nothing_else_is_checked():
    cs = cset("meituan_store_header_cart.xml")
    v = validate(Proposal(candidate_id="c99", text="x"), ctx(cs, budget=BudgetState(1, 1.0, steps_used=5)))
    assert not v.ok and v.candidate is None and rules(v) == ["not_in_set"]


def test_a_proposal_needs_an_id_or_a_point():
    v = validate(Proposal(), ctx(cset("meituan_store_header_cart.xml")))
    assert rules(v) == ["no_target"]


def test_a_point_is_snapped_to_the_nearest_candidate():
    cs = cset("meituan_store_header_cart.xml")
    c = pick(cs, "search.press")
    v = validate(Proposal(xy=(c.xy[0] + 12, c.xy[1] - 9)), ctx(cs))
    assert v.ok and v.candidate == c and v.snapped


def test_a_point_far_from_every_candidate_is_refused():
    cs = cset("meituan_store_header_cart.xml")
    v = validate(Proposal(xy=(0, 0)), ctx(cs))
    assert rules(v) == ["snap_too_far"]


def test_snap_never_picks_a_candidate_without_a_point():
    cs = cset("meituan_store_header_cart.xml")
    assert snap(cs, (0, 0)) is None
    empty = dataclasses.replace(cs, candidates=())
    assert snap(empty, (1, 1)) is None


def test_the_id_wins_over_a_point():
    cs = cset("meituan_store_header_cart.xml")
    a, b = pick(cs, "search.press"), pick(cs, "cart.open")
    v = validate(Proposal(candidate_id=a.id, xy=b.xy), ctx(cs))
    assert v.candidate == a and not v.snapped


def test_a_blocked_frame_has_nothing_to_propose():
    cs = candidates_for((FIX / "candidates" / "captcha.xml").read_text(encoding="utf8"), PROFILE, locked(), density=DENSITY)
    v = validate(Proposal(candidate_id="c01"), ctx(cs))
    assert rules(v) == ["not_in_set"] and "captcha" in v.rejections[0].detail


# ---------------------------------------------------------------------------
# commit and text
# ---------------------------------------------------------------------------


def test_a_commit_candidate_is_refused_even_if_one_were_ever_generated():
    cs = cset("meituan_store_header_cart.xml")
    rogue = Candidate("c90", "checkout.enter", "commit", "tap", (500, 2300))
    v = validate(Proposal(candidate_id="c90"), ctx(dataclasses.replace(cs, candidates=(*cs.candidates, rogue))))
    assert rules(v) == ["commit_refused"]


def test_typing_must_use_a_text_option():
    cs = cset("meituan_search_box_typed.xml")
    box = pick(cs, "text.type")
    ok = validate(Proposal(candidate_id=box.id, text="拿铁"), ctx(cs))
    assert ok.ok and ok.text == "拿铁"
    assert rules(validate(Proposal(candidate_id=box.id, text="任意文字"), ctx(cs))) == ["text_not_allowed"]
    assert rules(validate(Proposal(candidate_id=box.id), ctx(cs))) == ["text_not_allowed"]


def test_a_tap_carries_no_text():
    cs = cset("meituan_store_header_cart.xml")
    v = validate(Proposal(candidate_id=pick(cs, "search.press").id, text="美式"), ctx(cs))
    assert rules(v) == ["text_unexpected"]


# ---------------------------------------------------------------------------
# invariants through the validator
# ---------------------------------------------------------------------------


def test_confirming_a_hot_sheet_is_refused_when_cold_is_wanted():
    ledger = locked()
    cs = cset("meituan_spec_sheet_warm.xml", ledger)  # footer is 'add to cart'
    add = pick(cs, "cart.confirm_add")
    opts = sheet_options("meituan_spec_sheet_warm.xml", ledger)
    v = validate(Proposal(candidate_id=add.id), ctx(cs, ledger, brand=BRAND, active_items=("p_sku1",), options=opts))
    assert rules(v) == ["invariant:sheet_selection_agrees"]
    assert "ice want=True got=False" in v.rejections[0].detail


def test_confirming_a_cold_sheet_passes():
    ledger = locked()
    sheet = project_spec_sheet((FIX / "meituan_spec_sheet_warm.xml").read_text(encoding="utf8"), PROFILE)
    cs = cset("meituan_spec_sheet_warm.xml", ledger)
    cold = {"p_sku1": option_readback(project_spec_sheet((FIX / "meituan_spec_sheet_ice.xml").read_text(encoding="utf8"), PROFILE), ledger.bind.sku("sku1"), PROFILE)}
    assert sheet is not None
    v = validate(Proposal(candidate_id=pick(cs, "cart.confirm_add").id), ctx(cs, ledger, active_items=("p_sku1",), options=cold))
    assert v.ok


def test_with_two_active_items_one_agreeing_item_is_enough():
    ledger = locked()
    cs = cset("meituan_spec_sheet_warm.xml", ledger)
    hot = sheet_options("meituan_spec_sheet_warm.xml", ledger)["p_sku1"]
    cold = option_readback(
        project_spec_sheet((FIX / "meituan_spec_sheet_ice.xml").read_text(encoding="utf8"), PROFILE),
        ledger.bind.sku("sku2"), PROFILE,
    )
    add = pick(cs, "cart.confirm_add")
    both = ctx(cs, ledger, active_items=("p_sku1", "p_sku2"), options={"p_sku1": hot, "p_sku2": cold})
    assert validate(Proposal(candidate_id=add.id), both).ok
    only_hot = ctx(cs, ledger, active_items=("p_sku1",), options={"p_sku1": hot})
    assert not validate(Proposal(candidate_id=add.id), only_hot).ok


def test_an_add_on_a_sheet_opened_for_nothing_is_refused():
    cs = cset("meituan_spec_sheet_warm.xml")
    v = validate(Proposal(candidate_id=pick(cs, "cart.confirm_add").id), ctx(cs, active_items=()))
    assert rules(v) == ["invariant:add_serves_obligation"]


def test_an_add_on_a_sheet_of_unknown_purpose_is_not_refused():
    cs = cset("meituan_spec_sheet_warm.xml")
    assert validate(Proposal(candidate_id=pick(cs, "cart.confirm_add").id), ctx(cs, active_items=None)).ok


def test_a_row_plus_that_serves_nothing_is_refused():
    cs = cset("meituan_search_box_collapsed.xml")
    cutlery = pick(cs, "item.plus")
    v = validate(Proposal(candidate_id=cutlery.id), ctx(cs))
    assert rules(v) == ["invariant:add_serves_obligation"]


def test_an_add_before_the_store_is_locked_is_refused():
    ledger = pr.dual_drink_ledger()
    cs = cset("meituan_item_detail_add.xml", ledger)
    v = validate(Proposal(candidate_id=pick(cs, "cart.confirm_add").id), ctx(cs, ledger))
    assert "invariant:locked_before_add" in rules(v)


def test_entering_a_store_of_another_brand_is_refused():
    cs = candidates_for((FIX / "candidates" / "store_list.xml").read_text(encoding="utf8"), PROFILE, locked(), density=DENSITY)
    enter = pick(cs, "store.enter")
    assert enter.target_brand == "瑞幸咖啡"
    assert validate(Proposal(candidate_id=enter.id), ctx(cs)).ok
    other = pr.dual_drink_ledger(brand="库迪")
    other.lock_store("s2", "库迪", "b")
    v = validate(Proposal(candidate_id=enter.id), ctx(cs, other))
    assert rules(v) == ["invariant:enter_in_scope"]


# ---------------------------------------------------------------------------
# budget
# ---------------------------------------------------------------------------


def test_steps_and_wall_budget():
    cs = cset("meituan_store_header_cart.xml")
    c = pick(cs, "search.press")
    over = validate(Proposal(candidate_id=c.id), ctx(cs, budget=BudgetState(10, 90.0, steps_used=10, elapsed_s=91.0)))
    assert set(rules(over)) == {"budget_steps", "budget_wall"}
    assert validate(Proposal(candidate_id=c.id), ctx(cs, budget=BudgetState(10, 90.0, steps_used=9, elapsed_s=89.0))).ok


def _scrolls(n: int) -> tuple[ActRecord, ...]:
    return tuple(ActRecord("list.scroll_down", (540, 1688), PROGRESS) for _ in range(n))


def test_a_third_scroll_is_refused_only_when_nothing_changed():
    cs = cset("meituan_store_header_cart.xml")
    c = pick(cs, "list.scroll_down")
    p = Proposal(candidate_id=c.id)
    assert validate(p, ctx(cs, recent=_scrolls(1), stalled=1)).ok
    assert validate(p, ctx(cs, recent=_scrolls(2), stalled=0, progress=None)).ok  # the screen moved: keep going
    stuck = validate(p, ctx(cs, recent=_scrolls(2), stalled=2, progress=None))
    assert rules(stuck) == ["scroll_cap"]
    other_dir = pick(cs, "list.scroll_up")
    assert rules(validate(Proposal(candidate_id=other_dir.id), ctx(cs, recent=_scrolls(2), stalled=2))) == ["scroll_cap"]


def test_a_tap_between_scrolls_resets_the_run():
    cs = cset("meituan_store_header_cart.xml")
    recent = (*_scrolls(2), ActRecord("search.press", (477, 183), None))
    assert validate(Proposal(candidate_id=pick(cs, "list.scroll_down").id), ctx(cs, recent=recent, stalled=2)).ok


def test_the_same_act_three_times_without_progress_is_refused():
    cs = cset("meituan_store_header_cart.xml")
    c = pick(cs, "search.press")
    same = tuple(ActRecord(c.role, c.xy, PROGRESS) for _ in range(2))
    assert rules(validate(Proposal(candidate_id=c.id), ctx(cs, recent=same, progress=PROGRESS))) == ["repeat_cap"]
    better = dataclasses.replace(PROGRESS, satisfied=2)
    assert validate(Proposal(candidate_id=c.id), ctx(cs, recent=same, progress=better)).ok  # it worked before


def test_rejections_accumulate():
    cs = cset("meituan_item_detail_add.xml", pr.dual_drink_ledger())
    led = pr.dual_drink_ledger()
    v = validate(
        Proposal(candidate_id=pick(cs, "cart.confirm_add").id),
        ctx(cs, led, brand="库迪", active_items=(), budget=BudgetState(1, 1.0, steps_used=1)),
    )
    assert set(rules(v)) == {"invariant:brand_scope", "invariant:locked_before_add",
                             "invariant:add_serves_obligation", "budget_steps"}


# ---------------------------------------------------------------------------
# journal events
# ---------------------------------------------------------------------------


def test_events_record_accepted_and_refused_proposals():
    cs = cset("meituan_store_header_cart.xml")
    ok = Proposal(candidate_id=pick(cs, "search.press").id, policy_id="rule", rationale="open search",
                  usage=(("model", "m1"), ("tokens", 12)))
    e = policy_event(3, ok, validate(ok, ctx(cs)))
    assert (e["event"], e["step"], e["role"], e["rules"]) == ("og_policy_propose", 3, "search.press", [])
    assert e["usage"] == {"model": "m1", "tokens": 12} and e["rationale"] == "open search"
    bad = Proposal(candidate_id="c99", policy_id="model")
    e2 = policy_event(4, bad, validate(bad, ctx(cs)))
    assert (e2["event"], e2["candidate_id"], e2["role"], e2["rules"]) == ("og_policy_reject", "c99", None, ["not_in_set"])


# ---------------------------------------------------------------------------
# mutation: break one rule, the battery must notice
# ---------------------------------------------------------------------------


def _battery() -> None:
    ledger = locked()
    header = cset("meituan_store_header_cart.xml", ledger)
    search = pick(header, "search.press")
    # membership
    assert rules(validate(Proposal(candidate_id="c99"), ctx(header, ledger))) == ["not_in_set"]
    # snap, near and far
    assert validate(Proposal(xy=(search.xy[0] + 5, search.xy[1])), ctx(header, ledger)).ok
    assert rules(validate(Proposal(xy=(0, 0)), ctx(header, ledger))) == ["snap_too_far"]
    # commit
    rogue = Candidate("c90", "checkout.enter", "commit", "tap", (500, 2300))
    assert "commit_refused" in rules(validate(Proposal(candidate_id="c90"), ctx(dataclasses.replace(header, candidates=(*header.candidates, rogue)), ledger)))
    # text
    typed = cset("meituan_search_box_typed.xml", ledger)
    box = pick(typed, "text.type")
    assert rules(validate(Proposal(candidate_id=box.id, text="任意文字"), ctx(typed, ledger))) == ["text_not_allowed"]
    assert validate(Proposal(candidate_id=box.id, text="拿铁"), ctx(typed, ledger)).ok
    assert rules(validate(Proposal(candidate_id=search.id, text="美式"), ctx(header, ledger))) == ["text_unexpected"]
    # invariants
    sheet = cset("meituan_spec_sheet_warm.xml", ledger)
    add = pick(sheet, "cart.confirm_add")
    hot = sheet_options("meituan_spec_sheet_warm.xml", ledger)
    assert not validate(Proposal(candidate_id=add.id), ctx(sheet, ledger, active_items=("p_sku1",), options=hot)).ok
    assert not validate(Proposal(candidate_id=add.id), ctx(sheet, ledger, active_items=())).ok
    # budget
    assert not validate(Proposal(candidate_id=search.id), ctx(header, ledger, budget=BudgetState(10, 90.0, steps_used=10))).ok
    assert not validate(Proposal(candidate_id=search.id), ctx(header, ledger, budget=BudgetState(10, 90.0, elapsed_s=90.0))).ok
    down = pick(header, "list.scroll_down")
    assert rules(validate(Proposal(candidate_id=down.id), ctx(header, ledger, recent=_scrolls(2), stalled=2))) == ["scroll_cap"]
    same = tuple(ActRecord(search.role, search.xy, PROGRESS) for _ in range(2))
    assert rules(validate(Proposal(candidate_id=search.id), ctx(header, ledger, recent=same, progress=PROGRESS))) == ["repeat_cap"]


def test_battery_passes_on_the_real_rules():
    _battery()


def _wrap_resolve(fn):
    real = val_mod._resolve

    def wrapped(p, c):
        return fn(real, p, c)

    return wrapped


def _always_in_set(real, p, c):
    cand, snapped, bad = real(p, c)
    if bad is not None and bad.rule == "not_in_set" and c.candidates.candidates:
        return c.candidates.candidates[0], False, None
    return cand, snapped, bad


MUTANTS = {
    "any_id_accepted": (val_mod, "_resolve", lambda: _wrap_resolve(_always_in_set)),
    "snap_accepts_anything": (val_mod, "SNAP_FRAC", lambda: 100.0),
    "commit_allowed": (val_mod, "EFFECT_COMMIT", lambda: "never"),
    "text_unchecked": (val_mod, "ACTION_TYPE", lambda: "never"),
    "scroll_cap_off": (val_mod, "MAX_SCROLLS_IN_ROW", lambda: 99),
    "repeat_cap_off": (val_mod, "MAX_REPEAT", lambda: 99),
    "budget_ignored": (val_mod, "_budget", lambda: (lambda c, x: [])),
    "invariants_off": (inv_mod, "INVARIANTS", lambda: {}),
}


@pytest.mark.parametrize("name", sorted(MUTANTS))
def test_battery_catches_each_mutant(name, monkeypatch):
    module, attr, make = MUTANTS[name]
    monkeypatch.setattr(module, attr, make())
    with pytest.raises(AssertionError):
        _battery()


# --- removal (P7a / oas.md F15) --------------------------------------------------------------------------------


def _remove_check(progress):
    cs = cset("meituan_cart_panel_two.xml")
    minus = pick(cs, "cart.minus")
    return validate(Proposal(candidate_id=minus.id), ctx(cs, progress=progress))


def test_a_removal_is_refused_when_the_frame_was_not_assessed():
    assert rules(_remove_check(None)) == ["invariant:remove_only_on_conflict"]


def test_a_removal_is_refused_when_no_row_is_in_conflict():
    """The live case: the model removed the one drink the request needed."""
    assert rules(_remove_check(PROGRESS)) == ["invariant:remove_only_on_conflict"]


def test_a_removal_passes_when_the_cart_holds_a_surplus_or_a_wrong_row():
    conflict = Progress(leaves=4, satisfied=1, units_have=2, units_need=2, conflicts=1)
    assert _remove_check(conflict).ok


def _removal_unchecked():
    return {k: v for k, v in inv_mod.INVARIANTS.items() if k != "remove_only_on_conflict"}


def test_mutant_without_the_removal_invariant_the_needed_drink_can_be_removed(monkeypatch):
    monkeypatch.setattr(inv_mod, "INVARIANTS", _removal_unchecked())
    assert _remove_check(PROGRESS).ok  # the test above would fail: that is what catches the mutant
