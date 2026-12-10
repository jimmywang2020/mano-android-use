"""P2 readbacks (og/readback.py): row, option (sheet) and line (cart) against one SKU class.

Fixtures are real Meituan dumps (tests/fixtures). Corpus tests read the frozen replay baseline and
skip when runs/ is not on this machine.
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest

from mano_android_use.og.ledger import Ledger, SkuBind
from mano_android_use.og.oas import ObjNode, project_item_rows, project_spec_sheet
from mano_android_use.og.profile import load_profile
from mano_android_use.og.project import project_xml
from mano_android_use.og.readback import (
    MATCH,
    MISMATCH,
    UNKNOWN,
    is_combo,
    judge,
    line_readback,
    option_readback,
    row_readback,
    sheet_ice,
    temperature_of,
)

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "tests" / "fixtures"
PROFILE = load_profile(ROOT / "profiles" / "meituan.json")
BASELINE = ROOT / "docs" / "og" / "baseline" / "replay-baseline.json"
DENSITY = 480.0

AMERICANO_COLD = SkuBind("s1", {"drink_family": "美式", "ice": True}, "nl_explicit", "hard")
LATTE_COLD = SkuBind("s2", {"drink_family": "拿铁", "ice": True}, "nl_explicit", "hard")
ICE_ONLY = SkuBind("s3", {"ice": True}, "nl_explicit", "hard")


def _sheet(name: str) -> ObjNode:
    tree = project_spec_sheet((FIX / f"meituan_spec_sheet_{name}.xml").read_text(encoding="utf8"), PROFILE)
    assert tree is not None
    return tree


def _line(name, ice, *, family="美式", qty=1, spec="大杯、少甜"):
    return {"name": name, "qty": qty, "cy": 100, "attrs": {"drink_family": family, "ice": ice, "variant": None}, "spec": spec}


# ---------------------------------------------------------------------------
# vocabulary
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "label, want",
    [
        ("冰", True), ("冷", True), ("少冰", True), ("全冰去水", True), ("标准冰", True),
        ("冰丨推荐", True), ("少冰丨推荐", True), ("正常冰(推荐)", True), ("正常冰（推荐）", True),
        ("去冰", True),  # oas.md D1: a no-ice option on a cold drink is still cold
        ("热", False), ("温热", False),
        ("大杯", None), ("默认", None),
    ],
)
def test_temperature_words(label, want):
    assert temperature_of(label, PROFILE) is want


def test_hot_word_wins_over_a_cold_character():
    assert temperature_of("热冰", PROFILE) is False


@pytest.mark.parametrize(
    "name, spec, want",
    [
        ("美式芝士牛堡套餐", "", True),
        ("海盐坚果拿铁（热）+海盐坚果美式（冰）", "", True),
        ("双杯清新手打柠檬茶（特惠）", "清新手打柠檬茶（600毫升、正常冰(推荐)）×2", True),
        ("冰美式", "大杯、少甜", False),
        ("", None, False),
    ],
)
def test_is_combo(name, spec, want):
    assert is_combo(name, spec, PROFILE) is want


def test_profile_without_readback_vocab_is_rejected():
    vocab = {k: v for k, v in PROFILE.attribute_vocab.items() if k != "temp_hot"}
    with pytest.raises(ValueError, match="temp_hot"):
        temperature_of("热", replace(PROFILE, attribute_vocab=vocab))
    tokens = {k: v for k, v in PROFILE.tokens.items() if k != "spec_temperature_headers"}
    with pytest.raises(ValueError, match="spec_temperature_headers"):
        sheet_ice(_sheet("ice"), replace(PROFILE, tokens=tokens))


# ---------------------------------------------------------------------------
# judge
# ---------------------------------------------------------------------------


def test_judge_unknown_is_never_a_match():
    verdict, checks = judge({"drink_family": "美式", "ice": True}, {"drink_family": "美式", "ice": None})
    assert verdict == UNKNOWN
    assert [(c.key, c.verdict) for c in checks] == [("drink_family", MATCH), ("ice", UNKNOWN)]


def test_judge_false_is_a_value_not_a_missing_reading():
    assert judge({"ice": False}, {"ice": False})[0] == MATCH
    assert judge({"ice": True}, {"ice": False})[0] == MISMATCH


def test_judge_mismatch_beats_unknown():
    assert judge({"drink_family": "美式", "ice": True}, {"drink_family": "拿铁", "ice": None})[0] == MISMATCH


# ---------------------------------------------------------------------------
# option readback (the sheet, before confirming)
# ---------------------------------------------------------------------------


def test_sheet_ice_reads_the_selected_temperature_options():
    assert {n: sheet_ice(_sheet(n), PROFILE) for n in ("cold", "hot", "ice", "lin", "std", "warm")} == {
        "cold": True, "hot": False, "ice": True, "lin": True, "std": True, "warm": False,
    }


def test_option_readback_refuses_a_hot_default_when_cold_is_wanted():
    rb = option_readback(_sheet("hot"), AMERICANO_COLD, PROFILE)
    assert rb.verdict == MISMATCH
    assert [(c.key, c.want, c.got) for c in rb.checks] == [("ice", True, False)]
    assert rb.unchecked == ("drink_family",)  # the sheet cannot state the drink; the row does


def test_option_readback_passes_a_cold_selection_and_names_what_it_cannot_check():
    rb = option_readback(_sheet("ice"), AMERICANO_COLD, PROFILE)
    assert rb.verdict == MATCH and rb.unchecked == ("drink_family",)


def test_option_readback_with_nothing_readable_is_unknown():
    sku = SkuBind("s", {"drink_family": "美式"}, "nl_explicit", "hard")
    rb = option_readback(_sheet("ice"), sku, PROFILE)
    assert rb.verdict == UNKNOWN and rb.checks == ()


def test_option_readback_without_a_temperature_group_is_unknown_not_a_pass():
    sheet = _sheet("ice")
    stripped = ObjNode(sheet.kind, sheet.label, sheet.cx, sheet.cy, sheet.attrs, sheet.state,
                       tuple(g for g in sheet.children if g.label != "温度"))
    rb = option_readback(stripped, ICE_ONLY, PROFILE)
    assert rb.verdict == UNKNOWN
    assert rb.checks[0].got is None


def test_mixed_temperature_groups_are_unreadable():
    sheet = _sheet("ice")
    hot_group = ObjNode("option_group", "冰度", 0, 0, state={"selected": ["温热"]},
                        children=(ObjNode("option", "温热", 0, 0, state={"selected": True}),))
    mixed = ObjNode(sheet.kind, sheet.label, sheet.cx, sheet.cy, sheet.attrs, sheet.state, (*sheet.children, hot_group))
    assert sheet_ice(mixed, PROFILE) is None


# ---------------------------------------------------------------------------
# row readback (before opening)
# ---------------------------------------------------------------------------


def _rows(name):
    return project_item_rows((FIX / f"meituan_menu_rows_{name}.xml").read_text(encoding="utf8"), PROFILE)


def test_row_readback_family_matches_but_ice_is_not_stated_by_the_name():
    row = next(r for r in _rows("spec") if r.label == "拿铁")
    rb = row_readback(row, LATTE_COLD)
    assert rb.verdict == UNKNOWN  # the name says latte, not cold: open the sheet to find out


def test_row_readback_name_with_a_temperature_word_is_decided():
    row = next(r for r in _rows("spec") if r.label == "全冰经典拿铁")
    assert row_readback(row, LATTE_COLD).verdict == MATCH
    assert row_readback(row, AMERICANO_COLD).verdict == MISMATCH


def test_row_readback_combo_never_matches_even_when_its_name_looks_right():
    row = next(r for r in _rows("set") if r.label == "美式芝士牛堡套餐")
    assert row.attrs["drink_family"] == "美式"  # the name heuristic is fooled (oas.md F7)
    rb = row_readback(row, SkuBind("s", {"drink_family": "美式"}, "nl_explicit", "hard"))
    assert (rb.verdict, rb.excluded) == (MISMATCH, "combo")


# ---------------------------------------------------------------------------
# line readback (completion evidence)
# ---------------------------------------------------------------------------


def test_line_readback_counts_units_of_matching_lines():
    rb = line_readback([_line("冰美式", True, qty=2), _line("热美式", False)], AMERICANO_COLD, PROFILE)
    assert rb.units == 2
    assert [r.name for r in rb.matched] == ["冰美式"]


def test_line_readback_hot_line_is_a_near_miss_on_ice():
    rb = line_readback([_line("热美式", False)], AMERICANO_COLD, PROFILE)
    assert rb.units == 0
    assert [(m.key, m.want, m.got, m.line.name) for m in rb.near] == [("ice", True, False, "热美式")]


def test_line_readback_other_drink_is_not_a_near_miss_when_two_keys_differ():
    rb = line_readback([_line("热拿铁", False, family="拿铁")], AMERICANO_COLD, PROFILE)
    assert rb.near == () and rb.units == 0


def test_line_readback_unreadable_line_is_neither_counted_nor_a_conflict():
    rb = line_readback([_line("美式", None)], AMERICANO_COLD, PROFILE)
    assert (rb.units, rb.near) == (0, ())
    assert [r.name for r in rb.unreadable] == ["美式"]


def test_line_readback_skips_combo_lines():
    rb = line_readback([_line("美式芝士牛堡套餐", True)], AMERICANO_COLD, PROFILE)
    assert rb.units == 0 and [r.name for r in rb.excluded] == ["美式芝士牛堡套餐"]


def test_line_readback_skips_lines_with_no_unit_or_no_name():
    rb = line_readback([_line("冰美式", True, qty=0), _line("", True)], AMERICANO_COLD, PROFILE)
    assert rb.units == 0 and rb.matched == ()


def test_line_identity_ignores_whitespace_in_the_name():
    rb = line_readback([_line("冰 美式", True)], AMERICANO_COLD, PROFILE)
    assert rb.matched[0].key == ("冰美式", "大杯、少甜")


# ---------------------------------------------------------------------------
# corpus
# ---------------------------------------------------------------------------


def _corpus(surface=None, *, min_frames=50):
    if not BASELINE.exists():
        pytest.skip("replay baseline not present")
    steps = [s for s in json.loads(BASELINE.read_text(encoding="utf8"))["steps"]
             if surface is None or s["surface"] == surface]
    frames = [ROOT / "runs" / s["step"] for s in steps if (ROOT / "runs" / s["step"]).exists()]
    if len(frames) < min_frames:
        pytest.skip("runs/ corpus not on this machine")
    return frames


def test_corpus_sheet_ice_is_readable_on_nearly_every_sheet():
    frames = _corpus("spec_sheet")
    read = [sheet_ice(project_spec_sheet(f.read_text(encoding="utf8"), PROFILE), PROFILE) for f in frames]
    # Measured 2026-12-10 on the 316-frame corpus: 300 frames have a temperature group.
    assert sum(r is not None for r in read) / len(read) >= 0.9


def test_corpus_line_readback_agrees_with_the_ledger_unit_count():
    """Same cart evidence, same class: readback units equal Ledger's count unless a combo line is present."""
    frames = _corpus("cart_panel", min_frames=20)
    classes = [AMERICANO_COLD, LATTE_COLD, ICE_ONLY,
               SkuBind("t", {"drink_family": "茶", "ice": True}, "nl_explicit", "hard"),
               SkuBind("h", {"ice": False}, "nl_explicit", "hard")]
    checked = with_combo = 0
    for f in frames:
        obs = project_xml(f.read_text(encoding="utf8"), PROFILE, density=DENSITY)
        if not (obs.cart_panel and obs.cart_consistent is True):
            continue
        for sku in classes:
            ledger_units = sum(int(l.get("qty") or 0) for l in obs.cart_lines if sku.matches(l.get("attrs") or {}))
            rb = line_readback(obs.cart_lines, sku, PROFILE)
            if rb.excluded:
                with_combo += 1
                assert rb.units <= ledger_units, f
            else:
                assert rb.units == ledger_units, (f, sku.slot)
            checked += 1
    assert checked >= 50


def test_corpus_cart_line_ice_agrees_with_the_temperature_words_of_its_spec():
    """The cart line's name-derived ice must not contradict the spec line it was ordered with."""
    frames = _corpus("cart_panel", min_frames=20)
    seen = disagree = 0
    for f in frames:
        obs = project_xml(f.read_text(encoding="utf8"), PROFILE, density=DENSITY)
        for line in obs.cart_lines:
            attr = (line.get("attrs") or {}).get("ice")
            if attr is None or is_combo(line["name"], line.get("spec"), PROFILE):
                continue
            temps = {t for tok in (line.get("spec") or "").replace("(", "、").split("、")
                     if (t := temperature_of(tok, PROFILE)) is not None}
            if len(temps) != 1:
                continue
            seen += 1
            disagree += attr is not next(iter(temps))
    assert seen >= 10
    assert disagree == 0, f"{disagree} of {seen} cart lines: ice attribute contradicts the spec line"
