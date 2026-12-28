"""Phase AE: stage↔ui preflight matrix + android_run wiring."""

from __future__ import annotations

from pathlib import Path

from mano_android_use.run_loop import (
    TERMINAL_CONTEXT_MISMATCH,
    TERMINAL_OK,
    android_run,
    continue_hint_for_run,
)
from mano_android_use.stage_preflight import (
    CODE_ENTER_VS_LIST,
    CODE_SEARCHBOX_VS_OPEN_SEARCH,
    CODE_SHEET_VS_OPEN_SPEC,
    CODE_SHEET_VS_TYPE,
    CODE_TYPE_WHILE_LIST,
    CODE_WRONG_STORE,
    INTENT_CONFIRM_ADD,
    INTENT_ENTER_STORE,
    INTENT_OPEN_SEARCH,
    INTENT_OPEN_SPEC,
    INTENT_TYPE_SEARCH,
    classify_stage_intent,
    preflight_stage,
)


def test_classify_intents():
    assert (
        classify_stage_intent("店头点顶栏「搜索」，直到出现「请输入商品名」")
        == INTENT_OPEN_SEARCH
    )
    assert (
        classify_stage_intent("输入「金烘美式」并搜索，点选规格加入购物车")
        == INTENT_TYPE_SEARCH
    )
    assert classify_stage_intent("点「埃塞金烘美式」旁的「选规格」打开规格") == INTENT_OPEN_SPEC
    assert (
        classify_stage_intent(
            "点加入购物车直到已添加1件",
            success_check={"labels_any": ["已添加1件"]},
        )
        == INTENT_CONFIRM_ADD
    )
    assert (
        classify_stage_intent("打开美团外卖，搜索瑞幸并进入门店") == INTENT_ENTER_STORE
    )


def test_classify_waimai_channel_not_enter_store_f3p():
    """f3o/f3p: 点外卖进入频道 must not classify as enter_store (false P-enter)."""
    for goal in (
        "点首页外卖进入外卖频道，直到顶栏出现请输入商家或商品名称；不要点金刚分类或特价饮品",
        "点首页外卖图标进入外卖频道，直到顶栏请输入商家或商品名称",
        "点首页外卖图标，到外卖频道顶栏可搜商家。不要点金刚分类或特价饮品。不要支付。",
    ):
        assert classify_stage_intent(goal) != INTENT_ENTER_STORE, goal
    # Still enter when Host really means store entry.
    assert (
        classify_stage_intent("打开美团外卖，搜索瑞幸并进入门店") == INTENT_ENTER_STORE
    )


def test_p_sheet_open_spec_mismatch():
    v = preflight_stage(
        goal="点「埃塞金烘美式」右侧「选规格」，打开规格弹层。成功看到「已选规格」。不要加入购物车。",
        tree_hints=["选规格"],
        success_check={"labels_any": ["已选规格", "份量"]},
        summary="labels=[份量, 杯型, 已选规格, 加入购物车]",
        labels=["份量", "杯型", "已选规格", "加入购物车"],
    )
    assert v.intent == INTENT_OPEN_SPEC
    assert not v.ok
    assert v.code == CODE_SHEET_VS_OPEN_SPEC
    assert "加入购物车" in v.repair_goal
    assert "type_query_while_sheet" in v.dont


def test_p_sheet_type_mismatch():
    v = preflight_stage(
        goal="清空搜索框，输入「金烘拿铁」并搜索。成功看到「埃塞金烘拿铁」。",
        tree_hints=["金烘拿铁"],
        success_check={"labels_any": ["埃塞金烘拿铁", "选规格"]},
        summary="labels=[份量, 杯型, 已选规格, 埃塞金烘拿铁, 选规格]",
        labels=["份量", "杯型", "已选规格", "埃塞金烘拿铁", "选规格"],
    )
    assert v.intent == INTENT_TYPE_SEARCH
    assert not v.ok
    assert v.code == CODE_SHEET_VS_TYPE


def test_p_searchbox_early_goal():
    v = preflight_stage(
        goal="店头点顶栏「搜索」，直到出现「请输入商品名」。",
        tree_hints=["搜索"],
        success_check={"labels_any": ["请输入商品名"]},
        summary="labels=[请输入商品名, 热门搜索]",
        labels=["请输入商品名", "热门搜索", "搜索"],
    )
    assert v.intent == INTENT_OPEN_SEARCH
    assert v.ok and v.early_goal
    assert CODE_SEARCHBOX_VS_OPEN_SEARCH in v.code or v.code == CODE_SEARCHBOX_VS_OPEN_SEARCH


def test_p_enter_wrong_store():
    v = preflight_stage(
        goal="打开美团外卖，搜索瑞幸并进入门店。",
        success_check={"labels_any": ["请输入商品名", "商家背景墙", "外送"]},
        summary="labels=[全家便利店（创智云城二店）, 综合分, 美团快送]",
        labels=["全家便利店（创智云城二店）", "综合分", "美团快送", "¥20起送"],
    )
    assert v.intent == INTENT_ENTER_STORE
    assert not v.ok
    assert v.code == CODE_WRONG_STORE


