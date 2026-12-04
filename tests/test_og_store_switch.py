"""Store-switch rule and "+1" on a cart row (taskspec 10.2 item 6; refactor-plan 2.0).

Store-switch rule: a cart counts only when the run's store context is the locked branch.
- the context comes from complete entered-store names (store header, cart drawer that shows one);
- a leave surface (global_search, store_list) clears it;
- another branch sets it to that branch (not attributable to the lock).

"+1": when a class_count is short and a matching cart row has a clickable increment control,
tap it once; a tap that leaves the row's qty unchanged is re-observed once, then the run stops.
"""

from __future__ import annotations

import test_og_cycle as T  # helpers: _node, _xml, _row, _cart_panel, _dual_ledger, FakeDevice, PROFILE

from mano_android_use.og import Bind, BrandBind, Forbid, Ledger, Predicate, SkuBind, Stop, Target
from mano_android_use.og.cycle import Limits, ingest, run_cycle, step_frame
from mano_android_use.og.pick import pick_increment
from mano_android_use.og.project import StoreContext, project_xml

PROFILE = T.PROFILE
LOCK = "凯达尔集团中心大厦店"
OTHER = "悦方广场店"
ICE_AMERICANO = dict(name="标准美式", desc_line="默认·大杯·默认浓度、冰")
ICE_LATTE = dict(name="全冰经典拿铁", desc_line="默认·大杯·默认浓度、冰")


def _proj(xml: str):
    return project_xml(xml, PROFILE, density=480)


def _header(branch: str) -> str:
    return T._xml(
        T._node(text="商家背景墙", bounds="[0,0][900,600]"),
        T._node(text=f"瑞幸咖啡({branch})", bounds="[0,620][900,700]"),
    )


SEARCH = T._xml(T._node(text="历史搜索", bounds="[0,200][300,260]"))


def _rows(*specs: dict, cy0: int = 1000, qty: int = 1) -> list[str]:
    out: list[str] = []
    for i, spec in enumerate(specs):
        out += T._row(spec["name"], cy0 + 200 * i, qty, desc_line=spec["desc_line"])
    return out


def _cart(*rows: str, badge: int, brand: str | None = None) -> str:
    """A cart drawer. ``brand`` = store name shown in the drawer (None: no store name on screen)."""
    line = f"瑞幸咖啡({brand})" if brand else None
    return T._cart_panel(*rows, badge=badge, brand_line=line)


def _count_ledger(n: int) -> Ledger:
    """One ice americano, n cups (class_count, no witness)."""
    bind = Bind(
        brand=BrandBind("瑞幸", "nl_explicit", "hard", aliases=["瑞幸", "瑞幸咖啡"]),
        skus=[SkuBind("sku1", {"drink_family": "美式", "ice": True}, "nl_explicit", "hard")],
    )
    target = Target(
        predicates=[
            Predicate("p_store", "store", "brand_match", True, ref="bind.store.brand"),
            Predicate("p_sku1_n", "cart", "class_count", True, ref="bind.skus[slot=sku1].class_pred", n=n),
        ],
        forbid=[Forbid("f_brand", "brand_mismatch", "reject_no_bypass")],
        stop=Stop(),
    )
    return Ledger(bind=bind, target=target)


# ---------------------------------------------------------------------------
# StoreContext
# ---------------------------------------------------------------------------


def test_context_is_set_by_a_complete_entered_store_and_cleared_by_a_leave_surface():
    ctx = StoreContext()
    ctx.observe(_proj(_header(LOCK)))
    assert ctx.branch == LOCK
    ctx.observe(_proj(SEARCH))
    assert ctx.branch is None


def test_truncated_store_name_does_not_change_the_context():
    ctx = StoreContext()
    ctx.observe(_proj(_header(LOCK)))
    truncated = T._xml(
        T._node(text="商家背景墙", bounds="[0,0][900,600]"),
        T._node(text="瑞幸咖啡(凯达尔集团中", bounds="[0,620][900,700]"),
    )
    ctx.observe(_proj(truncated))
    assert ctx.branch == LOCK


def test_same_store_as_needs_a_known_lock_and_a_known_context():
    ctx = StoreContext()
    assert ctx.same_store_as(LOCK) is False  # no context yet
    ctx.observe(_proj(_header(LOCK)))
    assert ctx.same_store_as(LOCK) is True
    assert ctx.same_store_as(None) is False  # no lock: nothing to attribute to
    ctx.observe(_proj(_header(OTHER)))
    assert ctx.same_store_as(LOCK) is False


# ---------------------------------------------------------------------------
# store-switch rule, frame by frame (step_frame = replay and live share this)
# ---------------------------------------------------------------------------


