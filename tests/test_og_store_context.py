"""Store context: only the store the user is in may lock the store or trigger a brand reject.

A store name on store_list or global_search is a search or list result. Regression for
11-30 S04 (locked to a list item, then every real cart was refused) and 12-02 S01 (a search
result halted the run as a brand mismatch).
"""

from __future__ import annotations

import test_og_cycle as T  # helpers: _node, _xml, _cart_panel, _proj, FakeDevice

from mano_android_use.og import Bind, BrandBind, Forbid, Ledger, Predicate, SkuBind, Stop, Target
from mano_android_use.og.cycle import ingest, run_cycle
from mano_android_use.og.guard import VERDICT_PROCEED, VERDICT_REJECT, guard
from mano_android_use.og.project import ENTERED_STORE_SURFACES, entered_store

PROFILE = T.PROFILE

LIST_STORE = "瑞幸咖啡(悦方广场店)"
ENTERED = "瑞幸咖啡(凯达尔集团中心大厦店)"

STORE_LIST = T._xml(
    T._node(text="综合排序", bounds="[0,200][300,260]"),
    T._node(text=LIST_STORE, bounds="[0,300][900,360]"),
)
STORE_HEADER = T._xml(
    T._node(text="商家背景墙", bounds="[0,0][900,600]"),
    T._node(text=ENTERED, bounds="[0,620][900,700]"),
)
STORE_HEADER_TRUNCATED = T._xml(
    T._node(text="商家背景墙", bounds="[0,0][900,600]"),
    T._node(text="瑞幸咖啡(凯达尔集团中", bounds="[0,620][900,700]"),
)
GLOBAL_SEARCH = T._xml(
    T._node(text="历史搜索", bounds="[0,200][300,260]"),
    T._node(text=ENTERED, bounds="[0,300][900,360]"),
)


def _ledger(brand: str) -> Ledger:
    bind = Bind(
        brand=BrandBind(brand, "nl_explicit", "hard", aliases=[brand, brand + "咖啡"]),
        skus=[SkuBind("sku1", {"drink_family": "美式"}, "nl_explicit", "hard")],
    )
    target = Target(
        predicates=[
            Predicate("p_store", "store", "brand_match", True, ref="bind.store.brand"),
            Predicate("p_sku1", "cart", "class_exists", True, ref="bind.skus[slot=sku1].class_pred"),
        ],
        forbid=[Forbid("f_brand", "brand_mismatch", "reject_no_bypass")],
        stop=Stop(),
    )
    return Ledger(bind=bind, target=target)


def test_entered_store_surfaces_are_store_header_and_cart_only():
    assert ENTERED_STORE_SURFACES == frozenset({"store_header", "cart_panel"})


def test_store_list_name_is_not_the_entered_store_and_does_not_lock():
    obs = T._proj(STORE_LIST)
    assert obs.surface == "store_list"
    assert obs.store is not None  # the name is visible...
    assert entered_store(obs) is None  # ...but it is not the store the user is in
    led = _ledger("瑞幸")
    ingest(obs, led)
    assert led.bind.locked is None


def test_store_header_locks_the_entered_store():
    obs = T._proj(STORE_HEADER)
    assert obs.surface == "store_header"
    led = _ledger("瑞幸")
    ingest(obs, led)
    assert led.bind.locked is not None
    assert led.bind.locked.branch == "凯达尔集团中心大厦店"


def test_list_then_entered_store_locks_the_entered_store_not_the_list_item():
    """11-30 S04: a store_list visit came before the real store page. The lock must be the real store."""
    led = _ledger("瑞幸")
    ingest(T._proj(STORE_LIST), led)
    ingest(T._proj(STORE_HEADER), led)
    assert led.bind.locked is not None
    assert led.bind.locked.branch == "凯达尔集团中心大厦店"


def test_truncated_store_header_does_not_lock():
    obs = T._proj(STORE_HEADER_TRUNCATED)
    assert obs.surface == "store_header"
    assert entered_store(obs)["complete"] is False
    led = _ledger("瑞幸")
    ingest(obs, led)
    assert led.bind.locked is None


def test_cart_panel_store_is_entered_and_locks():
    obs = T._proj(T._cart_panel(*T._row("全冰美式", 900, 1, desc_line="默认·大杯"), badge=1))
    assert obs.surface == "cart_panel"
    assert entered_store(obs) is not None
    led = _ledger("瑞幸")
    ingest(obs, led)
    assert led.bind.locked is not None


def test_search_result_of_another_brand_does_not_reject():
    """12-02 S01: the goal is 库迪; a search result showing 瑞幸 is not the store, so no halt."""
    led = _ledger("库迪")
    dec = guard(T._proj(GLOBAL_SEARCH), led)
    assert dec.verdict == VERDICT_PROCEED
    res = run_cycle(T.FakeDevice([GLOBAL_SEARCH]), led, profile=PROFILE, density=480)
    assert res.status not in ("REJECT", "HALT"), res


def test_store_list_of_another_brand_does_not_reject():
    led = _ledger("库迪")
    assert guard(T._proj(STORE_LIST), led).verdict == VERDICT_PROCEED


def test_entered_store_of_another_brand_still_rejects():
    """A wrong brand on the store page the user is in is still a hard reject (f_brand)."""
    led = _ledger("库迪")
    dec = guard(T._proj(STORE_HEADER), led)
    assert dec.verdict == VERDICT_REJECT
    res = run_cycle(T.FakeDevice([STORE_HEADER]), led, profile=PROFILE, density=480)
    assert res.status == "REJECT", res
