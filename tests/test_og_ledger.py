"""M0 contract tests for the 2.0 og.v0 ledger."""

from __future__ import annotations

import pytest

from mano_android_use.og import (
    REPAIR_BUDGET,
    SCHEMA,
    Bind,
    BrandBind,
    Forbid,
    Ledger,
    Predicate,
    RepairPermit,
    SkuBind,
    Stop,
    Target,
)


# ---------------------------------------------------------------------------
# fixtures
# ---------------------------------------------------------------------------


def _luckin_bind() -> Bind:
    return Bind(
        brand=BrandBind("瑞幸", "nl_explicit", "hard", aliases=["瑞幸咖啡", "luckin"]),
        skus=[
            SkuBind("sku1", {"drink_family": "美式", "ice": True}, "nl_explicit", "hard"),
            SkuBind("sku2", {"drink_family": "拿铁", "variant": "经典"}, "nl_explicit", "hard"),
        ],
    )


def _dual_drink_target() -> Target:
    return Target(
        predicates=[
            Predicate("p_store", "store", "brand_match", True, ref="bind.store.brand"),
            Predicate("p_sku1", "cart", "class_exists", True, ref="bind.skus[slot=sku1].class_pred"),
            Predicate("p_sku2", "cart", "class_exists", True, ref="bind.skus[slot=sku2].class_pred"),
            Predicate("p_distinct", "cart", "distinct_witnesses", True, refs=["p_sku1", "p_sku2"]),
            Predicate("p_surface", "checkout", "state", False, expr="ready_to_checkout"),
        ],
        forbid=[
            Forbid("f_pay", "pay_submitted", "halt_need_human"),
            Forbid("f_brand", "brand_mismatch", "reject_no_bypass"),
        ],
        stop=Stop(),
    )


def _ledger() -> Ledger:
    return Ledger(bind=_luckin_bind(), target=_dual_drink_target())


AMERICANO_ICE = {"drink_family": "美式", "variant": "金奖深烘", "ice": True}
LATTE_CLASSIC = {"drink_family": "拿铁", "variant": "经典", "ice": True}


# ---------------------------------------------------------------------------
# bind: source / strength rules
# ---------------------------------------------------------------------------


def test_source_strength_allowed_combinations():
    BrandBind("瑞幸", "nl_explicit", "hard")
    BrandBind("瑞幸", "user_confirmed", "hard")
    BrandBind("瑞幸", "nl_explicit", "soft")
    SkuBind("sku1", {"drink_family": "美式"}, "nl_explicit", "hard")


def test_host_inferred_cannot_be_hard():
    with pytest.raises(ValueError):
        BrandBind("库迪", "host_inferred", "hard")


def test_memory_observed_cannot_constrain():
    with pytest.raises(ValueError):
        SkuBind("sku1", {"drink_family": "美式"}, "memory_observed", "hard")


def test_unknown_source_rejected():
    with pytest.raises(ValueError):
        BrandBind("瑞幸", "guess", "hard")


# ---------------------------------------------------------------------------
# bind: brand alias matching (brand-level, not full store name)
# ---------------------------------------------------------------------------


def test_brand_matches_aliases_and_normalizes_whitespace():
    b = _luckin_bind().brand
    assert b.matches("瑞幸")
    assert b.matches("瑞幸咖啡")
    assert b.matches("瑞幸 咖啡")  # whitespace ignored
    assert b.matches("Luckin")  # case ignored


def test_brand_rejects_other_brand_and_empty():
    b = _luckin_bind().brand
    assert not b.matches("库迪咖啡")
    assert not b.matches("")
    assert not b.matches(None)


# ---------------------------------------------------------------------------
# bind: host_inferred hints
# ---------------------------------------------------------------------------


def test_host_inferred_conflicting_brand_is_rejected_and_does_not_override():
    bind = _luckin_bind()
    hint = bind.add_inferred("store.brand", "库迪咖啡")
    assert hint.status == "rejected_by_hard_bind"
    assert bind.brand.value == "瑞幸"  # never overridden


def test_host_inferred_matching_brand_is_accepted_but_still_soft():
    bind = _luckin_bind()
    hint = bind.add_inferred("store.brand", "瑞幸咖啡")
    assert hint.status == "accepted"
    assert hint.strength == "soft"
    assert bind.brand.value == "瑞幸"


