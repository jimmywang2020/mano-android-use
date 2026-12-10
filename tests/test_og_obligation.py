"""P2 obligation tree, assessment, progress and invariants (og/obligation.py, og/invariants.py).

Frames here are synthetic cart lines (the shape project_xml produces) plus real sheet fixtures.
The mutation tests at the end break one rule at a time and require the battery to notice.
"""

from __future__ import annotations

import dataclasses
import importlib.util
from pathlib import Path

import pytest

import mano_android_use.og.invariants as inv_mod
import mano_android_use.og.obligation as ob_mod
import mano_android_use.og.readback as rb_mod
from mano_android_use.og.invariants import (
    ROLE_CONFIRM_ADD,
    ROLE_SHEET_PLUS,
    Probe,
    check_invariants,
)
from mano_android_use.og.ledger import Ledger, Predicate, Target, SkuBind
from mano_android_use.og.oas import ObjNode, project_spec_sheet
from mano_android_use.og.obligation import (
    KIND_DISTINCT,
    KIND_ITEM,
    KIND_STORE,
    SOURCE_CART,
    SOURCE_LOCK,
    SOURCE_OBSERVED,
    SOURCE_WITNESS,
    STATUS_CONFLICT,
    STATUS_SATISFIED,
    STATUS_UNSATISFIED,
    Evidence,
    Obligation,
    ProgressTracker,
    assess,
    evidence_from_facts,
    obligations_of,
    progress_of,
    screen_fingerprint,
)
from mano_android_use.og.profile import load_profile
from mano_android_use.og.readback import MISMATCH, UNKNOWN, option_readback

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "tests" / "fixtures"
PROFILE = load_profile(ROOT / "profiles" / "meituan.json")

_spec = importlib.util.spec_from_file_location("project_replay", ROOT / "scripts" / "project_replay.py")
pr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pr)

BRAND = "瑞幸"


def line(name, ice, *, family, qty=1, spec="大杯、少甜"):
    return {"name": name, "qty": qty, "cy": 100,
            "attrs": {"drink_family": family, "ice": ice, "variant": None}, "spec": spec}


COLD_AMERICANO = line("冰美式", True, family="美式")
HOT_AMERICANO = line("热美式", False, family="美式", spec="大杯、热")
COLD_LATTE = line("冰拿铁", True, family="拿铁")
# The name heuristic is fooled by a set (oas.md F7): it reads one cold americano out of this name.
COMBO = line("海盐坚果拿铁（热）+海盐坚果美式（冰）", True, family="美式", spec="")


def ev(*lines, brand=BRAND):
    return Evidence(brand, tuple(lines))


def no_cart(brand=BRAND):
    return Evidence(brand, None)


def dual(**kw) -> Ledger:
    return pr.dual_drink_ledger(**kw)


def count_ledger(n: int) -> Ledger:
    base = dual()
    bind = dataclasses.replace(base.bind, skus=[base.bind.sku("sku1")])
    target = Target(
        predicates=[
            Predicate("p_store", "store", "brand_match", True, ref="bind.store.brand"),
            Predicate("p_sku1", "cart", "class_count", True, ref="bind.skus[slot=sku1].class_pred", n=n),
        ],
        forbid=[],
    )
    return Ledger(bind=bind, target=target)


def run(ledger: Ledger, evidence: Evidence):
    return assess(obligations_of(ledger), ledger, evidence, PROFILE)


def status(a, oid):
    return a.leaf(oid).status


# ---------------------------------------------------------------------------
# the tree
# ---------------------------------------------------------------------------


def test_tree_of_the_dual_drink_ledger():
    tree = obligations_of(dual())
    assert tree.kind == "collection"
    assert [(c.id, c.kind) for c in tree.children] == [
        ("p_store", KIND_STORE), ("p_sku1", KIND_ITEM), ("p_sku2", KIND_ITEM), ("p_distinct", KIND_DISTINCT),
    ]
    sku1 = tree.children[1]
    assert (sku1.slot, dict(sku1.pattern), sku1.n) == ("sku1", {"drink_family": "美式", "ice": True}, 1)
    assert tree.children[3].refs == ("p_sku1", "p_sku2")


def test_class_count_item_carries_n():
    assert obligations_of(count_ledger(2)).children[1].n == 2


def test_state_predicates_have_no_obligation_form_in_v0():
    led = dual()
    led.target.predicates.append(Predicate("p_x", "app", "state", True, expr="x"))
    with pytest.raises(ValueError, match="no obligation form"):
        obligations_of(led)


