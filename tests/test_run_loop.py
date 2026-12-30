import json
from pathlib import Path

import pytest

from mano_android_use.success_check import SuccessCheck
from mano_android_use.run_loop import (
    TERMINAL_ERROR,
    TERMINAL_HUMAN,
    TERMINAL_OK,
    TERMINAL_STUCK,
    TERMINAL_TIME_BUDGET,
    _action_fingerprint,
    android_run,
    collect_tree_candidates,
    extract_quoted_labels,
    screen_signature,
    tree_is_sparse,
    try_tree_shortcut,
)
from mano_android_use.trace_report import EVENT_STEP, load_step_spans, load_trace


class _FakeSession:
    def __init__(self, *, awake: bool = True, trace_dir: Path | None = None):
        self.trace_id = "test-run"
        self.trace_dir = Path(trace_dir) if trace_dir else Path("/tmp/mau-test-run")
        self.trace_dir.mkdir(parents=True, exist_ok=True)
        self._begin_trace_calls = 0
        self.last_size = (1000, 1000)
        self.last_xml = "<hierarchy/>"
        self.last_package = "app.demo"
        self._events = []
        self._step = 0
        self._awake = awake
        self._find_hits: list[dict] = []
        self._taps: list[dict] = []
        self._presses: list[dict] = []
        self._summary = "package=app.demo; labels=[设置]"
        self._package = "app.demo"
        self._observe_calls: list[dict] = []
        self._tree_nodes = [
            {"text": "设置", "desc": "", "bounds": [0, 0, 10, 10]},
            {"text": "搜索", "desc": "", "bounds": [0, 0, 10, 10]},
            {"text": "更多", "desc": "", "bounds": [0, 0, 10, 10]},
        ]
        self._shot = self.trace_dir / "fake-shot.png"
        if not self._shot.is_file():
            self._shot.write_bytes(b"PNG")

    def begin_trace(self, *, traces_root=None):
        self._begin_trace_calls += 1
        return {"trace_id": self.trace_id, "trace_dir": str(self.trace_dir)}

    def ensure_awake(self, *, auto_wake: bool = True):
        return {"awake": self._awake, "wakefulness": "Awake" if self._awake else "Asleep", "ok": True, "woke": False}

    def find(self, query, limit: int = 10):
        hits = []
        for h in self._find_hits:
            blob = " ".join(
                str(x)
                for x in (h.get("text"), h.get("desc"), h.get("resource_id"))
                if x
            )
            if query in blob:
                hits.append(h)
            if len(hits) >= limit:
                break
        return {"query": query, "count": len(hits), "hits": hits}

    def launch(self, package: str, *, cold: bool = False):
        self._launches = getattr(self, "_launches", [])
        self._launches.append({"package": package, "cold": cold})
        # Mirror device: after launch, observe package tracks the target app.
        self._package = package
        self.last_package = package
        self._summary = f"package={package}; labels=[设置]"
        return {"ok": True, "package": package, "mode": "cold" if cold else "warm"}

    def observe(
        self,
        detail: str = "tree",
        max_nodes: int = 80,
        bump_step: bool = True,
        capture_mode: str | None = None,
    ):
        mode = capture_mode or (
            "tree" if detail == "tree" else ("shot" if detail == "screenshot" else "full")
        )
        self._observe_calls.append(
            {"detail": detail, "mode": mode, "bump_step": bump_step}
        )
        if bump_step:
            self._step += 1
        elif self._step <= 0:
            self._step = 1
        shot = str(self._shot) if mode in {"full", "shot"} else ""
        nodes = list(self._tree_nodes) if mode in {"full", "tree"} else list(self._tree_nodes)
        return {
            "step": self._step,
            "summary": self._summary,
            "package": self._package,
            "safety": {"allow": True, "code": "OK", "reason": ""},
            "screenshot_path": shot,
            "capture_mode": mode,
            "tree_compact": nodes,
            "observe_breakdown": {
                "capture_mode": mode,
                "screenshot_ms": 5 if mode in {"full", "shot"} else 0,
                "xml_ms": 7 if mode in {"full", "tree"} else 0,
                "capture_attempt": 1,
                "screenshot_skipped": mode == "tree",
                "xml_skipped": mode == "shot",
            },
        }

    def tap(self, x, y, semantic_hint: str = "", via: str | None = None):
        self._taps.append({"x": x, "y": y, "via": via, "hint": semantic_hint})
        # Opt-in: mutate summary so tree_shortcut post-verify (P3) sees a new sig.
        if getattr(self, "_mutate_screen_on_tap", False):
            if "; after_tap" not in self._summary:
                self._summary = f"{self._summary}; after_tap"
            if not self._package.endswith(".after"):
                self._package = f"{self._package}.after"
                self.last_package = self._package
        out = {"ok": True}
        if via:
            out["via"] = via
        return out

    def swipe(self, *a, **k):
        out = {"ok": True}
        if k.get("via"):
            out["via"] = k["via"]
        return out

    def type_text(self, text, semantic_hint: str = "", via: str | None = None):
        # Change screen sig so post-type unchanged-recover does not fire during veto loops.
        if f"typed:{text}" not in self._summary:
            self._summary = f"{self._summary}; typed:{text}"
        # Phase AH act_verify: land the string in an EditText on last_xml.
        safe = str(text).replace("&", "&amp;").replace("<", "&lt;").replace('"', "&quot;")
        self.last_xml = (
            "<?xml version='1.0'?><hierarchy>"
            f'<node class="android.widget.EditText" text="{safe}" '
            'clickable="true" bounds="[100,100][900,200]"/>'
            "</hierarchy>"
        )
        out = {"ok": True}
        if via:
            out["via"] = via
        return out

    def press(self, button, via: str | None = None):
        self._presses.append({"button": button, "via": via})
        out = {"ok": True}
        if via:
            out["via"] = via
        return out

    def log_event(self, row):
        self._events.append(row)
        path = self.trace_dir / "journal.jsonl"
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"run_id": self.trace_id, **row}, ensure_ascii=False) + "\n")


def test_empty_goal():
    res = android_run(_FakeSession(), "  ")
    assert res.status == TERMINAL_ERROR


def test_screen_off_need_human():
    res = android_run(_FakeSession(awake=False), "打开设置", max_steps=3)
    assert res.status == TERMINAL_HUMAN
    assert res.screen and res.screen.get("awake") is False
    assert res.tips


def test_action_fingerprint():
    fp = _action_fingerprint(
        {"action": "click"},
        {"pixel": [10, 20]},
    )
    assert fp == "click:[10, 20]:None"


