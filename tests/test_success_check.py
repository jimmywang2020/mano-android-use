from pathlib import Path

from mano_android_use.run_loop import TERMINAL_OK, TERMINAL_STUCK, android_run, continue_hint_for_run
from mano_android_use.success_check import SuccessCheck, evaluate_success

FIXTURES = Path(__file__).parent / "fixtures"


def test_evaluate_package_and_labels():
    v = evaluate_success(
        SuccessCheck(package="ctrip.android.view", labels_any=["北京"], labels_all=["民宿"]),
        package="ctrip.android.view",
        summary="package=ctrip; labels=[北京, 民宿, ¥398]",
        xml="",
    )
    assert v.ok

    bad = evaluate_success(
        SuccessCheck(package="ctrip.android.view", labels_all=["北京", "民宿"]),
        package="ctrip.android.view",
        summary="labels=[酒店]",
        xml="",
    )
    assert not bad.ok
    assert any("北京" in r for r in bad.reasons)


def test_forbid_labels_blocks_search_sheet_false_complete():
    """Dest-name on 请输入终点 recommend list must not pass a gated check."""
    loose = evaluate_success(
        SuccessCheck(package="com.sdu.didi.psnger", labels_any=["香蜜湖"]),
        package="com.sdu.didi.psnger",
        summary="labels=[请输入终点, 香蜜湖, 为你推荐]",
        xml="",
    )
    assert loose.ok  # shows why fixture OR is dangerous

    gated = evaluate_success(
        SuccessCheck(
            package="com.sdu.didi.psnger",
            labels_any=["选路线", "一口价", "未拼成"],
            forbid_labels=["请输入终点"],
        ),
        package="com.sdu.didi.psnger",
        summary="labels=[请输入终点, 香蜜湖, 为你推荐]",
        xml="",
    )
    assert not gated.ok
    assert any("forbid_labels" in r for r in gated.reasons)

    fare = evaluate_success(
        SuccessCheck(
            package="com.sdu.didi.psnger",
            labels_all=["未拼成", "一口价"],
            forbid_labels=["请输入终点"],
        ),
        package="com.sdu.didi.psnger",
        summary="labels=[选路线, 未拼成 48.8元, 一口价 32.5 元, 特惠快车]",
        xml="",
    )
    assert fare.ok


def test_forbid_labels_from_mapping_aliases():
    check = SuccessCheck.from_mapping(
        {
            "package": "com.sdu.didi.psnger",
            "labels_any": ["选路线"],
            "require_absent": ["请输入终点"],
        }
    )
    assert check is not None
    assert check.forbid_labels == ["请输入终点"]
    assert "forbid_labels" in check.to_dict()


def test_summary_only_ignores_buried_xml_city():
    """Opt out of foreground tree: buried XML city must not trigger."""
    v = evaluate_success(
        SuccessCheck(
            package="ctrip.android.view",
            labels_all=["北京"],
            labels_any=["酒店"],
            use_foreground_tree=False,
        ),
        package="ctrip.android.view",
        summary="package=ctrip.android.view; labels=[会员, 酒店, 攻略]",
        xml='<hierarchy><node package="ctrip.android.view" text="北京精品游"/></hierarchy>',
    )
    assert not v.ok


def test_didi_fare_check_despite_dirty_summary():
    """U2/ColorOS: systemui-filled summary still finds 一口价 via foreground tree."""
    xml = (FIXTURES / "didi_fare_with_systemui.xml").read_text(encoding="utf-8")
    dirty = "package=com.sdu.didi.psnger; labels=[15:07, 微博通知：, 哔哩哔哩通知：, 抖音通知：]"
    v = evaluate_success(
        SuccessCheck(
            package="com.sdu.didi.psnger",
            labels_any=["一口价", "元", "价格详情"],
        ),
        package="com.sdu.didi.psnger",
        summary=dirty,
        xml=xml,
    )
    assert v.ok
    assert v.matched

    home = (FIXTURES / "didi_home_with_systemui.xml").read_text(encoding="utf-8")
    home_v = evaluate_success(
        SuccessCheck(
            package="com.sdu.didi.psnger",
            labels_any=["一口价", "价格详情"],
        ),
        package="com.sdu.didi.psnger",
        summary=dirty,
        xml=home,
    )
    assert not home_v.ok