def test_an_obligation_has_no_status_to_set():
    tree = obligations_of(dual())
    assert not hasattr(tree, "status")
    with pytest.raises(dataclasses.FrozenInstanceError):
        tree.id = "other"  # type: ignore[misc]


def test_assess_does_not_touch_the_ledger():
    led = dual()
    before = led.to_dict()
    run(led, ev(COLD_AMERICANO, COLD_LATTE))
    assert led.to_dict() == before


# ---------------------------------------------------------------------------
# assessment
# ---------------------------------------------------------------------------


def test_nothing_in_the_cart_yet():
    a = run(dual(), ev())
    assert status(a, "p_store") == STATUS_SATISFIED
    assert status(a, "p_sku1") == STATUS_UNSATISFIED
    assert a.leaf("p_sku1").deviation == ("units:0/1",)
    assert status(a, "p_distinct") == STATUS_UNSATISFIED
    assert a.status == STATUS_UNSATISFIED


def test_both_drinks_in_a_verified_cart_satisfy_everything():
    a = run(dual(), ev(COLD_AMERICANO, COLD_LATTE))
    assert [c.status for c in a.children] == [STATUS_SATISFIED] * 4
    assert a.leaf("p_sku1").source == SOURCE_CART
    assert a.leaf("p_distinct").source == SOURCE_CART
    assert a.status == STATUS_SATISFIED


def test_hot_default_in_the_cart_is_a_conflict_that_names_the_key():
    """The Cotti failure: the cart holds a hot americano where a cold one was asked for."""
    a = run(dual(), ev(HOT_AMERICANO, COLD_LATTE))
    sku1 = a.leaf("p_sku1")
    assert sku1.status == STATUS_CONFLICT
    assert any("near:ice want=True got=False" in d for d in sku1.deviation)
    assert status(a, "p_sku2") == STATUS_SATISFIED
    assert a.status == STATUS_CONFLICT


def test_a_line_that_belongs_to_another_item_is_not_a_near_miss():
    a = run(dual(), ev(COLD_LATTE))
    assert status(a, "p_sku1") == STATUS_UNSATISFIED  # not a conflict: the latte is sku2's
    assert status(a, "p_sku2") == STATUS_SATISFIED


def test_more_units_than_asked_is_a_conflict():
    a = run(dual(), ev(dict(COLD_AMERICANO, qty=2), COLD_LATTE))
    assert status(a, "p_sku1") == STATUS_CONFLICT
    assert a.leaf("p_sku1").deviation[0] == "over:2/1"


def test_combo_line_does_not_count():
    a = run(dual(), ev(COMBO))
    assert status(a, "p_sku1") == STATUS_UNSATISFIED
    assert a.leaf("p_sku1").have == 0


def test_another_brand_is_a_conflict():
    a = run(dual(), ev(COLD_AMERICANO, COLD_LATTE, brand="库迪"))
    assert status(a, "p_store") == STATUS_CONFLICT
    assert a.status == STATUS_CONFLICT


def test_brand_not_observed_is_unsatisfied_not_conflict():
    a = run(dual(), ev(brand=None))
    assert a.leaf("p_store").deviation == ("brand_unobserved",)


def test_store_source_tells_a_lock_from_a_sighting():
    led = dual()
    assert run(led, ev()).leaf("p_store").source == SOURCE_OBSERVED
    led.lock_store("s1", BRAND, "branch")
    assert run(led, ev()).leaf("p_store").source == SOURCE_LOCK


def test_without_a_verified_cart_only_a_bound_witness_counts():
    led = dual()
    led.lock_store("s1", BRAND, "branch")
    assert status(run(led, no_cart()), "p_sku1") == STATUS_UNSATISFIED
    led.bind_witness("p_sku1", "r|冰美式", {"drink_family": "美式", "ice": True})
    a = run(led, no_cart())
    assert a.leaf("p_sku1").status == STATUS_SATISFIED
    assert a.leaf("p_sku1").source == SOURCE_WITNESS
    assert status(a, "p_sku2") == STATUS_UNSATISFIED
    assert status(a, "p_distinct") == STATUS_UNSATISFIED  # sku2 is still short


def test_distinct_on_witnesses_needs_different_ids():
    led = dual()
    led.lock_store("s1", BRAND, "branch")
    led.bind_witness("p_sku1", "r|a", {"drink_family": "美式", "ice": True})
    led.bind_witness("p_sku2", "r|b", {"drink_family": "拿铁", "ice": True})
    a = run(led, no_cart())
    assert (status(a, "p_distinct"), a.leaf("p_distinct").source) == (STATUS_SATISFIED, SOURCE_WITNESS)


