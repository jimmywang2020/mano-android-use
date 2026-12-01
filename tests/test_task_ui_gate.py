"""Phase AB2: task ↔ ui cross-check."""

from __future__ import annotations

from mano_android_use.run_loop import build_task_patch
from mano_android_use.task_ui_gate import cross_check_task_ui


def test_cross_check_strips_store_without_arrive_proof():
    prog, warnings = cross_check_task_ui(
        {
            "world": {"store": "瑞幸", "cart_count": 0},
            "completed_slots": ["A_enter_store"],
        },
        summary="labels=[综合排序, 堂食店, 瑞幸咖啡]",
        labels=["综合排序", "堂食店", "瑞幸咖啡"],
        surface_guess="list",
    )
    assert warnings
    assert "store" not in (prog.get("world") or {})
    assert "store_arrive" in (prog.get("needs_confirm") or [])


def test_cross_check_keeps_store_with_search_box():
    prog, warnings = cross_check_task_ui(
        {"world": {"store": "瑞幸"}, "completed_slots": ["A_enter_store"]},
        summary="labels=[请输入商品名, 热门搜索]",
        labels=["请输入商品名"],
        surface_guess="menu",
    )
    assert not warnings
    assert prog["world"]["store"] == "瑞幸"


def test_build_task_patch_emits_warnings_on_weak_arrive():
    patch = build_task_patch(
        status="GOAL_REACHED",
        goal="进店",
        progress={"world": {"store": "瑞幸"}, "completed_slots": ["A_enter_store"]},
        screen_digest={
            "summary": "labels=[综合排序, 堂食店]",
            "labels": ["综合排序", "堂食店"],
            "surface_guess": "list",
        },
        summary="labels=[综合排序, 堂食店]",
    )
    assert patch.get("warnings")
    assert "store" not in (patch.get("progress") or {}).get("world", {})
    assert "store_arrive" in (patch.get("needs_confirm") or [])
