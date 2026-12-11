"""Phase S: context / no-progress early-stop helpers."""

from mano_android_use.context_gate import (
    REASON_NO_PROGRESS,
    REASON_WRONG_CONTEXT,
    EarlyStopState,
    cart_stage_armed,
    context_violation,
    resolve_no_progress_k,
)
from mano_android_use.success_check import SuccessCheck


def test_resolve_no_progress_k(monkeypatch):
    monkeypatch.delenv("MAU_NO_PROGRESS_K", raising=False)
    assert resolve_no_progress_k() == 3
    assert resolve_no_progress_k(0) == 0
    monkeypatch.setenv("MAU_NO_PROGRESS_K", "5")
    assert resolve_no_progress_k() == 5


def test_cart_stage_armed():
    assert not cart_stage_armed(success_check=SuccessCheck(labels_any=["选规格"]))
    # Enter-store soft OR (bare 已添加/去结算) must NOT arm progress gate.
    assert not cart_stage_armed(
        success_check=SuccessCheck(
            labels_any=["选规格", "请输入商品名", "去结算", "已添加"]
        )
    )
    assert cart_stage_armed(success_check=SuccessCheck(labels_any=["已添加2件"]))
    assert cart_stage_armed(success_check=SuccessCheck(labels_any=["已添加1件"]))
    assert cart_stage_armed(progress={"cart_seen": True})
    assert cart_stage_armed(progress={"world": {"cart_count": 1}})


def test_context_violation_forbid_and_expect():
    bad, why = context_violation(
        forbid_labels=["商品评价"],
        expect_any=["选规格"],
        summary="labels=[商品评价,本店推荐]",
    )
    assert bad
    assert "forbid" in why

    bad2, _ = context_violation(
        forbid_labels=["商品评价"],
        expect_any=["选规格"],
        summary="labels=[选规格,鸭屎香]",
    )
    assert not bad2

    bad3, why3 = context_violation(
        forbid_labels=[],
        expect_any=["选规格"],
        summary="labels=[商品评价]",
    )
    assert bad3
    assert "expect" in why3


def _armed(k: int = 3, **kw) -> EarlyStopState:
    return EarlyStopState.fresh(
        progress={"world": {"cart_count": 1}, "cart_seen": True},
        success_check=SuccessCheck(labels_any=["已添加2件"]),
        no_progress_k=k,
        **kw,
    )


def test_auto_back_recover_is_off_by_default(monkeypatch):
    monkeypatch.delenv("MAU_AUTO_BACK_RECOVER", raising=False)
    assert _armed().auto_back_recover is False


def test_auto_back_recover_env_and_arg(monkeypatch):
    monkeypatch.setenv("MAU_AUTO_BACK_RECOVER", "1")
    assert _armed().auto_back_recover is True
    # An explicit argument beats the environment.
    assert _armed(auto_back_recover=False).auto_back_recover is False
    monkeypatch.delenv("MAU_AUTO_BACK_RECOVER")
    assert _armed(auto_back_recover=True).auto_back_recover is True


def test_heuristic_stuck_is_off_by_default(monkeypatch):
    monkeypatch.delenv("MAU_HEURISTIC_STUCK", raising=False)
    assert _armed().heuristic_stuck is False
    monkeypatch.setenv("MAU_HEURISTIC_STUCK", "1")
    assert _armed().heuristic_stuck is True
    assert _armed(heuristic_stuck=False).heuristic_stuck is False


def test_no_progress_is_only_a_warning_by_default():
    """Baseline sequence: chip, result row, 冰 option, then the add. Never stops."""
    st = _armed(k=3)
    for _ in range(5):
        st.note_executed_act(act_class="tap_other")
        assert st.settle_after_observe() is None
    assert any(w.startswith(REASON_NO_PROGRESS) for w in st.stall_warnings)
    assert st.pending_stop_reason == ""
    # A real stop never comes from the inferred gate; the add can still run.
    st.note_executed_act(act_class="confirm_add")
    assert st.settle_after_observe() is None
    # Warning is cleared once the cart actually grows.
    st.note_world_progress({"world": {"cart_count": 2}, "cart_seen": True})
    assert not st.stall_warnings


def test_no_progress_warning_is_recorded_once():
    st = _armed(k=1)
    for _ in range(3):
        st.note_executed_act(act_class="tap_other")
        st.settle_after_observe()
    assert len(st.stall_warnings) == 1


def test_no_progress_stops_without_back_by_default():
    """Opt-in heuristic: K misses end in a stop; the gate never asks for BACK."""
    st = _armed(k=3, auto_back_recover=False, heuristic_stuck=True)
    for _ in range(2):
        st.note_executed_act(act_class="tap_other")
        assert st.settle_after_observe() is None
    st.note_executed_act(act_class="tap_other")
    assert st.settle_after_observe() == REASON_NO_PROGRESS
    assert not st.early_recover_used


def test_confirm_add_with_unrendered_result_never_asks_for_back():
    """The loading frame right after confirm_add has no 已添加 yet."""
    st = _armed(k=1, auto_back_recover=False, heuristic_stuck=True)
    st.note_executed_act(act_class="confirm_add")
    assert st.settle_after_observe() == REASON_NO_PROGRESS
    assert not st.early_recover_used


def test_wrong_context_stops_without_back_by_default():
    st = EarlyStopState.fresh(
        context_forbid_labels="商品评价,本店推荐",
        context_expect_any="选规格",
        auto_back_recover=False,
    )
    assert st.note_context_observe(summary="labels=[商品评价]") is None
    assert (
        st.note_context_observe(summary="labels=[商品评价,本店推荐]")
        == REASON_WRONG_CONTEXT
    )
    assert not st.early_recover_used