def test_cart_after_a_leave_surface_is_not_evidence_even_though_the_store_is_locked():
    ctx = StoreContext()
    led = T._dual_ledger()
    step_frame(_proj(_header(LOCK)), led, ctx)  # locks the store
    assert led.bind.locked is not None
    step_frame(_proj(SEARCH), led, ctx)  # leave: context unknown
    cart = _cart(*_rows(ICE_AMERICANO, ICE_LATTE), badge=2)
    fr = step_frame(_proj(cart), led, ctx)
    assert fr.done is False
    assert "p_sku1" not in led.witnesses and "p_sku2" not in led.witnesses


def test_cart_on_another_branch_is_not_attributable():
    ctx = StoreContext()
    led = T._dual_ledger()
    step_frame(_proj(_header(LOCK)), led, ctx)
    step_frame(_proj(_header(OTHER)), led, ctx)  # drift: context is the other branch
    cart = _cart(*_rows(ICE_AMERICANO, ICE_LATTE), badge=2)
    fr = step_frame(_proj(cart), led, ctx)
    assert fr.done is False
    assert not led.witnesses


def test_returning_to_the_locked_branch_makes_the_cart_attributable_again():
    ctx = StoreContext()
    led = T._dual_ledger()
    step_frame(_proj(_header(LOCK)), led, ctx)
    step_frame(_proj(SEARCH), led, ctx)
    cart = _cart(*_rows(ICE_AMERICANO, ICE_LATTE), badge=2)
    assert step_frame(_proj(cart), led, ctx).done is False
    step_frame(_proj(_header(LOCK)), led, ctx)  # back on the locked store's header
    fr = step_frame(_proj(cart), led, ctx)
    assert fr.done is True
    assert set(led.witnesses) == {"p_sku1", "p_sku2"}


def test_cart_drawer_that_shows_the_locked_store_is_attributable_after_a_leave():
    ctx = StoreContext()
    led = T._dual_ledger()
    step_frame(_proj(_header(LOCK)), led, ctx)
    step_frame(_proj(SEARCH), led, ctx)
    cart = _cart(*_rows(ICE_AMERICANO, ICE_LATTE), badge=2, brand=LOCK)
    fr = step_frame(_proj(cart), led, ctx)  # the drawer names the store: context is restored
    assert fr.done is True


def test_ingest_without_a_context_uses_only_the_frame_itself():
    led = T._dual_ledger()
    # A cart frame with no store name and no context binds nothing.
    cart = _cart(*_rows(ICE_AMERICANO, ICE_LATTE), badge=2)
    ingest(_proj(_header(LOCK)), led)  # lock on the frame's own store
    assert led.bind.locked is not None
    events = ingest(_proj(cart), led)
    assert "cart_not_attributable" in events
    assert not led.witnesses


# ---------------------------------------------------------------------------
# run_cycle: the same rule, and the stop reasons
# ---------------------------------------------------------------------------


def test_run_cycle_does_not_count_a_cart_with_no_store_context():
    led = T._dual_ledger()
    ingest(_proj(_header(LOCK)), led)  # ledger locked, but the run starts with no context
    cart = _cart(*_rows(ICE_AMERICANO, ICE_LATTE), badge=2)
    dev = T.FakeDevice([cart])
    res = run_cycle(dev, led, profile=PROFILE, density=480)
    assert res.status == "NO_ACTION"
    assert "not attributable" in res.reason
    assert dev.taps == []


def test_run_cycle_reports_the_context_it_saw_on_drift():
    led = T._dual_ledger()
    ingest(_proj(_header(LOCK)), led)
    cart = _cart(*_rows(ICE_AMERICANO), badge=1, brand=OTHER)
    res = run_cycle(T.FakeDevice([cart]), led, profile=PROFILE, density=480)
    assert res.status == "NO_ACTION"
    assert OTHER in res.reason


def test_run_cycle_shared_context_carries_the_store_into_the_cart_call():
    """Live flow: the store header is read in one call, the cart drawer (no store name) in a later call."""
    led = _count_ledger(2)
    ctx = StoreContext()
    first = run_cycle(T.FakeDevice([_header(LOCK)]), led, profile=PROFILE, density=480, ctx=ctx)
    assert first.status == "NO_ACTION"  # store header has no pick rule; the lock is set by ingest
    assert led.bind.locked is not None and ctx.branch == LOCK
    dev = T.FakeDevice([_cart(*_rows(ICE_AMERICANO), badge=1), _cart(*_rows(ICE_AMERICANO, qty=2), badge=2)])
    res = run_cycle(dev, led, profile=PROFILE, density=480, ctx=ctx)
    assert res.status == "DONE"
    assert dev.taps == [(975, 1000)]