def test_stuck_on_repeated_clicks(monkeypatch):
    session = _FakeSession()

    class _G:
        model = "fake"

        def propose(self, image, instruction):
            from mano_android_use.grounder import GrounderResult

            return GrounderResult(
                True,
                "fake",
                {"action": "click", "coordinate": [100, 100]},
                "{}",
            )

    monkeypatch.setattr("mano_android_use.run_loop.Grounder", lambda model=None: _G())
    monkeypatch.setattr(
        "mano_android_use.run_loop.pixel_from_normalized",
        lambda action, w, h: {"action": "click", "pixel": [100, 100]},
    )
    res = android_run(
        session,
        "open settings",
        max_steps=10,
        stuck_repeat=3,
        stuck_same_summary=0,
    )
    assert res.status == TERMINAL_STUCK
    assert res.steps == 3


@pytest.mark.parametrize("auto_back", [False, True])
def test_stuck_on_unchanged_screen_skips_vlm(monkeypatch, auto_back):
    session = _FakeSession()
    proposes = {"n": 0}

    class _G:
        model = "fake"

        def propose(self, image, instruction):
            from mano_android_use.grounder import GrounderResult

            proposes["n"] += 1
            return GrounderResult(
                True,
                "fake",
                {"action": "click", "coordinate": [proposes["n"], proposes["n"]]},
                "{}",
            )

    monkeypatch.setattr("mano_android_use.run_loop.Grounder", lambda model=None: _G())
    monkeypatch.setattr(
        "mano_android_use.run_loop.pixel_from_normalized",
        lambda action, w, h: {
            "action": "click",
            "pixel": list(action.get("coordinate") or [1, 1]),
        },
    )
    # Step1 VLM click arms act_grace (once per sig); next 2 same-screen steps
    # skip BACK but may still VLM; then recover/wait; STUCK on 3rd post-grace unchanged.
    res = android_run(
        session,
        "noop",
        max_steps=10,
        stuck_repeat=99,
        stuck_same_summary=3,
        auto_back_recover=auto_back,
        heuristic_stuck=True,
    )
    assert res.status == TERMINAL_STUCK
    assert res.steps == 6
    assert "unchanged screen" in res.reason
    assert proposes["n"] == 3  # initial + 2 grace steps
    assert any(e.get("vlm_skipped") for e in session._events)
    assert res.cost_report and res.cost_report.get("vlm_skipped", 0) >= 1
    if auto_back:
        assert session._presses and session._presses[0]["button"] == "BACK"
    else:
        # Default: an unchanged screen is waited out, never BACKed from.
        assert not session._presses
    assert res.continue_hint is not None


def _scripted_grounder(monkeypatch, coords):
    """Grounder that clicks the given coordinates in order (last one repeats)."""
    calls = {"n": 0}

    class _G:
        model = "fake"

        def propose(self, image, instruction):
            from mano_android_use.grounder import GrounderResult

            c = coords[min(calls["n"], len(coords) - 1)]
            calls["n"] += 1
            return GrounderResult(
                True, "fake", {"action": "click", "coordinate": list(c)}, "{}"
            )

    monkeypatch.setattr("mano_android_use.run_loop.Grounder", lambda model=None: _G())
    monkeypatch.setattr(
        "mano_android_use.run_loop.pixel_from_normalized",
        lambda action, w, h: {
            "action": "click",
            "pixel": list(action.get("coordinate") or [1, 1]),
        },
    )
    return calls


def test_unchanged_screen_is_a_warning_not_stuck_by_default(monkeypatch):
    """Inferred stall: no STUCK, the VLM keeps acting, the Host gets a warning."""
    session = _FakeSession()
    # Distinct targets each step, so no repeated-action stop either.
    calls = _scripted_grounder(monkeypatch, [(i + 1, i + 1) for i in range(30)])
    res = android_run(
        session,
        "noop",
        max_steps=10,
        stuck_repeat=99,
        stuck_same_summary=3,
    )
    assert res.status != TERMINAL_STUCK
    assert res.status == "BUDGET_EXCEEDED"
    assert not session._presses  # never a blind BACK
    assert res.stall_warnings and res.stall_warnings[0].startswith("unchanged_screen")
    out = res.to_dict()
    assert out["task_patch"]["warnings"] == res.stall_warnings
    # After the warning the grounder is consulted again instead of being skipped.
    assert calls["n"] > 3


def test_repeated_action_is_still_stuck_by_default(monkeypatch):
    """Evidence-based stop stays: the same click three times is a proven loop."""
    session = _FakeSession()
    _scripted_grounder(monkeypatch, [(7, 7)])
    res = android_run(session, "noop", max_steps=10, stuck_repeat=3, stuck_same_summary=0)
    assert res.status == TERMINAL_STUCK
    assert "repeated action" in res.reason


def test_terminate_success(monkeypatch):
    """Phase AG: bare terminate:success without Host positive labels is vetoed."""
    session = _FakeSession()

    class _G:
        model = "fake"

        def propose(self, image, instruction):
            from mano_android_use.grounder import GrounderResult

            assert "Do NOT return terminate:success" in instruction
            return GrounderResult(
                True,
                "fake",
                {"action": "terminate", "status": "success"},
                "{}",
            )

    monkeypatch.setattr("mano_android_use.run_loop.Grounder", lambda model=None: _G())
    res = android_run(session, "already done", max_steps=5, stuck_same_summary=0)
    assert res.status in {TERMINAL_STUCK, "BUDGET_EXCEEDED"}
    assert any(h.get("terminate_vetoed") for h in res.history)
    assert any(
        h.get("terminate_veto_reason") == "terminate_not_success_path" for h in res.history
    )


def test_step_timing_and_trace_json(monkeypatch, tmp_path: Path):
    session = _FakeSession(trace_dir=tmp_path)

    class _G:
        model = "fake-model"

        def propose(self, image, instruction):
            from mano_android_use.grounder import GrounderResult

            return GrounderResult(
                True,
                "fake-model",
                {"action": "terminate", "status": "success"},
                "{}",
                prompt_tokens=12,
                completion_tokens=3,
                call_count=1,
                latency_ms=7,
            )

    monkeypatch.setattr("mano_android_use.run_loop.Grounder", lambda model=None: _G())
    res = android_run(session, "already done", max_steps=5)
    assert res.status in {TERMINAL_OK, TERMINAL_STUCK, "BUDGET_EXCEEDED"}
    assert res.history and "timing" in res.history[0]
    timing = res.history[0]["timing"]
    assert timing["event"] == EVENT_STEP
    assert timing["grounder_ms"] >= 0
    assert timing["observe_ms"] >= 0
    assert timing["act_ms"] == 0
    assert timing["prompt_tokens"] >= 12
    assert timing["completion_tokens"] == 3
    assert timing["action"] == "terminate"
    assert res.trace_summary is not None
    assert res.trace_summary["steps"] >= 1
    assert res.cost_report is not None
    assert "narrative" in res.cost_report
    assert res.cost_report["prompt_tokens"] >= 12
    assert res.cost_report["prompt_tokens"] % 12 == 0
    assert res.cost_report["by_phase"]["grounder"]["prompt_tokens"] >= 12
    assert "Dominant:" in res.cost_report["narrative"]
    assert (tmp_path / "trace.json").is_file()
    assert any(e.get("event") == EVENT_STEP for e in session._events)
    spans = load_step_spans(tmp_path)
    assert len(spans) >= 1
    doc = load_trace(tmp_path)
    assert doc["totals"]["prompt_tokens"] >= 12


