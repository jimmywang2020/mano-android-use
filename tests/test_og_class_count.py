"""class_count (taskspec 10.2 step 2): recomputed per evaluation, never latched."""

from __future__ import annotations

from pathlib import Path

import pytest

from mano_android_use.og import Bind, BrandBind, Forbid, Ledger, Predicate, SkuBind, Stop, Target
from mano_android_use.og.cycle import run_cycle
from mano_android_use.og.profile import load_profile_by_id
from mano_android_use.og.project import project_xml

import test_og_cycle as T  # helpers: _cart_panel, _row, FakeDevice

PROFILE = load_profile_by_id("meituan", Path(__file__).resolve().parents[1] / "profiles")


def _ledger(n: int, drink_family: str = "美式") -> Ledger:
    bind = Bind(
        brand=BrandBind("瑞幸", "nl_explicit", "hard", aliases=["瑞幸", "瑞幸咖啡"]),
        skus=[SkuBind("sku1", {"drink_family": drink_family}, "nl_explicit", "hard")],
    )
    target = Target(
        predicates=[
            Predicate("p_store", "store", "brand_match", True, ref="bind.store.brand"),
            Predicate("p_count", "cart", "class_count", True, ref="bind.skus[slot=sku1].class_pred", n=n),
        ],
        forbid=[Forbid("f_brand", "brand_mismatch", "reject_no_bypass")],
        stop=Stop(),
    )
    return Ledger(bind=bind, target=target)


def _line(name: str, qty: int, drink_family: str) -> dict:
    return {"name": name, "qty": qty, "cy": 0, "attrs": {"drink_family": drink_family}}


def _facts(lines: list[dict], verified: bool = True) -> dict:
    return {"store_brand": "瑞幸", "verified": verified, "cart_lines": lines}


def test_one_row_two_cups_meets_n2():
    res = _ledger(2).evaluate(_facts([_line("埃塞金烘美式", 2, "美式")]))
    assert res.predicates["p_count"] is True
    assert res.done is True


def test_one_row_two_cups_does_not_meet_n3():
    res = _ledger(3).evaluate(_facts([_line("埃塞金烘美式", 2, "美式")]))
    assert res.predicates["p_count"] is False
    assert res.done is False


def test_two_rows_same_drink_sum_units():
    lines = [_line("埃塞金烘美式", 1, "美式"), _line("金奖深烘美式", 1, "美式")]
    assert _ledger(2).evaluate(_facts(lines)).done is True


def test_rows_of_other_drinks_are_not_counted():
    lines = [_line("埃塞金烘美式", 1, "美式"), _line("经典拿铁", 5, "拿铁")]
    res = _ledger(2).evaluate(_facts(lines))
    assert res.predicates["p_count"] is False


def test_not_verified_is_not_decidable_even_with_enough_units():
    res = _ledger(2).evaluate(_facts([_line("埃塞金烘美式", 2, "美式")], verified=False))
    assert res.predicates["p_count"] is False
    assert res.done is False


def test_count_is_recomputed_not_latched():
    led = _ledger(2)
    assert led.evaluate(_facts([_line("埃塞金烘美式", 2, "美式")])).done is True
    # The user removed a cup: the same ledger must not keep the old DONE.
    res = led.evaluate(_facts([_line("埃塞金烘美式", 1, "美式")]))
    assert res.predicates["p_count"] is False
    assert res.done is False


def test_no_fallback_to_older_count_when_current_observation_is_unverified():
    led = _ledger(2)
    assert led.evaluate(_facts([_line("埃塞金烘美式", 2, "美式")])).done is True
    res = led.evaluate(_facts([_line("埃塞金烘美式", 2, "美式")], verified=False))
    assert res.done is False


def test_class_count_leaves_no_witness_state():
    led = _ledger(2)
    led.evaluate(_facts([_line("埃塞金烘美式", 2, "美式")]))
    assert led.witnesses == {}


@pytest.mark.parametrize("n", [0, -1, True, 2.5, None])
def test_class_count_requires_integer_n_at_least_one(n):
    p = Predicate("p_count", "cart", "class_count", True, ref="bind.skus[slot=sku1].class_pred", n=n)
    with pytest.raises(ValueError):
        p.validate_shape()


def test_n_is_rejected_on_other_kinds():
    p = Predicate("p_sku1", "cart", "class_exists", True, ref="bind.skus[slot=sku1].class_pred", n=2)
    with pytest.raises(ValueError, match="n is only valid"):
        p.validate_shape()


def test_class_count_ref_must_point_to_existing_slot():
    led = _ledger(2)
    led.target.predicates[1] = Predicate(
        "p_count", "cart", "class_count", True, ref="bind.skus[slot=sku9].class_pred", n=2
    )
    with pytest.raises(ValueError):
        led.target.validate(led.bind)


def test_class_count_roundtrip_keeps_n():
    p = Predicate("p_count", "cart", "class_count", True, ref="bind.skus[slot=sku1].class_pred", n=2)
    assert p.to_dict()["n"] == 2
    assert Predicate.from_dict(p.to_dict()) == p


def test_run_cycle_reaches_done_for_one_row_two_cups():
    """End to end: the cycle's facts carry cart_lines from the same observation as verified."""
    led = _ledger(2)
    xml = T._cart_panel(*[n for r in [T._row("埃塞金烘美式", 1700, 2)] for n in r], badge=2)
    dev = T.FakeDevice([xml])
    res = run_cycle(dev, led, profile=PROFILE, density=480)
    assert res.status == "DONE", res.reason


def test_run_cycle_does_not_finish_one_cup_for_n2():
    led = _ledger(2)
    xml = T._cart_panel(*[n for r in [T._row("埃塞金烘美式", 1700, 1)] for n in r], badge=1)
    dev = T.FakeDevice([xml])
    res = run_cycle(dev, led, profile=PROFILE, density=480)
    assert res.status != "DONE"