def test_meituan_deep_header_cart_bar_via_label_index():
    """Bottom cart chrome is findable via label_index (Phase N); bare chrome ≠ GOAL (U2)."""
    xml = (FIXTURES / "meituan_store_deep_header.xml").read_text(encoding="utf-8")
    bare = evaluate_success(
        SuccessCheck(
            package="com.sankuai.meituan",
            labels_any=["已添加", "去结算"],
            forbid_labels=["立即支付"],
        ),
        package="com.sankuai.meituan",
        summary="package=com.sankuai.meituan; labels=[头图区0, 头图区1]",
        xml=xml,
    )
    assert not bare.ok
    assert any("cart_chrome_alone" in r for r in bare.reasons)

    # Counted 已添加N件 still counts as intentional cart-size proof (not weak chrome).
    counted = evaluate_success(
        SuccessCheck(
            package="com.sankuai.meituan",
            labels_any=["已添加1件", "去结算"],
            forbid_labels=["立即支付"],
        ),
        package="com.sankuai.meituan",
        summary="package=com.sankuai.meituan; labels=[头图区0, 购物车，已添加1件商品，点击查看, 去结算]",
        xml="",
    )
    assert counted.ok


def test_cart_chrome_alone_not_acquire_goal():
    """Phase U2: residual 已添加/去结算 without sku must not GOAL acquire."""
    alone = evaluate_success(
        SuccessCheck(labels_any=["已添加", "去结算"]),
        package="com.sankuai.meituan",
        summary="labels=[已添加, 去结算, 差¥12起送, 加量牛肉]",
        xml="",
    )
    assert not alone.ok
    assert any("cart_chrome_alone" in r for r in alone.reasons)

    with_sku = evaluate_success(
        SuccessCheck(labels_any=["已添加", "去结算", "粿条"]),
        package="com.sankuai.meituan",
        summary="labels=[已添加, 去结算, 汕头鱼饺墨鱼丸粿条]",
        xml="",
    )
    assert with_sku.ok
    assert "粿条" in with_sku.matched

    counted = evaluate_success(
        SuccessCheck(labels_any=["已添加1件", "已添加 1 件"]),
        package="com.sankuai.meituan",
        summary="labels=[购物车，已添加1件商品，点击查看, 去结算]",
        xml="",
    )
    assert counted.ok


def test_didi_carpool_overlay_unfinished_via_label_index():
    xml = (FIXTURES / "didi_fare_carpool_overlay.xml").read_text(encoding="utf-8")
    v = evaluate_success(
        SuccessCheck(
            package="com.sdu.didi.psnger",
            labels_all=["未拼成", "一口价"],
            forbid_labels=["请输入终点"],
        ),
        package="com.sdu.didi.psnger",
        summary="package=com.sdu.didi.psnger; labels=[途经点-0, 定位-0]",
        xml=xml,
    )
    assert v.ok


def test_use_xml_still_available():
    v = evaluate_success(
        SuccessCheck(labels_any=["埋藏价"], use_xml=True, use_foreground_tree=False),
        package="x",
        summary="labels=[]",
        xml='<node text="埋藏价99"/>',
    )
    assert v.ok


def test_resume_spec_shape():
    hint = continue_hint_for_run(
        goal="查价",
        package="com.sdu.didi.psnger",
        last_summary="labels=[一口价]",
        status="TIME_BUDGET",
        progress={"fare_seen": True},
        screen_digest={"labels": ["一口价78.9元"]},
        tree_hints=["拼车"],
        success_check={"package": "com.sdu.didi.psnger", "labels_any": ["一口价"]},
    )
    assert hint["next_actor"] == "host"
    assert hint["do"]["omit_package"] is True
    assert hint["do"]["cold_start"] is False
    assert "HOME" in hint["dont"]
    assert "reopen_search_enter" not in hint["dont"]
    assert hint["progress"]["fare_seen"] is True
    assert hint["action"] == "android_run"  # legacy


