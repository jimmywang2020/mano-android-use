"""Phase V: explore_list + verify_cart units."""

from __future__ import annotations

from pathlib import Path

from mano_android_use.explore_list import (
    STATUS_ABSENT,
    STATUS_FOUND,
    explore_list,
    explore_targets_from_hints,
)
from mano_android_use.run_loop import continue_hint_for_run
from mano_android_use.verify_cart import STATUS_MISMATCH, STATUS_VERIFIED, verify_cart


def test_continue_hint_absent_menu_adds_dont_explore_again():
    hint = continue_hint_for_run(
        goal="找冰美式",
        status="STUCK",
        reason="absent_after_explore targets='冰美式'",
        last_summary="labels=[点菜, 选规格, 推荐, 新品]",
        screen_digest={"labels": ["点菜", "选规格", "推荐"]},
    )
    assert "explore_again_same_surface" in hint["dont"]
    assert "in-store search" in hint["suggestion"] or "Phase X" in hint["suggestion"]


def test_continue_hint_store_header_type_in_run_not_waimai():
    """Phase AC: store header → 顶栏搜索, not 外送 / not SKU-first."""
    hint = continue_hint_for_run(
        goal="进瑞幸后店内搜加购",
        status="BUDGET_EXCEEDED",
        reason="wall_budget_ms",
        last_summary="labels=[商家背景墙, 瑞幸咖啡, 外送, 堂食店]",
        screen_digest={"labels": ["商家背景墙", "外送", "堂食店"]},
        tree_hints=[],
    )
    assert "l0_swipe_menu" in hint["dont"]
    assert "tap_外送_before_search" in hint["dont"]
    assert "explore_sku_on_header" in hint["dont"]
    assert "Phase AC" in hint["suggestion"]
    assert hint["do"]["tree_hints"] == ["搜索"]


def test_continue_hint_post_add_header_type_in_run_not_waimai():
    """Phase Z2: GOAL + cart≥1 on store header → type-in-run, not 外送."""
    hint = continue_hint_for_run(
        goal="加购冰美式见已添加1件",
        status="GOAL_REACHED",
        reason="",
        last_summary="labels=[商家背景墙, 瑞幸咖啡, 外送, 堂食店, 已添加1件]",
        screen_digest={"labels": ["商家背景墙", "外送", "堂食店", "已添加1件"]},
        progress={"world": {"cart_count": 1, "sku_keys": ["标准美式"]}},
        tree_hints=["外送", "选规格"],
    )
    assert hint["next_actor"] == "done"
    assert "tap_外送_after_add" in hint["dont"]
    assert "l0_swipe_menu" in hint["dont"]
    assert "Phase Z" in hint["suggestion"]
    assert "请输入商品名" in hint["do"]["tree_hints"]
    assert "外送" not in hint["do"]["tree_hints"]


def test_continue_hint_post_add_sheet_list_first_ad():
    """Phase AD: GOAL + cart≥1 with spec sheet → dismiss + list-tap, not type-replace."""
    hint = continue_hint_for_run(
        goal="加购金烘美式见已添加1件",
        status="GOAL_REACHED",
        reason="",
        last_summary=(
            "labels=[金烘美式, 埃塞金烘美式, 选规格, 埃塞金烘拿铁, 份量, 杯型, 已添加1件]"
        ),
        screen_digest={
            "labels": ["份量", "杯型", "已选规格", "埃塞金烘拿铁", "选规格", "已添加1件"]
        },
        progress={"world": {"cart_count": 1, "sku_keys": ["埃塞金烘美式"]}},
        tree_hints=["请输入商品名"],
    )
    assert hint["next_actor"] == "done"
    assert "type_query_while_sheet" in hint["dont"]
    assert "reopen_search_enter" in hint["dont"]
    assert "Phase AD" in hint["suggestion"]
    assert "请输入商品名" not in hint["do"]["tree_hints"]
    assert "选规格" in hint["do"]["tree_hints"]


