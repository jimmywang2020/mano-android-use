"""TaskSpec v0 compiler (taskspec 5, 6, 7, 10.2): taskspec.v0 dict -> Ledger + Limits."""

from __future__ import annotations

import copy
import importlib.util
import json
import re
from pathlib import Path

import pytest

from mano_android_use.og import TaskSpecError, compile_taskspec
from mano_android_use.og.cycle import Limits, run_cycle
from mano_android_use.og.profile import load_profile_by_id

import test_og_cycle as T  # helpers: _cart_panel, _row, FakeDevice

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs" / "og" / "taskspec.md"
PROFILE = load_profile_by_id("meituan", ROOT / "profiles")

_spec = importlib.util.spec_from_file_location("project_replay", ROOT / "scripts" / "project_replay.py")
pr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pr)


def _doc_examples() -> list[dict]:
    """The full taskspec.v0 examples in docs/og/taskspec.md, in document order (A, B, C, D)."""
    out: list[dict] = []
    for block in re.findall(r"```json\n(.*?)```", DOC.read_text(encoding="utf-8"), flags=re.S):
        try:
            obj = json.loads(block)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict) and obj.get("schema") == "taskspec.v0":
            out.append(obj)
    return out


def _a() -> dict:
    return copy.deepcopy(_doc_examples()[0])


def _codes(spec: dict) -> tuple[str, list[str]]:
    with pytest.raises(TaskSpecError) as exc:
        compile_taskspec(spec, PROFILE)
    return exc.value.code, exc.value.problems


def test_doc_examples_are_four_taskspecs():
    assert len(_doc_examples()) == 4


def test_doc_example_a_compiles_to_the_replay_dual_drink_ledger():
    spec = _a()
    out = compile_taskspec(spec, PROFILE)
    assert out.ledger.to_dict() == pr.dual_drink_ledger().to_dict()
    assert out.intent == spec["intent"]
    assert out.archetype == "collection"
    assert out.levels_allowed == ("L0",)
    assert out.limits == Limits()
    assert out.package == PROFILE.package


@pytest.mark.parametrize(
    "index, needle",
    [(1, "query"), (2, "L1"), (3, "browse")],
)
def test_doc_examples_b_c_d_are_unsupported_in_v0(index, needle):
    # B, C, D target other apps, and there is no such profile in v0, so they would be
    # "invalid" on app.id. Point app at the test profile to isolate the archetype and level rules.
    spec = _doc_examples()[index]
    spec["app"] = {"id": PROFILE.id, "package": PROFILE.package}
    code, problems = _codes(spec)
    assert code == "unsupported"
    assert any(needle in p for p in problems), problems


def test_doc_example_b_for_an_app_without_profile_is_invalid():
    code, problems = _codes(_doc_examples()[1])
    assert code == "invalid"
    assert any("does not match the profile" in p for p in problems)


def test_host_inferred_soft_attr_makes_the_slot_soft():
    spec = _a()
    spec["provenance"]["predicates.p_sku1.attrs.ice"] = {"source": "host_inferred", "strength": "soft"}
    out = compile_taskspec(spec, PROFILE)
    sku = out.ledger.bind.sku("sku1")
    assert (sku.source, sku.strength) == ("host_inferred", "soft")
    assert sku.class_pred == {"drink_family": "美式", "ice": True}


def test_host_inferred_cannot_be_hard():
    spec = _a()
    spec["provenance"]["predicates.p_sku1.attrs.ice"] = {"source": "host_inferred", "strength": "hard"}
    code, problems = _codes(spec)
    assert code == "invalid"
    assert any("host_inferred" in p for p in problems)


def test_missing_provenance_for_an_attr_is_invalid():
    spec = _a()
    del spec["provenance"]["predicates.p_sku2.attrs.ice"]
    code, problems = _codes(spec)
    assert code == "invalid"
    assert any("p_sku2.attrs.ice" in p for p in problems)


def test_provenance_for_no_field_is_invalid():
    spec = _a()
    spec["provenance"]["predicates.p_ghost.attrs.ice"] = {"source": "nl_explicit", "strength": "hard"}
    code, problems = _codes(spec)
    assert code == "invalid"
    assert any("matches no field" in p for p in problems)


