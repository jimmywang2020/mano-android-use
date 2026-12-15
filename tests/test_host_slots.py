"""Phase M3 Host SlotSpec thin lib."""

from __future__ import annotations

from pathlib import Path

from mano_android_use.host_slots import (
    AFF_BRAND_TOPBAR_SEARCH,
    AFF_DISMISS_SHEET,
    AFF_ENTER_STORE,
    AFF_LIST_TAP,
    AFF_NEED_FIND,
    AFF_TYPE_REPLACE,
    AFF_WAIMAI_CHANNEL,
    SlotSpec,
    apply_goal_verify_gate,
    build_android_run_args,
    build_stage_from_ui,
    commit_slot,
    host_step,
    load_slot_graph,
    next_slot,
    on_done,
    pick_affordance,
    prepare_slot_android_run,
    sanitize_progress_for_slots,
    slot_peek,
    slot_requires_verify,
    slot_verify_mode,
    slots_from_plan_stages,
)
from mano_android_use.success_check import SuccessCheck, evaluate_success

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

    # Phase AG: requires_verify → on_done alone does not complete
    pending = on_done(prog, b)
    assert "B_add_lemon_tea" not in pending.get("completed_slots", [])
    assert pending.get("pending_verify") == "B_add_lemon_tea"
    assert next_slot(graph, pending) is not None and next_slot(graph, pending).id == "B_add_lemon_tea"

    prog = commit_slot(prog, b)
    assert prog["completed_slots"][-1] == "B_add_lemon_tea"
    assert "B_add_lemon_tea" in prog["verified_slots"]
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

    prog = commit_slot(prog, c)
    assert set(prog["world"]["sku_keys"]) >= {"柠檬茶", "奶茶"}
    assert prog["world"]["cart_count"] == 2

    d = next_slot(graph, prog)
    assert d is not None and d.id == "D_verify_cart"
    assert d.hints == []
    assert slot_requires_verify(d) is True
    prog = commit_slot(prog, d)
    assert next_slot(graph, prog) is None
    step = host_step(graph, prog)
    assert step["done"] is True
    assert slot_peek(graph, prog)["done"] is True


def test_ag_goal_gate_strips_completed_until_commit():
    graph = load_slot_graph(SLOTS / "meituan-luckin-dual-drink.slots.json")
    b = graph.by_id()["B_add_americano"]
    assert slot_requires_verify(b) is True
    args = build_android_run_args(b, {"completed_slots": ["A_enter_store", "A1_open_search"]})
    assert args.progress["active_slot"]["requires_verify"] is True
    prog, nv = apply_goal_verify_gate(args.progress, status="GOAL_REACHED")
    assert nv is not None and nv["slot_id"] == "B_add_americano"
    assert "B_add_americano" not in prog.get("completed_slots", [])
    assert prog.get("pending_verify") == "B_add_americano"
    prog2 = commit_slot(prog, b)
    assert "B_add_americano" in prog2["completed_slots"]
    assert next_slot(graph, prog2).id == "C_add_coconut_latte"


def test_ag8_luckin_enter_requires_brand_and_surface_verify():
    """UF coffee + 商家背景墙 must not GOAL; A/A1 surface-verify."""
    graph = load_slot_graph(SLOTS / "meituan-luckin-dual-drink.slots.json")
    a = graph.by_id()["A_enter_store"]
    a1 = graph.by_id()["A1_open_search"]
    assert slot_requires_verify(a) is True
    assert slot_verify_mode(a) == "surface"
    assert slot_requires_verify(a1) is True
    assert slot_verify_mode(a1) == "surface"
    assert slot_verify_mode(graph.by_id()["B_add_americano"]) == "cart"

    check = SuccessCheck.from_mapping(a.done_when)
    assert check is not None
    uf = evaluate_success(
        check,
        package="com.sankuai.meituan",
        summary=(
            "labels=[商家背景墙, 堂食店, UF coffee（南山西丽店）, "
            "到店自取, 外送, 自取]"
        ),
        xml="",
    )
    assert not uf.ok
    assert any("瑞幸咖啡" in r for r in uf.reasons)

    luckin = evaluate_success(
        check,
        package="com.sankuai.meituan",
        summary=(
            "labels=[商家背景墙, 堂食店, 瑞幸咖啡(凯达尔集团中心大厦店), "
            "到店自取, 外送, 自取]"
        ),
        xml="",
    )
    assert luckin.ok

    pending = on_done({}, a)
    assert pending.get("pending_verify") == "A_enter_store"
    assert "A_enter_store" not in pending.get("completed_slots", [])
    committed = commit_slot(pending, a)
    assert "A_enter_store" in committed["completed_slots"]
    assert "A_enter_store" in committed["verified_slots"]