def test_resume_spec_stuck_dont_reopen_search_enter():
    hint = continue_hint_for_run(
        goal="加购",
        status="STUCK",
        reason="wrong context (wrong_context)",
        progress={
            "policy": {"banned_hint_labels": ["已添加", "去结算"]},
        },
    )
    assert hint["next_actor"] == "host"
    assert "reopen_search_enter" in hint["dont"]
    assert "reopen_search_enter" in hint["suggestion"]
    assert "banned_hint_labels" in hint["suggestion"] or "已添加" in hint["suggestion"]


def test_resume_spec_done_on_goal_reached():
    hint = continue_hint_for_run(
        goal="查价",
        status="GOAL_REACHED",
        progress={"fare_seen": True},
        screen_digest={"labels": ["一口价"], "evidence_refs": {"xml": "/tmp/x.xml"}},
    )
    assert hint["next_actor"] == "done"
    assert "Goal reached" in hint["suggestion"]
    assert "screenshot" in hint["suggestion"].lower() or "evidence_refs" in hint["suggestion"]
    assert hint["progress"]["fare_seen"] is True
    assert "reopen_search_enter" not in hint["dont"]


def test_resume_spec_wrong_package_hint():
    hint = continue_hint_for_run(
        goal="打开美团",
        status="STUCK",
        reason="wrong_package after launch: want='com.sankuai.meituan' got='com.android.mms'",
        package="com.android.mms",
    )
    assert hint["next_actor"] == "host"
    assert "Wrong app" in hint["suggestion"] or "wrong" in hint["suggestion"].lower()
    assert "screenshot" in hint["suggestion"].lower() or "Phase U" in hint["suggestion"]


def test_search_box_alone_is_store_arrive_aa():
    """Phase AA/AB: 请输入商品名 alone is valid store-arrive for search-acquire."""
    alone = evaluate_success(
        SuccessCheck(labels_any=["请输入商品名", "商家背景墙", "外送", "自取"]),
        package="com.sankuai.meituan",
        summary="labels=[请输入商品名, 热门搜索, 冰美式]",
        xml="",
    )
    assert alone.ok

    with_menu = evaluate_success(
        SuccessCheck(labels_any=["选规格", "请输入商品名"]),
        package="com.sankuai.meituan",
        summary="labels=[请输入商品名, 选规格, 林里招牌]",
        xml="",
    )
    assert with_menu.ok


def test_tangshi_badge_alone_not_arrive_ab():
    """Phase AB: list badge「堂食店」alone ≠ store-arrive (AA5 regression)."""
    badge = evaluate_success(
        SuccessCheck(labels_any=["请输入商品名", "商家背景墙", "堂食店", "外送"]),
        package="com.sankuai.meituan",
        summary="labels=[综合排序, 30分钟送达, 瑞幸咖啡, 堂食店]",
        xml="",
    )
    assert not badge.ok
    assert any("weak_store_badge" in r or "arrive_proof" in r for r in badge.reasons)


def test_list_chrome_选规格_not_enter_store():
    """Phase Z1: 选规格 on waimai list chrome without in-store proof ≠ GOAL."""
    listed = evaluate_success(
        SuccessCheck(labels_any=["选规格"]),
        package="com.sankuai.meituan",
        summary="labels=[综合排序, 30分钟送达, 减配送费, 瑞幸咖啡, 选规格]",
        xml="",
    )
    assert not listed.ok
    assert any("list_chrome" in r for r in listed.reasons)

    instore = evaluate_success(
        SuccessCheck(labels_any=["选规格"]),
        package="com.sankuai.meituan",
        summary="labels=[请输入商品名, 选规格, 生椰拿铁, 标准美式]",
        xml="",
    )
    assert instore.ok


