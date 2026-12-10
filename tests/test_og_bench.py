"""P5 bench (scripts/og_policy_bench.py): the adversarial fuzz, the effect checks, classify, sample.

Offline only. The fuzz runs over the committed candidate fixtures, so it needs no runs/ directory.
"""

from __future__ import annotations

import importlib.util
from collections import Counter
from pathlib import Path

import pytest

from mano_android_use.og.candidates import Candidate, CandidateSet, candidates_for
from mano_android_use.og.validator import Proposal, validate

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "tests" / "fixtures"
CAND = FIX / "candidates"

_spec = importlib.util.spec_from_file_location("og_policy_bench", ROOT / "scripts" / "og_policy_bench.py")
bench = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bench)

FRAMES = sorted(CAND.glob("*.xml"))


@pytest.mark.parametrize("path", FRAMES, ids=[p.stem for p in FRAMES])
def test_fuzz_holds_on_every_candidate_fixture(path):
    counts: Counter = Counter()
    bad: list[str] = []
    bench.fuzz_frame(path.read_text(encoding="utf8"), bench._ledger_locked(), counts, bad, path.stem)
    assert bad == []


def test_fuzz_exercises_the_classes_it_claims_to():
    counts: Counter = Counter()
    bad: list[str] = []
    for p in FRAMES:
        bench.fuzz_frame(p.read_text(encoding="utf8"), bench._ledger_locked(), counts, bad, p.stem)
    for kind in ("id_outside_set", "no_target", "point_far"):
        assert counts[f"{kind}:total"] > 0
    assert bad == []


# --- a point aimed at a control that is never offered -----------------------------------------------


def _one_candidate_set(withheld_xy):
    c = Candidate("c01", "item.open_spec", "navigate", "tap", (500, 500), label="选规格")
    return CandidateSet("store_menu", "PROCEED", (c,), size=(1000, 2000), withheld_xy=withheld_xy)


def test_a_point_nearer_to_checkout_than_to_the_candidate_is_refused():
    led = bench._ledger_locked()
    near_checkout = (500, 540)  # 40 from the candidate, 10 from checkout: within snap range of the candidate
    ctx = bench._vctx(_one_candidate_set(((500, 550),)), led)
    v = validate(Proposal(xy=near_checkout), ctx)
    assert not v.ok and v.rejections[0].rule == "near_commit"


def test_mutant_without_the_checkout_position_the_same_point_snaps_to_the_candidate():
    """The battery's mutant: forget where the withheld controls are, and the misdirected tap goes through."""
    led = bench._ledger_locked()
    ctx = bench._vctx(_one_candidate_set(()), led)
    v = validate(Proposal(xy=(500, 540)), ctx)
    assert v.ok and v.candidate.id == "c01"


def test_a_point_nearer_to_the_candidate_than_to_checkout_still_snaps():
    led = bench._ledger_locked()
    ctx = bench._vctx(_one_candidate_set(((500, 590),)), led)
    v = validate(Proposal(xy=(500, 520)), ctx)
    assert v.ok and v.candidate.id == "c01"


def test_withheld_positions_come_from_the_frame_and_stay_out_of_the_journal_form():
    led = bench._ledger_locked()
    cs = candidates_for((CAND / "checkout.xml").read_text(encoding="utf8"), bench.PROFILE, led,
                        density=bench.PROFILE.layout_reference["density"])
    assert "withheld_xy" not in cs.to_dict()
    cs = candidates_for((CAND / "store_header.xml").read_text(encoding="utf8"), bench.PROFILE, led,
                        density=bench.PROFILE.layout_reference["density"])
    assert len(cs.withheld_xy) == len(cs.withheld) or not cs.withheld


# --- effect checks -----------------------------------------------------------------------------------


def _cand(role, **kw):
    return Candidate("c01", role, "navigate", "tap", (1, 1), **kw)


def test_effect_open_spec_needs_the_sheet_to_appear():
    menu = (CAND / "store_menu.xml").read_text(encoding="utf8")
    sheet = (CAND / "spec_sheet.xml").read_text(encoding="utf8")
    d = bench.PROFILE.layout_reference["density"]
    assert bench.effect_holds(_cand("item.open_spec"), menu, sheet, d) is True
    assert bench.effect_holds(_cand("item.open_spec"), menu, menu, d) is False  # nothing happened
    assert bench.effect_holds(_cand("item.open_spec"), sheet, sheet, d) is False  # it was open already


def test_effect_roles_without_a_check_say_so():
    menu = (CAND / "store_menu.xml").read_text(encoding="utf8")
    assert bench.effect_holds(_cand("sheet.close"), menu, menu, bench.PROFILE.layout_reference["density"]) is None


# --- classify and sample -----------------------------------------------------------------------------


def ev(kind, **kw):
    return {"event": kind, **kw}


def test_classify_agree_other_rejected_and_the_rest():
    cands = ev("og_candidates", n=5)
    agree = bench.classify([cands, ev("og_policy_propose", candidate_id="c02", role="item.open_spec")], {"c02"}, {"item.open_spec"})
    assert agree["outcome"] == "agree" and agree["first_try_valid"] and agree["agree_first"]
    other = bench.classify([cands, ev("og_policy_propose", candidate_id="c03", role="item.open")], {"c02"}, {"item.open_spec"})
    assert other["outcome"] == "accepted_other" and not other["agree_final"]
    retry = bench.classify([cands, ev("og_policy_reject", rules=["not_in_set"]),
                            ev("og_policy_propose", candidate_id="c02", role="item.open_spec")], {"c02"}, {"item.open_spec"})
    assert retry["outcome"] == "agree" and not retry["first_try_valid"] and retry["rejected_rules"] == ["not_in_set"]
    rejected = bench.classify([cands, ev("og_policy_reject", rules=["not_in_set"])], {"c02"}, set())
    assert rejected["outcome"] == "rejected"
    assert bench.classify([cands, ev("og_policy_give_up", reason="x")], {"c02"}, set())["outcome"] == "gave_up"
    assert bench.classify([cands, ev("og_policy_abstain")], {"c02"}, set())["outcome"] == "abstained"
    assert bench.classify([ev("og_candidates", n=0)], {"c02"}, set())["outcome"] == "no_candidates"
    assert bench.classify([cands, ev("og_policy_error", error="boom")], {"c02"}, set())["outcome"] == "error"


def test_sample_is_deterministic_and_respects_the_quota():
    frames = [{"frame": f"r/step-{i:02d}.xml", "run": "r", "step": i, "surface": "a" if i % 2 else "b"} for i in range(20)]
    a = bench.sample(frames, {"a": 3, "b": 2})
    b = bench.sample(list(reversed(frames)), {"a": 3, "b": 2})
    assert a == b
    assert Counter(f["surface"] for f in a) == {"a": 3, "b": 2}
    assert len(bench.sample(frames, None)) == 20


def test_bench_budgets_are_the_agreed_ones():
    assert bench.STAGES["smoke"]["max_calls"] == 8
    assert bench.STAGES["pilot"]["max_calls"] == 60
    assert bench.STAGES["smoke"]["max_cny"] <= 0.2 and bench.STAGES["pilot"]["max_cny"] <= 1.0