def test_ag7_sanitize_strips_unverified_completed():
    graph = load_slot_graph(SLOTS / "meituan-luckin-dual-drink.slots.json")
    dirty = {
        "completed_slots": [
            "A_enter_store",
            "A1_open_search",
            "B_add_americano",
            "C_add_coconut_latte",
        ],
        "verified_slots": [],
    }
    clean, warnings = sanitize_progress_for_slots(dirty, graph)
    # AG8: A/A1 also require verify — all handwritten unverified ids stripped.
    assert clean["completed_slots"] == []
    assert any("ag7_sanitize" in w for w in warnings)
    # Verified slots are kept (including surface A).
    kept, warn2 = sanitize_progress_for_slots(
        {
            "completed_slots": ["A_enter_store", "B_add_americano"],
            "verified_slots": ["A_enter_store", "B_add_americano"],
        },
        graph,
    )
    assert kept["completed_slots"] == ["A_enter_store", "B_add_americano"]
    assert warn2 == []


def test_ag7_prepare_slot_id_seeds_active_and_overrides_goal():
    path = str(SLOTS / "meituan-luckin-dual-drink.slots.json")
    prepared = prepare_slot_android_run(
        slots_path=path,
        slot_id="B_add_americano",
        progress={
            "completed_slots": [
                "A_enter_store",
                "A1_open_search",
                "B_add_americano",  # handwritten fake
            ],
            "verified_slots": ["A_enter_store", "A1_open_search"],
        },
    )
    assert prepared["ok"] is True
    assert "B_add_americano" not in prepared["progress"]["completed_slots"]
    assert any("ag7_sanitize" in w for w in prepared["warnings"])
    args = prepared["args"]
    assert args is not None
    assert args.slot_id == "B_add_americano"
    assert args.slots_path == path
    assert args.progress["active_slot"]["requires_verify"] is True
    assert "美式" in args.goal or "美式" in "".join(args.tree_hints)
    mcp = args.to_mcp_arguments()
    assert mcp["slot_id"] == "B_add_americano"
    assert mcp["slots_path"] == path


def test_ag7_slot_peek_warns_and_embeds_slot_id():
    graph = load_slot_graph(SLOTS / "meituan-luckin-dual-drink.slots.json")
    path = str(SLOTS / "meituan-luckin-dual-drink.slots.json")
    peek = slot_peek(
        graph,
        {
            "completed_slots": ["A_enter_store", "A1_open_search", "B_add_americano"],
            "verified_slots": ["A_enter_store", "A1_open_search"],
        },
        slots_path=path,
    )
    assert "B_add_americano" not in peek["progress"]["completed_slots"]
    assert peek["warnings"]
    assert "ag7_sanitize" in peek["tip"] or "AG7" in peek["tip"]
    mcp = (peek.get("args") or {}).get("mcp_arguments") or {}
    assert mcp.get("slot_id") == "B_add_americano" or peek["slot"]["id"] == "B_add_americano"
    assert mcp.get("slots_path") == path

    pending_peek = slot_peek(
        graph,
        {
            "completed_slots": ["A_enter_store", "A1_open_search"],
            "verified_slots": ["A_enter_store", "A1_open_search"],
            "pending_verify": "B_add_americano",
            "active_slot": {"slot_id": "B_add_americano", "requires_verify": True},
        },
        slots_path=path,
    )
    assert "commit_slot" in pending_peek["tip"]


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


def test_pick_affordance_a_fixed_waimai_topbar_brand():
    """Arrive: home→外卖频道→顶栏搜品牌→点店卡 (not kingkong/promo)."""
    graph = load_slot_graph(SLOTS / "meituan-dual-drink.slots.json")
    a = next(s for s in graph.slots if s.id == "A_enter_store")
    assert {c["id"] for c in a.candidates} >= {
        "waimai_channel",
        "brand_topbar_search",
        "enter_store",
    }
    assert pick_affordance(a, "美团首页 外卖 超市") == AFF_WAIMAI_CHANNEL
    assert (
        pick_affordance(a, "请输入商家或商品名称 附近商家 综合排序")
        == AFF_BRAND_TOPBAR_SEARCH
    )
    assert (
        pick_affordance(a, "柠檬茶(某某店) 起送20 免配送费") == AFF_ENTER_STORE
    )
    assert (
        pick_affordance(a, "商家背景墙 瑞幸咖啡 外送 自取") == AFF_ENTER_STORE
    )
    stage = build_stage_from_ui(
        a, "请输入商家或商品名称 附近商家", affordance=AFF_BRAND_TOPBAR_SEARCH
    )
    assert "请输入商家或商品名称" in stage.goal
    assert "金刚" in stage.goal or "特价饮品" in stage.goal
    assert "柠檬茶" in stage.tree_hints

    luckin = load_slot_graph(SLOTS / "meituan-luckin-dual-drink.slots.json")
    la = next(s for s in luckin.slots if s.id == "A_enter_store")
    assert "瑞幸咖啡" in la.hints
    assert pick_affordance(la, "请输入商家或商品名称") == AFF_BRAND_TOPBAR_SEARCH
    brand_stage = build_stage_from_ui(
        la, "请输入商家或商品名称", affordance=AFF_BRAND_TOPBAR_SEARCH
    )
    assert "瑞幸咖啡" in brand_stage.goal
    assert "瑞幸咖啡" in brand_stage.tree_hints