def test_spec_sheet_blocks_list_search_done_ad():
    """Phase AD3: 美式弹层下透出拿铁/选规格 ≠ list/search GOAL."""
    under_sheet = evaluate_success(
        SuccessCheck(labels_any=["埃塞金烘拿铁", "选规格"]),
        package="com.sankuai.meituan",
        summary=(
            "labels=[金烘美式, 埃塞金烘美式, 选规格, 埃塞金烘拿铁, "
            "份量, 杯型, 已选规格：默认、超大杯]"
        ),
        xml="",
    )
    assert not under_sheet.ok
    assert any("spec_sheet_open" in r for r in under_sheet.reasons)

    cart_ok = evaluate_success(
        SuccessCheck(labels_any=["已添加1件", "已添加 1 件"]),
        package="com.sankuai.meituan",
        summary="labels=[份量, 杯型, 已选规格, 已添加1件, 去结算]",
        xml="",
    )
    assert cart_ok.ok

    open_spec_ok = evaluate_success(
        SuccessCheck(labels_any=["份量", "杯型", "加入购物车"]),
        package="com.sankuai.meituan",
        summary="labels=[份量, 杯型, 已选规格, 加入购物车, 埃塞金烘拿铁]",
        xml="",
    )
    assert open_spec_ok.ok


def test_wrong_store_chrome_not_arrive_ad():
    """Phase AD4: 便利店/超市 without strong arrive ≠ cafe enter."""
    convenience = evaluate_success(
        SuccessCheck(labels_any=["请输入商品名", "商家背景墙", "外送", "自取"]),
        package="com.sankuai.meituan",
        summary="labels=[全家便利店（创智云城二店）, 综合分, 美团快送, ¥20起送]",
        xml="",
    )
    assert not convenience.ok
    assert any("wrong_store" in r or "arrive_proof" in r for r in convenience.reasons)

    cafe = evaluate_success(
        SuccessCheck(labels_any=["请输入商品名", "商家背景墙", "外送"]),
        package="com.sankuai.meituan",
        summary="labels=[商家背景墙, 瑞幸咖啡, 外送, 自取]",
        xml="",
    )
    assert cafe.ok


def test_store_header_arrive_ok_and_tab_alone_veto():
    """Phase AB: 店头 商家背景墙+外送 OK；裸外送 veto."""
    header = evaluate_success(
        SuccessCheck(labels_any=["请输入商品名", "商家背景墙", "外送", "自取"]),
        package="com.sankuai.meituan",
        summary="labels=[商家背景墙, 瑞幸咖啡, 外送, 堂食店]",
        xml="",
    )
    assert header.ok

    tab_alone = evaluate_success(
        SuccessCheck(labels_any=["外送"]),
        package="com.sankuai.meituan",
        summary="labels=[外送, 综合排序, 30分钟送达]",
        xml="",
    )
    assert not tab_alone.ok
    assert any("store_tab_alone" in r or "arrive_proof" in r for r in tab_alone.reasons)