def test_one_cart_row_cannot_serve_two_overlapping_items():
    led = dual(sku1_pred={"ice": True}, sku2_pred={"drink_family": "美式"})
    a = run(led, ev(COLD_AMERICANO))
    assert status(a, "p_sku1") == STATUS_SATISFIED and status(a, "p_sku2") == STATUS_SATISFIED
    assert a.leaf("p_distinct").deviation == ("distinct:row_shared",)
    assert a.status == STATUS_UNSATISFIED
    b = run(led, ev(COLD_AMERICANO, COLD_LATTE))  # a second row frees the assignment
    assert status(b, "p_distinct") == STATUS_SATISFIED
    assert status(b, "p_sku1") == STATUS_SATISFIED  # two cold rows, but the americano is also sku2's
    c = run(led, ev(COLD_AMERICANO, COLD_LATTE, line("冰摩卡", True, family="摩卡")))
    assert status(c, "p_sku1") == STATUS_CONFLICT  # two cold rows nobody else can claim


def test_evidence_from_facts_ignores_lines_of_an_unverified_cart():
    facts = {"store_brand": BRAND, "verified": False, "cart_lines": [COLD_AMERICANO]}
    assert evidence_from_facts(facts) == Evidence(BRAND, None)
    assert evidence_from_facts({**facts, "verified": True}).cart_lines == (COLD_AMERICANO,)


@pytest.mark.parametrize(
    "lines, want, have, deviation_head",
    [
        ([], STATUS_UNSATISFIED, 0, "units:0/2"),
        ([COLD_AMERICANO], STATUS_UNSATISFIED, 1, "units:1/2"),
        ([dict(COLD_AMERICANO, qty=2)], STATUS_SATISFIED, 2, None),
        ([dict(COLD_AMERICANO, qty=3)], STATUS_CONFLICT, 3, "over:3/2"),
        ([COLD_AMERICANO, HOT_AMERICANO], STATUS_CONFLICT, 1, "units:1/2"),
    ],
)
def test_class_count_item(lines, want, have, deviation_head):
    a = run(count_ledger(2), ev(*lines)).leaf("p_sku1")
    assert (a.status, a.have, a.need) == (want, have, 2)
    if deviation_head:
        assert a.deviation[0] == deviation_head


def test_corpus_assessment_never_claims_more_than_the_ledger_and_differs_only_where_declared():
    """On real verified cart frames: satisfied here implies satisfied in Ledger.evaluate. The two
    differ only by the declared rules (a surplus is a conflict, a combo line does not count)."""
    import json

    from mano_android_use.og.project import project_xml

    baseline = ROOT / "docs" / "og" / "baseline" / "replay-baseline.json"
    if not baseline.exists():
        pytest.skip("replay baseline not present")
    frames = [ROOT / "runs" / s["step"] for s in json.loads(baseline.read_text(encoding="utf8"))["steps"]
              if s["surface"] == "cart_panel" and (ROOT / "runs" / s["step"]).exists()]
    if len(frames) < 20:
        pytest.skip("runs/ corpus not on this machine")
    classes = [{"drink_family": "美式", "ice": True}, {"drink_family": "拿铁", "ice": True},
               {"ice": True}, {"ice": False}, {"drink_family": "茶", "ice": True}]
    compared = 0
    for f in frames:
        obs = project_xml(f.read_text(encoding="utf8"), PROFILE, density=480.0)
        if not (obs.cart_panel and obs.cart_consistent is True):
            continue
        facts = {"store_brand": BRAND, "verified": True, "cart_lines": obs.cart_lines}
        for pred in classes:
            for n in (1, 2):
                led = count_ledger(n)
                led.bind.skus[0] = SkuBind("sku1", pred, "nl_explicit", "hard")
                theirs = led.evaluate(facts).predicates["p_sku1"]
                mine = assess(obligations_of(led), led, evidence_from_facts(facts), PROFILE).leaf("p_sku1")
                if mine.status == STATUS_SATISFIED:
                    assert theirs, (f, pred, n)
                elif theirs:
                    explained = mine.deviation[0].startswith("over:") or any(
                        rb_mod.is_combo(l["name"], l.get("spec"), PROFILE) for l in obs.cart_lines
                    )
                    assert explained, (f, pred, n, mine)
                compared += 1
    assert compared >= 100


# ---------------------------------------------------------------------------
# progress
# ---------------------------------------------------------------------------


