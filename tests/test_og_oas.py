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
DENSITY = 480.0  # reference device dpi (profile layout.reference)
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


# ---------------------------------------------------------------------------
# P1 slice 2: item rows, search box, whole-screen tree
# ---------------------------------------------------------------------------

from mano_android_use.og.oas import (  # noqa: E402
    KIND_CART_LINE,
    KIND_CONTROL,
    KIND_ITEM_BUTTON,
    KIND_ITEM_ROW,
    KIND_SCREEN,
    KIND_SEARCH_BOX,
    ROLE_OPEN_SET,
    ROLE_OPEN_SPEC,
    ROLE_PLUS,
    project_controls,
    project_item_rows,
    project_screen,
    project_search_box,
)


def _xml(name: str) -> str:
    return (FIX / name).read_text(encoding="utf8")


def test_menu_rows_have_name_price_and_one_spec_button_each():
    rows = project_item_rows(_xml("meituan_menu_rows_spec.xml"), PROFILE)
    assert len(rows) == 6
    assert all(r.kind == KIND_ITEM_ROW for r in rows)
    for r in rows:
        assert r.label
        assert r.attrs["price"] is not None
        assert [c.attrs["role"] for c in r.children] == [ROLE_OPEN_SPEC]
        assert all(c.kind == KIND_ITEM_BUTTON for c in r.children)
    # rows are in screen order and do not share a tap point
    assert [r.cy for r in rows] == sorted(r.cy for r in rows)
    pts = [(c.cx, c.cy) for r in rows for c in r.children]
    assert len(pts) == len(set(pts))


def test_price_split_over_nodes_is_joined():
    # One row shows the price as currency sign + integer + fraction in three nodes.
    rows = project_item_rows(_xml("meituan_menu_rows_spec.xml"), PROFILE)
    assert 23.1 in {r.attrs["price"] for r in rows}


def test_a_neighbour_label_is_never_the_row_name():
    # The price strip carries a promo label and a 'now/was' price. Neither is the name.
    rows = project_item_rows(_xml("meituan_menu_rows_spec.xml"), PROFILE)
    assert not any(r.label.startswith("\u00a5") for r in rows)
    assert all(len(r.label) >= 2 for r in rows)


def test_plus_button_carries_quantity_and_set_rows_are_combos():
    rows = project_item_rows(_xml("meituan_menu_rows_plus.xml"), PROFILE)
    plus = [r for r in rows if [c.attrs["role"] for c in r.children] == [ROLE_PLUS]]
    sets = [r for r in rows if [c.attrs["role"] for c in r.children] == [ROLE_OPEN_SET]]
    assert len(plus) == 3 and len(sets) == 1 and len(rows) == 4
    for r in plus:
        assert r.state["qty"] == 0  # read from the plus button's own description
        assert r.attrs["combo"] is True  # two drinks in one name: attrs from the name are unreliable
    assert sets[0].state["qty"] is None


def test_set_button_is_found_through_its_clickable_parent():
    rows = project_item_rows(_xml("meituan_menu_rows_set.xml"), PROFILE)
    sets = [r for r in rows if any(c.attrs["role"] == ROLE_OPEN_SET for c in r.children)]
    assert sets
    assert all(r.attrs["combo"] for r in sets)
    assert all(c.cx > 0 and c.cy > 0 for r in sets for c in r.children)


def test_search_box_three_states():
    collapsed = project_search_box(_xml("meituan_search_box_collapsed.xml"), PROFILE)
    empty = project_search_box(_xml("meituan_search_box_empty.xml"), PROFILE)
    typed = project_search_box(_xml("meituan_search_box_typed.xml"), PROFILE)
    assert collapsed.kind == KIND_SEARCH_BOX
    assert collapsed.state == {"editable": False, "focused": False, "query": None}
    assert empty.state["editable"] and empty.state["query"] is None
    assert typed.state["editable"] and typed.state["query"]
    assert typed.label == typed.state["query"]


def test_no_search_box_when_absent():
    assert project_search_box("<hierarchy/>", PROFILE) is None
    assert project_search_box("", PROFILE) is None


