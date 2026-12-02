"""2b acceptance: profiles/meituan.json is a faithful copy of the literals in og/.

These tests compare the JSON against the module constants that project.py and
pick.py still define. Step 2c switches the code to read the profile; after that
these tests become behavior tests on the profile alone.
"""

from __future__ import annotations

from pathlib import Path

from mano_android_use.og import pick, project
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


def test_package_matches_code():
    assert profile().package == project._MEITUAN_PKG == pick.MEITUAN_PKG


def test_reference_device_is_recorded():
    p = profile()
    assert dict(p.layout_reference) == {"width": 1080, "height": 2412, "density": 480}
    assert p.layout_unit == "px"


def test_layout_px_matches_code():
    px = profile().layout_px
    assert px["row_name_window"] == project.ROW_NAME_WINDOW == 260
    assert px["row_spec_window"] == project.ROW_SPEC_WINDOW == 200
    assert px["row_dedupe"] == project.ROW_DEDUPE_PX == 40
    # Inline literal in _name_for_row and _desc_for_row (`-40 <= row.cy - n.cy`).
    # Not a module constant, so the purity scanner does not see it. Recorded here.
    assert px["row_name_below"] == 40


def test_patterns_match_code():
    pats = profile().patterns
    assert pats["cart_badge"].pattern == project._BADGE.pattern
    assert pats["stepper_qty"].pattern == project._STEPPER.pattern
    assert pats["store_name"].pattern == project._STORE.pattern
    assert pats["tag_only"].pattern == project._TAG_ONLY.pattern


def test_text_rules_match_code():
    p = profile()
    assert p.text_rules["desc_like"] == tuple(project._DESC_LIKE)
    assert p.text_rules["desc_separators"] == ("·", "、")


def test_attribute_vocab_matches_code():
    p = profile()
    assert p.attribute_vocab["drink_family"] == tuple(project._DRINK_FAMILIES)
    assert p.attribute_vocab["modifier"] == tuple(project._MODIFIERS)
    # sku_attrs(): `if "冰" in name ... elif "热" in name` (and the same for desc)
    assert p.attribute_vocab["ice_true"] == ("冰",)
    assert p.attribute_vocab["ice_false"] == ("热",)


def test_roles_match_code():
    p = profile()
    assert p.roles["retry"] == (pick.RETRY_TEXT,)
    assert p.roles["back"] == (pick.BACK_DESC,)


def test_surface_tokens_match_code_literals():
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