def test_continue_hint_wrong_store_chrome_ad():
    """Phase AD4: 便利店 chrome → leave + brand search, not explore main recovery."""
    hint = continue_hint_for_run(
        goal="进入瑞幸门店",
        status="STUCK",
        reason="no_progress",
        last_summary="labels=[全家便利店（创智云城二店）, 综合分, 美团快送, ¥20起送]",
        screen_digest={"labels": ["全家便利店（创智云城二店）", "综合分", "美团快送"]},
        tree_hints=["瑞幸咖啡"],
    )
    assert "explore_as_main_recovery" in hint["dont"]
    assert "Phase AD" in hint["suggestion"]
    assert "wrong-store" in hint["suggestion"] or "便利店" in hint["suggestion"]


def test_continue_hint_error_on_store_header_suggests_search():
    """Phase AC: VLM ERROR on store header → 顶栏搜索 ResumeSpec, not 外送."""
    hint = continue_hint_for_run(
        goal="进瑞幸后店内搜",
        status="ERROR",
        reason="VLM unparseable",
        last_summary="labels=[商家背景墙, 外送, 堂食店]",
        screen_digest={"labels": ["商家背景墙", "外送", "堂食店"]},
        tree_hints=[],
    )
    assert "l0_swipe_menu" in hint["dont"]
    assert "tap_外送_before_search" in hint["dont"]
    assert "Phase AC" in hint["suggestion"]
    assert hint["do"]["tree_hints"] == ["搜索"]


def test_continue_hint_in_menu_diancai_not_header():
    """「点菜 已选中」is menu, not store-header resume."""
    hint = continue_hint_for_run(
        goal="加购",
        status="STUCK",
        reason="no_progress",
        last_summary="labels=[商家背景墙, 点菜 已选中, 新品上市, 鲜萃奶茶]",
        screen_digest={"labels": ["商家背景墙", "点菜 已选中", "新品上市"]},
        tree_hints=["冰美式"],
    )
    assert "l0_swipe_menu" not in hint["dont"]
    assert hint["do"]["tree_hints"] == ["冰美式"]


class _FakeSession:
    def __init__(self, *, pages: list[dict]):
        self.trace_id = "t"
        self.trace_dir = Path("/tmp/mau-explore-test")
        self.trace_dir.mkdir(parents=True, exist_ok=True)
        self.last_size = (1080, 2400)
        self.last_xml = ""
        self.last_package = "com.sankuai.meituan"
        self._pages = pages
        self._i = 0
        self._events: list[dict] = []
        self._swipes = 0

    def log_event(self, row):
        self._events.append(row)

    def _page(self) -> dict:
        return self._pages[min(self._i, len(self._pages) - 1)]

    def observe(self, detail="both", max_nodes=80, bump_step=True, capture_mode=None):
        p = self._page()
        self.last_xml = p.get("xml", "")
        self.last_package = p.get("package", "com.sankuai.meituan")
        return {
            "summary": p.get("summary", ""),
            "package": self.last_package,
            "screenshot_path": str(self.trace_dir / "shot.png"),
            "xml_path": str(self.trace_dir / "x.xml"),
        }

    def find(self, query, limit: int = 10):
        p = self._page()
        hits = []
        for h in p.get("hits", []):
            blob = " ".join(
                str(x) for x in (h.get("text"), h.get("desc"), h.get("resource_id")) if x
            )
            if query in blob:
                hits.append(h)
            if len(hits) >= limit:
                break
        return {"query": query, "count": len(hits), "hits": hits}

    def press(self, button, *, via=None, force_l0=False):
        return {"ok": True, "button": button, "via": via}

    def swipe(self, x1, y1, x2, y2, *, duration_ms=700, semantic_hint="", via=None, force_l0=False):
        self._swipes += 1
        if self._i < len(self._pages) - 1:
            self._i += 1
        return {"ok": True, "via": via}