def test_wall_budget_returns_time_budget(monkeypatch, tmp_path: Path):
    session = _FakeSession(trace_dir=tmp_path)
    real_observe = session.observe

    def _slow_observe(
        detail: str = "tree",
        max_nodes: int = 80,
        bump_step: bool = True,
        capture_mode: str | None = None,
    ):
        import time

        time.sleep(0.05)
        return real_observe(
            detail=detail,
            max_nodes=max_nodes,
            bump_step=bump_step,
            capture_mode=capture_mode,
        )

    session.observe = _slow_observe  # type: ignore[method-assign]

    class _G:
        model = "fake"

        def propose(self, image, instruction):
            from mano_android_use.grounder import GrounderResult

            return GrounderResult(
                True,
                "fake",
                {"action": "click", "coordinate": [1, 1]},
                "{}",
            )

    monkeypatch.setattr("mano_android_use.run_loop.Grounder", lambda model=None: _G())
    monkeypatch.setattr(
        "mano_android_use.run_loop.pixel_from_normalized",
        lambda action, w, h: {"action": "click", "pixel": [1, 1]},
    )
    res = android_run(
        session,
        "slow goal",
        max_steps=10,
        wall_budget_ms=1,
        stuck_repeat=99,
        stuck_same_summary=0,
    )
    assert res.status == TERMINAL_TIME_BUDGET
    assert "wall_budget_ms" in res.reason
    assert res.cost_report is not None
    assert "narrative" in res.cost_report
    assert res.continue_hint is not None
    assert res.continue_hint.get("action") == "android_run"
    assert res.continue_hint.get("recommended_max_steps") == 8


def test_system_button_press_alias(monkeypatch):
    session = _FakeSession()
    pressed = []

    def _press(button, via=None):
        pressed.append(button)
        return {"ok": True, "via": via}

    session.press = _press  # type: ignore[method-assign]

    class _G:
        model = "fake"
        _n = 0

        def propose(self, image, instruction):
            from mano_android_use.grounder import GrounderResult

            self._n += 1
            if self._n == 1:
                return GrounderResult(
                    True,
                    "fake",
                    {"action": "system_button_press", "button_name": "home"},
                    "{}",
                )
            return GrounderResult(
                True,
                "fake",
                {"action": "terminate", "status": "success"},
                "{}",
            )

    monkeypatch.setattr("mano_android_use.run_loop.Grounder", lambda model=None: _G())
    res = android_run(
        session, "go home then done", max_steps=5, stuck_same_summary=0
    )
    assert pressed == ["home"]
    assert res.status in {TERMINAL_OK, TERMINAL_STUCK, "BUDGET_EXCEEDED"}


def test_quoted_labels_and_screen_signature():
    assert extract_quoted_labels('打开「设置」然后点"蓝牙"') == ["设置", "蓝牙"]


_GOAL_B = (
    "店内搜框已开：搜「冰美式」（输入，或点历史搜索里的「冰美式」），点「标准美式」的"
    "「选规格」，温度选「冰」，点「加入购物车」。成功见「已添加1件」。"
)
_GOAL_C = (
    "在店内搜索框里换搜「拿铁」（清除旧关键词后输入，或点历史搜索里的「冰拿铁」），"
    "点「生椰拿铁（原创）」的「选规格」，温度选「冰」，点「加入购物车」。成功须「已添加2件」。"
)


def test_typed_search_keyword_is_not_a_tap_hint():
    """f3b-d: 换搜「拿铁」 became a hint and tapped hot-search 花生拿铁."""
    labels = extract_quoted_labels(_GOAL_C, max_labels=8)
    assert "拿铁" not in labels
    assert "冰拿铁" in labels  # the history chip is a real control
    assert labels[:2] == ["冰拿铁", "生椰拿铁（原创）"]
    assert extract_quoted_labels("店头点顶栏「搜索」（放大镜）") == ["搜索"]
    assert extract_quoted_labels("输入「冰美式」后搜索") == []
    assert extract_quoted_labels("点历史搜索「冰拿铁」") == ["冰拿铁"]


def test_goal_b_keeps_history_chip_but_not_typed_keyword():
    labels = extract_quoted_labels(_GOAL_B, max_labels=8)
    # 冰美式 appears twice: typed (skipped) and as a history chip (kept, once).
    assert labels.count("冰美式") == 1
    assert labels[0] == "冰美式"
    assert {"标准美式", "选规格", "冰", "加入购物车"} <= set(labels)


_GOAL_ENTER_SANDUNBA = (
    "进美团外卖后只点顶栏「请输入商家或商品名称」搜「三顿棒炸鸡」，再点「三顿棒」店卡进店。"
    "进店后若「自取」高亮则点「外送」。禁止金刚、拼单、运营大卡。不要支付。"
)
_GOAL_LUCKIN_ENTER = (
    "在顶栏搜出的瑞幸店列中点任意「瑞幸咖啡(…店)」进店（店名须含瑞幸，勿点 UF/其它咖啡促销卡）。"
    "进店后若「自取」高亮则点「外送」。停枪须「瑞幸咖啡」+（请输入商品名或商家背景墙）。"
    "不要点更多好价/单品促销卡、金刚/特价饮品/拼单。不要支付。"
)


def test_condition_quote_is_not_a_tap_hint():
    """若「自取」高亮 is a state check; the waimai page has a real 自取 tab."""
    labels = extract_quoted_labels(_GOAL_ENTER_SANDUNBA, max_labels=8)
    assert "自取" not in labels
    assert labels == ["请输入商家或商品名称", "三顿棒", "外送"]
    luckin = extract_quoted_labels(_GOAL_LUCKIN_ENTER, max_labels=8)
    assert "自取" not in luckin
    assert "外送" in luckin
    assert extract_quoted_labels("进店后若落在「自取」须先点「外送」") == ["外送"]
    assert extract_quoted_labels("点「自取」") == ["自取"]
    assert extract_quoted_labels("温度选「冰」") == ["冰"]
    cands = collect_tree_candidates(
        _GOAL_ENTER_SANDUNBA,
        ["外卖", "请输入商家或商品名称", "三顿棒炸鸡", "外送"],
    )
    assert "自取" not in cands
    assert cands[-1] == "三顿棒"


