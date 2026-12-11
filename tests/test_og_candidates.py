"""P3 candidates (og/candidates.py): the only legal action space of a policy.

Unit tests use real dumps from tests/fixtures. Snapshot tests compare the generator with the golden
files in tests/fixtures/candidates (one frame per surface, written by scripts/og_candidate_snapshots.py).
Corpus tests read the frozen replay baseline and skip when runs/ is not on this machine.
"""

from __future__ import annotations

import importlib.util
import json
from collections import Counter
from pathlib import Path

import pytest

from mano_android_use.og.candidates import (
    EFFECT_COMMIT,
    ROLE_CART_PLUS,
    ROLE_ITEM_OPEN_SET,
    ROLE_ITEM_OPEN_SPEC,
    ROLE_ITEM_PLUS,
    ROLE_OPTION_SELECT,
    ROLE_SCROLL_DOWN,
    ROLE_SCROLL_UP,
    ROLE_TEXT_TYPE,
    candidates_for,
)
from mano_android_use.og.oas import ROLE_STORE_ENTER, project_screen, project_store_cards
from mano_android_use.og.profile import load_profile

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "tests" / "fixtures"
SNAP = FIX / "candidates"
PROFILE = load_profile(ROOT / "profiles" / "meituan.json")
BASELINE = ROOT / "docs" / "og" / "baseline" / "replay-baseline.json"
DENSITY = 480.0

_spec = importlib.util.spec_from_file_location("project_replay", ROOT / "scripts" / "project_replay.py")
pr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pr)


def _xml(name: str) -> str:
    return (FIX / name).read_text(encoding="utf8")


def cands(name: str, *, ledger=None, unsatisfied=None):
    return candidates_for(_xml(name), PROFILE, ledger or pr.dual_drink_ledger(), density=DENSITY, unsatisfied=unsatisfied)


def roles(cs) -> list[str]:
    return sorted(c.role for c in cs.candidates)


# ---------------------------------------------------------------------------
# spec sheet
# ---------------------------------------------------------------------------


def test_sheet_offers_only_unselected_options_and_the_sheet_controls():
    cs = cands("meituan_spec_sheet_hot.xml")
    opts = [c for c in cs.candidates if c.role == ROLE_OPTION_SELECT]
    assert opts and all(c.group for c in opts)
    assert "热" not in [c.label for c in opts]  # the selected option is not an action
    assert ("温度", "冰") in {(c.group, c.label) for c in opts}
    assert {"cart.confirm_add", "sheet.close"} <= set(roles(cs))
    assert not {"search.press", "cart.open"} & set(roles(cs))  # the page behind is not offered


def test_sheet_with_a_stepper_offers_plus_and_minus_not_confirm():
    cs = cands("meituan_spec_sheet_cold.xml")
    assert {"sheet.plus", "sheet.minus", "sheet.close"} <= set(roles(cs))
    assert "cart.confirm_add" not in roles(cs)
    effects = {c.role: c.effect for c in cs.candidates}
    assert (effects["sheet.plus"], effects["sheet.minus"]) == ("L0.add", "L0.remove")


# ---------------------------------------------------------------------------
# cart drawer
# ---------------------------------------------------------------------------


def test_cart_drawer_offers_line_stepper_close_and_withholds_checkout():
    cs = cands("meituan_cart_panel_two.xml")
    assert roles(cs).count(ROLE_CART_PLUS) == 2
    assert roles(cs).count("cart.minus") == 2 and "cart.close" in roles(cs)
    assert cs.withheld == ("checkout.enter",)
    assert all(c.effect != EFFECT_COMMIT for c in cs.candidates)


def test_cart_plus_serves_only_the_item_its_line_matches():
    ledger = pr.dual_drink_ledger(sku1_pred={"drink_family": "茶", "ice": True})
    cs = cands("meituan_cart_panel_two.xml", ledger=ledger)
    serves = {c.label: c.serves for c in cs.candidates if c.role == ROLE_CART_PLUS}
    assert serves["单丛鸭屎香手打柠檬茶"] == ("p_sku1",)
    assert serves["双杯清新手打柠檬茶（特惠）"] == ()  # a bundle line is not a match