def test_brand_scope_must_be_hard():
    spec = _a()
    spec["scope"]["hard"] = False
    code, problems = _codes(spec)
    assert code == "invalid"
    assert any("hard" in p for p in problems)


def test_two_single_unit_slots_with_same_attrs_are_rejected():
    spec = _a()
    spec["predicates"][1]["attrs"] = copy.deepcopy(spec["predicates"][0]["attrs"])
    spec["provenance"]["predicates.p_sku2.attrs.drink_family"] = spec["provenance"]["predicates.p_sku1.attrs.drink_family"]
    code, problems = _codes(spec)
    assert code == "invalid"
    assert any("same attrs" in p and "count N" in p for p in problems)


def test_two_single_unit_slots_need_distinct_witnesses():
    spec = _a()
    spec["predicates"] = [p for p in spec["predicates"] if p["kind"] != "distinct_witnesses"]
    code, problems = _codes(spec)
    assert code == "invalid"
    assert any("need a distinct_witnesses" in p for p in problems)


def _two_cups_spec(n: int = 2) -> dict:
    """One item with count N (same SKU twice): the 10.2 rule, not two slots."""
    spec = _a()
    spec["predicates"] = [
        {"id": "p_cups", "kind": "item_exists", "slot": "cups", "attrs": {"drink_family": "美式", "ice": True}, "count": n},
    ]
    spec["provenance"] = {
        "scope.value": {"source": "nl_explicit", "strength": "hard"},
        "predicates.p_cups.attrs.drink_family": {"source": "nl_explicit", "strength": "hard"},
        "predicates.p_cups.attrs.ice": {"source": "nl_explicit", "strength": "hard"},
        "authorization.levels_allowed": {"source": "user_confirmed", "strength": "hard"},
    }
    return spec


def test_same_sku_count_two_compiles_to_one_class_count():
    out = compile_taskspec(_two_cups_spec(2), PROFILE)
    kinds = {p.id: (p.kind, p.n) for p in out.ledger.target.predicates}
    assert kinds == {"p_store": ("brand_match", None), "p_cups": ("class_count", 2)}
    assert out.ledger.witnesses == {}  # class_count never binds a witness


def test_count_two_is_done_on_one_row_of_two_cups_and_not_on_one_cup():
    led = compile_taskspec(_two_cups_spec(2), PROFILE).ledger

    def facts(qty: int) -> dict:
        line = {"name": "全冰美式", "qty": qty, "cy": 0, "attrs": {"drink_family": "美式", "ice": True}}
        return {"store_brand": "瑞幸咖啡", "verified": True, "cart_lines": [line]}

    assert led.evaluate(facts(2)).done is True
    assert led.evaluate(facts(1)).done is False


def test_count_with_distinct_predicate_is_invalid():
    spec = _two_cups_spec(2)
    spec["predicates"].append(
        {"id": "p_sku2", "kind": "item_exists", "slot": "sku2", "attrs": {"drink_family": "拿铁", "ice": True}}
    )
    spec["predicates"].append({"id": "p_distinct", "kind": "distinct_witnesses", "refs": ["p_cups", "p_sku2"]})
    spec["provenance"]["predicates.p_sku2.attrs.drink_family"] = {"source": "nl_explicit", "strength": "hard"}
    spec["provenance"]["predicates.p_sku2.attrs.ice"] = {"source": "nl_explicit", "strength": "hard"}
    code, problems = _codes(spec)
    assert code == "invalid"
    assert any("distinct_witnesses refs must be exactly" in p for p in problems)


def test_limits_above_default_ask_the_user():
    spec = _a()
    spec["limits"] = {"max_steps": 12, "max_wall_s": 90}
    code, problems = _codes(spec)
    assert code == "ask_user"
    assert any("max_steps" in p for p in problems)
    spec["limits"] = {"max_steps": 10, "max_wall_s": 120}
    code, problems = _codes(spec)
    assert code == "ask_user"
    assert any("max_wall_s" in p for p in problems)


def test_limits_below_default_are_accepted():
    spec = _a()
    spec["limits"] = {"max_steps": 5, "max_wall_s": 30}
    assert compile_taskspec(spec, PROFILE).limits == Limits(max_steps=5, max_wall_s=30.0)