def test_c_goal_hint_hits_history_chip_not_hot_search_chip():
    """Replay of the f3 search page: hot search 花生拿铁 sits above history 冰拿铁."""
    from mano_android_use.tree import resolve_tap_target

    xml = """<?xml version='1.0' encoding='UTF-8' standalone='yes' ?>
<hierarchy rotation="0">
  <node class="f" package="com.sankuai.meituan" bounds="[0,0][1080,2400]">
    <node class="t" text="热门搜索" bounds="[40,280][300,330]" package="com.sankuai.meituan"/>
    <node class="a" text="花生拿铁" clickable="true" bounds="[40,520][520,610]"
          package="com.sankuai.meituan"/>
    <node class="t" text="历史搜索" bounds="[40,1500][300,1550]" package="com.sankuai.meituan"/>
    <node class="a" text="冰拿铁" clickable="true" bounds="[40,1600][300,1690]"
          package="com.sankuai.meituan"/>
  </node>
</hierarchy>
"""
    session = _FakeSession()
    session.last_xml = xml
    session.last_package = "com.sankuai.meituan"
    cands = collect_tree_candidates(_GOAL_C)
    hit = try_tree_shortcut(session, cands)
    assert hit is not None
    assert hit["query"] == "冰拿铁"
    assert (hit["x"], hit["y"]) == (170, 1645)
    assert collect_tree_candidates('打开「设置」', ["蓝牙"]) == ["蓝牙", "设置"]
    sig_a = screen_signature(package="a", summary="package=a; labels=[x]")
    sig_b = screen_signature(package="a", summary="package=a; labels=[x]")
    assert sig_a == sig_b
    assert screen_signature(package="a", summary="package=a; labels=[y]") != sig_a


def test_tree_shortcut_skips_grounder(monkeypatch, tmp_path: Path):
    session = _FakeSession(trace_dir=tmp_path)
    session._find_hits = [
        {"text": "设置", "center": [120, 340], "clickable": True},
    ]
    proposes = {"n": 0}

    class _G:
        model = "fake"

        def propose(self, image, instruction):
            from mano_android_use.grounder import GrounderResult

            proposes["n"] += 1
            return GrounderResult(
                True,
                "fake",
                {"action": "terminate", "status": "success"},
                "{}",
            )

    monkeypatch.setattr("mano_android_use.run_loop.Grounder", lambda model=None: _G())

    # After tree tap, change summary so unchanged path does not fire; then terminate.
    summaries = [
        "package=app.demo; labels=[设置]",
        "package=com.android.settings; labels=[设置, 搜索]",
    ]

    def _obs(
        detail: str = "tree",
        max_nodes: int = 80,
        bump_step: bool = True,
        capture_mode: str | None = None,
    ):
        mode = capture_mode or (
            "tree" if detail == "tree" else ("shot" if detail == "screenshot" else "full")
        )
        session._observe_calls.append(
            {"detail": detail, "mode": mode, "bump_step": bump_step}
        )
        if bump_step:
            session._step += 1
            session._summary = summaries[min(session._step - 1, len(summaries) - 1)]
            session._package = (
                "com.android.settings" if session._step > 1 else "app.demo"
            )
        # bump_step=False: P3 post-tap verify — keep whatever tap mutated.
        shot = str(session._shot) if mode in {"full", "shot"} else ""
        return {
            "step": session._step,
            "summary": session._summary,
            "package": session._package,
            "safety": {"allow": True, "code": "OK", "reason": ""},
            "screenshot_path": shot,
            "capture_mode": mode,
            "tree_compact": list(session._tree_nodes),
            "observe_breakdown": {
                "capture_mode": mode,
                "screenshot_ms": 1 if mode in {"full", "shot"} else 0,
                "xml_ms": 1 if mode in {"full", "tree"} else 0,
            },
        }

    def _tap(x, y, semantic_hint: str = "", via: str | None = None):
        session._taps.append({"x": x, "y": y, "via": via, "hint": semantic_hint})
        session._summary = summaries[1]
        session._package = "com.android.settings"
        out = {"ok": True}
        if via:
            out["via"] = via
        return out

    session.observe = _obs  # type: ignore[method-assign]
    session.tap = _tap  # type: ignore[method-assign]

    res = android_run(
        session,
        '打开「设置」',
        max_steps=5,
        tree_hints=["设置"],
        stuck_same_summary=0,
    )
    assert res.status in {TERMINAL_OK, TERMINAL_STUCK, "BUDGET_EXCEEDED"}
    assert proposes["n"] >= 1  # terminate vetoed → may loop; tree tap still first
    assert session._taps and session._taps[0]["via"] == "tree_shortcut"
    assert session._taps[0]["x"] == 120
    assert any(
        e.get("via") == "tree_shortcut" and e.get("vlm_skipped") for e in session._events
    )
    assert res.cost_report and "tree_shortcut" in (res.cost_report.get("by_via") or {})


def test_tree_shortcut_no_screen_change_falls_through_to_vlm(monkeypatch, tmp_path: Path):
    """Phase P3: shortcut tap that leaves the same screen sig → VLM same step."""
    session = _FakeSession(trace_dir=tmp_path)
    # Default FakeSession.tap does not mutate screen → post-verify miss.
    session._find_hits = [
        {"text": "设置", "center": [120, 340], "clickable": True},
    ]
    proposes = {"n": 0}

    class _G:
        model = "fake"

        def propose(self, image, instruction):
            from mano_android_use.grounder import GrounderResult

            proposes["n"] += 1
            return GrounderResult(
                True,
                "fake",
                {"action": "terminate", "status": "success"},
                "{}",
            )

    monkeypatch.setattr("mano_android_use.run_loop.Grounder", lambda model=None: _G())
    res = android_run(
        session,
        '打开「设置」',
        max_steps=4,
        tree_hints=["设置"],
        stuck_same_summary=0,
    )
    assert res.status in {TERMINAL_OK, TERMINAL_STUCK, "BUDGET_EXCEEDED"}
    assert session._taps  # white tap happened
    assert proposes["n"] >= 1  # VLM same step (or next) after miss
    assert any(e.get("event") == "tree_shortcut_miss" for e in session._events)
    # First history step should carry miss flag when shortcut attempted
    miss_steps = [h for h in res.history if h.get("tree_shortcut_miss")]
    assert miss_steps
    assert miss_steps[0].get("tree_shortcut_miss_reason") == "no_screen_change"