# ---------------------------------------------------------------------------
# menu rows, search box, store header
# ---------------------------------------------------------------------------


def test_row_open_spec_serves_only_items_the_name_supports():
    cs = cands("meituan_menu_rows_spec.xml")
    serves = {c.label: c.serves for c in cs.candidates if c.role == ROLE_ITEM_OPEN_SPEC}
    assert serves["拿铁"] == ("p_sku2",)  # latte supports the latte item, contradicts the americano
    assert serves["全冰经典拿铁"] == ("p_sku2",)


def test_unsatisfied_filter_narrows_serves():
    cs = cands("meituan_menu_rows_spec.xml", unsatisfied={"p_sku1"})
    assert all(c.serves == () for c in cs.candidates if c.role == ROLE_ITEM_OPEN_SPEC)


def test_combo_rows_never_serve_and_a_row_with_no_supporting_key_serves_nothing():
    sets = cands("meituan_menu_rows_set.xml")
    assert all(c.serves == () for c in sets.candidates if c.role == ROLE_ITEM_OPEN_SET)
    plus = cands("meituan_search_box_collapsed.xml")
    cutlery = [c for c in plus.candidates if c.role == ROLE_ITEM_PLUS]
    assert cutlery and all(c.serves == () for c in cutlery)  # nothing in a name like that supports a drink


def test_typing_is_offered_only_for_an_editable_box_and_bounded_by_the_obligations():
    typed = cands("meituan_search_box_typed.xml")
    (box,) = [c for c in typed.candidates if c.role == ROLE_TEXT_TYPE]
    assert box.action == "type" and box.text_options == ("拿铁", "瑞幸", "美式")
    collapsed = cands("meituan_search_box_collapsed.xml")
    assert ROLE_TEXT_TYPE not in roles(collapsed)  # the collapsed field is opened with search.press first
    assert "search.press" in roles(collapsed)


def test_locking_the_store_reorders_the_text_options_but_does_not_narrow_them():
    """P7a: the model typed the brand into the store's own search. Order is a hint; the legal set is unchanged."""
    led = pr.dual_drink_ledger()
    led.lock_store("瑞幸|x", "瑞幸", "x")
    (before,) = [c for c in cands("meituan_search_box_typed.xml").candidates if c.role == ROLE_TEXT_TYPE]
    (after,) = [c for c in cands("meituan_search_box_typed.xml", ledger=led).candidates if c.role == ROLE_TEXT_TYPE]
    assert set(after.text_options) == set(before.text_options)
    assert after.text_options == ("拿铁", "美式", "瑞幸")  # brand last once the store is locked


def test_store_header_withholds_checkout_and_offers_search_and_cart():
    cs = cands("meituan_store_header_cart.xml")
    assert {"search.press", "cart.open"} <= set(roles(cs))
    assert cs.withheld == ("checkout.enter",)


def test_item_detail_offers_confirm_add():
    assert "cart.confirm_add" in roles(cands("meituan_item_detail_add.xml"))


# ---------------------------------------------------------------------------
# scroll, determinism, blocked frames
# ---------------------------------------------------------------------------


def test_scroll_both_ways_with_screen_relative_swipes():
    cs = cands("meituan_store_header_cart.xml")
    down = next(c for c in cs.candidates if c.role == ROLE_SCROLL_DOWN)
    up = next(c for c in cs.candidates if c.role == ROLE_SCROLL_UP)
    w, h = cs.size
    assert down.swipe[0] == down.swipe[2] == w // 2 and down.swipe[1] > down.swipe[3]
    assert up.swipe == (down.swipe[0], down.swipe[3], down.swipe[2], down.swipe[1])
    assert 0 < down.swipe[3] < down.swipe[1] < h


def test_ids_are_unique_stable_and_ordered():
    a, b = cands("meituan_menu_rows_spec.xml"), cands("meituan_menu_rows_spec.xml")
    assert a == b
    ids = [c.id for c in a.candidates]
    assert len(set(ids)) == len(ids) and ids == sorted(ids)


