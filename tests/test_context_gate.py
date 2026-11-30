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


def test_no_progress_recover_then_stuck():
    st = EarlyStopState.fresh(
        progress={"world": {"cart_count": 1}, "cart_seen": True},
        success_check=SuccessCheck(labels_any=["已添加2件"]),
        no_progress_k=3,
    )
    assert st.progress_gate_armed
    assert st.note_executed_act() is None
    assert st.note_executed_act() is None
    assert st.note_executed_act() == "recover"
    assert st.early_recover_used
    assert st.note_executed_act() == REASON_NO_PROGRESS


def test_no_progress_disabled_when_k0():
    st = EarlyStopState.fresh(
        progress={"cart_seen": True},
        no_progress_k=0,
    )
    for _ in range(5):
        assert st.note_executed_act() is None


def test_no_progress_not_armed_enter_store():
    st = EarlyStopState.fresh(
        success_check=SuccessCheck(labels_any=["选规格"]),
        no_progress_k=3,
    )
    assert not st.progress_gate_armed
    for _ in range(5):
        assert st.note_executed_act() is None


def test_context_gate_recover_then_stuck():
    st = EarlyStopState.fresh(
        context_forbid_labels="商品评价,本店推荐",
        context_expect_any="选规格",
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
    st.note_executed_act()
    st.note_executed_act()
    assert st.no_progress_streak == 2
    st.note_world_progress({"world": {"cart_count": 2}})
    assert st.no_progress_streak == 0
    assert st.baseline_cart == 2
