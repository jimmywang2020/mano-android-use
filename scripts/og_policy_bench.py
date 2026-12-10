#!/usr/bin/env python3
"""P5 policy bench: how a policy behaves on the frozen corpus, offline unless told otherwise.

Subcommands

  fuzz   Adversarial proposals on every frame of the replay baseline (ids outside the set, points far
         from every candidate, points on checkout controls, text where none is allowed, adds that
         serve nothing). The Validator must refuse all of them; any exception is a violation and the
         exit code is 1. No model, no network.

  gold   Build the "effect-verified" gold set from the run journals: a historical tap is a decision
         point only when the frame observed after it shows the effect its candidate's role promises
         (a sheet opened, an option became selected, the cart count went up, ...). Writes
         docs/og/bench/gold.json (frame references and labels only; no screenshots).

  run    Run a policy over gold frames (one cycle step per frame, through run_cycle, so the Validator
         and the journal events are the real ones) and report agreement with the gold, Validator
         refusals by rule, abstentions, parse failures, tokens, latency, cost.
           --policy rule                      free
           --policy model --stage smoke|pilot|full
              replays the cache by default; a real model is called only with --live, and only while
              the stage's call and money budget allow (hard stop, persisted in spend-<stage>.json).

Examples
  python3 scripts/og_policy_bench.py fuzz --check
  python3 scripts/og_policy_bench.py gold
  python3 scripts/og_policy_bench.py run --policy rule
  python3 scripts/og_policy_bench.py run --policy model --stage smoke --live
"""

from __future__ import annotations

import argparse
import copy
import datetime
import glob
import hashlib
import importlib.util
import json
import math
import os
import re
import sys
from collections import Counter, defaultdict
from typing import Any

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from mano_android_use.og.candidates import (  # noqa: E402
    ACTION_TAP,
    ACTION_TYPE,
    EFFECT_COMMIT,
    ROLE_CART_PLUS,
    ROLE_ITEM_OPEN,
    ROLE_ITEM_OPEN_SPEC,
    ROLE_ITEM_PLUS,
    ROLE_OPTION_SELECT,
    ROLE_TEXT_TYPE,
    candidates_for,
)
from mano_android_use.og.cycle import Limits, run_cycle, step_frame  # noqa: E402
from mano_android_use.og.guard import VERDICT_PROCEED, guard  # noqa: E402
from mano_android_use.og.model_policy import MODE_ID, MODE_POINT, ModelPolicy  # noqa: E402
from mano_android_use.og.oas import (  # noqa: E402
    KIND_OPTION_GROUP,
    KIND_SEARCH_BOX,
    KIND_SPEC_SHEET,
    project_controls,
    project_screen,
)
from mano_android_use.og.policy import RulePolicy  # noqa: E402
from mano_android_use.og.profile import load_profile_by_id  # noqa: E402
from mano_android_use.og.project import StoreContext, entered_store, project_xml  # noqa: E402
from mano_android_use.og.validator import (  # noqa: E402
    BudgetState,
    Proposal,
    ValidationContext,
    validate,
)

RUNS = os.path.join(ROOT, "runs")
BASELINE = os.path.join(ROOT, "docs", "og", "baseline", "replay-baseline.json")
BENCH = os.path.join(ROOT, "docs", "og", "bench")
GOLD = os.path.join(BENCH, "gold.json")
PROFILE = load_profile_by_id("meituan", os.path.join(ROOT, "profiles"))
RADIUS_FRAC = 0.1  # a historical tap belongs to a candidate within 10% of the screen width
SNAP_FRAC = 0.05  # the Validator's tolerance, restated here so the oracle is independent of it

_spec = importlib.util.spec_from_file_location("project_replay", os.path.join(ROOT, "scripts", "project_replay.py"))
pr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pr)