def test_screen_with_a_sheet_is_modal_and_hides_the_page_behind_it():
    screen = project_screen(_xml("meituan_spec_sheet_hot.xml"), PROFILE, density=DENSITY)
    assert screen.kind == KIND_SCREEN
    assert screen.state["modal"] == KIND_SPEC_SHEET
    assert screen.children[0].kind == KIND_SPEC_SHEET
    assert all(c.kind == KIND_CONTROL for c in screen.children[1:])
    assert not any(n.kind == KIND_ITEM_ROW for n in screen.walk())


def test_screen_without_a_sheet_lists_search_box_then_rows():
    screen = project_screen(_xml("meituan_menu_rows_spec.xml"), PROFILE, density=DENSITY)
    assert screen.state["modal"] is None
    kinds = [c.kind for c in screen.children]
    assert kinds.count(KIND_ITEM_ROW) == 6
    assert all(k in (KIND_SEARCH_BOX, KIND_ITEM_ROW, KIND_CONTROL) for k in kinds)


def test_row_profile_without_entries_is_rejected():
    bad = replace(PROFILE, tokens={k: v for k, v in PROFILE.tokens.items() if k != "set_button"})
    with pytest.raises(ValueError, match="set_button"):
        project_item_rows("<hierarchy/>", bad)


def test_corpus_rows_are_well_formed():
    if not BASELINE.exists():
        pytest.skip("replay baseline not present")
    steps = [s["step"] for s in json.loads(BASELINE.read_text(encoding="utf8"))["steps"]
             if s["surface"] != "spec_sheet"]
    runs = ROOT / "runs"
    frames = [runs / s for s in steps if (runs / s).exists()]
    if len(frames) < 500:
        pytest.skip("runs/ corpus not on this machine")
    rows = frames_with_rows = 0
    for f in frames:
        xml = f.read_text(encoding="utf8")
        if not xml.strip():
            continue
        found = project_item_rows(xml, PROFILE)
        frames_with_rows += bool(found)
        for r in found:
            rows += 1
            assert r.label and r.children
            assert r.attrs["price"] is not None
            pts = [(c.cx, c.cy) for c in r.children]
            assert len(pts) == len(set(pts))
    # Measured 2026-12-10 on the frozen corpus: 1544 rows in 447 frames, every row priced and with a button.
    assert rows >= 1400
    assert frames_with_rows >= 400


def test_cart_drawer_is_modal_and_lines_are_objects():
    screen = project_screen(_xml("meituan_cart_panel_two.xml"), PROFILE, density=DENSITY)
    assert screen.state["modal"] == "cart_panel"
    assert screen.state["surface"] == "cart_panel"
    assert screen.state["cart_badge"] == 2 and screen.state["cart_consistent"] is True
    lines = [n for n in screen.children if n.kind == KIND_CART_LINE]
    assert len(lines) == 2
    assert all(n.kind in (KIND_CART_LINE, KIND_CONTROL) for n in screen.children)
    assert [n.state["qty"] for n in lines] == [1, 1]
    # The spec line is the evidence a witness binds to: it carries the ice choice of each cup.
    assert all(n.attrs["spec"] for n in lines)
    assert all(len(n.children) == 1 and n.children[0].attrs["role"] == ROLE_PLUS for n in lines)
    assert not any(n.kind == KIND_ITEM_ROW for n in screen.walk())


def test_screen_state_reports_the_surface_without_a_modal():
    screen = project_screen(_xml("meituan_menu_rows_spec.xml"), PROFILE, density=DENSITY)
    assert screen.state["surface"] == "store_menu"
    assert screen.state["cart_consistent"] is None


# ---------------------------------------------------------------------------
# P1 slice 3: named controls
# ---------------------------------------------------------------------------


def _roles(nodes) -> list[str]:
    return sorted(n.attrs["role"] for n in nodes)


def test_store_header_offers_search_and_cart_and_reports_checkout_as_commit():
    ctl = project_controls(_xml("meituan_store_header_cart.xml"), PROFILE, scope="page")
    assert _roles(ctl) == ["cart.open", "checkout.enter", "search.press"]
    by_role = {n.attrs["role"]: n for n in ctl}
    assert by_role["checkout.enter"].attrs["effect"] == "commit"
    assert by_role["search.press"].attrs["effect"] == "nav"
    # search is a top-bar control, checkout a bottom-bar control
    assert by_role["search.press"].cy < by_role["checkout.enter"].cy
    assert all(n.cx > 0 and n.cy > 0 for n in ctl)


