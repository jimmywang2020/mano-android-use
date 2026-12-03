"""Surface precedence pins (2c).

project_xml checks surfaces in a fixed order. spec_sheet must win over item_detail:
16 live spec-sheet pages also contain 商品评价 + 加入购物车 + 本店推荐, so the order
is the only thing that keeps them out of item_detail. Changing the order is a
behavior change and needs a replay baseline review (scripts/og_baseline.py --check).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from mano_android_use.og.profile import load_profile_by_id
from mano_android_use.og.project import project_xml

ROOT = Path(__file__).resolve().parents[1]
PROFILE = load_profile_by_id("meituan", ROOT / "profiles")
LIVE_SAMPLE = ROOT / "runs" / "20261124-134733-dfdea0" / "step-05.xml"


def _node(text: str = "", desc: str = "", cls: str = "android.widget.TextView",
          bounds: str = "[0,0][100,100]") -> str:
    return (
        f'<node index="0" text="{text}" resource-id="" class="{cls}" package="com.sankuai.meituan" '
        f'content-desc="{desc}" checkable="false" checked="false" clickable="false" '
        f'enabled="true" focusable="false" focused="false" scrollable="false" long-clickable="false" '
        f'password="false" selected="false" bounds="{bounds}" />'
    )


def _xml(*nodes: str) -> str:
    return "<?xml version='1.0' encoding='UTF-8' ?><hierarchy rotation=\"0\">" + "".join(nodes) + "</hierarchy>"


@pytest.mark.skipif(not LIVE_SAMPLE.is_file(), reason="runs/ sample not present")
def test_live_spec_sheet_sample_is_spec_sheet():
    xml = LIVE_SAMPLE.read_text(encoding="utf-8")
    assert project_xml(xml, PROFILE, density=480).surface == "spec_sheet"


def test_spec_sheet_beats_item_detail_tokens():
    xml = _xml(
        _node(text="关闭选规格", bounds="[0,0][300,80]"),
        _node(text="商品评价", bounds="[0,100][300,140]"),
        _node(text="加入购物车", bounds="[0,150][300,190]"),
        _node(text="本店推荐", bounds="[0,200][300,240]"),
    )
    assert project_xml(xml, PROFILE, density=480).surface == "spec_sheet"


def test_item_detail_without_sheet_is_item_detail():
    xml = _xml(
        _node(text="商品评价", bounds="[0,0][300,40]"),
        _node(text="加入购物车", bounds="[0,100][300,140]"),
        _node(text="本店推荐", bounds="[0,200][300,240]"),
    )
    assert project_xml(xml, PROFILE, density=480).surface == "item_detail"


def test_checkout_beats_spec_sheet():
    xml = _xml(
        _node(text="已选规格", bounds="[0,0][300,80]"),
        _node(text="立即支付", bounds="[0,100][300,140]"),
    )
    assert project_xml(xml, PROFILE, density=480).surface == "checkout"


def test_waimai_home_needs_both_pairs_of_words_per_pair():
    # 甜点饮品 alone is not enough; the pair is an AND within one token list
    xml = _xml(_node(text="甜点饮品", bounds="[0,0][300,80]"))
    assert project_xml(xml, PROFILE, density=480).surface == "unknown"
    xml = _xml(_node(text="外卖", bounds="[0,0][300,80]"), _node(text="团购", bounds="[0,100][300,180]"))
    assert project_xml(xml, PROFILE, density=480).surface == "waimai_home"