def test_progress_counts_leaves_and_capped_units():
    p0 = progress_of(run(dual(), ev()))
    assert (p0.leaves, p0.satisfied, p0.units_have, p0.units_need, p0.conflicts) == (4, 1, 0, 2, 0)
    p1 = progress_of(run(dual(), ev(COLD_AMERICANO)))
    assert (p1.satisfied, p1.units_have) == (2, 1)
    p2 = progress_of(run(dual(), ev(COLD_AMERICANO, COLD_LATTE)))
    assert p2.complete and not p1.complete


def test_progress_does_not_count_units_over_the_need():
    p = progress_of(run(count_ledger(2), ev(dict(COLD_AMERICANO, qty=3))))
    assert p.units_have == 2 and p.conflicts == 1 and not p.complete


def test_tracker_counts_identical_frames_and_resets_on_any_change():
    t = ProgressTracker()
    p = progress_of(run(dual(), ev()))
    q = progress_of(run(dual(), ev(COLD_AMERICANO)))
    assert [t.observe(p, "a"), t.observe(p, "a"), t.observe(p, "a")] == [0, 1, 2]
    assert t.observe(p, "b") == 0  # same progress, new screen
    assert t.observe(q, "b") == 0  # new progress, same screen
    assert t.observe(q, "b") == 1


def test_fingerprint_ignores_position_but_not_state():
    a = ObjNode("option", "x", 1, 2, state={"selected": False})
    assert screen_fingerprint(a) == screen_fingerprint(ObjNode("option", "x", 90, 80, state={"selected": False}))
    assert screen_fingerprint(a) != screen_fingerprint(ObjNode("option", "x", 1, 2, state={"selected": True}))
    assert screen_fingerprint(a) != screen_fingerprint(ObjNode("option", "y", 1, 2, state={"selected": False}))


# ---------------------------------------------------------------------------
# invariants
# ---------------------------------------------------------------------------


def _option(name: str, sku: SkuBind):
    sheet = project_spec_sheet((FIX / f"meituan_spec_sheet_{name}.xml").read_text(encoding="utf8"), PROFILE)
    return option_readback(sheet, sku, PROFILE)


def _locked() -> Ledger:
    led = dual()
    led.lock_store("s1", BRAND, "branch")
    return led


def test_brand_scope():
    assert check_invariants(_locked(), Probe(brand=BRAND)) == ()
    assert check_invariants(_locked(), Probe(brand=None)) == ()
    (v,) = check_invariants(_locked(), Probe(brand="库迪"))
    assert v.invariant == "brand_scope"


def test_an_add_needs_a_locked_store():
    probe = Probe(brand=BRAND, effect="L0.add")
    assert [v.invariant for v in check_invariants(dual(), probe)] == ["locked_before_add"]
    assert check_invariants(_locked(), probe) == ()
    assert check_invariants(dual(), Probe(effect="nav")) == ()


@pytest.mark.parametrize("role", [ROLE_CONFIRM_ADD, ROLE_SHEET_PLUS])
def test_confirming_a_sheet_that_disagrees_is_refused(role):
    sku = dual().bind.sku("sku1")
    hot = _option("hot", sku)
    assert hot.verdict == MISMATCH
    (v,) = check_invariants(_locked(), Probe(brand=BRAND, effect="L0.add", role=role, option=hot))
    assert v.invariant == "sheet_selection_agrees" and "ice want=True got=False" in v.detail


def test_matching_or_unreadable_sheet_is_not_refused():
    sku = dual().bind.sku("sku1")
    for readback in (_option("ice", sku), dataclasses.replace(_option("ice", sku), verdict=UNKNOWN)):
        assert check_invariants(_locked(), Probe(effect="L0.add", role=ROLE_CONFIRM_ADD, option=readback)) == ()


def test_the_sheet_check_applies_only_to_adding_roles():
    hot = _option("hot", dual().bind.sku("sku1"))
    assert check_invariants(_locked(), Probe(effect="nav", role="sheet.close", option=hot)) == ()


def test_violations_accumulate():
    hot = _option("hot", dual().bind.sku("sku1"))
    vs = check_invariants(dual(), Probe(brand="库迪", effect="L0.add", role=ROLE_CONFIRM_ADD, option=hot))
    assert {v.invariant for v in vs} == {"brand_scope", "locked_before_add", "sheet_selection_agrees"}


# ---------------------------------------------------------------------------
# mutation: break one rule, the battery must notice
# ---------------------------------------------------------------------------