@pytest.mark.parametrize(
    "surface, blocked_verdict",
    [("captcha", "need_human"), ("checkout", "handoff_to_user"),
     ("xml_empty", "screenshot_fallback"), ("unknown", "screenshot_fallback")],
)
def test_frames_guard_stops_have_no_candidates(surface, blocked_verdict):
    cs = candidates_for((SNAP / f"{surface}.xml").read_text(encoding="utf8"), PROFILE, pr.dual_drink_ledger(), density=DENSITY)
    assert (cs.candidates, cs.verdict) == ((), blocked_verdict) and cs.blocked


def test_another_app_has_no_candidates():
    cs = candidates_for((SNAP / "non_target_app.xml").read_text(encoding="utf8"), PROFILE, pr.dual_drink_ledger(), density=DENSITY)
    assert cs.candidates == () and cs.blocked == "not the target app"


@pytest.mark.parametrize("surface, role", [("error", "recover.retry_control"), ("image_viewer", "recover.top_left_icon")])
def test_recover_frames_offer_exactly_the_recovery_act(surface, role):
    cs = candidates_for((SNAP / f"{surface}.xml").read_text(encoding="utf8"), PROFILE, pr.dual_drink_ledger(), density=DENSITY)
    assert [c.role for c in cs.candidates] == [role]
    assert cs.candidates[0].effect == "nav"


def test_empty_xml_is_blocked_not_an_error():
    cs = candidates_for("", PROFILE, pr.dual_drink_ledger(), density=DENSITY)
    assert cs.candidates == () and cs.blocked


# ---------------------------------------------------------------------------
# store cards
# ---------------------------------------------------------------------------


def test_store_cards_carry_the_brand_for_the_scope_check():
    xml = (SNAP / "store_list.xml").read_text(encoding="utf8")
    cards = project_store_cards(xml, PROFILE)
    assert cards and all(c.attrs["role"] == ROLE_STORE_ENTER and c.attrs["brand"] for c in cards)
    cs = candidates_for(xml, PROFILE, pr.dual_drink_ledger(), density=DENSITY)
    enter = [c for c in cs.candidates if c.role == ROLE_STORE_ENTER]
    assert [c.target_brand for c in enter] == [c.attrs["brand"] for c in cards]


def test_store_cards_are_not_projected_on_a_store_page():
    screen = project_screen(_xml("meituan_store_header_cart.xml"), PROFILE, density=DENSITY)
    assert all(n.kind != "store_card" for n in screen.children)


def test_store_cards_need_the_profile_pattern():
    from dataclasses import replace
    bad = replace(PROFILE, patterns={k: v for k, v in PROFILE.patterns.items() if k != "store_name"})
    with pytest.raises(ValueError, match="store_name"):
        project_store_cards("<hierarchy/>", bad)


# ---------------------------------------------------------------------------
# golden snapshots, one frame per surface
# ---------------------------------------------------------------------------


def _snapshot_surfaces() -> list[str]:
    return sorted(p.stem for p in SNAP.glob("*.xml"))


def test_there_is_a_snapshot_for_every_surface_of_the_baseline():
    surfaces = set(json.loads(BASELINE.read_text(encoding="utf8"))["aggregate"]["surface"])
    assert surfaces <= set(_snapshot_surfaces())


@pytest.mark.parametrize("surface", _snapshot_surfaces())
def test_snapshot_matches_the_generator(surface):
    xml = (SNAP / f"{surface}.xml").read_text(encoding="utf8")
    want = {k: v for k, v in json.loads((SNAP / f"{surface}.json").read_text(encoding="utf8")).items() if k != "source"}
    got = candidates_for(xml, PROFILE, pr.dual_drink_ledger(), density=DENSITY).to_dict()
    assert got == want


@pytest.mark.parametrize("surface", _snapshot_surfaces())
def test_no_snapshot_offers_commit(surface):
    data = json.loads((SNAP / f"{surface}.json").read_text(encoding="utf8"))
    assert all(c["effect"] != EFFECT_COMMIT for c in data["candidates"])


# ---------------------------------------------------------------------------
# corpus
# ---------------------------------------------------------------------------


