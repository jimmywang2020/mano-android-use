from pathlib import Path

from mano_android_use.som import (
    build_som_targets,
    format_som_instruction,
    overlay_som,
    resolve_som_action,
)

_XML = """<?xml version='1.0' encoding='UTF-8' standalone='yes' ?>
<hierarchy rotation="0">
  <node class="android.widget.FrameLayout" package="com.sankuai.meituan" bounds="[0,0][1080,2400]">
    <node class="a" text="茶百道（兴东24h店）" clickable="true"
          bounds="[114,417][522,474]" package="com.sankuai.meituan"/>
    <node class="a" text="瑞幸咖啡(勤诚达大厦店)" clickable="true"
          bounds="[114,318][564,375]" package="com.sankuai.meituan"/>
  </node>
</hierarchy>
"""


def test_build_som_targets_numbers_fold_matched_hints():
    targets = build_som_targets(
        _XML,
        ["茶百道（兴东 24h 店）", "瑞幸咖啡（勤诚达大厦店）"],
        package="com.sankuai.meituan",
    )
    assert [t["id"] for t in targets] == [1, 2]
    assert (targets[0]["x"], targets[0]["y"]) == (318, 445)
    assert (targets[1]["x"], targets[1]["y"]) == (339, 346)


def test_resolve_som_action_maps_id_to_pixel():
    targets = build_som_targets(
        _XML, ["茶百道（兴东 24h 店）"], package="com.sankuai.meituan"
    )
    act = resolve_som_action({"action": "click", "som": 1}, targets)
    assert act is not None
    assert act["pixel"] == [318, 445]
    assert "茶百道" in act["text"]


def test_resolve_som_ignores_unknown_id():
    targets = build_som_targets(
        _XML, ["茶百道（兴东 24h 店）"], package="com.sankuai.meituan"
    )
    assert resolve_som_action({"action": "click", "som": 9}, targets) is None


def test_format_som_instruction_mentions_som_json():
    text = format_som_instruction(
        [{"id": 1, "query": "茶百道", "x": 10, "y": 20, "label": "茶百道"}]
    )
    assert '"som"' in text
    assert "1." in text


def test_overlay_som_returns_path(tmp_path: Path):
    # Minimal valid 1x1 PNG
    png = tmp_path / "s.png"
    png.write_bytes(
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
        b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\x0f\x00"
        b"\x00\x01\x01\x00\x05\x18\xd8N\x00\x00\x00\x00IEND\xaeB`\x82"
    )
    out = overlay_som(png, [{"id": 1, "x": 0, "y": 0, "query": "a", "label": "a"}])
    # With pillow (dev extra) we get a new file; without, original is returned.
    assert out == png or out.is_file()