# ---------------------------------------------------------------------------
# "+1" on a cart row
# ---------------------------------------------------------------------------


def test_plus_control_is_read_from_the_clickable_row_container():
    cart = _cart(*_rows(ICE_AMERICANO), badge=1, brand=LOCK)
    obs = _proj(cart)
    line = obs.cart_lines[0]
    # _row draws the "增加，已添加1份" container at x 950..1000, y cy±25 (cy = 1000)
    assert line["plus"] == {"cx": 975, "cy": 1000}


def test_plus_is_none_when_the_only_increment_node_is_not_clickable():
    row = [
        T._node(text="标准美式", bounds="[100,940][500,970]"),
        T._node(text="默认·大杯·默认浓度、冰", bounds="[100,975][700,995]"),
        T._node(desc="减少，已添加1份", cls="android.view.ViewGroup", bounds="[860,975][900,1025]", clickable=True),
        T._node(text="1", desc="已添加1份", bounds="[910,975][940,1025]"),
        T._node(desc="增加", cls="android.widget.ImageView", bounds="[950,990][980,1010]", clickable=False),
    ]
    obs = _proj(_cart(*row, badge=1, brand=LOCK))
    assert obs.cart_lines and obs.cart_lines[0]["plus"] is None


def test_pick_increment_taps_the_row_plus_and_refuses_a_row_without_one():
    line = _proj(_cart(*_rows(ICE_AMERICANO), badge=1, brand=LOCK)).cart_lines[0]
    act = pick_increment(line, PROFILE)
    assert (act.kind, act.x, act.y, act.affordance) == ("tap", 975, 1000, "increment_plus")
    assert pick_increment({"plus": None, "name": "x", "qty": 1}, PROFILE).kind == "give_up"


def test_increment_reaches_count_with_one_tap_then_done():
    led = _count_ledger(2)
    dev = T.FakeDevice([
        _cart(*_rows(ICE_AMERICANO), badge=1, brand=LOCK),
        _cart(*_rows(ICE_AMERICANO, qty=2), badge=2, brand=LOCK),
    ])
    res = run_cycle(dev, led, profile=PROFILE, density=480)
    assert res.status == "DONE"
    assert dev.taps == [(975, 1000)]


def test_increment_is_not_taken_when_the_count_is_already_met():
    led = _count_ledger(2)
    dev = T.FakeDevice([_cart(*_rows(ICE_AMERICANO, qty=2), badge=2, brand=LOCK)])
    res = run_cycle(dev, led, profile=PROFILE, density=480)
    assert res.status == "DONE"
    assert dev.taps == []


def test_increment_that_changes_nothing_is_retried_once_then_escalates():
    led = _count_ledger(2)
    still_one = _cart(*_rows(ICE_AMERICANO), badge=1, brand=LOCK)
    dev = T.FakeDevice([still_one])
    res = run_cycle(dev, led, profile=PROFILE, density=480, limits=Limits(max_steps=6))
    assert res.status == "ESCALATE"
    assert "did not change" in res.reason
    assert dev.taps == [(975, 1000)]  # one tap only: no blind second tap that could overshoot


def test_no_increment_for_a_cart_that_is_not_attributable():
    led = _count_ledger(2)
    dev = T.FakeDevice([_cart(*_rows(ICE_AMERICANO), badge=1)])  # no store name, no context
    ingest(_proj(_header(LOCK)), led)
    res = run_cycle(dev, led, profile=PROFILE, density=480)
    assert res.status == "NO_ACTION"
    assert dev.taps == []


def test_no_increment_when_the_matching_row_has_no_clickable_plus():
    led = _count_ledger(2)
    row = [
        T._node(text="标准美式", bounds="[100,940][500,970]"),
        T._node(text="默认·大杯·默认浓度、冰", bounds="[100,975][700,995]"),
        T._node(desc="减少，已添加1份", cls="android.view.ViewGroup", bounds="[860,975][900,1025]", clickable=True),
        T._node(text="1", desc="已添加1份", bounds="[910,975][940,1025]"),
    ]
    dev = T.FakeDevice([_cart(*row, badge=1, brand=LOCK)])
    res = run_cycle(dev, led, profile=PROFILE, density=480)
    assert res.status == "NO_ACTION"
    assert "clickable +1" in res.reason
    assert dev.taps == []


def test_profile_declares_the_increment_role():
    assert PROFILE.roles["stepper_plus"] == ("增加",)