def test_corpus_no_commit_unique_ids_points_on_screen_and_known_roles():
    if not BASELINE.exists():
        pytest.skip("replay baseline not present")
    steps = json.loads(BASELINE.read_text(encoding="utf8"))["steps"]
    frames = [ROOT / "runs" / s["step"] for s in steps if (ROOT / "runs" / s["step"]).exists()]
    if len(frames) < 200:
        pytest.skip("runs/ corpus not on this machine")
    ledger = pr.dual_drink_ledger()
    seen_roles: Counter = Counter()
    withheld = 0
    for f in frames:
        cs = candidates_for(f.read_text(encoding="utf8", errors="replace"), PROFILE, ledger, density=DENSITY)
        ids = [c.id for c in cs.candidates]
        assert len(set(ids)) == len(ids), f
        w, h = cs.size
        for c in cs.candidates:
            assert c.effect != EFFECT_COMMIT, (f, c.role)
            for x, y in ([c.xy] if c.xy else []) + ([c.swipe[:2], c.swipe[2:]] if c.swipe else []):
                assert 0 <= x <= w and 0 <= y <= h, (f, c.role, c.xy)
            seen_roles[c.role] += 1
        withheld += bool(cs.withheld)
    assert withheld > 0  # checkout buttons exist in the corpus and were held back
    assert {ROLE_OPTION_SELECT, ROLE_ITEM_OPEN_SPEC, ROLE_CART_PLUS, ROLE_STORE_ENTER, ROLE_TEXT_TYPE} <= set(seen_roles)


# ---------------------------------------------------------------------------
# coverage report
# ---------------------------------------------------------------------------


def test_coverage_report_counts_covered_missed_and_skipped_taps(tmp_path):
    spec = importlib.util.spec_from_file_location("og_candidate_coverage", ROOT / "scripts" / "og_candidate_coverage.py")
    cov = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cov)
    xml = _xml("meituan_store_header_cart.xml")
    ledger = pr.dual_drink_ledger()
    search = next(c for c in candidates_for(xml, PROFILE, ledger, density=DENSITY).candidates if c.role == "search.press")
    run = tmp_path / "r1"
    run.mkdir()
    (run / "step-01.xml").write_text(xml, encoding="utf8")
    events = [
        {"ts_ms": 1000, "event": "observe", "step": 1},
        {"ts_ms": 2000, "event": "tap", "xy": list(search.xy), "hint": "open search"},
        {"ts_ms": 3000, "event": "tap", "xy": [3, 3], "hint": None},  # a point nothing covers
        {"ts_ms": 4000, "event": "observe", "step": 2},  # step-02.xml is not on disk
        {"ts_ms": 5000, "event": "tap", "xy": [500, 500], "hint": "x"},
        {"ts_ms": 500, "event": "tap", "xy": [1, 1]},  # before any observation: ignored
    ]
    (run / "journal.jsonl").write_text("\n".join(json.dumps(e) for e in events) + "\nnot json\n", encoding="utf8")
    rep = cov.coverage(str(tmp_path), {"r1/step-01.xml", "r1/step-02.xml"}, ledger, PROFILE, DENSITY)
    assert (rep["taps"], rep["covered"], rep["skipped_not_in_baseline"]) == (2, 1, 1)
    assert rep["by_surface"]["store_header"] == {"taps": 2, "covered": 1, "rate": 0.5}
    assert rep["covered_by_role"] == {"search.press": 1}
    assert rep["rate_on_frames_with_a_set"] == 0.5


def test_every_row_has_a_card_candidate_and_a_combo_card_serves_nothing():
    spec = cands("meituan_menu_rows_spec.xml")
    opens = [c for c in spec.candidates if c.role == "item.open"]
    assert {c.label for c in opens} >= {"拿铁", "全冰经典拿铁"}
    assert all(c.effect == "nav" for c in opens)
    sets = cands("meituan_menu_rows_set.xml")
    combo = [c for c in sets.candidates if c.role == "item.open" and dict(c.info)["combo"]]
    assert combo and all(c.serves == () for c in combo)