def test_early_stop_on_success_check(monkeypatch):
    class _S:
        trace_id = "r"
        trace_dir = Path("/tmp/mau")
        last_size = (100, 100)
        last_xml = "<node text='北京精品民宿' bounds='[0,900][1080,1000]'/>"
        last_package = "ctrip.android.view"

        def ensure_awake(self, *, auto_wake=True):
            return {"awake": True, "wakefulness": "Awake", "ok": True, "woke": False}

        def observe(
            self,
            detail="tree",
            max_nodes=80,
            bump_step=True,
            capture_mode=None,
        ):
            return {
                "step": 1,
                "summary": "package=ctrip.android.view; labels=[北京, 民宿列表]",
                "package": "ctrip.android.view",
                "safety": {"allow": True, "code": "OK", "reason": ""},
                "screenshot_path": "",
                "capture_mode": "tree",
                "tree_compact": [
                    {"text": "北京"},
                    {"text": "民宿列表"},
                    {"text": "筛选"},
                ],
            }

        def log_event(self, row):
            pass

    called = {"n": 0}

    class _G:
        model = "fake"

        def propose(self, *a, **k):
            called["n"] += 1
            raise AssertionError("should not propose when check already ok")

    monkeypatch.setattr("mano_android_use.run_loop.Grounder", lambda model=None: _G())
    res = android_run(
        _S(),
        "搜北京民宿",
        max_steps=5,
        success_check=SuccessCheck(
            package="ctrip.android.view",
            labels_any=["北京"],
            labels_all=["民宿"],
        ),
    )
    assert res.status == TERMINAL_OK
    assert res.reason == "success_check satisfied"
    assert called["n"] == 0
    assert res.progress and res.progress.get("goal_matched")


def test_terminate_vetoed_then_stuck(monkeypatch, tmp_path: Path):
    shot = tmp_path / "shot.png"
    shot.write_bytes(b"PNG")

    class _S:
        trace_id = "r"
        trace_dir = tmp_path
        last_size = (100, 100)
        last_xml = "<hierarchy/>"
        last_package = "other.app"
        _step = 0
        _shot = shot

        def ensure_awake(self, *, auto_wake=True):
            return {"awake": True, "wakefulness": "Awake", "ok": True, "woke": False}

        def observe(
            self,
            detail="tree",
            max_nodes=80,
            bump_step=True,
            capture_mode=None,
        ):
            mode = capture_mode or (
                "tree" if detail == "tree" else ("shot" if detail == "screenshot" else "full")
            )
            if bump_step:
                self._step += 1
            return {
                "step": self._step or 1,
                "summary": "package=other.app; labels=[首页]",
                "package": "other.app",
                "safety": {"allow": True, "code": "OK", "reason": ""},
                "screenshot_path": str(self._shot) if mode in {"full", "shot"} else "",
                "capture_mode": mode,
                "tree_compact": [
                    {"text": "首页"},
                    {"text": "我的"},
                    {"text": "更多"},
                ],
                "observe_breakdown": {"capture_mode": mode, "screenshot_ms": 0, "xml_ms": 1},
            }

        def log_event(self, row):
            pass

    class _G:
        model = "fake"

        def propose(self, image, instruction):
            from mano_android_use.grounder import GrounderResult

            # Always claim success; check should veto until budget/stuck
            return GrounderResult(
                True, "fake", {"action": "terminate", "status": "success"}, "{}"
            )

    monkeypatch.setattr("mano_android_use.run_loop.Grounder", lambda model=None: _G())
    res = android_run(
        _S(),
        "open ctrip",
        max_steps=3,
        stuck_same_summary=0,
        success_check=SuccessCheck(package="ctrip.android.view", labels_any=["北京"]),
    )
    # vetoed each step → eventually BUDGET
    assert res.status in {"BUDGET_EXCEEDED", TERMINAL_STUCK}
    assert any(h.get("terminate_vetoed") for h in res.history)


def test_forbid_only_check_never_passes():
    """Regression: forbid-only success used to pass on the first observe (false GOAL)."""
    v = evaluate_success(
        SuccessCheck(forbid_labels=["去结算支付"]),
        package="com.sankuai.meituan",
        summary="package=com.sankuai.meituan; labels=[茶百道（兴东 24h 店）, 点菜]",
    )
    assert v.ok is False
    assert any("forbid-only" in r for r in v.reasons)


def test_forbid_plus_positive_still_passes_when_clean():
    v = evaluate_success(
        SuccessCheck(labels_all=["点菜"], forbid_labels=["去结算支付"]),
        package="com.sankuai.meituan",
        summary="package=com.sankuai.meituan; labels=[点菜, 评价]",
    )
    assert v.ok is True


