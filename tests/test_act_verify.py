from pathlib import Path

from mano_android_use.act_verify import type_text_landed, verify_type_act
from mano_android_use.run_loop import TERMINAL_STUCK, android_run
from mano_android_use.success_check import SuccessCheck

_XML_EMPTY_BOX = """<?xml version='1.0' encoding='UTF-8' standalone='yes' ?>
<hierarchy rotation="0">
  <node class="android.widget.FrameLayout" package="com.sankuai.meituan" bounds="[0,0][1080,2400]">
    <node class="android.widget.EditText" text="请输入商品名" clickable="true"
          bounds="[100,100][900,200]" package="com.sankuai.meituan"
          resource-id="com.sankuai.meituan:id/search_edit_text"/>
  </node>
</hierarchy>
"""

_XML_TYPED = """<?xml version='1.0' encoding='UTF-8' standalone='yes' ?>
<hierarchy rotation="0">
  <node class="android.widget.FrameLayout" package="com.sankuai.meituan" bounds="[0,0][1080,2400]">
    <node class="android.widget.EditText" text="茶百道" clickable="true"
          bounds="[100,100][900,200]" package="com.sankuai.meituan"
          resource-id="com.sankuai.meituan:id/search_edit_text"/>
  </node>
</hierarchy>
"""


def test_type_text_landed_requires_input_node():
    assert not type_text_landed(_XML_EMPTY_BOX, "茶百道")
    assert type_text_landed(_XML_TYPED, "茶百道")
    assert type_text_landed(_XML_TYPED, "茶 百 道")  # fold drops spaces


def test_verify_type_act_reports_miss():
    v = verify_type_act(xml=_XML_EMPTY_BOX, text="茶百道")
    assert v["ok"] is False
    assert v["reason"] == "text_not_in_field"


def test_type_not_landed_is_retried_not_progress(monkeypatch, tmp_path: Path):
    """Phase AH: type that does not appear in EditText must not arm grace / DONE."""
    shot = tmp_path / "shot.png"
    shot.write_bytes(b"PNG")
    xml_box = {"v": _XML_EMPTY_BOX}

    class _S:
        trace_id = "r"
        trace_dir = tmp_path
        last_size = (1080, 2400)
        last_xml = _XML_EMPTY_BOX
        last_package = "com.sankuai.meituan"
        _step = 0
        _shot = shot
        _events: list = []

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
            self.last_xml = xml_box["v"]
            return {
                "step": self._step or 1,
                "summary": "package=com.sankuai.meituan; labels=[请输入商品名]",
                "package": "com.sankuai.meituan",
                "safety": {"allow": True, "code": "OK", "reason": ""},
                "screenshot_path": str(self._shot) if mode in {"full", "shot"} else "",
                "capture_mode": mode,
                "tree_compact": [{"text": "请输入商品名", "class": "EditText"}],
                "observe_breakdown": {"capture_mode": mode, "screenshot_ms": 0, "xml_ms": 1},
            }

        def log_event(self, row):
            self._events.append(row)

    class _G:
        model = "fake"
        n = 0

        def propose(self, image, instruction):
            from mano_android_use.grounder import GrounderResult

            _G.n += 1
            return GrounderResult(
                True, "fake", {"action": "type", "text": "茶百道"}, "{}"
            )

    def _apply(session, action, mapped, semantic_hint="", via=None):
        # Simulate IME "ok" without changing the EditText text.
        return {"ok": True, "via": via or "android_run"}

    monkeypatch.setattr("mano_android_use.run_loop.Grounder", lambda model=None: _G())
    monkeypatch.setattr("mano_android_use.run_loop.apply_action", _apply)
    res = android_run(
        _S(),
        "搜索茶百道",
        max_steps=3,
        stuck_same_summary=0,
        success_check=SuccessCheck(labels_any=["点菜"]),
    )
    assert res.status in {TERMINAL_STUCK, "BUDGET_EXCEEDED"}
    assert any(h.get("act_verify", {}).get("ok") is False for h in res.history)
    assert not any(h.get("type_grace_armed") for h in res.history)
    assert _G.n >= 2  # retried after verify miss
