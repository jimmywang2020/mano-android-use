"""profile.v0 loader: validation, freezing, and id resolution.

Fixtures use a neutral "demo" app so the tests stay free of real App literals.
"""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path

import pytest

from mano_android_use.og.profile import (
    SCHEMA,
    ProfileError,
    build,
    load_profile,
    load_profile_by_id,
    validate,
)


def demo_raw() -> dict:
    return {
        "schema": SCHEMA,
        "id": "demo",
        "package": "com.example.demo",
        "category": "commerce",
        "payment_capability": "transactional",
        "layout": {
            "unit": "dp",
            "reference": {"width": 1080, "height": 2412, "density": 480},
            "dp": {"row_name_window": 86.5, "row_dedupe": 13.5},
        },
        "patterns": {"badge": r"items: (\d+)"},
        "roles": {"retry": ["reload"], "back": ["back"]},
        "text_rules": {"stopwords": ["promo"]},
        "attribute_vocab": {"family": ["alpha", "beta"]},
        "tokens": {"checkout": ["pay now"]},
        "affordances": {
            "pay now": {"class": "side_effect.commit", "carries_payment": True},
            "add": {"class": "side_effect.commit"},
        },
    }


def test_valid_profile_loads_and_exposes_fields():
    p = build(demo_raw(), source="demo.json")
    assert p.id == "demo"
    assert p.package == "com.example.demo"
    assert p.payment_capability == "transactional"
    assert p.layout_unit == "dp"
    assert p.layout_reference["density"] == 480
    assert p.layout_dp["row_name_window"] == 86.5
    assert p.layout_px_at(480)["row_name_window"] == 259.5  # 86.5 dp * 480 / 160
    assert p.roles["retry"] == ("reload",)
    assert isinstance(p.patterns["badge"], re.Pattern)
    assert p.affordances["pay now"]["carries_payment"] is True


def test_profile_is_frozen():
    p = build(demo_raw())
    with pytest.raises(TypeError):
        p.roles["retry"] = ("x",)  # type: ignore[index]
    with pytest.raises(AttributeError):
        p.id = "other"  # type: ignore[misc]


def test_minimal_profile_with_optional_sections_omitted():
    raw = {
        "schema": SCHEMA,
        "id": "tiny",
        "package": "com.example.tiny",
        "category": "other",
        "payment_capability": "none",
        "layout": {"reference": {"width": 720, "height": 1600, "density": 320}},
    }
    p = build(raw)
    assert p.roles == {} and p.patterns == {} and p.affordances == {}


def _expect_problem(raw: dict, needle: str) -> None:
    problems = validate(raw)
    assert any(needle in x for x in problems), f"expected {needle!r} in {problems}"


def test_wrong_schema_rejected():
    raw = demo_raw()
    raw["schema"] = "profile.v9"
    _expect_problem(raw, "schema must be")


def test_unknown_top_level_key_rejected():
    raw = demo_raw()
    raw["pakage"] = "typo"  # a misspelled key must not be silently ignored
    _expect_problem(raw, "unknown top-level keys")


def test_missing_required_key_rejected():
    raw = demo_raw()
    del raw["package"]
    _expect_problem(raw, "missing required key: package")


@pytest.mark.parametrize("bad_id", ["Demo", "1demo", "a", "demo-app", "../etc"])
def test_bad_id_rejected(bad_id):
    raw = demo_raw()
    raw["id"] = bad_id
    _expect_problem(raw, "id must match")


@pytest.mark.parametrize("bad_pkg", ["demo", "com..demo", "Com.Example", "com.example.demo app"])
def test_bad_package_rejected(bad_pkg):
    raw = demo_raw()
    raw["package"] = bad_pkg
    _expect_problem(raw, "package must be a dotted identifier")


def test_bad_enums_rejected():
    raw = demo_raw()
    raw["category"] = "gaming"
    raw["payment_capability"] = "crypto"
    problems = validate(raw)
    assert any("category must be one of" in x for x in problems)
    assert any("payment_capability must be one of" in x for x in problems)


def test_layout_unit_must_be_dp():
    raw = demo_raw()
    raw["layout"]["unit"] = "px"
    _expect_problem(raw, "layout.unit must be 'dp'")


def test_layout_requires_reference_device():
    raw = demo_raw()
    del raw["layout"]["reference"]
    _expect_problem(raw, "layout.reference must be an object")


def test_layout_reference_must_be_positive_ints():
    raw = demo_raw()
    raw["layout"]["reference"]["density"] = 0
    raw["layout"]["dp"]["row_dedupe"] = "40"
    problems = validate(raw)
    assert any("layout.reference.density must be a positive integer" in x for x in problems)
    assert any("layout.dp.row_dedupe must be a positive number" in x for x in problems)


def test_bool_is_not_an_int():
    raw = demo_raw()
    raw["layout"]["dp"]["row_dedupe"] = True
    _expect_problem(raw, "layout.dp.row_dedupe must be a positive number")