def test_brand_topbar_search_done_when_rejects_waimai_feed_f3n():
    """f3n: feed 起送/瑞幸咖啡( + 金刚 ≠ brand_topbar_search DONE; 搜结果店列才算。

    Also: search gun must not hang in-store arrive labels (请输入商品名/商家背景墙)
    — those belong to enter_store only (avoids explore-on-list STUCK).
    """
    luckin = load_slot_graph(SLOTS / "meituan-luckin-dual-drink.slots.json")
    a = next(s for s in luckin.slots if s.id == "A_enter_store")
    brand_cand = next(c for c in a.candidates if c["id"] == "brand_topbar_search")
    enter_cand = next(c for c in a.candidates if c["id"] == "enter_store")
    brand_dw = brand_cand["done_when"]
    assert "起送" not in (brand_dw.get("labels_any") or [])
    assert "瑞幸咖啡(" in (brand_dw.get("labels_any") or [])
    for feed_fp in ("美食", "拼好饭", "限时秒杀", "猜你想搜"):
        assert feed_fp in (brand_dw.get("forbid_labels") or [])
    for arrive in ("请输入商品名", "商家背景墙"):
        assert arrive in (brand_dw.get("forbid_labels") or [])
        assert arrive not in (brand_dw.get("labels_any") or [])

    check = SuccessCheck.from_mapping(brand_dw)
    assert check is not None

    # Vacuous feed (f3n): nearby Luckin + kingkong — must NOT pass.
    feed = evaluate_success(
        check,
        package="com.sankuai.meituan",
        summary=(
            "labels=[美食, 拼好饭, 秒杀, 限时秒杀中, 瑞幸咖啡(稻兴环球科创中心店), "
            "起送, ¥20, 免配送费]"
        ),
        xml="",
    )
    assert not feed.ok
    assert any("forbid_labels present" in r for r in feed.reasons)

    # Suggest page after opening search box — not results yet.
    suggest = evaluate_success(
        check,
        package="com.sankuai.meituan",
        summary="labels=[茶百道, 搜索, 猜你想搜, 瑞幸, 瑞幸咖啡, 历史搜索]",
        xml="",
    )
    assert not suggest.ok

    # True brand search results store list — no feed/kingkong chrome.
    results = evaluate_success(
        check,
        package="com.sankuai.meituan",
        summary=(
            "labels=[瑞幸咖啡, 更多好价, 瑞幸咖啡(甲岸美生智谷店), 月售, 600+, "
            "起送, ¥20, 免配送费, 1.3km]"
        ),
        xml="",
    )
    assert results.ok

    # build_stage_from_ui must echo the same non-vacuous success_check.
    stage = build_stage_from_ui(
        a, "请输入商家或商品名称 附近商家", affordance=AFF_BRAND_TOPBAR_SEARCH
    )
    sc = stage.success_check
    assert "瑞幸咖啡(" in (sc.get("labels_any") or [])
    assert "起送" not in (sc.get("labels_any") or [])
    assert "美食" in (sc.get("forbid_labels") or [])
    assert "请输入商品名" in (sc.get("forbid_labels") or [])

    # enter_store still owns strong arrive; search results alone ≠ enter DONE.
    enter_check = SuccessCheck.from_mapping(enter_cand["done_when"])
    assert enter_check is not None
    assert not evaluate_success(
        enter_check,
        package="com.sankuai.meituan",
        summary=(
            "labels=[瑞幸咖啡(甲岸美生智谷店), 起送, ¥20, 更多好价]"
        ),
        xml="",
    ).ok
    assert evaluate_success(
        enter_check,
        package="com.sankuai.meituan",
        summary="labels=[商家背景墙, 瑞幸咖啡, 外送, 自取]",
        xml="",
    ).ok