def test_tree_shortcut_miss_refreshes_screenshot_before_vlm(monkeypatch, tmp_path: Path):
    """f3 regression: a shortcut tap that closed an (unseen-by-tree) sheet looked like
    'no change'; the VLM then acted on the pre-tap screenshot. It must get a fresh one."""
    session = _FakeSession(trace_dir=tmp_path)
    session._find_hits = [{"text": "设置", "center": [120, 340], "clickable": True}]
    order: list[str] = []
    real_observe = session.observe
    real_tap = session.tap

    def observe(*a, **k):
        out = real_observe(*a, **k)
        order.append(f"observe:{k.get('detail') or (a[0] if a else 'tree')}:{k.get('bump_step', True)}")
        return out

    def tap(*a, **k):
        order.append("tap")
        return real_tap(*a, **k)

    session.observe = observe
    session.tap = tap

    class _G:
        model = "fake"

        def propose(self, image, instruction):
            from mano_android_use.grounder import GrounderResult

            order.append("propose")
            return GrounderResult(
                True, "fake", {"action": "terminate", "status": "success"}, "{}"
            )

    monkeypatch.setattr("mano_android_use.run_loop.Grounder", lambda model=None: _G())
    res = android_run(
        session, '打开「设置」', max_steps=3, tree_hints=["设置"], stuck_same_summary=0
    )
    assert "propose" in order and "tap" in order
    first_propose = order.index("propose")
    tap_at = order.index("tap")
    between = order[tap_at + 1 : first_propose]
    # post-tap tree check, then one fresh full capture, right before the VLM.
    assert between[-1] == "observe:both:False"
    assert any(e.get("event") == "stale_frame_refresh" for e in session._events)
    assert any(h.get("stale_frame_refresh_ms") is not None for h in res.history)


def test_tree_shortcut_multi_hit_falls_through_to_vlm(monkeypatch):
    session = _FakeSession()
    session._find_hits = [
        {"text": "设置", "center": [10, 10]},
        {"text": "设置", "center": [20, 20]},
    ]

    class _G:
        model = "fake"

        def propose(self, image, instruction):
            from mano_android_use.grounder import GrounderResult

            return GrounderResult(
                True,
                "fake",
                {"action": "terminate", "status": "success"},
                "{}",
            )

    monkeypatch.setattr("mano_android_use.run_loop.Grounder", lambda model=None: _G())
    res = android_run(
        session, "打开设置", max_steps=3, tree_hints=["设置"], stuck_same_summary=0
    )
    assert res.status in {TERMINAL_OK, TERMINAL_STUCK, "BUDGET_EXCEEDED"}
    assert session._taps == []


def test_tree_is_sparse():
    assert tree_is_sparse({"tree_compact": []})
    assert tree_is_sparse({"tree_compact": [{"text": "", "desc": ""}]})
    assert not tree_is_sparse(
        {
            "tree_compact": [
                {"text": "a"},
                {"text": "b"},
                {"text": "c"},
            ]
        }
    )


def test_vlm_path_uses_single_full_observe(monkeypatch, tmp_path: Path):
    """android_run pays one full observe per step; no tree→full upgrade tax."""
    session = _FakeSession(trace_dir=tmp_path)

    class _G:
        model = "fake"

        def propose(self, image, instruction):
            from mano_android_use.grounder import GrounderResult

            assert Path(image).is_file()
            return GrounderResult(
                True,
                "fake",
                {"action": "terminate", "status": "success"},
                "{}",
            )

    monkeypatch.setattr("mano_android_use.run_loop.Grounder", lambda model=None: _G())
    res = android_run(session, "done", max_steps=3, stuck_same_summary=0)
    assert res.status in {TERMINAL_OK, TERMINAL_STUCK, "BUDGET_EXCEEDED"}
    modes = [c["mode"] for c in session._observe_calls]
    assert modes and all(m == "full" for m in modes)  # full only; may loop after terminate veto
    assert "shot" not in modes
    assert not res.history[0].get("observe_upgrade")
    timing = res.history[0]["timing"]
    assert timing.get("observe_mode") == "full"
    assert int(timing.get("observe_xml_ms") or 0) >= 0
    assert int(timing.get("observe_screenshot_ms") or 0) >= 0


def test_sparse_tree_still_vlm_with_full(monkeypatch, tmp_path: Path):
    """Empty a11y does not block VLM when every step already has a full PNG."""
    session = _FakeSession(trace_dir=tmp_path)
    session._tree_nodes = []

    class _G:
        model = "fake"

        def propose(self, image, instruction):
            from mano_android_use.grounder import GrounderResult

            return GrounderResult(
                True,
                "fake",
                {"action": "terminate", "status": "success"},
                "{}",
            )

    monkeypatch.setattr("mano_android_use.run_loop.Grounder", lambda model=None: _G())
    res = android_run(session, "webview", max_steps=3, stuck_same_summary=0)
    assert res.status in {TERMINAL_OK, TERMINAL_STUCK, "BUDGET_EXCEEDED"}
    modes = [c["mode"] for c in session._observe_calls]
    assert modes and all(m == "full" for m in modes)
    assert not res.history[0].get("observe_upgrade")