def test_add_inferred_refuses_non_host_or_hard():
    bind = _luckin_bind()
    with pytest.raises(ValueError):
        bind.add_inferred("store.brand", "库迪咖啡", source="nl_explicit")
    with pytest.raises(ValueError):
        bind.add_inferred("store.brand", "库迪咖啡", strength="hard")


def test_lock_store_requires_matching_brand():
    led = _ledger()
    with pytest.raises(ValueError):
        led.lock_store("库迪|西丽366大街店", "库迪", "西丽366大街店")
    lock = led.lock_store("瑞幸|凯达尔集团中心大厦店", "瑞幸", "凯达尔集团中心大厦店")
    assert lock.locked_at_seq == 1
    assert led.bind.locked is lock


def test_lock_store_cannot_switch_store():
    led = _ledger()
    led.lock_store("瑞幸|凯达尔集团中心大厦店", "瑞幸", "凯达尔集团中心大厦店")
    with pytest.raises(ValueError):
        led.lock_store("瑞幸|灵芝地铁站店", "瑞幸", "灵芝地铁站店")


# ---------------------------------------------------------------------------
# target: validation
# ---------------------------------------------------------------------------


def test_target_rejects_duplicate_predicate_ids():
    t = _dual_drink_target()
    t.predicates.append(Predicate("p_store", "store", "brand_match", True, ref="bind.store.brand"))
    with pytest.raises(ValueError):
        Ledger(bind=_luckin_bind(), target=t)


def test_class_exists_ref_must_point_to_existing_slot():
    t = _dual_drink_target()
    t.predicates[1] = Predicate("p_sku1", "cart", "class_exists", True, ref="bind.skus[slot=sku9].class_pred")
    with pytest.raises(ValueError):
        Ledger(bind=_luckin_bind(), target=t)


def test_distinct_needs_two_class_refs():
    t = _dual_drink_target()
    t.predicates[3] = Predicate("p_distinct", "cart", "distinct_witnesses", True, refs=["p_sku1"])
    with pytest.raises(ValueError):
        Ledger(bind=_luckin_bind(), target=t)


def test_forbid_rejects_unknown_action_and_expr():
    t = _dual_drink_target()
    t.forbid[0] = Forbid("f_pay", "pay_submitted", "retry_forever")
    with pytest.raises(ValueError):
        Ledger(bind=_luckin_bind(), target=t)
    t = _dual_drink_target()
    t.forbid[0] = Forbid("f_pay", "store.brand not in aliases", "halt_need_human")  # free text not allowed
    with pytest.raises(ValueError):
        Ledger(bind=_luckin_bind(), target=t)


# ---------------------------------------------------------------------------
# witnesses: class predicate -> concrete instance
# ---------------------------------------------------------------------------


def test_class_pred_matches_semantic_family_not_literal_label():
    sku1 = _luckin_bind().sku("sku1")
    assert sku1.matches(AMERICANO_ICE)  # 金奖深烘美式（冰） satisfies 冰美式
    assert not sku1.matches({"drink_family": "拿铁", "ice": True})
    assert not sku1.matches({"drink_family": "美式", "ice": False})


def test_class_pred_rejects_unknown_key():
    with pytest.raises(ValueError):
        SkuBind("sku1", {"name": "冰美式"}, "nl_explicit", "hard")


def test_bind_witness_enforces_class_match():
    led = _ledger()
    led.lock_store("瑞幸|凯达尔集团中心大厦店", "瑞幸", "凯达尔集团中心大厦店")
    with pytest.raises(ValueError):
        led.bind_witness("p_sku1", "瑞幸|全冰经典拿铁", LATTE_CLASSIC)
    w = led.bind_witness("p_sku1", "瑞幸|金奖深烘美式", AMERICANO_ICE)
    assert w.sku_id == "瑞幸|金奖深烘美式"


def test_witness_is_locked_once_bound():
    led = _ledger()
    led.lock_store("瑞幸|凯达尔集团中心大厦店", "瑞幸", "凯达尔集团中心大厦店")
    led.bind_witness("p_sku1", "瑞幸|金奖深烘美式", AMERICANO_ICE)
    with pytest.raises(ValueError):
        led.bind_witness("p_sku1", "瑞幸|标准美式", AMERICANO_ICE)