def _battery() -> None:
    """A compact check of every rule the readbacks and the assessment stand on."""
    led = _locked()
    sku1 = led.bind.sku("sku1")

    # temperature words, hot wins
    assert rb_mod.temperature_of("温热", PROFILE) is False
    assert rb_mod.temperature_of("热冰", PROFILE) is False
    assert rb_mod.temperature_of("去冰", PROFILE) is True
    # a hot default on the sheet is refused, a cold one is not
    assert _option("hot", sku1).verdict == MISMATCH
    assert _option("ice", sku1).verdict == rb_mod.MATCH
    # unknown is never a pass
    assert rb_mod.line_readback([line("美式", None, family="美式")], sku1, PROFILE).units == 0
    assert _option("ice", SkuBind("s", {"drink_family": "美式"}, "nl_explicit", "hard")).verdict == UNKNOWN
    # the cart: counts, near miss, combo, over, brand, distinct
    assert run(led, ev(COLD_AMERICANO, COLD_LATTE)).status == STATUS_SATISFIED
    assert run(led, ev(COLD_AMERICANO)).leaf("p_sku1").have == 1
    assert run(led, ev(HOT_AMERICANO, COLD_LATTE)).leaf("p_sku1").status == STATUS_CONFLICT
    assert run(led, ev(COMBO)).leaf("p_sku1").have == 0
    assert run(led, ev(dict(COLD_AMERICANO, qty=2), COLD_LATTE)).status == STATUS_CONFLICT
    assert run(led, ev(COLD_AMERICANO, COLD_LATTE, brand="库迪")).status == STATUS_CONFLICT
    overlap = dual(sku1_pred={"ice": True}, sku2_pred={"drink_family": "美式"})
    assert run(overlap, ev(COLD_AMERICANO)).leaf("p_distinct").status == STATUS_UNSATISFIED
    # an unsatisfied leaf keeps the root unsatisfied
    assert run(led, ev(COLD_AMERICANO)).status == STATUS_UNSATISFIED
    # invariants
    hot = _option("hot", sku1)
    assert check_invariants(led, Probe(effect="L0.add", role=ROLE_CONFIRM_ADD, option=hot))
    assert check_invariants(dual(), Probe(effect="L0.add"))
    assert check_invariants(led, Probe(brand="库迪"))


def test_battery_passes_on_the_real_rules():
    _battery()


def _judge_wrap(fn):
    real = rb_mod.judge

    def wrapped(class_pred, attrs):
        return fn(real, class_pred, attrs)

    return wrapped


def _swap_precedence(label, profile):
    text = rb_mod.norm_label(label)
    if any(w in text for w in profile.attribute_vocab["temp_cold"]):
        return True
    if any(w in text for w in profile.attribute_vocab["temp_hot"]):
        return False
    return None


def _line_readback_plus_one(real):
    def wrapped(lines, sku, profile):
        rb = real(lines, sku, profile)
        return dataclasses.replace(rb, units=rb.units + 1)

    return wrapped


def _line_readback_no_near(real):
    def wrapped(lines, sku, profile):
        return dataclasses.replace(real(lines, sku, profile), near=())

    return wrapped


MUTANTS = {
    "judge_always_match": (rb_mod, "judge", lambda: _judge_wrap(lambda real, p, a: (rb_mod.MATCH, ()))),
    "judge_ignores_ice": (rb_mod, "judge", lambda: _judge_wrap(
        lambda real, p, a: real({k: v for k, v in p.items() if k != "ice"}, a))),
    "judge_unknown_passes": (rb_mod, "judge", lambda: _judge_wrap(
        lambda real, p, a: real({k: v for k, v in p.items() if a.get(k) is not None}, a))),
    "combo_never": (rb_mod, "is_combo", lambda: (lambda name, spec, profile: False)),
    "cold_wins_over_hot": (rb_mod, "temperature_of", lambda: _swap_precedence),
    "units_off_by_one": (ob_mod, "line_readback", lambda: _line_readback_plus_one(rb_mod.line_readback)),
    "near_miss_dropped": (ob_mod, "line_readback", lambda: _line_readback_no_near(rb_mod.line_readback)),
    "distinct_always": (ob_mod, "_distinct_assignment", lambda: (lambda options: True)),
    "root_always_satisfied": (ob_mod, "_roll_up", lambda: (lambda statuses: STATUS_SATISFIED)),
    "invariants_off": (inv_mod, "INVARIANTS", lambda: {}),
}


@pytest.mark.parametrize("name", sorted(MUTANTS))
def test_battery_catches_each_mutant(name, monkeypatch):
    module, attr, make = MUTANTS[name]
    monkeypatch.setattr(module, attr, make())
    with pytest.raises(AssertionError):
        _battery()