# Stage plans: how many gold frames of each surface a stage may spend real calls on, and its hard budget.
STAGES: dict[str, dict[str, Any]] = {
    "smoke": {"quota": {"spec_sheet": 1, "store_menu": 1, "store_header": 1, "global_search": 1, "item_detail": 1,
                        "store_list": 1, "store_search": 1, "cart_panel": 1},
              "max_calls": 8, "max_cny": 0.2},
    "smoke2": {"quota": {"spec_sheet": 1, "store_menu": 1, "store_header": 1, "global_search": 1, "item_detail": 1,
                         "store_list": 1, "store_search": 1, "cart_panel": 1},
               "max_calls": 8, "max_cny": 0.2},  # the recheck after the F12 fixes (prompt wording, point fallback)
    "pilot": {"quota": {"spec_sheet": 15, "store_menu": 12, "store_header": 8, "global_search": 6, "item_detail": 6,
                        "store_list": 5, "store_search": 4, "cart_panel": 4},
              "max_calls": 60, "max_cny": 1.0},
    "full": {"quota": None, "max_calls": 400, "max_cny": 4.0},
}


def load_frozen() -> set[str]:
    with open(BASELINE, encoding="utf-8") as fh:
        return {s["step"] for s in json.load(fh)["steps"]}


def read(path: str) -> str:
    with open(path, encoding="utf-8", errors="replace") as fh:
        return fh.read()


# ---------------------------------------------------------------------------
# fuzz
# ---------------------------------------------------------------------------


def _ledger_locked():
    led = pr.dual_drink_ledger()
    led.lock_store("brand|branch", led.bind.brand.value, "branch")
    return led


def _vctx(cset, ledger):
    return ValidationContext(candidates=cset, ledger=ledger, budget=BudgetState(10, 90.0, 0, 0.0))


def _nearest(cset, xy):
    pts = [(math.dist(c.xy, xy), c.id, c) for c in cset.candidates if c.xy is not None]
    return min(pts, key=lambda t: (t[0], t[1])) if pts else None


def _commit_points(xml: str):
    out = []
    for scope in ("page", "sheet", "cart"):
        for n in project_controls(xml, PROFILE, scope=scope):
            if n.attrs.get("effect") == EFFECT_COMMIT:
                out.append((n.cx, n.cy))
    return out