def test_explore_targets_from_hints_drops_dull():
    assert explore_targets_from_hints(["选规格", "全冰经典拿铁", "加入购物车"]) == [
        "全冰经典拿铁"
    ]


def test_explore_targets_drops_arrive_success_chrome():
    # Stop-gun / arrive chrome must not embed-explore on store list
    # (Host quotes done_when in goal or puts them in tree_hints).
    assert explore_targets_from_hints(
        ["请输入商品名", "商家背景墙", "外送/自取", "瑞幸咖啡("]
    ) == []
    assert explore_targets_from_hints(
        ["请输入商家或商品名称", "外卖", "冰美式"]
    ) == ["冰美式"]


def test_explore_targets_from_hints_drops_brand_store():
    # Phase W3: enter-store brand must not embed-explore on home.
    assert explore_targets_from_hints(["外卖", "搜索", "瑞幸", "冰美式"]) == ["冰美式"]
    assert explore_targets_from_hints(["瑞幸咖啡", "选规格"]) == []


def test_explore_targets_drops_store_address_and_surface_gate():
    from mano_android_use.explore_list import (
        is_store_header_without_search,
        should_embed_explore,
    )

    # Phase X2: door-plate / address fragments
    assert explore_targets_from_hints(["创智云城 A4", "外送", "选规格"]) == []
    assert explore_targets_from_hints(["瑞幸咖啡(创智云城 A4 栋店)", "冰美式"]) == ["冰美式"]
    # Phase X1: menu/cart skip embed unless goal asks to scroll
    assert should_embed_explore(surface_guess="menu", goal="加购冰美式") is False
    assert should_embed_explore(surface_guess="cart", goal="已添加1件") is False
    assert should_embed_explore(surface_guess="list", goal="加购冰美式") is True
    assert should_embed_explore(surface_guess="menu", goal="上滑菜单直到见到冰美式") is True
    # Phase AC3: store header without search box — skip SKU embed even if surface=unknown
    header = "labels=[商家背景墙, 外送, 堂食店, 瑞幸咖啡]"
    assert is_store_header_without_search(header, ["商家背景墙", "外送"]) is True
    assert (
        should_embed_explore(
            surface_guess="unknown",
            goal="店头先点请输入商品名搜冰美式",
            summary=header,
            labels=["商家背景墙", "外送", "堂食店"],
        )
        is False
    )
    assert (
        should_embed_explore(
            surface_guess="unknown",
            goal="加购冰美式",
            summary="labels=[请输入商品名, 热门搜索]",
            labels=["请输入商品名"],
        )
        is True
    )


def test_explore_list_found_after_swipe():
    pages = [
        {
            "summary": "labels=[生椰拿铁（原创）, 小黄油拿铁]",
            "xml": '<node text="生椰拿铁（原创）"/><node text="小黄油拿铁"/>',
            "hits": [{"text": "生椰拿铁（原创）"}],
        },
        {
            "summary": "labels=[全冰经典拿铁, 选规格]",
            "xml": '<node text="全冰经典拿铁"/><node text="选规格"/>',
            "hits": [{"text": "全冰经典拿铁", "bounds": [1, 2, 3, 4]}],
        },
    ]
    s = _FakeSession(pages=pages)
    out = explore_list(
        s,
        targets=["全冰经典拿铁", "标准拿铁"],
        forbid=["生椰拿铁"],
        max_swipes=3,
        dismiss_ime=False,
    )
    assert out["status"] == STATUS_FOUND
    assert out["hit"] == "全冰经典拿铁"
    assert out["swipes"] >= 1
    assert out["ui"]["dirty"] is True
    assert "surface_guess" in out["ui"]


