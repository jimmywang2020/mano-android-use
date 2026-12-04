"""Stages that must prove the cart drawer is open need a drawer-only label.

Live false positive (2026-12-04, run 20261204-114440-62ef94): a stage to open the cart drawer used
labels_any [已添加1份, 已添加1件]. Both also show on the store page bottom bar, so the check passed
with the drawer still closed and no action taken. The drawer itself shows 已加购商品 and 清空.
"""

from mano_android_use.success_check import SuccessCheck, evaluate_success

PKG = "com.sankuai.meituan"

STORE_PAGE = "labels=[商家背景墙, 瑞幸咖啡(勤诚达大厦店), 外送, 自取, 去结算, 已添加1件]"
CART_DRAWER = "labels=[已加购商品, 清空, 全冰小黄油美式, 已添加1份, 去结算, 已添加1件]"


def test_count_label_alone_passes_on_store_page_so_it_cannot_prove_the_drawer():
    v = evaluate_success(
        SuccessCheck(package=PKG, labels_any=["已添加1份", "已添加1件"]),
        package=PKG,
        summary=STORE_PAGE,
        xml="",
    )
    # Phase AG: this used to pass (the false positive the drawer stage must not
    # use). The store-page footer count alone is now blocked.
    assert not v.ok
    assert any("store_footer_cart_count" in r for r in v.reasons)


def test_drawer_marker_passes_only_when_the_drawer_is_open():
    check = SuccessCheck(package=PKG, labels_all=["已加购商品"], forbid_labels=["去结算支付"])
    assert evaluate_success(check, package=PKG, summary=CART_DRAWER, xml="").ok
    assert not evaluate_success(check, package=PKG, summary=STORE_PAGE, xml="").ok
