"""P1 slice 1: spec-sheet object tree (og/oas.py).

Fixtures are real Meituan dumps copied from runs/ (tests/fixtures/meituan_spec_sheet_*.xml).
The corpus test reads the frozen replay baseline and skips when runs/ is not on this machine.
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest

from mano_android_use.og.oas import (
    KIND_OPTION,
    KIND_OPTION_GROUP,
    KIND_SPEC_SHEET,
    ObjNode,
    norm_label,
    project_spec_sheet,
    summary_tokens,
)
from mano_android_use.og.profile import load_profile

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "tests" / "fixtures"
PROFILE = load_profile(ROOT / "profiles" / "meituan.json")
BASELINE = ROOT / "docs" / "og" / "baseline" / "replay-baseline.json"
TEMP_GROUPS = ("\u6e29\u5ea6", "\u51b0\u5ea6")  # profile header words for temperature / ice level


def _tree(name: str) -> ObjNode:
    xml = (FIX / f"meituan_spec_sheet_{name}.xml").read_text(encoding="utf8")
    tree = project_spec_sheet(xml, PROFILE)
    assert tree is not None
    return tree


def _group(tree: ObjNode, label: str) -> ObjNode:
    return next(g for g in tree.children if g.label == label)


def _labels(group: ObjNode) -> list[str]:
    return [o.label for o in group.children]


def _selected(group: ObjNode) -> list[str]:
    return [o.label for o in group.children if o.state["selected"]]


def test_tree_shape_and_kinds():
    tree = _tree("ice")
    assert tree.kind == KIND_SPEC_SHEET
    assert all(g.kind == KIND_OPTION_GROUP for g in tree.children)
    assert all(o.kind == KIND_OPTION for g in tree.children for o in g.children)


def test_hot_default_is_readable_from_the_summary_not_from_node_flags():
    # Default hot drink: the summary line says hot; the ice option exists, is not selected,
    # and carries a tap point. Node flags (clickable/selected) are all false in the dump itself.
    tree = _tree("hot")
    temp = next(g for g in tree.children if g.label in TEMP_GROUPS)
    assert len(temp.children) == 2
    assert _selected(temp) == [temp.children[0].label]  # hot first
    cold = next(o for o in temp.children if not o.state["selected"])
    assert cold.cx > 0 and cold.cy > 0


def test_ice_selected_and_alternative_has_a_tap_point():
    tree = _tree("ice")
    temp = next(g for g in tree.children if g.label in TEMP_GROUPS)
    sel = next(o for o in temp.children if o.state["selected"])
    other = next(o for o in temp.children if not o.state["selected"])
    assert sel.label != other.label
    assert (sel.cx, sel.cy) != (other.cx, other.cy)
    assert tree.state["unmatched_summary"] == []


def test_page_behind_the_sheet_is_not_part_of_the_tree():
    # The dump carries menu rows behind the sheet. None of their names may appear as options.
    tree = _tree("hot")
    all_labels = {n.label for n in tree.walk()}
    for behind in ("\u71d5\u9ea6\u62ff\u94c1", "\u54b8\u829d\u58eb\u8c46\u4e73\u62ff\u94c1"):
        assert behind not in all_labels


def test_price_and_note_text_is_not_an_option():
    tree = _tree("std")
    labels = {o.label for g in tree.children for o in g.children}
    assert not any(label.startswith("\u00a5") for label in labels)
    assert not any("\uff0c" in label for label in labels)  # sentence note under the temperature header


@pytest.mark.parametrize("name,expected", [
    ("warm", ["1\u4eba\u4efd", "\u6e29\u70ed"]),
    ("cold", ["1\u4eba\u4efd", "\u51b7"]),
])
def test_summary_follows_selection_between_frames(name, expected):
    tree = _tree(name)
    assert list(tree.state["selected"]) == expected
    temp = _group(tree, "\u6e29\u5ea6")
    assert _selected(temp) == [expected[1]]


def test_unmatched_summary_tokens_are_reported_not_invented():
    tree = _tree("hot")
    assert tree.state["unmatched_summary"]  # groups scrolled out of the dump
    # No option is marked selected for a token that has no option node.
    marked = {o.label for n in tree.walk() if n.kind == KIND_OPTION for o in [n] if o.state["selected"]}
    assert marked.isdisjoint(set(tree.state["unmatched_summary"]))


def test_no_summary_line_means_no_sheet():
    xml = (FIX / "meituan_search_bar.xml").read_text(encoding="utf8")
    assert project_spec_sheet(xml, PROFILE) is None
    assert project_spec_sheet("", PROFILE) is None


def test_summary_tokens_split_on_profile_separators():
    raw = "\u5df2\u9009\u89c4\u683c\uff1a\u5927\u676f\u3001\u51b0\u3001\u5c11\u751c"
    assert summary_tokens(raw, PROFILE) == ("\u5927\u676f", "\u51b0", "\u5c11\u751c")


def test_norm_label_folds_width_and_space():
    assert norm_label("\u6b63\u5e38\u51b0\uff08\u63a8\u8350\uff09") == norm_label("\u6b63\u5e38\u51b0(\u63a8\u8350)")
    assert norm_label(" a b ") == "ab"


def test_profile_without_spec_entries_is_rejected():
    tokens = {k: v for k, v in PROFILE.tokens.items() if k != "spec_summary"}
    bad = replace(PROFILE, tokens=tokens)
    with pytest.raises(ValueError, match="spec_summary"):
        project_spec_sheet("<hierarchy/>", bad)


def test_corpus_every_spec_sheet_frame_builds_and_temperature_selection_is_unique():
    if not BASELINE.exists():
        pytest.skip("replay baseline not present")
    steps = [s["step"] for s in json.loads(BASELINE.read_text(encoding="utf8"))["steps"]
             if s["surface"] == "spec_sheet"]
    runs = ROOT / "runs"
    frames = [runs / s for s in steps if (runs / s).exists()]
    if len(frames) < 50:
        pytest.skip("runs/ corpus not on this machine")
    built = with_temp = unique = 0
    for f in frames:
        tree = project_spec_sheet(f.read_text(encoding="utf8"), PROFILE)
        assert tree is not None, f
        assert tree.children, f
        built += 1
        temp = next((g for g in tree.children if g.label in TEMP_GROUPS), None)
        if temp is None:
            continue
        with_temp += 1
        unique += len(_selected(temp)) == 1
    assert built == len(frames)
    # Measured 2026-12-10 on the 316-frame corpus: 300 frames with a temperature group, 296 with
    # exactly one selected (the rest: a header outside the profile vocabulary, or nothing chosen).
    assert with_temp >= 290
    assert unique / with_temp >= 0.97