def test_tree_shortcut_still_uses_full_observe(monkeypatch, tmp_path: Path):
    """tree_shortcut skips VLM but still uses the step's full capture (XML+PNG)."""
    session = _FakeSession(trace_dir=tmp_path)
    session._find_hits = [{"text": "设置", "center": [1, 2], "clickable": True}]

    class _G:
        model = "fake"

        def propose(self, image, instruction):
            from mano_android_use.grounder import GrounderResult

            return GrounderResult(
                True,
                "fake",
                {"action": "terminate", "status": "success"},
                "{}",
            )

    monkeypatch.setattr("mano_android_use.run_loop.Grounder", lambda model=None: _G())
    summaries = [
        "package=app.demo; labels=[设置]",
        "package=com.android.settings; labels=[设置]",
    ]

    def _obs(
        detail: str = "tree",
        max_nodes: int = 80,
        bump_step: bool = True,
        capture_mode: str | None = None,
    ):
        mode = capture_mode or (
            "tree" if detail == "tree" else ("shot" if detail == "screenshot" else "full")
        )
        session._observe_calls.append({"detail": detail, "mode": mode, "bump_step": bump_step})
        if bump_step:
            session._step += 1
            session._summary = summaries[min(session._step - 1, len(summaries) - 1)]
            session._package = "com.android.settings" if session._step > 1 else "app.demo"
        shot = str(session._shot) if mode in {"full", "shot"} else ""
        return {
            "step": session._step,
            "summary": session._summary,
            "package": session._package,
            "safety": {"allow": True, "code": "OK", "reason": ""},
            "screenshot_path": shot,
            "capture_mode": mode,
            "tree_compact": list(session._tree_nodes),
            "observe_breakdown": {
                "capture_mode": mode,
                "screenshot_ms": 1 if mode in {"full", "shot"} else 0,
                "xml_ms": 1 if mode in {"full", "tree"} else 0,
            },
        }

    def _tap(x, y, semantic_hint: str = "", via: str | None = None):
        session._taps.append({"x": x, "y": y, "via": via, "hint": semantic_hint})
        session._summary = summaries[1]
        session._package = "com.android.settings"
        out = {"ok": True}
        if via:
            out["via"] = via
        return out

    session.observe = _obs  # type: ignore[method-assign]
    session.tap = _tap  # type: ignore[method-assign]
    res = android_run(
        session,
        '打开「设置」',
        max_steps=5,
        tree_hints=["设置"],
        stuck_same_summary=0,
    )
    assert res.status in {TERMINAL_OK, TERMINAL_STUCK, "BUDGET_EXCEEDED"}
    assert session._observe_calls[0]["mode"] == "full"
    assert session._taps and session._taps[0]["via"] == "tree_shortcut"
    # Logical steps use full capture; P3 may add one bump_step=False tree post-verify.
    fulls = [c for c in session._observe_calls if c["mode"] == "full" and c.get("bump_step")]
    assert len(fulls) >= 2
    assert any(
        c["mode"] == "tree" and not c.get("bump_step") for c in session._observe_calls
    )


def test_type_grace_skips_unchanged_back(monkeypatch, tmp_path: Path):
    """After type, same screen signature must not trigger BACK recover."""
    session = _FakeSession(trace_dir=tmp_path)
    n = {"i": 0}

    class _G:
        model = "fake"

        def propose(self, image, instruction):
            from mano_android_use.grounder import GrounderResult

            n["i"] += 1
            if n["i"] == 1:
                return GrounderResult(
                    True, "fake", {"action": "type", "text": "柠檬茶"}, "{}"
                )
            # Should not be needed: success_check fires after type mutates summary.
            return GrounderResult(
                True,
                "fake",
                {"action": "terminate", "status": "success"},
                "{}",
            )

    monkeypatch.setattr("mano_android_use.run_loop.Grounder", lambda model=None: _G())
    res = android_run(
        session,
        "search lemon tea",
        max_steps=5,
        stuck_same_summary=3,
        stuck_repeat=99,
        success_check=SuccessCheck(labels_any=["typed:柠檬茶"]),
    )
    assert res.status == TERMINAL_OK
    assert n["i"] == 1  # typed once; next observe hits success_check
    assert not any(e.get("via") == "unchanged_recover" for e in session._events)
    assert any(h.get("act_grace_armed") or h.get("type_grace_armed") for h in res.history)


def test_click_grace_skips_unchanged_back(monkeypatch, tmp_path: Path):
    """After click, same screen signature must not trigger BACK recover."""
    session = _FakeSession(trace_dir=tmp_path)
    session._mutate_screen_on_tap = True
    n = {"i": 0}

    class _G:
        model = "fake"

        def propose(self, image, instruction):
            from mano_android_use.grounder import GrounderResult

            n["i"] += 1
            if n["i"] == 1:
                return GrounderResult(
                    True,
                    "fake",
                    {"action": "click", "coordinate": [0.5, 0.5]},
                    "{}",
                )
            return GrounderResult(
                True,
                "fake",
                {"action": "terminate", "status": "success"},
                "{}",
            )

    monkeypatch.setattr("mano_android_use.run_loop.Grounder", lambda model=None: _G())
    res = android_run(
        session,
        "tap cold option",
        max_steps=5,
        stuck_same_summary=3,
        stuck_repeat=99,
        success_check=SuccessCheck(labels_any=["after_tap"]),
    )
    assert res.status == TERMINAL_OK
    assert n["i"] == 1
    assert not any(e.get("via") == "unchanged_recover" for e in session._events)
    assert any(h.get("act_grace_armed") for h in res.history)


def test_package_defaults_to_warm_launch(monkeypatch, tmp_path: Path):
    session = _FakeSession(trace_dir=tmp_path)

    class _G:
        model = "fake"

        def propose(self, image, instruction):
            from mano_android_use.grounder import GrounderResult

            return GrounderResult(
                True,
                "fake",
                {"action": "terminate", "status": "success"},
                "{}",
            )

    monkeypatch.setattr("mano_android_use.run_loop.Grounder", lambda model=None: _G())
    res = android_run(
        session,
        "done",
        max_steps=2,
        package="com.sankuai.meituan",
        stuck_same_summary=0,
    )
    assert res.status in {TERMINAL_OK, TERMINAL_STUCK, "BUDGET_EXCEEDED"}
    assert session._launches == [{"package": "com.sankuai.meituan", "cold": False}]

    session2 = _FakeSession(trace_dir=tmp_path / "cold")
    monkeypatch.setattr("mano_android_use.run_loop.Grounder", lambda model=None: _G())
    res2 = android_run(
        session2,
        "done",
        max_steps=2,
        package="com.sankuai.meituan",
        cold_start=True,
        stuck_same_summary=0,
    )
    assert res2.status in {TERMINAL_OK, TERMINAL_STUCK, "BUDGET_EXCEEDED"}
    assert session2._launches == [{"package": "com.sankuai.meituan", "cold": True}]


def test_wrong_package_after_launch_early_stuck(monkeypatch, tmp_path: Path):
    """Phase U3: cold launch landing on SMS must STUCK before burning BUDGET."""
    session = _FakeSession(trace_dir=tmp_path)

    def _launch_wrong(package: str, *, cold: bool = False):
        session._launches = getattr(session, "_launches", [])
        session._launches.append({"package": package, "cold": cold})
        # Simulate SMS/ad hijack: launch reports ok but observe stays on mms.
        session._package = "com.android.mms"
        session.last_package = "com.android.mms"
        session._summary = "package=com.android.mms; labels=[短信, 广告]"
        return {"ok": True, "package": package, "mode": "cold" if cold else "warm"}

    session.launch = _launch_wrong  # type: ignore[method-assign]
    propose_n = {"n": 0}

    class _G:
        model = "fake"

        def propose(self, image, instruction):
            propose_n["n"] += 1
            from mano_android_use.grounder import GrounderResult

            return GrounderResult(
                True,
                "fake",
                {"action": "terminate", "status": "success"},
                "{}",
            )

    monkeypatch.setattr("mano_android_use.run_loop.Grounder", lambda model=None: _G())
    res = android_run(
        session,
        "打开美团搜粿条",
        max_steps=10,
        package="com.sankuai.meituan",
        cold_start=True,
        stuck_same_summary=0,
    )
    assert res.status == TERMINAL_STUCK
    assert "wrong_package" in (res.reason or "")
    assert propose_n["n"] == 0
    assert res.steps == 1
    sug = (res.continue_hint or {}).get("suggestion") or ""
    assert "Wrong app" in sug or "package" in sug.lower()


