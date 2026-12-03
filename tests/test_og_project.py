"""M1 projection tests: structured observation from UI XML (synthetic snippets)."""

from __future__ import annotations

from pathlib import Path

from mano_android_use.og.profile import load_profile_by_id
from mano_android_use.og.project import (
    branch_compatible,
    normalize_branch,
    project_xml,
    sku_attrs,
)

ROOT = Path(__file__).resolve().parents[1]
PROFILE = load_profile_by_id("meituan", ROOT / "profiles")


def _proj(xml_text):
    return project_xml(xml_text, PROFILE, density=480)


def _attrs(name, desc=None):
    return sku_attrs(name, desc, PROFILE)


def _node(
    text: str = "",
    desc: str = "",
    cls: str = "android.widget.TextView",
    bounds: str = "[0,0][100,100]",
    clickable: bool = False,
    package: str = "com.sankuai.meituan",
) -> str:
    return (
        f'<node index="0" text="{text}" resource-id="" class="{cls}" package="{package}" '
        f'content-desc="{desc}" checkable="false" checked="false" clickable="{str(clickable).lower()}" '
        f'enabled="true" focusable="false" focused="false" scrollable="false" long-clickable="false" '
        f'password="false" selected="false" bounds="{bounds}" />'
    )


def _xml(*nodes: str) -> str:
    return "<?xml version='1.0' encoding='UTF-8' ?><hierarchy rotation=\"0\">" + "".join(nodes) + "</hierarchy>"


def _row(name: str, cy: int, qty: int, *, desc_line: str = "") -> list[str]:
    """A cart-like row: name TextView above, optional sub-line, stepper (outer + inner TextView)."""
    out = [_node(text=name, bounds=f"[100,{cy - 60}][500,{cy - 30}]")]
    if desc_line:
        out.append(_node(text=desc_line, bounds=f"[100,{cy - 25}][700,{cy - 5}]"))
    out.append(_node(desc=f"减少，已添加{qty}份", cls="android.view.ViewGroup", bounds=f"[860,{cy - 25}][900,{cy + 25}]", clickable=True))
    out.append(_node(text=str(qty), desc=f"已添加{qty}份", bounds=f"[910,{cy - 25}][940,{cy + 25}]"))
    out.append(_node(desc=f"增加，已添加{qty}份", cls="android.view.ViewGroup", bounds=f"[950,{cy - 25}][1000,{cy + 25}]", clickable=True))
    return out


# ---------------------------------------------------------------------------
# cart rows and badge
# ---------------------------------------------------------------------------


def test_cart_rows_match_badge_and_are_consistent():
    nodes = [
        _node(text="瑞幸咖啡(凯达尔集团中心大厦店)", bounds="[0,0][900,80]"),
        _node(text="商家背景墙", bounds="[0,80][900,300]"),
        # occluded background menu stepper BEFORE 已加购商品 must be ignored
        *_row("背景遮罩里的菜单项", 1800, 1),
        _node(text="已加购商品", bounds="[42,1552][312,1625]"),
        *_row("埃塞金烘美式", 1700, 1, desc_line="默认·超大杯·默认浓度、冰、不另外加糖"),
        *_row("经典拿铁", 2000, 1, desc_line="默认·大杯·默认浓度、冰、不另外加糖"),
        _node(desc="去结算", cls="android.view.ViewGroup", bounds="[800,2280][1000,2340]", clickable=True),
        _node(desc="购物车，已添加2件商品，点击查看", cls="android.view.ViewGroup", bounds="[80,2260][160,2320]", clickable=True),
    ]
    obs = _proj(_xml(*nodes))
    assert obs.surface == "cart_panel"
    assert obs.cart_panel is True
    assert obs.cart_badge == 2
    assert [(l["name"], l["qty"]) for l in obs.cart_lines] == [("埃塞金烘美式", 1), ("经典拿铁", 1)]
    assert obs.cart_qty_sum == 2
    assert obs.cart_consistent is True
    assert obs.checkout_ready is True


def test_menu_stepper_without_cart_panel_is_not_a_cart_line():
    nodes = [
        _node(text="商家背景墙", bounds="[0,0][900,200]"),
        *_row("需要餐具", 740, 1),
        _node(desc="购物车，已添加3件商品，点击查看", cls="android.view.ViewGroup", bounds="[80,2260][160,2320]"),
    ]
    obs = _proj(_xml(*nodes))
    assert obs.surface == "store_header"
    assert obs.cart_panel is False
    assert obs.cart_lines == []
    assert obs.cart_consistent is None  # cart drawer closed: partial visibility, never judge


