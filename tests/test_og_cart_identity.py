"""Cart row identity: same product name, different spec line (real sample 2026-12-04).

The real cart panel had two rows named 全冰小黄油美式 with spec lines that differ only in
roast (深烘拼配 vs 意式拼配). Their attrs are identical, so attrs cannot tell them apart;
the row key is name + normalized spec line. See docs/og/taskspec.md 10.2.
"""

from __future__ import annotations

from pathlib import Path

from mano_android_use.og import Bind, BrandBind, Forbid, Ledger, Predicate, SkuBind, Stop, Target
from mano_android_use.og.cycle import ingest
from mano_android_use.og.profile import load_profile_by_id
from mano_android_use.og.project import normalize_spec, project_xml

MT = "com.sankuai.meituan"
ROOT = Path(__file__).resolve().parents[1]
PROFILE = load_profile_by_id("meituan", ROOT / "profiles")

DEEP = "默认·大杯·默认浓度、全冰去水、深烘拼配、不另外加糖"
ITALIAN = "默认·大杯·默认浓度、全冰去水、意式拼配、不另外加糖"


def _node(
    text: str = "",
    desc: str = "",
    cls: str = "android.widget.TextView",
    bounds: str = "[0,0][100,100]",
    clickable: bool = False,
) -> str:
    return (
        f'<node index="0" text="{text}" resource-id="" class="{cls}" package="{MT}" '
        f'content-desc="{desc}" checkable="false" checked="false" clickable="{str(clickable).lower()}" '
        f'enabled="true" focusable="false" focused="false" scrollable="false" long-clickable="false" '
        f'password="false" selected="false" bounds="{bounds}" />'
    )


def _xml(*nodes: str) -> str:
    return "<?xml version='1.0' encoding='UTF-8' ?><hierarchy rotation=\"0\">" + "".join(nodes) + "</hierarchy>"


def _row(name: str, cy: int, qty: int, *, spec: str) -> list[str]:
    """Cart row in the real order: name, spec line, stepper (same geometry as the real sample)."""
    return [
        _node(text=name, bounds=f"[246,{cy - 60}][540,{cy - 3}]"),
        _node(text=spec, bounds=f"[246,{cy - 25}][1038,{cy + 25}]"),
        _node(desc=f"减少，已添加{qty}份", cls="android.view.ViewGroup", bounds=f"[813,{cy - 33}][918,{cy + 33}]", clickable=True),
        _node(text=str(qty), desc=f"已添加{qty}份", bounds=f"[880,{cy - 33}][970,{cy + 33}]"),
        _node(desc=f"增加，已添加{qty}份", cls="android.view.ViewGroup", bounds=f"[933,{cy - 33}][1080,{cy + 33}]", clickable=True),
    ]


def _cart_panel(*rows: str, badge: int) -> str:
    nodes = [
        _node(text="瑞幸咖啡(凯达尔集团中心大厦店)", bounds="[0,0][900,80]"),
        _node(text="已加购商品", bounds="[42,1416][312,1489]"),
        *rows,
        _node(desc=f"购物车，已添加{badge}件商品，点击查看", cls="android.view.ViewGroup", bounds="[36,2220][173,2360]", clickable=True),
    ]
    return _xml(*nodes)


def _americano_pair_ledger() -> Ledger:
    """Two class_exists slots that both accept 美式 (same attrs), plus distinct_witnesses."""
    bind = Bind(
        brand=BrandBind("瑞幸", "nl_explicit", "hard", aliases=["瑞幸", "瑞幸咖啡"]),
        skus=[
            SkuBind("sku1", {"drink_family": "美式"}, "nl_explicit", "hard"),
            SkuBind("sku2", {"drink_family": "美式"}, "nl_explicit", "hard"),
        ],
    )
    target = Target(
        predicates=[
            Predicate("p_store", "store", "brand_match", True, ref="bind.store.brand"),
            Predicate("p_sku1", "cart", "class_exists", True, ref="bind.skus[slot=sku1].class_pred"),
            Predicate("p_sku2", "cart", "class_exists", True, ref="bind.skus[slot=sku2].class_pred"),
            Predicate("p_distinct", "cart", "distinct_witnesses", True, refs=["p_sku1", "p_sku2"]),
        ],
        forbid=[Forbid("f_brand", "brand_mismatch", "reject_no_bypass")],
        stop=Stop(),
    )
    return Ledger(bind=bind, target=target)


# ---------------------------------------------------------------------------
# projection: the row carries its normalized spec line
# ---------------------------------------------------------------------------


def test_normalize_spec_strips_whitespace_and_truncation_ellipsis():
    assert normalize_spec(" 默认·大杯 ， 深烘拼配 … ") == "默认·大杯，深烘拼配"
    assert normalize_spec(None) == ""


def test_cart_row_carries_spec_and_same_name_rows_differ_only_by_spec():
    xml = _cart_panel(*_row("全冰小黄油美式", 1658, 1, spec=DEEP), *_row("全冰小黄油美式", 1999, 1, spec=ITALIAN), badge=2)
    obs = project_xml(xml, PROFILE, density=480)
    assert obs.cart_consistent is True
    assert [l["name"] for l in obs.cart_lines] == ["全冰小黄油美式", "全冰小黄油美式"]
    assert [l["spec"] for l in obs.cart_lines] == [normalize_spec(DEEP), normalize_spec(ITALIAN)]
    # attrs cannot separate the two rows: that is why the row key uses the spec line
    assert obs.cart_lines[0]["attrs"] == obs.cart_lines[1]["attrs"]


# ---------------------------------------------------------------------------
# ingest: row key = name + spec line
# ---------------------------------------------------------------------------


def test_ingest_binds_two_same_name_rows_with_different_spec_to_two_slots():
    xml = _cart_panel(*_row("全冰小黄油美式", 1658, 1, spec=DEEP), *_row("全冰小黄油美式", 1999, 1, spec=ITALIAN), badge=2)
    obs = project_xml(xml, PROFILE, density=480)
    ledger = _americano_pair_ledger()
    events = ingest(obs, ledger)
    assert "bind_witness:p_sku1" in events and "bind_witness:p_sku2" in events
    ids = {ledger.witnesses["p_sku1"].sku_id, ledger.witnesses["p_sku2"].sku_id}
    assert len(ids) == 2
    brand = ledger.bind.locked.brand  # witness ids carry the locked store brand, as before this change
    assert ids == {
        f"{brand}|全冰小黄油美式|{normalize_spec(DEEP)}",
        f"{brand}|全冰小黄油美式|{normalize_spec(ITALIAN)}",
    }


def test_ingest_one_row_never_binds_two_slots():
    xml = _cart_panel(*_row("全冰小黄油美式", 1658, 1, spec=DEEP), badge=1)
    obs = project_xml(xml, PROFILE, density=480)
    ledger = _americano_pair_ledger()
    ingest(obs, ledger)
    assert "p_sku1" in ledger.witnesses
    assert "p_sku2" not in ledger.witnesses