def test_bad_regex_rejected():
    raw = demo_raw()
    raw["patterns"]["broken"] = "(unclosed"
    _expect_problem(raw, "patterns.broken does not compile")


def test_list_sections_must_be_nonempty_string_lists():
    raw = demo_raw()
    raw["roles"]["retry"] = []
    raw["tokens"]["checkout"] = ["ok", ""]
    problems = validate(raw)
    assert any("roles.retry must be a non-empty list" in x for x in problems)
    assert any("tokens.checkout contains a non-string or empty item" in x for x in problems)


def test_affordance_class_must_be_known():
    raw = demo_raw()
    raw["affordances"]["go"] = {"class": "side_effect.launch"}
    _expect_problem(raw, "affordances['go'].class must be one of")


def test_carries_payment_only_with_commit():
    raw = demo_raw()
    raw["affordances"]["pay now"] = {"class": "side_effect.pay", "carries_payment": True}
    _expect_problem(raw, "carries_payment is only valid with side_effect.commit")


def test_carries_payment_conflicts_with_capability_none():
    raw = demo_raw()
    raw["payment_capability"] = "none"
    _expect_problem(raw, "conflicts with payment_capability 'none'")


def test_all_problems_are_collected_not_just_the_first():
    raw = demo_raw()
    raw["schema"] = "x"
    raw["id"] = "BAD"
    raw["category"] = "gaming"
    with pytest.raises(ProfileError) as exc:
        build(raw)
    assert len(exc.value.problems) >= 3


def test_non_object_top_level_rejected():
    assert validate([1, 2]) == ["top level must be a JSON object"]


def test_load_profile_reports_invalid_json(tmp_path: Path):
    f = tmp_path / "demo.json"
    f.write_text("{not json", encoding="utf-8")
    with pytest.raises(ProfileError) as exc:
        load_profile(f)
    assert "not valid JSON" in exc.value.problems[0]


def test_load_profile_by_id_resolves_file(tmp_path: Path):
    (tmp_path / "demo.json").write_text(json.dumps(demo_raw()), encoding="utf-8")
    p = load_profile_by_id("demo", tmp_path)
    assert p.id == "demo"
    assert p.source.endswith("demo.json")


def test_load_profile_by_id_rejects_path_traversal(tmp_path: Path):
    with pytest.raises(ProfileError) as exc:
        load_profile_by_id("../demo", tmp_path)
    assert "app id must match" in exc.value.problems[0]


def test_load_profile_by_id_missing_file(tmp_path: Path):
    with pytest.raises(ProfileError) as exc:
        load_profile_by_id("demo", tmp_path)
    assert "no profile file" in exc.value.problems[0]


def test_file_id_must_match_requested_id(tmp_path: Path):
    raw = copy.deepcopy(demo_raw())
    raw["id"] = "other"
    (tmp_path / "demo.json").write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(ProfileError) as exc:
        load_profile_by_id("demo", tmp_path)
    assert "does not match requested" in exc.value.problems[0]


# ---------------------------------------------------------------------------
# controls
# ---------------------------------------------------------------------------


def _with_controls(controls: dict) -> dict:
    raw = demo_raw()
    raw["controls"] = controls
    return raw


def test_controls_valid_and_frozen():
    p = build(_with_controls({
        "search.press": {"labels": ["go"], "zone": "top", "scope": ["page"], "effect": "nav"},
        "cart.open": {"pattern": "badge", "scope": ["page"], "effect": "nav"},
    }))
    assert p.controls["search.press"]["labels"] == ("go",)
    assert p.controls["cart.open"]["pattern"] == "badge"
    with pytest.raises(TypeError):
        p.controls["x"] = {}  # type: ignore[index]


def test_profile_without_controls_has_none():
    assert build(demo_raw()).controls == {}


@pytest.mark.parametrize("spec,needle", [
    ({"scope": ["page"], "effect": "nav"}, "exactly one of labels, pattern"),
    ({"labels": ["a"], "pattern": "badge", "scope": ["page"], "effect": "nav"}, "exactly one of labels, pattern"),
    ({"pattern": "missing", "scope": ["page"], "effect": "nav"}, "must name an entry of patterns"),
    ({"labels": ["a"], "scope": ["page"], "effect": "pay"}, "effect must be one of"),
    ({"labels": ["a"], "scope": ["modal"], "effect": "nav"}, "scope must be a non-empty list"),
    ({"labels": ["a"], "scope": [], "effect": "nav"}, "scope must be a non-empty list"),
    ({"labels": ["a"], "zone": "left", "scope": ["page"], "effect": "nav"}, "zone must be one of"),
    ({"labels": ["a"], "scope": ["page"], "effect": "nav", "extra": 1}, "unknown keys"),
])
def test_controls_invalid_specs_are_rejected(spec, needle):
    problems = validate(_with_controls({"role.x": spec}))
    assert any(needle in p for p in problems), problems