def test_zero_qty_stepper_is_not_a_cart_line():
    nodes = [
        _node(text="已加购商品", bounds="[42,1552][312,1625]"),
        *_row("标准美式", 1800, 0),
        _node(desc="购物车，已添加1件商品，点击查看", cls="android.view.ViewGroup", bounds="[80,2260][160,2320]"),
    ]
    obs = _proj(_xml(*nodes))
    assert obs.cart_lines == []
    assert obs.cart_consistent is False  # drawer open, badge=1, 0 rows visible -> inconsistent


def test_outer_and_inner_stepper_nodes_count_once():
    nodes = [
        _node(text="已加购商品", bounds="[42,1552][312,1625]"),
        *_row("标准美式", 1800, 1),  # contains both ViewGroup and TextView carriers of 已添加1份
    ]
    obs = _proj(_xml(*nodes))
    assert len(obs.cart_lines) == 1


def test_spec_sheet_steppers_are_pending_not_cart():
    nodes = [
        _node(desc="关闭选规格", cls="android.view.ViewGroup", bounds="[500,2050][580,2100]", clickable=True),
        *_row("全冰经典拿铁", 1850, 1),
        _node(desc="购物车，已添加2件商品，点击查看", cls="android.view.ViewGroup", bounds="[80,2260][160,2320]"),
    ]
    obs = _proj(_xml(*nodes))
    assert obs.surface == "spec_sheet"
    assert obs.cart_lines == []
    assert [p["qty"] for p in obs.pending_qty] == [1]


# ---------------------------------------------------------------------------
# filters: tags are not SKU names
# ---------------------------------------------------------------------------


def test_tag_text_beside_product_is_not_chosen_as_name():
    nodes = [
        _node(text="生椰拿铁（原创）", bounds="[100,1600][500,1640]"),
        _node(text="热销", bounds="[100,1660][200,1690]"),
        _node(text="50克", bounds="[100,1700][200,1730]"),
        _node(desc="选规格", cls="android.view.ViewGroup", bounds="[900,1600][1000,1700]", clickable=True),
    ]
    obs = _proj(_xml(*nodes))
    names = [v["name"] for v in obs.visible_skus]
    assert "生椰拿铁（原创）" in names
    assert "热销" not in names
    assert "50克" not in names


# ---------------------------------------------------------------------------
# store identity
# ---------------------------------------------------------------------------


def test_store_complete_vs_truncated():
    full = _proj(_xml(_node(text="瑞幸咖啡(凯达尔集团中心大厦店)", bounds="[0,0][900,80]")))
    trunc = _proj(_xml(_node(text="瑞幸咖啡(凯达尔集...", bounds="[0,0][900,80]")))
    assert full.store["complete"] is True
    assert full.store["brand"] == "瑞幸咖啡"
    assert full.store["branch"] == "凯达尔集团中心大厦店"
    assert trunc.store["complete"] is False


def test_normalize_branch_strips_thin_spaces_and_brackets():
    assert normalize_branch("西丽\u2006366\u2006大街店") == "西丽366大街店"
    assert normalize_branch("创智云城 A4 栋店") == "创智云城A4栋店"
    assert normalize_branch("凯达尔集团中心大厦店)") == "凯达尔集团中心大厦店"


def test_branch_compatible_allows_truncation_rejects_other_branch():
    assert branch_compatible("凯达尔集团中心大厦店", "凯达尔集")  # truncated -> same store
    assert branch_compatible("凯达尔集团中心大厦店", "凯达尔集团中心大厦店")
    assert not branch_compatible("凯达尔集团中心大厦店", "西丽地铁站店")
    assert branch_compatible("凯达尔集团中心大厦店", None)  # unknown is not drift


# ---------------------------------------------------------------------------
# surface
# ---------------------------------------------------------------------------


def test_surface_global_search_vs_store_search():
    global_search = _proj(_xml(_node(text="请输入商品名", bounds="[0,0][900,80]"), _node(text="历史搜索", bounds="[0,100][300,140]")))
    store_search = _proj(_xml(_node(text="请输入商品名", bounds="[0,0][900,80]"), _node(text="热门搜索", bounds="[0,100][300,140]")))
    assert global_search.surface == "global_search"
    assert store_search.surface == "store_search"


def test_surface_store_header_when_background_wall_visible():
    obs = _proj(_xml(_node(text="商家背景墙", bounds="[0,0][900,80]")))
    assert obs.surface == "store_header"


def test_surface_item_detail_waimai_home_and_non_target_app():
    detail = _proj(_xml(
        _node(text="加量牛肉50克", bounds="[50,500][400,560]"),
        _node(text="加入购物车", bounds="[700,500][1000,560]"),
        _node(text="商品评价", bounds="[50,700][300,760]"),
    ))
    assert detail.surface == "item_detail"

    home = _proj(_xml(
        _node(text="美食", bounds="[50,300][200,360]"),
        _node(text="甜点饮品", bounds="[250,300][400,360]"),
    ))
    assert home.surface == "waimai_home"

    sms = _proj(_xml(
        _node(text="验证码", bounds="[50,300][400,360]", package="com.android.mms"),
    ))
    assert sms.surface == "non_target_app"


