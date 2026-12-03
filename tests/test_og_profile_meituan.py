"""profiles/meituan.json pins the Meituan literals that the og/ core used to hardcode.

2b copied the literals into the profile and checked them against module constants.
2c removed those constants from og/, so the expected values are now written here
as literals. Changing a value in profiles/meituan.json fails these tests on purpose:
it means the replay baseline must be re-evaluated (scripts/og_baseline.py --check).
"""

from __future__ import annotations

import re

import pytest
from pathlib import Path

from mano_android_use.og.profile import load_profile_by_id

ROOT = Path(__file__).resolve().parents[1]
PROFILES = ROOT / "profiles"


def profile():
    return load_profile_by_id("meituan", PROFILES)


def test_profile_file_passes_validator():
    p = profile()
    assert p.id == "meituan"
    assert p.category == "commerce"
    assert p.payment_capability == "transactional"


def test_package():
    assert profile().package == "com.sankuai.meituan"


def test_reference_device_is_recorded():
    p = profile()
    assert dict(p.layout_reference) == {"width": 1080, "height": 2412, "density": 480}
    assert p.layout_unit == "dp"


def test_layout_dp_values_reproduce_px_at_reference_density():
    """2h: dp values were px * 160 / 480; at the reference density they give back the measured px exactly."""
    p = profile()
    px = p.layout_px_at(480)
    assert px["row_name_window"] == 260.0
    assert px["row_spec_window"] == 200.0
    assert px["row_dedupe"] == 40.0
    # previously an inline literal in _name_for_row / _desc_for_row (`-40 <= row.cy - n.cy`)
    assert px["row_name_below"] == 40.0


def test_layout_px_scales_with_density():
    px = profile().layout_px_at(420)
    assert px["row_name_window"] == 227.5
    assert px["row_spec_window"] == 175.0
    assert px["row_dedupe"] == 35.0


@pytest.mark.parametrize("bad", [0, -480, None, True, "480"])
def test_layout_px_at_rejects_bad_density(bad):
    with pytest.raises(ValueError, match="density must be a positive dpi number"):
        profile().layout_px_at(bad)


def test_patterns_compile_and_match_known_strings():
    pats = profile().patterns
    assert pats["cart_badge"].pattern == "购物车，已添加(\\d+)件商品"
    assert pats["stepper_qty"].pattern == "已添加(\\d+)份"
    assert pats["store_name"].pattern == (
        "(?P<brand>[\\u4e00-\\u9fff]{1,3}咖啡)\\s*[（(](?P<branch>[^）)]{1,30})"
    )
    assert pats["tag_only"].pattern == "^(\\d+\\s*(克|g|ml|毫升|份|人份|件)|起)$"
    assert pats["cart_badge"].search("购物车，已添加3件商品").group(1) == "3"
    assert pats["stepper_qty"].search("已添加2份").group(1) == "2"
    assert pats["tag_only"].match("500克")
    assert isinstance(pats["store_name"], re.Pattern)


def test_text_rules():
    p = profile()
    # exact tuple from the pre-2c _DESC_LIKE (git HEAD:src/mano_android_use/og/project.py)
    assert p.text_rules["desc_like"] == (
        "·",
        "、",
        "默认",
        "一件即送",
        "月售",
        "¥",
        "折后价",
        "优惠",
        "已添加",
        "选规格",
        "加购",
        "到手",
        "配送",
        "距您",
        "起送",
        "共减",
        "再减",
        "再买",
        "再享",
        "装入",
        "选用后",
        "包含打包费",
        "官方补贴",
        "温馨提示",
        "免配送",
        "免打包",
        "店内销量",
        "店内复购",
        "回头客",
        "评分",
        "综合排序",
        "历史搜索",
        "猜你想搜",
        "热门搜索",
        "热销",
        "已售罄",
        "打包费",
        "招牌",
        "推荐",
        "售罄",
        "新品",
        "限时",
        "已加购商品",
        "清空",
    )
    assert p.text_rules["desc_separators"] == ("·", "、")


def test_attribute_vocab():
    p = profile()
    assert p.attribute_vocab["drink_family"] == ("美式", "拿铁", "摩卡", "卡布奇诺", "澳白", "茶", "柠檬茶")
    assert p.attribute_vocab["modifier"] == ("全冰", "冰", "热", "大杯", "中杯", "小杯", "超大杯")
    assert p.attribute_vocab["ice_true"] == ("冰",)
    assert p.attribute_vocab["ice_false"] == ("热",)


def test_roles():
    p = profile()
    assert p.roles["retry"] == ("重新加载",)
    assert p.roles["back"] == ("返回",)


def test_surface_tokens():
    """Every label the has()/== checks in project.project_xml and the pick rules use."""
    t = profile().tokens
    assert t["spec_sheet_open"] == ("关闭选规格", "已选规格")
    assert t["spec_button"] == ("选规格",)
    assert t["cart_panel_anchor"] == ("已加购商品",)
    assert t["store_header"] == ("商家背景墙",)
    assert t["search_box"] == ("请输入商品名",)
    assert t["checkout_ready"] == ("去结算",)
    assert t["captcha"] == (
        "身份核实", "请依次点击下图图标", "请拖动下方滑块", "请向右滑动滑块", "请输入图片中的内容",
    )
    assert t["checkout"] == ("立即支付", "去支付", "确认付款", "提交订单")
    assert t["error"] == ("云端数据错误", "请求异常", "重新加载")
    assert t["image_counter"] == ("/",)
    assert t["item_detail_review"] == ("商品评价", "点评网友推荐")
    assert t["item_detail_cart"] == ("加入购物车",)
    assert t["item_detail_recommend"] == ("本店推荐",)
    assert t["global_search"] == ("历史搜索", "猜你想搜")
    assert t["store_list"] == ("综合排序", "起送")
    assert t["waimai_home_pair_a"] == ("甜点饮品", "美食")
    assert t["waimai_home_pair_b"] == ("外卖", "团购")


def test_affordances_cover_checkout_labels_with_payment_flag():
    a = profile().affordances
    assert a["立即支付"]["carries_payment"] is True
    assert a["去支付"]["carries_payment"] is True
    assert a["确认付款"]["carries_payment"] is True
    assert a["提交订单"]["class"] == "side_effect.commit"
    assert "carries_payment" not in a["提交订单"]