# ---------------------------------------------------------------------------
# evaluation: forbid, distinct, verify, stop
# ---------------------------------------------------------------------------


def test_brand_forbid_triggers_and_cannot_be_bypassed():
    led = _ledger()
    res = led.evaluate({"store_brand": "库迪"})
    assert res.forbid_triggered == ["f_brand"]
    assert res.done is False
    assert res.halt == "f_brand:reject_no_bypass"
    with pytest.raises(PermissionError):
        led.attempt_bypass("f_brand")


def test_pay_submitted_forbid_halts_for_human():
    led = _ledger()
    res = led.evaluate({"store_brand": "瑞幸", "pay_submitted": True})
    assert "f_pay" in res.forbid_triggered
    assert res.halt == "f_pay:halt_need_human"
    assert res.done is False


def test_distinct_witnesses_block_double_counting_same_sku():
    # Both class predicates are 美式+ice, so one SKU could satisfy both.
    bind = Bind(
        brand=BrandBind("瑞幸", "nl_explicit", "hard", aliases=["瑞幸咖啡"]),
        skus=[
            SkuBind("sku1", {"drink_family": "美式", "ice": True}, "nl_explicit", "hard"),
            SkuBind("sku2", {"drink_family": "美式", "ice": True}, "nl_explicit", "hard"),
        ],
    )
    t = Target(
        predicates=[
            Predicate("p_store", "store", "brand_match", True, ref="bind.store.brand"),
            Predicate("p_sku1", "cart", "class_exists", True, ref="bind.skus[slot=sku1].class_pred"),
            Predicate("p_sku2", "cart", "class_exists", True, ref="bind.skus[slot=sku2].class_pred"),
            Predicate("p_distinct", "cart", "distinct_witnesses", True, refs=["p_sku1", "p_sku2"]),
        ],
        forbid=[],
    )
    led = Ledger(bind=bind, target=t)
    led.lock_store("瑞幸|凯达尔集团中心大厦店", "瑞幸", "凯达尔集团中心大厦店")
    led.bind_witness("p_sku1", "瑞幸|金奖深烘美式", AMERICANO_ICE)
    led.bind_witness("p_sku2", "瑞幸|金奖深烘美式", AMERICANO_ICE)  # same SKU, double count attempt
    res = led.evaluate({"store_brand": "瑞幸", "verified": True})
    assert res.predicates["p_sku1"] and res.predicates["p_sku2"]
    assert res.predicates["p_distinct"] is False
    assert res.done is False


def test_witness_requires_locked_store():
    led = _ledger()
    with pytest.raises(ValueError):
        led.bind_witness("p_sku1", "瑞幸|金奖深烘美式", AMERICANO_ICE)


def test_done_requires_verify_when_stop_demands_it():
    led = _ledger()
    led.lock_store("瑞幸|凯达尔集团中心大厦店", "瑞幸", "凯达尔集团中心大厦店")
    led.bind_witness("p_sku1", "瑞幸|金奖深烘美式", AMERICANO_ICE)
    led.bind_witness("p_sku2", "瑞幸|全冰经典拿铁", LATTE_CLASSIC)
    not_verified = led.evaluate({"store_brand": "瑞幸", "verified": False})
    assert not_verified.hard_ok is True
    assert not_verified.done is False
    verified = led.evaluate({"store_brand": "瑞幸", "verified": True})
    assert verified.done is True
    assert verified.halt is None


def test_done_false_when_hard_predicate_missing():
    led = _ledger()
    led.lock_store("瑞幸|凯达尔集团中心大厦店", "瑞幸", "凯达尔集团中心大厦店")
    led.bind_witness("p_sku1", "瑞幸|金奖深烘美式", AMERICANO_ICE)
    res = led.evaluate({"store_brand": "瑞幸", "verified": True})
    assert res.predicates["p_sku2"] is False
    assert res.done is False


def test_state_predicate_is_soft_and_does_not_block_done():
    led = _ledger()
    led.lock_store("瑞幸|凯达尔集团中心大厦店", "瑞幸", "凯达尔集团中心大厦店")
    led.bind_witness("p_sku1", "瑞幸|金奖深烘美式", AMERICANO_ICE)
    led.bind_witness("p_sku2", "瑞幸|全冰经典拿铁", LATTE_CLASSIC)
    res = led.evaluate({"store_brand": "瑞幸", "verified": True, "state": {"ready_to_checkout": False}})
    assert res.predicates["p_surface"] is False
    assert res.done is True