def test_surface_captcha_checkout_error_image_viewer_and_xml_empty():
    cap = _proj(_xml(
        _node(text="身份核实", bounds="[50,200][400,260]"),
        _node(text="请向右滑动滑块验证", bounds="[50,300][600,360]"),
    ))
    assert cap.surface == "captcha"

    pay = _proj(_xml(
        _node(text="立即支付", bounds="[700,2200][1000,2320]"),
    ))
    assert pay.surface == "checkout"

    err = _proj(_xml(
        _node(text="云端数据错误，请稍后重试", bounds="[100,800][800,860]"),
    ))
    assert err.surface == "error"

    img = _proj(_xml(
        _node(text="1", bounds="[480,100][500,140]"),
        _node(text="/", bounds="[500,100][520,140]"),
        _node(text="1", bounds="[520,100][540,140]"),
    ))
    assert img.surface == "image_viewer"

    empty = _proj(_xml(
        _node(text="10:41", bounds="[50,20][150,60]", package="com.android.systemui"),
        _node(text="", desc="", cls="android.widget.FrameLayout", bounds="[0,0][1080,2400]"),
    ))
    assert empty.surface == "xml_empty"


# ---------------------------------------------------------------------------
# SKU attributes
# ---------------------------------------------------------------------------


def test_sku_attrs_family_ice_variant():
    a = _attrs("全冰经典拿铁", None)
    assert a == {"drink_family": "拿铁", "ice": True, "variant": "经典"}
    b = _attrs("金奖深烘美式", "默认·大杯·默认浓度、冰、不另外加糖")
    assert b["drink_family"] == "美式" and b["ice"] is True and b["variant"] == "金奖深烘"
    c = _attrs("标准 美式", None)
    assert c["variant"] == "标准" and c["ice"] is None
    d = _attrs("埃塞金烘拿铁", "默认·大杯·默认浓度、热")
    assert d["ice"] is False and d["variant"] == "埃塞金烘"


# ---------------------------------------------------------------------------
# cart row name: anchor on the spec line when present (2h follow-up)
# ---------------------------------------------------------------------------


def test_cart_row_name_is_above_spec_line_not_a_caption_below_it():
    """A name-like caption between the spec line and the stepper must not be taken as the name.

    Synthetic layout with the same vertical order as a real cart row:
    name (cy 1876), spec line (cy 1938), caption (cy 1981), stepper (cy 2008).
    """
    stepper = [
        _node(desc="减少，已添加1份", cls="android.view.ViewGroup", bounds="[860,1983][900,2033]", clickable=True),
        _node(text="1", desc="已添加1份", bounds="[910,1983][940,2033]"),
        _node(desc="增加，已添加1份", cls="android.view.ViewGroup", bounds="[950,1983][1000,2033]", clickable=True),
    ]
    nodes = [
        _node(text="商家背景墙", bounds="[0,0][900,80]"),
        _node(text="已加购商品", bounds="[42,1552][312,1625]"),
        _node(text="维纳斯苹果奶绿", bounds="[246,1846][540,1906]"),
        _node(text="中杯·常规·不额外添加小料、3分糖(推荐)、少冰", bounds="[246,1916][950,1960]"),
        _node(text="匿名用户", bounds="[179,1952][339,2010]"),
        *stepper,
        _node(desc="购物车，已添加1件商品，点击查看", cls="android.view.ViewGroup", bounds="[80,2260][160,2320]", clickable=True),
    ]
    obs = _proj(_xml(*nodes))
    assert obs.surface == "cart_panel"
    assert [(l["name"], l["qty"]) for l in obs.cart_lines] == [("维纳斯苹果奶绿", 1)]
    assert obs.cart_consistent is True


def test_cart_row_without_spec_line_keeps_nearest_name_above_stepper():
    """No spec line: the old rule (nearest name above the stepper) still applies."""
    nodes = [
        _node(text="商家背景墙", bounds="[0,0][900,80]"),
        _node(text="已加购商品", bounds="[42,1552][312,1625]"),
        *_row("埃塞金烘美式", 1900, 1),
        _node(desc="购物车，已添加1件商品，点击查看", cls="android.view.ViewGroup", bounds="[80,2260][160,2320]", clickable=True),
    ]
    obs = _proj(_xml(*nodes))
    assert [(l["name"], l["qty"]) for l in obs.cart_lines] == [("埃塞金烘美式", 1)]