def test_click_missing_pixel_skips_not_error(monkeypatch, tmp_path: Path):
    session = _FakeSession(trace_dir=tmp_path)
    n = {"i": 0}

    class _G:
        model = "fake"

        def propose(self, image, instruction):
            from mano_android_use.grounder import GrounderResult

            n["i"] += 1
            if n["i"] == 1:
                # Malformed: click with no coordinate (airport A ERROR case).
                return GrounderResult(True, "fake", {"action": "click"}, "{}")
            return GrounderResult(
                True, "fake", {"action": "terminate", "status": "success"}, "{}"
            )

    monkeypatch.setattr("mano_android_use.run_loop.Grounder", lambda model=None: _G())
    res = android_run(session, "recover after bad click", max_steps=5, stuck_same_summary=0)
    assert res.status in {TERMINAL_OK, TERMINAL_STUCK, "BUDGET_EXCEEDED"}
    assert any(h.get("action_skipped") for h in res.history)
    assert session._begin_trace_calls == 1


def test_cost_report_scoped_to_history_not_prior_journal(monkeypatch, tmp_path: Path):
    session = _FakeSession(trace_dir=tmp_path)
    # Poison journal with a prior span that must not enter this call's cost_report.
    session.log_event(
        {
            "event": EVENT_STEP,
            "step": 99,
            "observe_ms": 9999,
            "grounder_ms": 8888,
            "act_ms": 7777,
            "step_ms": 26664,
            "prompt_tokens": 5000,
            "completion_tokens": 500,
            "action": "click",
            "via": "android_run",
        }
    )

    session._mutate_screen_on_tap = True

    class _G:
        model = "fake"

        def propose(self, image, instruction):
            from mano_android_use.grounder import GrounderResult

            # One click (not bare terminate) so Host success_check can fire next observe.
            return GrounderResult(
                True,
                "fake",
                {"action": "click", "coordinate": [100, 100]},
                "{}",
                prompt_tokens=12,
                completion_tokens=3,
            )

    monkeypatch.setattr("mano_android_use.run_loop.Grounder", lambda model=None: _G())
    res = android_run(
        session,
        "scoped cost",
        max_steps=3,
        stuck_same_summary=0,
        success_check=SuccessCheck(labels_any=["after_tap"]),
    )
    assert res.status == TERMINAL_OK
    assert res.cost_report["prompt_tokens"] == 12
    assert res.cost_report["total_ms"] < 5000
    # ResumeSpec always present, including GOAL_REACHED.
    assert res.continue_hint is not None
    assert res.continue_hint.get("next_actor") == "done"
    assert res.to_dict().get("resume", {}).get("next_actor") == "done"
    patch = res.to_dict().get("task_patch") or {}
    assert patch.get("schema") == "mau.task_patch.v1"
    assert patch.get("status") == TERMINAL_OK
    assert patch.get("resume", {}).get("next_actor") == "done"


def test_instruction_includes_progress_and_digest_labels():
    from mano_android_use.run_loop import _instruction

    text = _instruction(
        "查价",
        "package=demo; labels=[首页]",
        2,
        10,
        progress={"fare_seen": True, "saw:一口价": True},
        digest_labels=["一口价29.8元", "特价拼车", "未拼成"],
    )
    assert "fare_seen" in text
    assert "一口价29.8元" in text
    assert "do not press BACK" in text.lower() or "do not BACK" in text or "Progress hold" in text


def test_screen_digest_evidence_refs():
    from mano_android_use.run_loop import screen_digest_dict

    d = screen_digest_dict(
        package="com.demo",
        summary="package=com.demo; labels=[a]",
        xml='<hierarchy><node package="com.demo" text="a" bounds="[0,0][10,10]"/></hierarchy>',
        screenshot_path="/tmp/run/step-01.png",
        xml_path="/tmp/run/step-01.xml",
    )
    assert d["evidence_refs"]["screenshot"].endswith("step-01.png")
    assert d["evidence_refs"]["xml"].endswith("step-01.xml")


def test_build_and_merge_task_patch():
    from mano_android_use.run_loop import build_task_patch, merge_task_state, parse_progress_json

    patch = build_task_patch(
        status="TIME_BUDGET",
        goal="查价",
        trace_id="r1",
        trace_dir="runs/r1",
        progress={"opened_app": True},
        screen_digest={
            "package": "com.demo",
            "labels": ["一口价"],
            "evidence_refs": {"screenshot": "runs/r1/s.png", "xml": "runs/r1/s.xml"},
        },
        resume={"next_actor": "host", "do": {"omit_package": True}},
    )
    assert patch["schema"] == "mau.task_patch.v1"
    assert patch["evidence_refs"]["screenshot"].endswith("s.png")
    # Phase W: context buckets
    assert "context" in patch
    assert patch["context"]["ui"]["package"] == "com.demo"
    assert patch["context"]["ui"]["surface_guess"] in {"unknown", "cart", "menu", "list", "home"}
    assert "task" in patch["context"] and "stage" in patch["context"]
    state = merge_task_state({"progress": {"opened_app": True}}, patch)
    state = merge_task_state(state, {"progress": {"fare_seen": True}, "status": "GOAL_REACHED"})
    assert state["progress"]["opened_app"] is True
    assert state["progress"]["fare_seen"] is True
    assert state["status"] == "GOAL_REACHED"
    assert isinstance(state.get("context"), dict)
    assert parse_progress_json('{"fare_seen": true}')["fare_seen"] is True
    assert parse_progress_json({"opened_app": True})["opened_app"] is True


def test_context_guess_surface_list_chrome():
    from mano_android_use.context_contract import guess_surface

    assert guess_surface("labels=[综合排序, 0元起送, 丽雅苑]") == "list"
    assert guess_surface("labels=[选规格, 点菜]") == "menu"