def test_empty_check_still_passes_for_legacy_runs():
    """No success config at all keeps the old behaviour (no assertions to make)."""
    assert evaluate_success(None).ok is True


def test_store_footer_cart_count_alone_is_not_acquire():
    """Phase AG: 店铺页底部「已添加1件」单独出现不能当加购完成（no sheet open）。"""
    v = evaluate_success(
        SuccessCheck(labels_any=["已添加1件"]),
        package="com.sankuai.meituan",
        summary="package=com.sankuai.meituan; labels=[点菜, 评价, 已添加1件, 去结算]",
    )
    assert v.ok is False
    assert any("store_footer_cart_count" in r for r in v.reasons)


def test_cart_count_passes_with_drawer_marker():
    v = evaluate_success(
        SuccessCheck(labels_any=["已添加1件"]),
        package="com.sankuai.meituan",
        summary="package=com.sankuai.meituan; labels=[已加购商品, 已添加1件, 点菜]",
    )
    assert v.ok is True


def test_cart_count_passes_with_labels_all_sku():
    v = evaluate_success(
        SuccessCheck(labels_all=["豆乳米麻薯"], labels_any=["已添加1件"]),
        package="com.sankuai.meituan",
        summary="package=com.sankuai.meituan; labels=[点菜, 豆乳米麻薯, 已添加1件]",
    )
    assert v.ok is True


def test_terminate_success_without_positive_check_is_vetoed(monkeypatch, tmp_path: Path):
    """Phase AG: bare terminate:success with no Host labels must not GOAL_REACHED."""
    shot = tmp_path / "shot.png"
    shot.write_bytes(b"PNG")

    class _S:
        trace_id = "r"
        trace_dir = tmp_path
        last_size = (100, 100)
        last_xml = "<hierarchy/>"
        last_package = "com.sankuai.meituan"
        _step = 0
        _shot = shot

        def ensure_awake(self, *, auto_wake=True):
            return {"awake": True, "wakefulness": "Awake", "ok": True, "woke": False}

        def observe(
            self,
            detail="tree",
            max_nodes=80,
            bump_step=True,
            capture_mode=None,
        ):
            mode = capture_mode or (
                "tree" if detail == "tree" else ("shot" if detail == "screenshot" else "full")
            )
            if bump_step:
                self._step += 1
            return {
                "step": self._step or 1,
                "summary": "package=com.sankuai.meituan; labels=[首页]",
                "package": "com.sankuai.meituan",
                "safety": {"allow": True, "code": "OK", "reason": ""},
                "screenshot_path": str(self._shot) if mode in {"full", "shot"} else "",
                "capture_mode": mode,
                "tree_compact": [{"text": "首页"}],
                "observe_breakdown": {"capture_mode": mode, "screenshot_ms": 0, "xml_ms": 1},
            }

        def log_event(self, row):
            pass

    class _G:
        model = "fake"

        def propose(self, image, instruction):
            from mano_android_use.grounder import GrounderResult

            assert "Do NOT return terminate:success" in instruction
            return GrounderResult(
                True, "fake", {"action": "terminate", "status": "success"}, "{}"
            )

    monkeypatch.setattr("mano_android_use.run_loop.Grounder", lambda model=None: _G())
    res = android_run(
        _S(),
        "open anything",
        max_steps=3,
        stuck_same_summary=0,
        success_check=None,
    )
    assert res.status in {"BUDGET_EXCEEDED", TERMINAL_STUCK}
    assert any(h.get("terminate_vetoed") for h in res.history)
    assert any(
        h.get("terminate_veto_reason") == "terminate_not_success_path" for h in res.history
    )


def test_has_positive_assertion_helper():
    assert SuccessCheck(labels_all=["点菜"]).has_positive_assertion()
    assert not SuccessCheck(forbid_labels=["去结算支付"]).has_positive_assertion()
    assert not SuccessCheck().has_positive_assertion()