def test_item_detail_offers_confirm_add_as_an_add_effect():
    ctl = project_controls(_xml("meituan_item_detail_add.xml"), PROFILE, scope="page")
    add = [n for n in ctl if n.attrs["role"] == "cart.confirm_add"]
    assert len(add) == 1 and add[0].attrs["effect"] == "L0.add"


def test_sheet_without_the_add_button_shows_a_stepper_instead():
    # Once a spec is already in the cart the sheet footer is a +/- stepper, not 'add to cart'.
    stepper = project_controls(_xml("meituan_spec_sheet_cold.xml"), PROFILE, scope="sheet")
    assert _roles(stepper) == ["sheet.close", "sheet.minus", "sheet.plus"]
    fresh = project_controls(_xml("meituan_spec_sheet_warm.xml"), PROFILE, scope="sheet")
    assert _roles(fresh) == ["cart.confirm_add", "sheet.close"]
    assert {n.attrs["role"]: n.attrs["effect"] for n in stepper}["sheet.minus"] == "L0.remove"


def test_page_controls_are_not_offered_behind_a_sheet():
    # Checkout and search sit behind the sheet in the dump. In sheet scope they are not offered.
    roles = _roles(project_controls(_xml("meituan_spec_sheet_hot.xml"), PROFILE, scope="sheet"))
    assert "checkout.enter" not in roles and "search.press" not in roles
    screen = project_screen(_xml("meituan_spec_sheet_hot.xml"), PROFILE, density=DENSITY)
    assert all(n.attrs["role"].startswith(("sheet.", "cart.confirm_add"))
               for n in screen.children if n.kind == KIND_CONTROL)


def test_cart_scope_offers_minus_per_line_close_and_checkout_as_commit():
    ctl = project_controls(_xml("meituan_cart_panel_two.xml"), PROFILE, scope="cart")
    assert _roles(ctl) == ["cart.close", "cart.minus", "cart.minus", "checkout.enter"]
    effects = {n.attrs["role"]: n.attrs["effect"] for n in ctl}
    assert effects == {
        "cart.close": "nav", "cart.minus": "L0.remove", "checkout.enter": "commit",
    }


def test_controls_unknown_scope_or_empty_xml():
    assert project_controls("", PROFILE, scope="page") == []
    assert project_controls(_xml("meituan_store_header_cart.xml"), PROFILE, scope="nowhere") == []


def test_corpus_controls_are_unique_and_sheet_sets_are_exact():
    if not BASELINE.exists():
        pytest.skip("replay baseline not present")
    steps = [s for s in json.loads(BASELINE.read_text(encoding="utf8"))["steps"]]
    runs = ROOT / "runs"
    frames = [(s["surface"], runs / s["step"]) for s in steps if (runs / s["step"]).exists()]
    if len(frames) < 500:
        pytest.skip("runs/ corpus not on this machine")
    sheet_sets: dict[tuple[str, ...], int] = {}
    header = header_search = 0
    for surface, f in frames:
        xml = f.read_text(encoding="utf8")
        if not xml.strip():
            continue
        screen = project_screen(xml, PROFILE, density=DENSITY)
        ctl = [n for n in screen.children if n.kind == KIND_CONTROL]
        pts = [(n.attrs["role"], n.cx, n.cy) for n in ctl]
        assert len(pts) == len(set(pts)), f
        if surface == "spec_sheet":
            key = tuple(_roles(ctl))
            sheet_sets[key] = sheet_sets.get(key, 0) + 1
        if surface == "store_header":
            header += 1
            header_search += any(n.attrs["role"] == "search.press" for n in ctl)
    # Measured 2026-12-10: every one of the 316 sheet frames has the close control and exactly one of
    # {add button} or {minus + plus stepper}; 5 frames have a minus but no plus (add limit reached).
    allowed = {
        ("cart.confirm_add", "sheet.close"),
        ("sheet.close", "sheet.minus", "sheet.plus"),
        ("sheet.close", "sheet.minus"),
    }
    assert set(sheet_sets) <= allowed, sheet_sets
    assert sum(sheet_sets.values()) == 316
    assert header_search / header >= 0.95  # 308 of 316 store-header frames show the top-bar search