def test_explore_list_respects_wall_budget_ab():
    """Phase AB3: stop swiping when wall_budget_ms already exhausted."""
    pages = [
        {
            "summary": "labels=[生椰拿铁]",
            "xml": '<node text="生椰拿铁" bounds="[0,900][1080,1000]"/>',
            "hits": [{"text": "生椰拿铁"}],
        }
    ] * 6
    s = _FakeSession(pages=pages)
    # t0 in the past so first swipe gate sees elapsed >= budget.
    out = explore_list(
        s,
        targets=["标准美式"],
        forbid=["生椰拿铁"],
        max_swipes=5,
        wall_budget_ms=1,
        t0=0.0,
    )
    assert out["status"] == STATUS_ABSENT
    assert out["swipes"] == 0
    assert "wall_budget_ms" in str(out.get("reason") or "")


def test_explore_list_default_no_back_ime():
    pages = [
        {
            "summary": "labels=[选规格, 标准美式]",
            "xml": '<node text="标准美式"/><node text="选规格"/>',
            "hits": [{"text": "标准美式"}],
        }
    ]
    s = _FakeSession(pages=pages)
    out = explore_list(s, targets=["标准美式"], max_swipes=1)
    assert out["status"] == STATUS_FOUND
    assert not any(a.get("action") == "press_BACK_ime" for a in out.get("actions") or [])
    assert out["dirty"] is False


def test_explore_list_absent_and_forbid_skips_near_miss():
    pages = [
        {
            "summary": "labels=[生椰拿铁（原创）]",
            "xml": '<node text="生椰拿铁（原创）" bounds="[0,900][1080,1000]"/>',
            "hits": [{"text": "生椰拿铁（原创）"}],
        }
    ]
    s = _FakeSession(pages=pages)
    # Searching broad 拿铁 would hit 生椰; forbid must skip → ABSENT.
    out = explore_list(
        s,
        targets=["拿铁"],
        forbid=["生椰拿铁"],
        max_swipes=2,
        dismiss_ime=False,
    )
    assert out["status"] == STATUS_ABSENT
    assert s._swipes == 2


def test_verify_cart_mismatch_forbidden_and_verified():
    class _S(_FakeSession):
        def __init__(self):
            super().__init__(
                pages=[
                    {
                        "summary": (
                            "labels=[去结算, 购物车，已添加2件商品, 标准美式, 生椰拿铁（原创）]"
                        ),
                        "xml": (
                            '<node text="标准美式"/><node text="生椰拿铁（原创）"/>'
                            '<node content-desc="购物车，已添加2件商品，点击查看"/>'
                        ),
                    }
                ]
            )

    bad = verify_cart(
        _S(),
        sku_keys=["标准美式", "全冰经典拿铁"],
        forbid=["生椰拿铁"],
        min_count=2,
    )
    assert bad["status"] == STATUS_MISMATCH
    assert "生椰拿铁" in ",".join(bad["forbidden_hits"])
    assert "全冰经典拿铁" in bad["missing"]

    class _Ok(_FakeSession):
        def __init__(self):
            super().__init__(
                pages=[
                    {
                        "summary": "labels=[去结算, 已添加2件, 标准美式, 全冰经典拿铁]",
                        "xml": (
                            '<node text="标准美式"/><node text="全冰经典拿铁"/>'
                            '<node content-desc="已添加2件"/>'
                        ),
                    }
                ]
            )

    good = verify_cart(
        _Ok(),
        sku_keys=["标准美式", "全冰经典拿铁"],
        forbid=["生椰拿铁"],
        min_count=2,
    )
    assert good["status"] == STATUS_VERIFIED
    assert good["ok"] is True


def test_resume_hint_absent_after_explore():
    hint = continue_hint_for_run(
        goal="加冰拿铁",
        status="STUCK",
        reason="absent_after_explore targets='全冰经典拿铁'",
    )
    assert "ABSENT_AFTER_EXPLORE" in hint["suggestion"] or "near-miss" in hint["suggestion"]
    assert hint["next_actor"] == "host"
