"""Phase M3 Host SlotSpec thin lib."""

from __future__ import annotations

from pathlib import Path

from mano_android_use.host_slots import (
    AFF_DISMISS_SHEET,
    AFF_LIST_TAP,
    AFF_NEED_FIND,
    AFF_TYPE_REPLACE,
    SlotSpec,
    build_android_run_args,
    build_stage_from_ui,
    host_step,
    load_slot_graph,
    next_slot,
    on_done,
    pick_affordance,
    slot_peek,
    slots_from_plan_stages,
)

ROOT = Path(__file__).resolve().parents[1]
SLOTS = ROOT / "docs" / "examples" / "slots"
PLANS = ROOT / "docs" / "examples" / "plans"


def test_guotiao_under25_slots_world_state_gates():
    """Phase U1: 粿条 slots require sku / counted add, utensil C, forbid beef on verify."""
    graph = load_slot_graph(SLOTS / "meituan-guotiao-under25.slots.json")
    by_id = {s.id: s for s in graph.slots}
    assert "B_add_guotiao" in by_id
    b = by_id["B_add_guotiao"]
    assert "粿条" in (b.done_when.get("labels_all") or [])
    assert any("已添加1件" in str(x) for x in (b.done_when.get("labels_any") or []))
    c = by_id["C_required_utensil"]
    assert "餐具" in c.hints or "无需餐具" in c.hints
    d = by_id["D_verify_cart"]
    assert "粿条" in (d.done_when.get("labels_all") or [])
    assert "加量牛肉" in (d.done_when.get("forbid_labels") or [])


def test_next_slot_linear_and_on_done_replaces_hints():
    graph = load_slot_graph(SLOTS / "meituan-dual-drink.slots.json")
    prog: dict = {}
    a = next_slot(graph, prog)
    assert a is not None and a.id == "A_enter_store"
    assert a.package == "com.sankuai.meituan"
    args_a = build_android_run_args(a, prog)
    assert args_a.omit_package is False
    assert "外卖" in args_a.tree_hints
    assert "点菜" not in (a.done_when.get("labels_any") or [])

    prog = on_done(prog, a)
    assert prog["completed_slots"] == ["A_enter_store"]

    # Phase AC/AF: A1 open-search before acquire; A2 skip on search-acquire path
    a1 = next_slot(graph, prog)
    assert a1 is not None and a1.id == "A1_open_search"
    peek = slot_peek(graph, prog)
    assert peek["done"] is False
    assert "请输入商品名" in peek["suggested_find"]
    prog = on_done(prog, a1)

    # A2 is browse-only; search-acquire Host skips it
    a2 = next_slot(graph, prog)
    assert a2 is not None and a2.id == "A2_open_menu"
    prog = on_done(prog, a2)

    b = next_slot(graph, prog)
    assert b is not None and b.id == "B_add_lemon_tea"
    args_b = build_android_run_args(b, prog)
    assert args_b.omit_package is True
    assert "柠檬茶" in args_b.tree_hints  # SKU present (P2)
    assert "选规格" in args_b.tree_hints or "加入购物车" in args_b.tree_hints
    mcp = args_b.to_mcp_arguments()
    assert "package" not in mcp
    assert "柠檬茶" in mcp["tree_hints"]
    assert "已添加" in mcp["success_labels_any"]

    prog = on_done(prog, b)
    assert "柠檬茶" in prog["world"]["sku_keys"]
    assert prog["world"]["cart_count"] == 1
    # Phase T/U: while still acquiring, do not ban 已添加/去结算 into next progress.
    assert "马上抢" in prog["policy"]["banned_hint_labels"]
    assert "已添加" not in prog["policy"]["banned_hint_labels"]
    assert "去结算" not in prog["policy"]["banned_hint_labels"]

    c = next_slot(graph, prog)
    assert c is not None and c.id == "C_add_second_drink"
    # Hints replaced — not inherited bare 选规格-only from B without 奶茶
    assert c.hints[0] == "奶茶"
    assert "柠檬茶" not in c.hints

    prog = on_done(prog, c)
    assert set(prog["world"]["sku_keys"]) >= {"柠檬茶", "奶茶"}
    assert prog["world"]["cart_count"] == 2

    d = next_slot(graph, prog)
    assert d is not None and d.id == "D_verify_cart"
    assert d.hints == []
    prog = on_done(prog, d)
    assert next_slot(graph, prog) is None
    step = host_step(graph, prog)
    assert step["done"] is True
    assert slot_peek(graph, prog)["done"] is True


def test_didi_and_meituan_share_same_next_slot_api():
    meituan = load_slot_graph(SLOTS / "meituan-dual-drink.slots.json")
    didi = load_slot_graph(SLOTS / "didi-airport-fare.slots.json")
    # Identical control flow — only SlotSpec data differs
    for graph, first_id in ((meituan, "A_enter_store"), (didi, "A_open_didi")):
        prog: dict = {}
        slot = next_slot(graph, prog)
        assert slot is not None and slot.id == first_id
        prog = on_done(prog, slot)
        slot2 = next_slot(graph, prog)
        assert slot2 is not None
        assert first_id in slot2.depends_on
        args = build_android_run_args(slot2, prog)
        assert args.omit_package is True
        assert args.slot_id == slot2.id


def test_slots_from_plan_stages_linear_depends():
    import json

    plan = json.loads((PLANS / "didi-airport-carpool-vs-special.json").read_text())
    slots = slots_from_plan_stages(plan["stages"])
    assert [s.id for s in slots] == [
        "A_open_didi",
        "B_set_dest_airport",
        "C_read_carpool_and_special",
    ]
    assert slots[1].depends_on == ["A_open_didi"]
    assert slots[2].depends_on == ["B_set_dest_airport"]
    # load_slot_graph accepts plan JSON too
    g = load_slot_graph(PLANS / "meituan-lemon-tea-cart.json")
    assert g.slots[0].id == "A_enter_store"
    assert next_slot(g, {}) is not None


def test_slot_spec_from_mapping_aliases():
    s = SlotSpec.from_mapping(
        {
            "id": "x",
            "goal": "g",
            "tree_hints": "a,b",
            "success_check": {"labels_all": ["去结算"]},
            "depends_on": "p",
        }
    )
    assert s.hints == ["a", "b"]
    assert s.done_when["labels_all"] == ["去结算"]
    assert s.depends_on == ["p"]


def test_pick_affordance_c_list_first_y_thin():
    graph = load_slot_graph(SLOTS / "meituan-dual-drink.slots.json")
    c = next(s for s in graph.slots if s.id == "C_add_second_drink")
    assert pick_affordance(c, {"sheet_open": True}) == AFF_DISMISS_SHEET
    assert (
        pick_affordance(c, {"sheet_open": False, "sku2_visible": True}, sku2_needles=["奶茶"])
        == AFF_LIST_TAP
    )
    assert (
        pick_affordance(c, {"sheet_open": False, "sku2_absent": True}, sku2_needles=["奶茶"])
        == AFF_TYPE_REPLACE
    )
    assert pick_affordance(c, None) == AFF_NEED_FIND
    # Positive digest hit → list_tap without Host flag
    assert (
        pick_affordance(
            c,
            "列表 生椰拿铁 选规格 加入购物车",
            sku2_needles=["生椰拿铁"],
        )
        == AFF_LIST_TAP
    )
    args = build_stage_from_ui(
        c, {"sku2_visible": True}, {}, sku2_needles=["奶茶"]
    )
    assert "不要改搜" in args.goal
    assert args.tree_hints[0] == "奶茶"