def test_wrong_store_fp_skips_when_instore_chrome():
    """Phase AF: tile text 超市 + in-store 选规格 must not fire wrong_store."""
    from mano_android_use.success_check import wrong_store_chrome

    assert not wrong_store_chrome("超市优惠 选规格 加入购物车 已添加1件")


def test_wrong_store_fp_skips_home_and_waimai_kingkong_f3p():
    """f3o/f3p: home「小象超市」/ kingkong「超市便利」≠ wrong_store page."""
    from mano_android_use.success_check import wrong_store_chrome

    home = (
        "labels=[丽雅苑, 外卖, 团购, 酒店/旅行, 闪购, 小象超市, 美食, 拼好饭]"
    )
    assert not wrong_store_chrome(home)
    kingkong = (
        "labels=[pop_dialog_area_kingkong, 美食, 甜点饮品, 超市便利, 拼好饭, 秒杀]"
    )
    assert not wrong_store_chrome(kingkong)
    # Real convenience store page still flags.
    assert wrong_store_chrome(
        "labels=[全家便利店（创智云城二店）, 综合分, 美团快送, ¥20起送]"
    )


def test_p_enter_not_mismatch_on_meituan_home_f3p():
    """Even if Host mis-labels waimai goal as enter, home 小象超市 must not P-enter."""
    v = preflight_stage(
        goal="点首页外卖进入外卖频道，直到顶栏请输入商家或商品名称",
        tree_hints=["外卖"],
        success_check={"labels_any": ["请输入商家或商品名称", "附近商家"]},
        summary=(
            "labels=[丽雅苑, 外卖, 团购, 酒店/旅行, 闪购, 小象超市, 美食, 拼好饭]"
        ),
        labels=["丽雅苑", "外卖", "团购", "闪购", "小象超市", "美食", "拼好饭"],
    )
    assert v.intent != INTENT_ENTER_STORE
    assert v.ok or v.code != CODE_WRONG_STORE


def test_p_c_type_while_list_ready():
    v = preflight_stage(
        goal="仅当第2杯 ABSENT 才改搜「生椰拿铁」并点选规格加入购物车，直到已添加2件。",
        tree_hints=["生椰拿铁", "选规格"],
        success_check={"labels_any": ["已添加2件"]},
        summary="labels=[生椰拿铁, 选规格, 已添加1件, 去结算]",
        labels=["生椰拿铁", "选规格", "已添加1件", "去结算"],
        progress={"world": {"cart_count": 1}},
    )
    assert v.intent == INTENT_TYPE_SEARCH
    assert not v.ok
    assert v.code == CODE_TYPE_WHILE_LIST
    assert "不要改搜" in v.repair_goal
    assert "生椰拿铁" in v.repair_hints


def test_p_c_allows_type_when_target_sku_absent():
    """After B, 美式 rows still show 选规格 — must not block type for ABSENT 生椰."""
    v = preflight_stage(
        goal="仅当生椰拿铁 ABSENT：清搜框后输入生椰拿铁并搜索 →「选规格」→「加入购物车」。成功须「已添加2件」。",
        tree_hints=["请输入商品名", "生椰拿铁", "选规格", "加入购物车"],
        success_check={"labels_any": ["已添加2件"]},
        summary="labels=[请输入商品名, 标准美式, 标准 美式, 选规格, 加浓 美式]",
        labels=["请输入商品名", "标准美式", "标准 美式", "选规格", "选规格", "加浓 美式"],
        progress={"world": {"cart_count": 1, "sku_keys": ["标准 美式"]}},
    )
    assert v.intent == INTENT_TYPE_SEARCH
    assert v.ok
    assert v.code != CODE_TYPE_WHILE_LIST


def test_p_enter_shop_list_tap_card():
    v = preflight_stage(
        goal="打开美团外卖，搜索「瑞幸咖啡」并进入瑞幸门店。",
        success_check={"labels_any": ["请输入商品名", "商家背景墙", "外送"]},
        summary="labels=[综合排序, 30分钟送达, 瑞幸咖啡(凯达尔集团中心大厦店), 自取]",
        labels=["综合排序", "30分钟送达", "瑞幸咖啡(凯达尔集团中心大厦店)", "自取"],
    )
    assert v.intent == INTENT_ENTER_STORE
    assert not v.ok
    assert v.code == CODE_ENTER_VS_LIST
    assert "点店名" in v.repair_goal or "卡片" in v.repair_goal


def test_reenter_goal_not_blocked_by_wrong_store():
    v = preflight_stage(
        goal="离开当前店，换另一家瑞幸进入。",
        success_check={"labels_any": ["请输入商品名"]},
        summary="labels=[全家便利店, 综合分]",
        labels=["全家便利店", "综合分"],
    )
    # enter intent + 另一家 → allow wrong_store path
    assert v.ok or v.code != CODE_WRONG_STORE or _reenter_ok(v)