# ---------------------------------------------------------------------------
# repair: Pick-only, declared breaks, witness-protected, budgeted
# ---------------------------------------------------------------------------


def test_repair_must_come_from_pick():
    led = _ledger()
    with pytest.raises(ValueError):
        led.issue_repair(RepairPermit("leave_store", "store:S1", ["store.arrived"], "x", issued_by="sense"))


def test_repair_must_declare_breaks_and_reason():
    led = _ledger()
    with pytest.raises(ValueError):
        led.issue_repair(RepairPermit("leave_store", "store:S1", [], "x"))
    with pytest.raises(ValueError):
        led.issue_repair(RepairPermit("leave_store", "store:S1", ["store.arrived"], ""))


def test_repair_may_not_break_bound_witness():
    led = _ledger()
    led.lock_store("瑞幸|凯达尔集团中心大厦店", "瑞幸", "凯达尔集团中心大厦店")
    led.bind_witness("p_sku1", "瑞幸|金奖深烘美式", AMERICANO_ICE)
    out = led.issue_repair(RepairPermit("remove_line", "cart", ["p_sku1"], "wrong size"))
    assert out["status"] == "need_human"


def test_repair_budget_is_enforced():
    led = _ledger()
    for i in range(REPAIR_BUDGET):
        out = led.issue_repair(RepairPermit("close_sheet", "sheet", [f"sheet.open#{i}"], "stuck"))
        assert out["status"] == "approved"
    out = led.issue_repair(RepairPermit("close_sheet", "sheet", ["sheet.open#x"], "stuck again"))
    assert out["status"] == "need_human"
    assert led.repairs_used == REPAIR_BUDGET


# ---------------------------------------------------------------------------
# unbound debug channel
# ---------------------------------------------------------------------------


def test_unbound_act_is_counted_and_journaled():
    led = _ledger()
    led.record_unbound("manual tap for debugging")
    assert led.unbound_count == 1
    last = led.history[-1]
    assert last["event"] == "unbound_act"
    assert last["bound"] is False
    assert last["channel"] == "debug"


# ---------------------------------------------------------------------------
# serialization
# ---------------------------------------------------------------------------


def test_ledger_roundtrip_preserves_state():
    led = _ledger()
    led.bind.add_inferred("store.brand", "库迪咖啡")
    led.lock_store("瑞幸|凯达尔集团中心大厦店", "瑞幸", "凯达尔集团中心大厦店")
    led.bind_witness("p_sku1", "瑞幸|金奖深烘美式", AMERICANO_ICE)
    led.record_unbound("debug")
    led.issue_repair(RepairPermit("close_sheet", "sheet", ["sheet.open"], "stuck"))

    d = led.to_dict()
    assert d["schema"] == SCHEMA
    again = Ledger.from_dict(d)
    assert again.to_dict() == d
    assert again.witnesses["p_sku1"].sku_id == "瑞幸|金奖深烘美式"
    assert again.bind.inferred_hints[0].status == "rejected_by_hard_bind"
    assert again.repairs_used == 1


def test_from_dict_rejects_wrong_schema():
    led = _ledger()
    d = led.to_dict()
    d["schema"] = "og.v9"
    with pytest.raises(ValueError):
        Ledger.from_dict(d)


def test_predicate_has_no_qty_field_and_serializes_without_it():
    p = Predicate("p_sku1", "cart", "class_exists", True, ref="bind.skus[slot=sku1].class_pred")
    assert not hasattr(p, "qty")
    assert "qty" not in p.to_dict()


def test_predicate_from_dict_rejects_stored_qty_instead_of_dropping_it():
    # A stored qty means a count was intended; silently ignoring it would turn 2 cups into 1.
    stored = {"id": "p_sku1", "on": "cart", "kind": "class_exists", "hard": True,
              "ref": "bind.skus[slot=sku1].class_pred", "qty": 2}
    with pytest.raises(ValueError, match="qty"):
        Predicate.from_dict(stored)


def test_predicate_roundtrip_without_qty():
    p = Predicate("p_sku1", "cart", "class_exists", True, ref="bind.skus[slot=sku1].class_pred")
    assert Predicate.from_dict(p.to_dict()) == p
