"""M2 tests: guard / pick / cycle on scripted XML (offline, no device)."""

from __future__ import annotations

from pathlib import Path

import pytest

from mano_android_use.og import Bind, BrandBind, Forbid, Ledger, Predicate, SkuBind, Stop, Target
from mano_android_use.og.cycle import Limits, run_cycle
from mano_android_use.og.guard import (
    Decision,
    VERDICT_HANDOFF,
    VERDICT_NEED_HUMAN,
    VERDICT_PROCEED,
    VERDICT_RECOVER,
    VERDICT_REJECT,
    VERDICT_REOBSERVE,
    VERDICT_SCREENSHOT,
    guard,
)
from mano_android_use.og.pick import pick
from mano_android_use.og.profile import load_profile_by_id
from mano_android_use.og.project import project_xml

MT = "com.sankuai.meituan"
ROOT = Path(__file__).resolve().parents[1]
PROFILE = load_profile_by_id("meituan", ROOT / "profiles")


def _proj(xml_text):
    return project_xml(xml_text, PROFILE, density=480)


def _pick(xml_text, decision):
    return pick(xml_text, decision, PROFILE)


# ---------------------------------------------------------------------------
# fixtures
# ---------------------------------------------------------------------------


def _node(
    text: str = "",
    desc: str = "",
    cls: str = "android.widget.TextView",
    bounds: str = "[0,0][100,100]",
    clickable: bool = False,
    package: str = MT,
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
    out = [_node(text=name, bounds=f"[100,{cy - 60}][500,{cy - 30}]")]
    if desc_line:
        out.append(_node(text=desc_line, bounds=f"[100,{cy - 25}][700,{cy - 5}]"))
    out.append(_node(desc=f"减少，已添加{qty}份", cls="android.view.ViewGroup", bounds=f"[860,{cy - 25}][900,{cy + 25}]", clickable=True))
    out.append(_node(text=str(qty), desc=f"已添加{qty}份", bounds=f"[910,{cy - 25}][940,{cy + 25}]"))
    out.append(_node(desc=f"增加，已添加{qty}份", cls="android.view.ViewGroup", bounds=f"[950,{cy - 25}][1000,{cy + 25}]", clickable=True))
    return out


def _cart_panel(*rows: str, badge: int, brand_line: str | None = "瑞幸咖啡(凯达尔集团中心大厦店)") -> str:
    nodes: list[str] = []
    if brand_line:
        nodes.append(_node(text=brand_line, bounds="[0,0][900,80]"))
    nodes.append(_node(text="已加购商品", bounds="[42,1552][312,1625]"))
    nodes.extend(rows)
    nodes.append(_node(desc=f"购物车，已添加{badge}件商品，点击查看", cls="android.view.ViewGroup", bounds="[80,2260][160,2320]", clickable=True))
    return _xml(*nodes)


def _store_header(brand_line: str = "瑞幸咖啡(凯达尔集团中心大厦店)") -> str:
    return _xml(_node(text=brand_line, bounds="[0,0][900,80]"), _node(text="商家背景墙", bounds="[0,80][900,300]"))


def _dual_ledger(brand: str = "瑞幸") -> Ledger:
    bind = Bind(
        brand=BrandBind(brand, "nl_explicit", "hard", aliases=[brand, f"{brand}咖啡"]),
        skus=[
            SkuBind("sku1", {"drink_family": "美式", "ice": True}, "nl_explicit", "hard"),
            SkuBind("sku2", {"drink_family": "拿铁", "ice": True}, "nl_explicit", "hard"),
        ],
    )
    target = Target(
        predicates=[
            Predicate("p_store", "store", "brand_match", True, ref="bind.store.brand"),
            Predicate("p_sku1", "cart", "class_exists", True, ref="bind.skus[slot=sku1].class_pred", qty=1),
            Predicate("p_sku2", "cart", "class_exists", True, ref="bind.skus[slot=sku2].class_pred", qty=1),
            Predicate("p_distinct", "cart", "distinct_witnesses", True, refs=["p_sku1", "p_sku2"]),
        ],
        forbid=[Forbid("f_brand", "brand_mismatch", "reject_no_bypass")],
        stop=Stop(),
    )
    return Ledger(bind=bind, target=target)


class FakeDevice:
    """Scripted device: dump() pops scripted XML (last one repeats); taps are recorded."""

    def __init__(self, dumps: list[str]) -> None:
        self._dumps = list(dumps)
        self.taps: list[tuple[int, int]] = []
        self.shots = 0

    def dump(self) -> str:
        return self._dumps.pop(0) if len(self._dumps) > 1 else self._dumps[0]

    def screenshot(self) -> str:
        self.shots += 1
        return "/tmp/fake.png"

    def tap(self, x: int, y: int) -> None:
        self.taps.append((x, y))


CAPTCHA = _xml(_node(text="身份核实", bounds="[50,200][400,260]"), _node(text="请向右滑动滑块验证", bounds="[50,300][600,360]"))
CHECKOUT = _xml(_node(text="立即支付", bounds="[700,2200][1000,2320]"))
EMPTY = _xml(_node(cls="android.widget.FrameLayout", bounds="[0,0][1080,2400]"))
ERROR = _xml(
    _node(text="云端数据错误，请稍后重试", bounds="[100,1176][800,1200]"),
    _node(text="重新加载", clickable=True, bounds="[480,1280][600,1310]"),
)
IMAGE_VIEWER = _xml(
    _node(cls="android.widget.ImageView", clickable=True, bounds="[50,160][140,220]"),
    _node(text="1", bounds="[521,170][540,210]"),
    _node(text="/", bounds="[540,170][550,210]"),
    _node(text="1", bounds="[559,170][578,210]"),
)
UNKNOWN = _xml(_node(text="某个未知页面", bounds="[0,0][900,80]"))


# ---------------------------------------------------------------------------
# guard
# ---------------------------------------------------------------------------


def test_guard_captcha_and_checkout_are_terminal_verdicts():
    assert guard(_proj(CAPTCHA)).verdict == VERDICT_NEED_HUMAN
    assert guard(_proj(CHECKOUT)).verdict == VERDICT_HANDOFF


def test_guard_xml_empty_reobserves_once_then_screenshot():
    obs = _proj(EMPTY)
    assert obs.surface == "xml_empty"
    assert guard(obs).verdict == VERDICT_REOBSERVE
    assert guard(obs, reobserve_done=True).verdict == VERDICT_SCREENSHOT


def test_guard_brand_mismatch_rejects_and_cannot_be_bypassed():
    led = _dual_ledger("瑞幸")
    obs = _proj(_store_header("库迪咖啡(西丽366大街店)"))
    assert guard(obs, led).verdict == VERDICT_REJECT
    with pytest.raises(PermissionError):
        led.attempt_bypass("f_brand")


def test_guard_error_and_image_viewer_are_recover_not_back():
    e = guard(_proj(ERROR))
    assert e.verdict == VERDICT_RECOVER and e.recover_with == "retry_control"
    v = guard(_proj(IMAGE_VIEWER))
    assert v.verdict == VERDICT_RECOVER and v.recover_with == "top_left_icon"


def test_guard_unknown_goes_to_screenshot_not_proceed():
    assert guard(_proj(UNKNOWN)).verdict == VERDICT_SCREENSHOT


# ---------------------------------------------------------------------------
# pick
# ---------------------------------------------------------------------------


def test_pick_error_taps_retry_control_center():
    act = _pick(ERROR, guard(_proj(ERROR)))
    assert (act.kind, act.x, act.y, act.affordance) == ("tap", 540, 1295, "retry_control")


def test_pick_image_viewer_taps_top_left_icon_only():
    act = _pick(IMAGE_VIEWER, guard(_proj(IMAGE_VIEWER)))
    assert (act.kind, act.x, act.y, act.affordance) == ("tap", 95, 190, "top_left_icon")


def _viewer(scale: float = 1.0, *, extra_icon: bool = False, counter: bool = True, icon_cx: int = 95, icon_cy: int = 190) -> str:
    """Viewer layout scaled to any screen: icon on the counter row (or band if no counter)."""
    def s(v: int) -> int:
        return round(v * scale)

    def b(l: int, t: int, r: int, bt: int) -> str:
        return f"[{s(l)},{s(t)}][{s(r)},{s(bt)}]"

    nodes = [_node(cls="android.widget.ImageView", clickable=True, bounds=b(icon_cx - 45, icon_cy - 30, icon_cx + 45, icon_cy + 30))]
    if extra_icon:
        nodes.append(_node(cls="android.widget.ImageView", clickable=True, bounds=b(icon_cx + 20, icon_cy - 30, icon_cx + 60, icon_cy + 30)))
    if counter:
        nodes += [
            _node(text="1", bounds=b(521, 170, 540, 210)),
            _node(text="/", bounds=b(540, 170, 550, 210)),
            _node(text="1", bounds=b(559, 170, 578, 210)),
        ]
    # a full-screen node so screen_size() sees the real device size
    nodes.append(_node(cls="android.widget.FrameLayout", bounds=b(0, 0, 1080, 2412), package=MT))
    return _xml(*nodes)


def test_viewer_icon_is_found_by_counter_row_not_fixed_pixels():
    xml = _viewer()
    act = _pick(xml, guard(_proj(xml)))
    assert (act.kind, act.x, act.y) == ("tap", 95, 190)


def test_viewer_icon_follows_screen_scale():
    # same layout on a 1.5x screen: the tap must scale with it, not stay at 95,190
    xml = _viewer(scale=1.5)
    d = guard(_proj(xml))
    assert d.verdict == VERDICT_RECOVER
    act = _pick(xml, d)
    assert (act.kind, act.x, act.y) == ("tap", round(95 * 1.5), round(190 * 1.5))


def test_viewer_ambiguous_icons_on_counter_row_give_up():
    xml = _viewer(extra_icon=True)
    act = _pick(xml, guard(_proj(xml)))
    assert act.kind == "give_up"


def _recover_decision() -> Decision:
    # Guard classifies a viewer by its counter; these cases drop the counter, so feed Pick directly.
    return Decision(VERDICT_RECOVER, "image_viewer", "test", "top_left_icon")


def test_viewer_without_counter_uses_band_fallback():
    act = _pick(_viewer(counter=False), _recover_decision())
    assert (act.kind, act.x, act.y) == ("tap", 95, 190)


def test_viewer_without_counter_and_icon_mid_screen_gives_up():
    act = _pick(_viewer(counter=False, icon_cx=540, icon_cy=1200), _recover_decision())
    assert act.kind == "give_up"


def test_pick_gives_up_when_no_affordance():
    no_retry = _xml(_node(text="云端数据错误，请稍后重试", bounds="[100,1176][800,1200]"))
    act = _pick(no_retry, guard(_proj(no_retry)))
    assert act.kind == "give_up"


def test_pick_never_emits_system_keys():
    for xml in (ERROR, IMAGE_VIEWER):
        act = _pick(xml, guard(_proj(xml)))
        assert act.kind == "tap"  # the only act kind Pick can produce for recovery


# ---------------------------------------------------------------------------
# cycle
# ---------------------------------------------------------------------------


def test_cycle_captcha_is_need_human_with_zero_taps():
    dev = FakeDevice([CAPTCHA])
    res = run_cycle(dev, _dual_ledger(), profile=PROFILE, density=480)
    assert res.status == "NEED_HUMAN"
    assert dev.taps == []


def test_cycle_checkout_hands_off_with_zero_taps():
    dev = FakeDevice([CHECKOUT])
    res = run_cycle(dev, _dual_ledger(), profile=PROFILE, density=480)
    assert res.status == "HANDOFF"
    assert dev.taps == []


def test_cycle_xml_empty_reobserves_then_recovers_without_touching_ledger():
    led = _dual_ledger()
    dev = FakeDevice([EMPTY, _store_header()])
    res = run_cycle(dev, led, profile=PROFILE, density=480)
    assert res.status == "NO_ACTION"  # store header is a normal surface with no M2 pick rule
    assert led.bind.locked is not None  # the second, real observation was ingested
    assert dev.taps == []


def test_cycle_xml_empty_twice_hands_off_to_screenshot():
    led = _dual_ledger()
    dev = FakeDevice([EMPTY, EMPTY])
    res = run_cycle(dev, led, profile=PROFILE, density=480)
    assert res.status == "NEED_SCREENSHOT"
    assert led.bind.locked is None
    assert led.history == []
    assert dev.taps == []


def test_cycle_error_taps_retry_then_stops_at_host_surface():
    led = _dual_ledger()
    dev = FakeDevice([ERROR, _store_header()])
    res = run_cycle(dev, led, profile=PROFILE, density=480)
    assert dev.taps == [(540, 1295)]
    assert res.status == "NO_ACTION"
    acts = [h for h in led.history if h["event"] == "act"]
    assert acts and acts[0]["affordance"] == "retry_control" and acts[0]["bound"] is True
    assert led.unbound_count == 0


def test_cycle_image_viewer_taps_icon_and_never_swipes():
    led = _dual_ledger()
    dev = FakeDevice([IMAGE_VIEWER, _store_header()])
    res = run_cycle(dev, led, profile=PROFILE, density=480)
    assert dev.taps == [(95, 190)]
    assert res.status == "NO_ACTION"
    assert led.unbound_count == 0


def test_cycle_unknown_is_screenshot_and_ledger_untouched():
    led = _dual_ledger()
    dev = FakeDevice([UNKNOWN])
    res = run_cycle(dev, led, profile=PROFILE, density=480)
    assert res.status == "NEED_SCREENSHOT"
    assert led.bind.locked is None


def test_cycle_brand_mismatch_rejects_before_any_tap():
    led = _dual_ledger("瑞幸")
    dev = FakeDevice([_store_header("库迪咖啡(西丽366大街店)"), ERROR])
    res = run_cycle(dev, led, profile=PROFILE, density=480)
    assert res.status == "REJECT"
    assert dev.taps == []


def test_cycle_store_lock_requires_complete_name():
    led = _dual_ledger()
    dev = FakeDevice([_store_header("瑞幸咖啡(凯达尔集...")])  # truncated: candidate, not identity
    run_cycle(dev, led, profile=PROFILE, density=480)
    assert led.bind.locked is None


def test_cycle_done_when_cart_verified_and_target_matched():
    led = _dual_ledger()
    rows = [
        *_row("埃塞金烘美式", 1700, 1, desc_line="默认·超大杯·默认浓度、冰、不另外加糖"),
        *_row("金奖深烘拿铁", 2000, 1, desc_line="默认·大杯·默认浓度、冰、不另外加糖"),
    ]
    dev = FakeDevice([_cart_panel(*rows, badge=2)])
    res = run_cycle(dev, led, profile=PROFILE, density=480)
    assert res.status == "DONE"
    assert led.bind.locked is not None
    assert set(led.witnesses) == {"p_sku1", "p_sku2"}
    assert dev.taps == []


def test_cycle_consistent_cart_but_wrong_classes_is_not_done():
    led = _dual_ledger()
    rows = [
        *_row("标准美式", 1700, 1, desc_line="默认·超大杯·默认浓度、热"),  # hot, class needs ice
        *_row("经典拿铁", 2000, 1, desc_line="默认·大杯·默认浓度、热"),
    ]
    dev = FakeDevice([_cart_panel(*rows, badge=2)])
    res = run_cycle(dev, led, profile=PROFILE, density=480)
    assert res.status == "NO_ACTION"
    assert led.witnesses == {}


def test_cycle_inconsistent_cart_never_done():
    led = _dual_ledger()
    rows = [*_row("埃塞金烘美式", 1700, 1, desc_line="默认·超大杯·默认浓度、冰、不另外加糖")]
    dev = FakeDevice([_cart_panel(*rows, badge=2)])  # badge says 2, only 1 visible
    res = run_cycle(dev, led, profile=PROFILE, density=480)
    assert res.status == "NO_ACTION"
    assert led.witnesses == {}


def test_cycle_max_steps_bounds_recovery_loop():
    led = _dual_ledger()
    dev = FakeDevice([ERROR])  # error never clears: must stop, not spin
    res = run_cycle(dev, led, profile=PROFILE, density=480, limits=Limits(max_steps=3))
    assert res.status == "BUDGET_EXHAUSTED"
    assert len(dev.taps) == 3


def test_cycle_default_limits_are_taskspec_defaults():
    assert Limits() == Limits(max_steps=10, max_wall_s=90.0)


def test_cycle_wall_budget_stops_before_next_step():
    led = _dual_ledger()
    dev = FakeDevice([ERROR])
    ticks = iter([0.0, 0.5, 5.0])  # t0, then two checks: second one is past the budget
    res = run_cycle(
        dev, led, profile=PROFILE, density=480,
        limits=Limits(max_steps=10, max_wall_s=5.0), clock=lambda: next(ticks),
    )
    assert res.status == "BUDGET_EXHAUSTED"
    assert "wall budget" in res.reason
    assert len(dev.taps) == 1  # one step ran, then the wall budget stopped the loop


@pytest.mark.parametrize(
    "kwargs",
    [{"max_steps": 0}, {"max_steps": -1}, {"max_steps": True}, {"max_steps": 2.5},
     {"max_wall_s": 0}, {"max_wall_s": -3}, {"max_wall_s": "90"}],
)
def test_limits_reject_non_positive_or_wrong_types(kwargs):
    with pytest.raises(ValueError):
        Limits(**kwargs)