def _reenter_ok(v) -> bool:
    return v.ok


def test_confirm_add_ok_while_sheet():
    v = preflight_stage(
        goal="规格弹层已开：点「加入购物车」，直到「已添加1件」。",
        tree_hints=["加入购物车"],
        success_check={"labels_any": ["已添加1件"]},
        summary="labels=[份量, 杯型, 已选规格, 加入购物车]",
        labels=["份量", "杯型", "已选规格", "加入购物车"],
    )
    assert v.intent == INTENT_CONFIRM_ADD
    assert v.ok


def test_continue_hint_context_mismatch():
    hint = continue_hint_for_run(
        goal="点选规格",
        status="CONTEXT_MISMATCH",
        reason="P-sheet:open_spec_while_sheet",
        last_summary="labels=[份量, 杯型]",
    )
    assert hint["next_actor"] == "host"
    assert "CONTEXT_MISMATCH" in hint["suggestion"]
    assert "resend_same_goal" in hint["dont"]


class _FakeSession:
    def __init__(self, *, summary: str, labels: list[str], xml: str = ""):
        self.trace_id = "ae-test"
        self.trace_dir = Path("/tmp/mau-ae-preflight")
        self.trace_dir.mkdir(parents=True, exist_ok=True)
        self.last_xml = xml or (
            "".join(f'<node text="{l}"/>' for l in labels)
        )
        self.last_package = "com.sankuai.meituan"
        self._summary = summary
        self._events: list[dict] = []

    def begin_trace(self):
        return None

    def note_android_run_begin(self):
        return None

    def ensure_awake(self, auto_wake=True):
        return {"awake": True}

    def observe(self, detail="both"):
        return {
            "summary": self._summary,
            "package": self.last_package,
            "screenshot_path": str(self.trace_dir / "shot.png"),
            "xml_path": str(self.trace_dir / "tree.xml"),
            "safety": {"allow": True},
            "capture_mode": "full",
        }

    def log_event(self, ev):
        self._events.append(ev)

    def launch(self, *a, **k):
        return {"ok": True}


def test_android_run_mismatch_sheet_open_spec(monkeypatch):
    labels = ["份量", "杯型", "已选规格", "加入购物车", "选规格"]
    summary = "package=com.sankuai.meituan; labels=[" + ", ".join(labels) + "]"
    sess = _FakeSession(summary=summary, labels=labels)

    # screen_digest_labels reads xml — provide text nodes
    res = android_run(
        sess,
        goal="点「埃塞金烘美式」右侧「选规格」，打开规格。成功见「已选规格」。不要加入购物车。",
        max_steps=4,
        tree_hints=["选规格"],
        success_check={"labels_any": ["已选规格", "份量"]},
        new_trace=True,
    )
    assert res.status == TERMINAL_CONTEXT_MISMATCH
    assert res.continue_hint is not None
    assert "加入购物车" in (res.continue_hint.get("do") or {}).get("goal", "")
    assert any(e.get("event") == "stage_preflight" for e in sess._events)


def test_android_run_searchbox_early_goal():
    labels = ["请输入商品名", "热门搜索", "搜索"]
    summary = "package=com.sankuai.meituan; labels=[" + ", ".join(labels) + "]"
    sess = _FakeSession(summary=summary, labels=labels)
    res = android_run(
        sess,
        goal="店头点顶栏「搜索」，直到出现「请输入商品名」。不要点外送。",
        max_steps=4,
        tree_hints=["搜索"],
        success_check={"labels_any": ["请输入商品名"]},
    )
    assert res.status == TERMINAL_OK
    assert "search" in (res.reason or "").lower() or "请输入" in (res.reason or "") or "open_search" in (
        res.reason or ""
    )


def test_android_run_force_stage_bypasses_mismatch():
    labels = ["份量", "杯型", "已选规格", "加入购物车"]
    summary = "package=com.sankuai.meituan; labels=[" + ", ".join(labels) + "]"
    sess = _FakeSession(summary=summary, labels=labels)

    # Will continue into loop; Grounder missing — stub observe-only then STUCK/ERROR.
    # Force bypass should not return CONTEXT_MISMATCH on step1 preflight.
    class _BoomGrounder:
        def __init__(self, *a, **k):
            self.model = "fake"

        def propose(self, *a, **k):
            raise RuntimeError("no VLM in unit")

    import mano_android_use.run_loop as rl

    orig = rl.Grounder
    rl.Grounder = _BoomGrounder  # type: ignore
    try:
        res = android_run(
            sess,
            goal="点「选规格」打开规格层。成功见「已选规格」。",
            max_steps=1,
            tree_hints=["选规格"],
            success_check={"labels_any": ["已选规格"]},
            force_stage=True,
        )
    finally:
        rl.Grounder = orig
    assert res.status != TERMINAL_CONTEXT_MISMATCH
    assert any(e.get("event") == "stage_preflight_bypassed" for e in sess._events)