def test_levels_above_l0_are_unsupported_and_unknown_levels_invalid():
    spec = _a()
    spec["authorization"]["levels_allowed"] = ["L0", "L1"]
    code, problems = _codes(spec)
    assert code == "unsupported"
    assert any("approval channel" in p for p in problems)
    spec["authorization"]["levels_allowed"] = ["L9"]
    code, _ = _codes(spec)
    assert code == "invalid"


def test_app_package_must_match_profile():
    spec = _a()
    spec["app"]["package"] = "com.example.other"
    code, problems = _codes(spec)
    assert code == "invalid"
    assert any("app.package" in p for p in problems)


def test_unknown_top_level_key_is_invalid():
    spec = _a()
    spec["extra"] = 1
    code, problems = _codes(spec)
    assert code == "invalid"
    assert any("unknown keys" in p for p in problems)


def test_wrong_schema_and_empty_intent_are_invalid():
    spec = _a()
    spec["schema"] = "taskspec.v1"
    spec["intent"] = "  "
    code, problems = _codes(spec)
    assert code == "invalid"
    assert len(problems) >= 2


def test_attr_values_must_be_in_profile_vocabulary():
    spec = _a()
    spec["predicates"][0]["attrs"]["drink_family"] = "咖啡猫"
    code, problems = _codes(spec)
    assert code == "invalid"
    assert any("profile vocabulary" in p for p in problems)


def test_attr_without_profile_vocabulary_is_invalid():
    spec = _a()
    spec["predicates"][0]["attrs"]["variant"] = "小黄油"
    code, problems = _codes(spec)
    assert code == "invalid"
    assert any("no vocabulary" in p for p in problems)


def test_ice_must_be_boolean():
    spec = _a()
    spec["predicates"][0]["attrs"]["ice"] = "yes"
    code, _ = _codes(spec)
    assert code == "invalid"


def test_collection_requires_verify_true_and_verify_view():
    spec = _a()
    spec["stop"]["require_verify"] = False
    code, problems = _codes(spec)
    assert code == "invalid"
    assert any("require_verify" in p for p in problems)
    spec = _a()
    spec["verify"]["evidence"] = "fact_visible"
    code, problems = _codes(spec)
    assert code == "invalid"
    assert any("verify_view" in p for p in problems)


def test_forbid_must_name_a_side_effect_class():
    spec = _a()
    spec["forbid"] = ["cart.add"]
    code, _ = _codes(spec)
    assert code == "invalid"
    spec["forbid"] = ["side_effect.pay"]
    assert compile_taskspec(spec, PROFILE).forbid == ("side_effect.pay",)


def test_reserved_brand_predicate_id_is_invalid():
    spec = _a()
    spec["predicates"][0]["id"] = "p_store"
    spec["predicates"][2]["refs"] = ["p_store", "p_sku2"]
    code, problems = _codes(spec)
    assert code == "invalid"
    assert any("reserved" in p for p in problems)


def test_fact_observed_predicate_is_unsupported_in_collection():
    spec = _a()
    spec["predicates"].append({"id": "p_fare", "kind": "fact_observed", "keys": ["fare.shared"]})
    code, problems = _codes(spec)
    assert code == "unsupported"
    assert any("fact_observed" in p for p in problems)


def test_forbid_states_is_unsupported_in_v0():
    spec = _a()
    spec["forbid_states"] = ["state.dest_input_pending"]
    code, _ = _codes(spec)
    assert code == "unsupported"


def test_non_object_spec_is_invalid():
    with pytest.raises(TaskSpecError) as exc:
        compile_taskspec(["not", "a", "spec"], PROFILE)
    assert exc.value.code == "invalid"


def test_compiled_ledger_drives_run_cycle_to_done():
    """End to end: the compiled Ledger + the cycle reach DONE on a verified cart panel."""
    spec = _two_cups_spec(2)
    out = compile_taskspec(spec, PROFILE)
    xml = T._cart_panel(*T._row("全冰美式", 900, 2, desc_line="默认·大杯"), badge=2)
    res = run_cycle(T.FakeDevice([xml]), out.ledger, profile=PROFILE, density=480, limits=out.limits)
    assert res.status == "DONE", res