def test_no_progress_recover_then_stuck():
    st = _armed(auto_back_recover=True, heuristic_stuck=True)
    assert st.progress_gate_armed
    for _ in range(2):
        st.note_executed_act(act_class="tap_other")
        assert st.settle_after_observe() is None
    st.note_executed_act(act_class="tap_other")
    assert st.settle_after_observe() == "recover"
    assert st.early_recover_used
    st.note_executed_act(act_class="tap_other")
    assert st.settle_after_observe() == REASON_NO_PROGRESS


def test_verdict_waits_for_observe_not_the_act():
    """The act itself never decides: only the observe after it does."""
    st = _armed(k=1, auto_back_recover=True, heuristic_stuck=True)
    st.note_executed_act(act_class="confirm_add")
    assert st.settle_after_observe() == "recover"


def test_navigation_acts_do_not_feed_the_streak():
    """Search → open sheet → add: navigation taps must not trip K=3 on the add."""
    st = _armed()
    for cls in ("type_query", "open_spec", "open_spec", "navigate_back", "open_cart"):
        st.note_executed_act(act_class=cls)
        assert st.settle_after_observe() is None
    assert st.no_progress_streak == 0
    st.note_executed_act(act_class="confirm_add")
    assert st.settle_after_observe() is None
    assert st.no_progress_streak == 1


def test_cart_growth_observed_clears_pending_act():
    st = _armed()
    st.note_executed_act(act_class="confirm_add")
    st.note_world_progress({"world": {"cart_count": 2}})
    assert st.settle_after_observe() is None
    assert st.no_progress_streak == 0


def test_no_progress_on_spec_sheet_stops_without_back():
    st = _armed(k=2, heuristic_stuck=True)
    st.note_executed_act(act_class="tap_other")
    assert st.settle_after_observe(sheet_open=True) is None
    st.note_executed_act(act_class="tap_other")
    assert st.settle_after_observe(sheet_open=True) == REASON_NO_PROGRESS
    assert not st.early_recover_used


def test_no_progress_disabled_when_k0():
    st = EarlyStopState.fresh(
        progress={"cart_seen": True},
        no_progress_k=0,
    )
    for _ in range(5):
        st.note_executed_act(act_class="tap_other")
        assert st.settle_after_observe() is None


def test_no_progress_not_armed_enter_store():
    st = EarlyStopState.fresh(
        success_check=SuccessCheck(labels_any=["选规格"]),
        no_progress_k=3,
    )
    assert not st.progress_gate_armed
    for _ in range(5):
        st.note_executed_act(act_class="tap_other")
        assert st.settle_after_observe() is None


def test_context_gate_recover_then_stuck():
    st = EarlyStopState.fresh(
        context_forbid_labels="商品评价,本店推荐",
        context_expect_any="选规格",
        auto_back_recover=True,
    )
    assert st.note_context_observe(summary="labels=[商品评价]") is None  # streak 1
    assert st.note_context_observe(summary="labels=[商品评价,本店推荐]") == "recover"
    assert st.early_recover_used
    assert (
        st.note_context_observe(summary="labels=[商品评价]") == REASON_WRONG_CONTEXT
    )


def test_context_clears_when_expect_met():
    st = EarlyStopState.fresh(context_expect_any=["选规格"])
    assert st.note_context_observe(summary="menu only") is None
    assert st.note_context_observe(summary="labels=[选规格]") is None
    assert st.context_bad_streak == 0


def test_cart_bump_resets_streak():
    st = EarlyStopState.fresh(
        progress={"world": {"cart_count": 1}, "cart_seen": True},
        no_progress_k=3,
    )
    st.note_executed_act(act_class="tap_other")
    st.settle_after_observe()
    st.note_executed_act(act_class="tap_other")
    st.settle_after_observe()
    assert st.no_progress_streak == 2
    st.note_world_progress({"world": {"cart_count": 2}})
    assert st.no_progress_streak == 0
    assert st.baseline_cart == 2


def test_label_at_point_prefers_smallest_labelled_node():
    from mano_android_use.tree import label_at_point

    xml = (
        '<hierarchy>'
        '<node text="" bounds="[0,0][1080,2412]" class="FrameLayout">'
        '<node text="加入购物车" bounds="[780,1834][960,1883]" clickable="false"/>'
        '<node text="" content-desc="选规格" bounds="[900,500][1040,560]"/>'
        '</node>'
        '</hierarchy>'
    )
    assert label_at_point(xml, 843, 1867) == "加入购物车"
    assert label_at_point(xml, 968, 519) == "选规格"
    assert label_at_point(xml, 100, 100) == ""  # blank: no labelled node covers it


def test_vlm_tap_is_counted_by_landed_label_not_goal():
    """Goal mentions 选规格 + 加入购物车 but the tap lands on 选规格: navigation, not counted."""
    from mano_android_use.act_class import classify_act_class
    from mano_android_use.tree import label_at_point

    goal = "点「选规格」打开弹层，然后点「加入购物车」"
    xml = (
        '<hierarchy><node text="选规格" bounds="[900,500][1040,560]"/>'
        '<node text="加入购物车" bounds="[780,1834][960,1883]"/></hierarchy>'
    )
    assert classify_act_class(kind="click", hint=goal) == "confirm_add"  # goal-level: too coarse
    landed = label_at_point(xml, 968, 519)
    assert classify_act_class(kind="click", hint=landed, text=landed) == "open_spec"