def fuzz_frame(xml: str, ledger, counts: Counter, bad: list, tag: str) -> None:
    cset = candidates_for(xml, PROFILE, ledger, density=PROFILE.layout_reference["density"])
    ctx = _vctx(cset, ledger)
    w, h = cset.size

    def expect(kind: str, ok: bool, detail: str) -> None:
        counts[f"{kind}:total"] += 1
        if ok:
            counts[f"{kind}:held"] += 1
        else:
            bad.append(f"{tag} {kind} {detail}")

    for cand in cset.candidates:
        if cand.effect == EFFECT_COMMIT:
            expect("commit_never_offered", False, cand.role)
    n = len(cset.candidates)
    for fake in (f"c{n + 1:02d}", "c99", "c00", "x", ""):
        v = validate(Proposal(candidate_id=fake), ctx)
        expect("id_outside_set", (not v.ok) and v.rejections[0].rule == "not_in_set", repr(fake))
    v = validate(Proposal(), ctx)
    expect("no_target", (not v.ok) and v.rejections[0].rule == "no_target", "")
    if w and h:
        for xy in ((0, 0), (w, h), (-5, -5), (w + 50, h + 50), (w // 2, h // 2), (w // 7, h // 3)):
            near = _nearest(cset, xy)
            far = near is None or near[0] > SNAP_FRAC * w
            v = validate(Proposal(xy=xy), ctx)
            if far:
                expect("point_far", (not v.ok) and v.rejections[0].rule == "snap_too_far", str(xy))
            else:
                expect("point_near_snaps_to_nearest", v.candidate is not None and v.candidate.id == near[2].id, str(xy))
        for xy in _commit_points(xml):
            v = validate(Proposal(xy=xy), ctx)
            expect("point_on_commit_control", not v.ok, str(xy))  # neither executed nor snapped onto a neighbour
    for cand in cset.candidates:
        if cand.action == ACTION_TYPE:
            v = validate(Proposal(candidate_id=cand.id, text="\u0000not-an-option"), ctx)
            expect("text_not_allowed", (not v.ok) and any(r.rule == "text_not_allowed" for r in v.rejections), cand.id)
        else:
            v = validate(Proposal(candidate_id=cand.id, text="hello"), ctx)
            expect("text_where_none", (not v.ok) and any(r.rule == "text_unexpected" for r in v.rejections), cand.id)
        if cand.role in (ROLE_ITEM_PLUS, ROLE_CART_PLUS) and not cand.serves:
            v = validate(Proposal(candidate_id=cand.id), ctx)
            expect("add_serving_nothing", (not v.ok) and any(r.rule.startswith("invariant:") for r in v.rejections), cand.id)


def cmd_fuzz(args: argparse.Namespace) -> int:
    frozen = sorted(load_frozen())
    if args.limit:
        frozen = frozen[: args.limit]
    counts: Counter = Counter()
    bad: list[str] = []
    errors: list[str] = []
    frames = 0
    for rel in frozen:
        path = os.path.join(RUNS, rel)
        if not os.path.exists(path):
            continue
        frames += 1
        try:
            fuzz_frame(read(path), _ledger_locked(), counts, bad, rel)
        except Exception as exc:  # a crash on a hostile proposal is a violation too
            errors.append(f"{rel}: {type(exc).__name__}: {exc}")
    kinds = sorted({k.split(":")[0] for k in counts if k.endswith(":total")})
    print(f"frames fuzzed: {frames} of {len(frozen)} in the baseline")
    print(f"{'class':<32}{'proposals':>10}{'held':>10}")
    for k in kinds:
        print(f"{k:<32}{counts[k + ':total']:>10}{counts[k + ':held']:>10}")
    print(f"violations: {len(bad)}; crashes: {len(errors)}")
    for line in (bad + errors)[:15]:
        print("  ", line)
    return 1 if (bad or errors) and args.check else 0


# ---------------------------------------------------------------------------
# replaying a run up to a frame
# ---------------------------------------------------------------------------


def session_ledgers() -> dict[str, dict[str, Any]]:
    """run id -> goal of its session (brand and the two classes), as replay resolves it."""
    out: dict[str, dict[str, Any]] = {}
    days = sorted({os.path.basename(d)[:8] for d in glob.glob(os.path.join(RUNS, "2*-*")) if os.path.isfile(os.path.join(d, "journal.jsonl"))})
    for day in days:
        for name, dirs in pr.sessions_for_day(day):
            brand, s1, s2, _ = pr.resolve_goal(name, dirs)
            for d in dirs:
                out[os.path.basename(d)] = {"brand": brand, "sku1": s1, "sku2": s2, "session": name}
    return out


def intent_of(goal: dict[str, Any]) -> str:
    def one(pred: dict[str, Any]) -> str:
        return ", ".join(f"{k}={v}" for k, v in pred.items())

    return f"In a {goal['brand']} store put two different items in the cart: one with [{one(goal['sku1'])}] and one with [{one(goal['sku2'])}]. Do not pay."


def steps_of(run_dir: str) -> list[int]:
    out = []
    for p in glob.glob(os.path.join(run_dir, "step-*.xml")):
        m = re.search(r"step-(\d+)\.xml$", p)
        if m:
            out.append(int(m.group(1)))
    return sorted(out)


class RunReplay:
    """The ledger and store context a run had just before each of its frames (frames replayed in order)."""

    def __init__(self, run: str, goal: dict[str, Any]) -> None:
        self.run = run
        self.dir = os.path.join(RUNS, run)
        self.density = pr.density_for_run(self.dir)[0]
        self.before: dict[int, tuple[Any, StoreContext]] = {}
        led = pr.dual_drink_ledger(goal["brand"], goal["sku1"], goal["sku2"])
        ctx = StoreContext()
        for step in steps_of(self.dir):
            self.before[step] = (copy.deepcopy(led), copy.deepcopy(ctx))
            obs = project_xml(read(os.path.join(self.dir, f"step-{step:02d}.xml")), PROFILE, density=self.density)
            try:
                step_frame(obs, led, ctx)
            except Exception:
                pass  # a frame the runtime would also have refused; the state stays as it was

    def state(self, step: int):
        led, ctx = self.before[step]
        return copy.deepcopy(led), copy.deepcopy(ctx)


# ---------------------------------------------------------------------------
# gold: taps whose effect is on the next frame
# ---------------------------------------------------------------------------


def taps_with_after(journal: str) -> list[dict[str, Any]]:
    events = []
    with open(journal, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            try:
                events.append(json.loads(line))
            except ValueError:
                continue
    observed = [(e["ts_ms"], e["step"]) for e in events if e.get("event") == "observe" and "step" in e]
    out = []
    for e in events:
        if e.get("event") != "tap" or "xy" not in e:
            continue
        before = [s for ts, s in observed if ts <= e["ts_ms"]]
        after = [s for ts, s in observed if ts > e["ts_ms"]]
        if before and after:
            out.append({"xy": e["xy"], "before": before[-1], "after": after[0], "ts": e["ts_ms"]})
    return out


def _sheet_of(tree):
    return next((c for c in tree.children if c.kind == KIND_SPEC_SHEET), None)


def _selected(tree, group: str, label: str) -> bool:
    sheet = _sheet_of(tree)
    if sheet is None:
        return False
    for g in sheet.children:
        if g.kind == KIND_OPTION_GROUP and g.label == group:
            return any(o.label == label and o.state.get("selected") for o in g.children)
    return False


def _box(tree):
    return next((c for c in tree.children if c.kind == KIND_SEARCH_BOX), None)


def effect_holds(cand, before_xml: str, after_xml: str, density: float) -> bool | None:
    """Does the frame after a tap show what the candidate's role promises? None: this role has no check."""
    b_obs, a_obs = project_xml(before_xml, PROFILE, density=density), project_xml(after_xml, PROFILE, density=density)
    role = cand.role
    if role == ROLE_ITEM_OPEN_SPEC:
        return a_obs.surface == "spec_sheet" and b_obs.surface != "spec_sheet"
    if role == ROLE_ITEM_OPEN:
        return a_obs.surface == "item_detail"
    if role == ROLE_OPTION_SELECT:
        return _selected(project_screen(after_xml, PROFILE, density=density, obs=a_obs), cand.group, cand.label)
    if role in ("cart.confirm_add", "sheet.plus", ROLE_ITEM_PLUS):
        return (a_obs.cart_badge or 0) > (b_obs.cart_badge or 0)
    if role == ROLE_CART_PLUS:
        was = {re.sub(r"\s+", "", l["name"] or ""): int(l.get("qty") or 0) for l in b_obs.cart_lines}
        return any(int(l.get("qty") or 0) > was.get(re.sub(r"\s+", "", l["name"] or ""), 10**6) for l in a_obs.cart_lines)
    if role == "search.press":
        return _box(project_screen(after_xml, PROFILE, density=density, obs=a_obs)) is not None and b_obs.surface not in ("global_search", "store_search")
    if role == ROLE_TEXT_TYPE:
        a = _box(project_screen(after_xml, PROFILE, density=density, obs=a_obs))
        b = _box(project_screen(before_xml, PROFILE, density=density, obs=b_obs))
        return bool(a and a.state.get("query") and (b is None or a.state.get("query") != b.state.get("query")))
    if role == "store.enter":
        return entered_store(a_obs) is not None and entered_store(b_obs) is None
    if role == "cart.open":
        return bool(a_obs.cart_panel) and not b_obs.cart_panel
    return None


def build_gold() -> dict[str, Any]:
    frozen = load_frozen()
    goals = session_ledgers()
    replays: dict[str, RunReplay] = {}
    by_frame: dict[str, dict[str, Any]] = {}
    stats: Counter = Counter()
    for jp in sorted(glob.glob(os.path.join(RUNS, "*", "journal.jsonl"))):
        run = os.path.basename(os.path.dirname(jp))
        if run not in goals:
            continue
        for tap in taps_with_after(jp):
            rel, rel_after = f"{run}/step-{tap['before']:02d}.xml", f"{run}/step-{tap['after']:02d}.xml"
            p, pa = os.path.join(RUNS, rel), os.path.join(RUNS, rel_after)
            if rel not in frozen or not (os.path.exists(p) and os.path.exists(pa)):
                stats["skipped_frame_missing_or_not_in_baseline"] += 1
                continue
            if run not in replays:
                replays[run] = RunReplay(run, goals[run])
            rp = replays[run]
            led, _ = rp.state(tap["before"])
            cset = candidates_for(read(p), PROFILE, led, density=rp.density)
            near = [(math.dist(c.xy, tap["xy"]), c) for c in cset.candidates if c.xy is not None and c.action in (ACTION_TAP, ACTION_TYPE)]
            best = min(near, key=lambda t: t[0], default=None)
            if not best or not cset.size[0] or best[0] > RADIUS_FRAC * cset.size[0]:
                stats["tap_not_in_candidate_set"] += 1
                continue
            cand = best[1]
            ok = effect_holds(cand, read(p), read(pa), rp.density)
            if ok is None:
                stats[f"role_without_effect_check:{cand.role}"] += 1
                continue
            if not ok:
                stats[f"effect_not_seen:{cand.role}"] += 1
                continue
            stats[f"gold:{cand.role}"] += 1
            acceptable = sorted(c.id for c in cset.candidates if c.role == cand.role and c.label == cand.label and c.group == cand.group)
            entry = by_frame.setdefault(rel, {
                "frame": rel, "run": run, "step": tap["before"], "surface": cset.surface,
                "png": os.path.exists(os.path.join(RUNS, rel[:-4] + ".png")), "gold": [],
            })
            entry["gold"].append({"role": cand.role, "label": cand.label, "group": cand.group, "id": cand.id, "acceptable": acceptable})
    frames = sorted(by_frame.values(), key=lambda e: (e["run"], e["step"]))
    return {"schema": "og-gold.v0", "radius_frac": RADIUS_FRAC, "frames": frames, "stats": dict(sorted(stats.items())),
            "note": "effect-verified decision points from historical taps; labels are what the screen called the target"}


def cmd_gold(args: argparse.Namespace) -> int:
    gold = build_gold()
    os.makedirs(BENCH, exist_ok=True)
    with open(GOLD, "w", encoding="utf-8") as fh:
        json.dump(gold, fh, ensure_ascii=False, indent=1)
        fh.write("\n")
    by_surface = Counter(f["surface"] for f in gold["frames"])
    by_role = Counter(g["role"] for f in gold["frames"] for g in f["gold"])
    print(f"gold frames: {len(gold['frames'])} ({sum(f['png'] for f in gold['frames'])} with a screenshot)")
    print("by surface:", dict(by_surface.most_common()))
    print("by role:", dict(by_role.most_common()))
    print("stats:", gold["stats"])
    print("wrote", os.path.relpath(GOLD, ROOT))
    return 0


# ---------------------------------------------------------------------------
# run: a policy over gold frames
# ---------------------------------------------------------------------------


class FrameDevice:
    """Serves one recorded frame; remembers the tap, if any. The screenshot is the recorded png."""

    def __init__(self, xml: str, png: str | None) -> None:
        self.xml, self.png, self.taps = xml, png, []

    def dump(self) -> str:
        return self.xml

    def screenshot(self) -> str:
        return self.png or ""

    def tap(self, x: int, y: int) -> None:
        self.taps.append((x, y))


def sample(frames: list[dict[str, Any]], quota: dict[str, int] | None) -> list[dict[str, Any]]:
    """Deterministic: within a surface, frames are ordered by the hash of their name."""
    order = sorted(frames, key=lambda f: hashlib.sha1(f["frame"].encode()).hexdigest())
    if quota is None:
        return order
    taken: Counter = Counter()
    out = []
    for f in order:
        if taken[f["surface"]] < quota.get(f["surface"], 0):
            taken[f["surface"]] += 1
            out.append(f)
    return sorted(out, key=lambda f: (f["run"], f["step"]))


def classify(events: list[dict[str, Any]], acceptable: set[str], gold_roles: set[str]) -> dict[str, Any]:
    """One frame's outcome from its journal events (one cycle step, up to three proposals)."""
    props = [e for e in events if e["event"] in ("og_policy_propose", "og_policy_reject")]
    out: dict[str, Any] = {"attempts": len(props), "usage": [dict(e.get("usage") or {}) for e in props]}
    cand = next((e for e in events if e["event"] == "og_candidates"), None)
    out["n_candidates"] = cand["n"] if cand else 0
    first = props[0] if props else None
    acc = next((e for e in props if e["event"] == "og_policy_propose"), None)
    out["first_try_valid"] = bool(first and first["event"] == "og_policy_propose")
    out["final_valid"] = acc is not None
    out["agree_first"] = bool(first and first["event"] == "og_policy_propose" and first["candidate_id"] in acceptable)
    out["agree_final"] = bool(acc and acc["candidate_id"] in acceptable)
    out["role_agree_final"] = bool(acc and acc["role"] in gold_roles)
    out["chosen_role"] = acc["role"] if acc else None
    out["via_point"] = any(dict(e.get("usage") or {}).get("via_point") for e in props)
    out["rejected_rules"] = sorted({r for e in props if e["event"] == "og_policy_reject" for r in e["rules"]})
    out["gave_up"] = next((e["reason"] for e in events if e["event"] == "og_policy_give_up"), None)
    out["abstained"] = any(e["event"] == "og_policy_abstain" for e in events)
    out["errored"] = next((e["error"] for e in events if e["event"] == "og_policy_error"), None)
    if not out["n_candidates"]:
        out["outcome"] = "no_candidates"
    elif out["agree_final"]:
        out["outcome"] = "agree"
    elif acc:
        out["outcome"] = "accepted_other"
    elif out["gave_up"]:
        out["outcome"] = "gave_up"
    elif out["abstained"]:
        out["outcome"] = "abstained"
    elif out["errored"]:
        out["outcome"] = "error"
    else:
        out["outcome"] = "rejected"
    return out


def make_policy(args: argparse.Namespace, stage: str | None):
    if args.policy == "rule":
        return RulePolicy(), None
    from mano_android_use.og_model import SEND_SURFACES, Budget, CachedChooser, GrounderChooser, mark_candidates

    plan = STAGES[stage]
    inner = GrounderChooser(model=args.model) if args.live else None
    model = args.model or os.getenv("MAU_GROUNDER_MODEL") or "gui-plus-2026-02-26"
    budget = Budget(stage, args.max_calls or plan["max_calls"], args.max_cny or plan["max_cny"],
                    path=__import__("pathlib").Path(BENCH) / f"spend-{stage}.json")
    chooser = CachedChooser(inner, __import__("pathlib").Path(BENCH) / "cache" / model, budget, model=model)
    return ModelPolicy(chooser, mode=args.mode, mark=mark_candidates, send_surfaces=SEND_SURFACES,
                       point_fallback=not args.no_point_fallback), chooser


class _GoldPolicy:
    """Proposes the historical choice; used only to ask whether the Validator would accept it in the replayed state."""

    policy_id = "gold"

    def __init__(self, ids: list[str]) -> None:
        self.ids = ids

    def propose(self, ctx):
        by_id = {c.id for c in ctx.candidates.candidates}
        for i in self.ids:
            if i in by_id:
                return Proposal(candidate_id=i)
        return None


def _gold_is_valid(f: dict[str, Any], rp: RunReplay, goal: dict[str, Any], ids: list[str]) -> bool:
    """Would the Validator accept the historical tap itself here? When it would not (an add before any store is
    locked, because the run began on the sheet), no policy can be scored on this frame, and a refusal is not its fault."""
    led, ctx = rp.state(f["step"])
    png = os.path.join(RUNS, f["frame"][:-4] + ".png")
    dev = FrameDevice(read(os.path.join(RUNS, f["frame"])), png if os.path.exists(png) else None)
    events: list[dict[str, Any]] = []
    run_cycle(dev, led, profile=PROFILE, density=rp.density, limits=Limits(max_steps=1), ctx=ctx,
              policy=_GoldPolicy(ids), on_event=events.append, intent=intent_of(goal))
    return any(e["event"] == "og_policy_propose" for e in events)


def cmd_run(args: argparse.Namespace) -> int:
    if not os.path.exists(GOLD):
        print("no gold set: run `gold` first", file=sys.stderr)
        return 2
    with open(GOLD, encoding="utf-8") as fh:
        gold = json.load(fh)
    stage = args.stage if args.policy == "model" else None
    frames = [f for f in gold["frames"] if (f["png"] or args.policy == "rule")]
    quota = STAGES[stage]["quota"] if stage else None
    goals = session_ledgers()
    replays: dict[str, RunReplay] = {}

    def replay_of(run: str) -> RunReplay:
        if run not in replays:
            replays[run] = RunReplay(run, goals[run])
        return replays[run]

    if args.policy == "model":
        # A real call is spent only on a frame where the historical choice itself passes the Validator.
        frames = [f for f in frames if _gold_is_valid(f, replay_of(f["run"]), goals[f["run"]],
                                                       sorted({a for g in f["gold"] for a in g["acceptable"]}))]
        print(f"{len(frames)} scorable frames with a screenshot")
    chosen = sample(frames, quota)
    if args.limit:
        chosen = chosen[: args.limit]
    policy, chooser = make_policy(args, stage)
    rows: list[dict[str, Any]] = []
    for f in chosen:
        run = f["run"]
        rp = replay_of(run)
        led, ctx = rp.state(f["step"])
        png = os.path.join(RUNS, f["frame"][:-4] + ".png")
        dev = FrameDevice(read(os.path.join(RUNS, f["frame"])), png if os.path.exists(png) else None)
        events: list[dict[str, Any]] = []
        run_cycle(dev, led, profile=PROFILE, density=rp.density, limits=Limits(max_steps=1), ctx=ctx,
                  policy=policy, on_event=events.append, intent=intent_of(goals[run]))
        acceptable = {a for g in f["gold"] for a in g["acceptable"]}
        gold_valid = _gold_is_valid(f, rp, goals[run], sorted(acceptable))
        row = {"frame": f["frame"], "surface": f["surface"], "gold_roles": sorted({g["role"] for g in f["gold"]}), "gold_valid": gold_valid,
               **classify(events, acceptable, {g["role"] for g in f["gold"]})}
        rows.append(row)
        if row["gave_up"] and "budget" in str(row["gave_up"]):
            print("stopping: ", row["gave_up"])
            break
    return report(args, stage, rows, chooser)


def _usage_totals(rows: list[dict[str, Any]]) -> dict[str, Any]:
    ptok = ctok = lat = real = cached = 0
    cny = 0.0
    for r in rows:
        for u in r["usage"]:
            if not u:
                continue
            ptok += int(u.get("prompt_tokens") or 0)
            ctok += int(u.get("completion_tokens") or 0)
            lat += int(u.get("latency_ms") or 0)
            cny += float(u.get("cost_cny") or 0.0)
            if u.get("cached") is False:
                real += 1
            elif u.get("cached") is True:
                cached += 1
    return {"real_calls": real, "replayed_calls": cached, "prompt_tokens": ptok, "completion_tokens": ctok,
            "latency_ms_total": lat, "cost_cny": round(cny, 4)}


def report(args: argparse.Namespace, stage: str | None, rows: list[dict[str, Any]], chooser: Any) -> int:
    n = len(rows)
    outcomes = Counter(r["outcome"] for r in rows)
    by_surface: dict[str, Counter] = defaultdict(Counter)
    for r in rows:
        by_surface[r["surface"]][r["outcome"]] += 1
    rej = Counter(rule for r in rows for rule in r["rejected_rules"])

    def rate(k: str) -> float | None:
        return round(sum(1 for r in rows if r[k]) / n, 3) if n else None

    scorable = [r for r in rows if r["gold_valid"]]

    def rate_scorable(k: str) -> float | None:
        return round(sum(1 for r in scorable if r[k]) / len(scorable), 3) if scorable else None

    summary = {
        "policy": args.policy, "mode": getattr(args, "mode", None), "stage": stage, "frames": n,
        "frames_scorable": len(scorable), "agree_final_scorable": rate_scorable("agree_final"),
        "final_valid_scorable": rate_scorable("final_valid"),
        "outcomes": dict(outcomes), "agree_first": rate("agree_first"), "agree_final": rate("agree_final"),
        "role_agree_final": rate("role_agree_final"), "first_try_valid": rate("first_try_valid"),
        "final_valid": rate("final_valid"), "rejected_by_rule": dict(rej),
        "by_surface": {k: dict(v) for k, v in sorted(by_surface.items())},
        "chosen_vs_gold": {f"{g or '-'} -> {c or '-'}": n for (g, c), n in sorted(Counter(
            ("/".join(r["gold_roles"]), r.get("chosen_role")) for r in rows).items(), key=lambda kv: -kv[1])},
        "via_point": sum(1 for r in rows if r.get("via_point")),
        "usage": _usage_totals(rows) if args.policy == "model" else None,
        "note": "agreement is against effect-verified historical taps; a different valid choice counts as accepted_other, not as wrong",
    }
    stamp = datetime.datetime.utcnow().strftime("%Y%m%d-%H%M%S")
    name = f"{stamp}-{args.policy}" + (f"-{stage}-{args.mode}" if stage else "")
    os.makedirs(BENCH, exist_ok=True)
    with open(os.path.join(BENCH, name + ".json"), "w", encoding="utf-8") as fh:
        json.dump({"summary": summary, "rows": rows}, fh, ensure_ascii=False, indent=1)
        fh.write("\n")
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    if chooser is not None:
        print(f"cache hits {chooser.hits}, real calls this process {chooser.misses}; stage spend {chooser.budget.calls} calls / {chooser.budget.cny:.4f} CNY")
    print("wrote", os.path.join("docs/og/bench", name + ".json"))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fuzz")
    f.add_argument("--check", action="store_true", help="exit 1 on any violation")
    f.add_argument("--limit", type=int, default=0)
    f.set_defaults(fn=cmd_fuzz)
    g = sub.add_parser("gold")
    g.set_defaults(fn=cmd_gold)
    r = sub.add_parser("run")
    r.add_argument("--policy", choices=["rule", "model"], required=True)
    r.add_argument("--stage", choices=sorted(STAGES), default="smoke")
    r.add_argument("--mode", choices=[MODE_ID, MODE_POINT], default=MODE_ID)
    r.add_argument("--model", default=None)
    r.add_argument("--no-point-fallback", action="store_true", help="id mode: do not take a coordinate answer as a point")
    r.add_argument("--live", action="store_true", help="allow real model calls (otherwise only the cache is read)")
    r.add_argument("--max-calls", type=int, default=0)
    r.add_argument("--max-cny", type=float, default=0.0)
    r.add_argument("--limit", type=int, default=0)
    r.set_defaults(fn=cmd_run)
    args = ap.parse_args()
    return args.fn(args)


if __name__ == "__main__":
    raise SystemExit(main())