def test_initial_progress_seeds_run(monkeypatch, tmp_path: Path):
    session = _FakeSession(trace_dir=tmp_path)
    session._summary = "package=app.demo; labels=[一口价, 未拼成]"
    session.last_xml = (
        '<hierarchy><node package="app.demo" text="一口价" bounds="[0,900][1080,1000]"/>'
        '<node package="app.demo" text="未拼成" bounds="[0,1000][1080,1100]"/></hierarchy>'
    )

    class _G:
        model = "fake"

        def propose(self, *a, **k):
            raise AssertionError("should early-stop on success_check")

    monkeypatch.setattr("mano_android_use.run_loop.Grounder", lambda model=None: _G())
    from mano_android_use.success_check import SuccessCheck

    res = android_run(
        session,
        "见价即可",
        max_steps=3,
        stuck_same_summary=0,
        success_check=SuccessCheck(labels_any=["一口价"]),
        initial_progress={"opened_app": True},
        new_trace=False,
    )
    assert res.status in {TERMINAL_OK, TERMINAL_STUCK, "BUDGET_EXCEEDED"}
    assert res.progress and res.progress.get("opened_app") is True
    assert res.progress.get("fare_seen") or res.progress.get("goal_matched")


def test_no_progress_is_a_warning_by_default_and_the_run_continues(
    monkeypatch, tmp_path: Path
):
    """Baseline replay: taps that cannot grow the cart must not end the run at K=3."""
    session = _FakeSession(trace_dir=tmp_path)
    session._summary = "package=app.demo; labels=[商品评价,本店推荐,详情]"
    session.last_xml = (
        '<hierarchy><node package="app.demo" text="商品评价" bounds="[0,900][1080,1000]"/>'
        '<node package="app.demo" text="本店推荐" bounds="[0,1000][1080,1100]"/></hierarchy>'
    )
    session._mutate_screen_on_tap = True
    _scripted_grounder(monkeypatch, [(200, 100 + i * 30) for i in range(1, 30)])
    from mano_android_use.success_check import SuccessCheck

    res = android_run(
        session,
        "加购第二杯到已添加2件",
        max_steps=8,
        stuck_same_summary=0,
        stuck_repeat=99,
        success_check=SuccessCheck(labels_any=["已添加2件"]),
        initial_progress={"world": {"cart_count": 1}, "cart_seen": True},
        no_progress_k=3,
    )
    assert res.status != TERMINAL_STUCK
    assert res.steps > 4  # the old gate stopped at step 4
    assert any(w.startswith("no_progress") for w in res.stall_warnings)
    assert not any(
        e.get("event") == "android_run_stop" and e.get("via") == "no_progress"
        for e in session._events
    )
    assert not session._presses
    assert res.to_dict()["task_patch"]["warnings"]


@pytest.mark.parametrize("auto_back", [False, True])
def test_no_progress_early_stuck_before_budget(monkeypatch, tmp_path: Path, auto_back):
    """Q4r3-like: cart stage keeps clicking without cart bump → STUCK no_progress."""
    session = _FakeSession(trace_dir=tmp_path)
    session._summary = "package=app.demo; labels=[商品评价,本店推荐,详情]"
    session.last_xml = (
        '<hierarchy><node package="app.demo" text="商品评价" bounds="[0,900][1080,1000]"/>'
        '<node package="app.demo" text="本店推荐" bounds="[0,1000][1080,1100]"/></hierarchy>'
    )
    session._mutate_screen_on_tap = True
    n = {"i": 0}

    class _G:
        model = "fake"

        def propose(self, image, instruction):
            from mano_android_use.grounder import GrounderResult

            n["i"] += 1
            y = 100 + n["i"] * 30
            return GrounderResult(
                True,
                "fake",
                {"action": "click", "coordinate": [200, y]},
                "{}",
            )

    monkeypatch.setattr("mano_android_use.run_loop.Grounder", lambda model=None: _G())
    monkeypatch.setattr(
        "mano_android_use.run_loop.pixel_from_normalized",
        lambda action, w, h: {
            "action": "click",
            "pixel": [int(action["coordinate"][0]), int(action["coordinate"][1])],
            "coordinate": action.get("coordinate"),
        },
    )
    from mano_android_use.success_check import SuccessCheck

    res = android_run(
        session,
        "加购第二杯到已添加2件",
        max_steps=10,
        stuck_same_summary=0,
        stuck_repeat=99,
        success_check=SuccessCheck(labels_any=["已添加2件"]),
        initial_progress={"world": {"cart_count": 1}, "cart_seen": True},
        no_progress_k=3,
        auto_back_recover=auto_back,
        heuristic_stuck=True,
    )
    assert res.status == TERMINAL_STUCK
    assert "no_progress" in res.reason
    assert res.steps < 10
    assert any(
        e.get("event") == "android_run_stop" and e.get("via") == "no_progress"
        for e in session._events
    )
    recovered = any(e.get("event") == "early_stop_recover" for e in session._events)
    pressed_back = any(p.get("button") == "BACK" for p in session._presses)
    # Default: stop and leave the screen alone. Opt-in: one BACK first.
    assert recovered is auto_back
    assert pressed_back is auto_back


@pytest.mark.parametrize("auto_back", [False, True])
def test_wrong_context_early_stuck(monkeypatch, tmp_path: Path, auto_back):
    session = _FakeSession(trace_dir=tmp_path)
    session._summary = "package=app.demo; labels=[商品评价,本店推荐]"
    session.last_xml = (
        '<hierarchy><node package="app.demo" text="商品评价" bounds="[0,900][1080,1000]"/>'
        '<node package="app.demo" text="本店推荐" bounds="[0,1000][1080,1100]"/></hierarchy>'
    )

    class _G:
        model = "fake"

        def propose(self, image, instruction):
            from mano_android_use.grounder import GrounderResult

            # First observe only has context streak=1; wait until streak trips.
            return GrounderResult(True, "fake", {"action": "wait"}, "{}")

    monkeypatch.setattr("mano_android_use.run_loop.Grounder", lambda model=None: _G())
    res = android_run(
        session,
        "打开规格加购",
        max_steps=8,
        stuck_same_summary=0,
        stuck_repeat=99,
        context_forbid_labels=["商品评价", "本店推荐"],
        context_expect_any=["选规格"],
        auto_back_recover=auto_back,
    )
    assert res.status == TERMINAL_STUCK
    assert "wrong_context" in res.reason
    recovered = any(e.get("event") == "early_stop_recover" for e in session._events)
    assert recovered is auto_back
    assert bool(session._presses) is auto_back
    assert any(
        e.get("event") == "android_run_stop" and e.get("via") == "wrong_context"
        for e in session._events
    )
