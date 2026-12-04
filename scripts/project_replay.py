#!/usr/bin/env python3
"""M1 offline validation: drive og.v0 Ledger from XML projections, not journal summaries.

For each historical session (grouped by run start gap), replays every step-NN.xml through
mano_android_use.og.project.project_xml, then:
  - checks projected cart badge vs journal "已添加N件" (agreement)
  - checks per-row self-consistency (sum of row qty == badge)
  - locks the store on first visible store, detects same-brand branch drift
  - binds class witnesses from cart rows, evaluates the dual-drink target

Usage:
  python3 scripts/project_replay.py --day 20261201
  python3 scripts/project_replay.py --runs 20261130-231142-3c9377 20261202-002630-2e5049
"""

from __future__ import annotations

import argparse
import collections
import datetime
import glob
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from mano_android_use.og import (  # noqa: E402
    Bind,
    BrandBind,
    Forbid,
    Ledger,
    Predicate,
    SkuBind,
    Stop,
    Target,
)
from mano_android_use.og.profile import load_profile_by_id  # noqa: E402
from mano_android_use.og.project import ENTERED_STORE_SURFACES, branch_compatible, project_xml  # noqa: E402

PROFILE = load_profile_by_id("meituan", os.path.join(ROOT, "profiles"))


def density_for_run(run_dir: str) -> tuple[float, str]:
    """Device density (dpi) for one run, and where it came from (2i / B1).

    "journal": the run recorded a device_fingerprint event (2i and later).
    "assumed": no fingerprint in the run; use the profile's reference density.
    """
    path = os.path.join(run_dir, "journal.jsonl")
    if os.path.isfile(path):
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                try:
                    ev = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if ev.get("event") == "device_fingerprint" and ev.get("density"):
                    return float(ev["density"]), "journal"
    return float(PROFILE.layout_reference["density"]), "assumed"

RUNS = os.path.join(ROOT, "runs")
JOURNAL_BADGE = re.compile(r"已添加\s*(\d+)\s*件")
_WS_RE = re.compile(r"\s+")


def run_start(run_dir: str) -> datetime.datetime:
    base = os.path.basename(run_dir)
    return datetime.datetime.strptime(base[:15], "%Y%m%d-%H%M%S")


def sessions_for_day(day: str, gap_sec: int = 300) -> list[tuple[str, list[str]]]:
    dirs = sorted(
        d for d in glob.glob(os.path.join(RUNS, f"{day}-*"))
        if os.path.isfile(os.path.join(d, "journal.jsonl"))
    )
    groups: list[list[str]] = []
    last = None
    for d in dirs:
        t = run_start(d)
        if last is None or (t - last).total_seconds() > gap_sec:
            groups.append([d])
        else:
            groups[-1].append(d)
        last = t
    return [(f"{day}_S{i:02d}({os.path.basename(g[0])[9:13]}-{os.path.basename(g[-1])[9:13]})", g)
            for i, g in enumerate(groups, start=1)]


def journal_badge_max(run_dir: str) -> int | None:
    best = None
    with open(os.path.join(run_dir, "journal.jsonl"), encoding="utf-8") as fh:
        for line in fh:
            try:
                ev = json.loads(line)
            except json.JSONDecodeError:
                continue
            m = JOURNAL_BADGE.search(ev.get("summary", "") or "")
            if m:
                n = int(m.group(1))
                best = n if best is None else max(best, n)
    return best


def dual_drink_ledger(
    brand: str = "瑞幸",
    sku1_pred: dict | None = None,
    sku2_pred: dict | None = None,
) -> Ledger:
    bind = Bind(
        brand=BrandBind(brand, "nl_explicit", "hard", aliases=[brand, f"{brand}咖啡"]),
        skus=[
            SkuBind("sku1", sku1_pred or {"drink_family": "美式", "ice": True}, "nl_explicit", "hard"),
            SkuBind("sku2", sku2_pred or {"drink_family": "拿铁", "ice": True}, "nl_explicit", "hard"),
        ],
    )
    target = Target(
        predicates=[
            Predicate("p_store", "store", "brand_match", True, ref="bind.store.brand"),
            Predicate("p_sku1", "cart", "class_exists", True, ref="bind.skus[slot=sku1].class_pred"),
            Predicate("p_sku2", "cart", "class_exists", True, ref="bind.skus[slot=sku2].class_pred"),
            Predicate("p_distinct", "cart", "distinct_witnesses", True, refs=["p_sku1", "p_sku2"]),
        ],
        forbid=[Forbid("f_brand", "brand_mismatch", "reject_no_bypass")],
        stop=Stop(),
    )
    return Ledger(bind=bind, target=target)


GOALS_PATH = os.path.join(ROOT, "docs", "og", "baseline", "goals.json")


def load_goal_manifest(path: str = GOALS_PATH) -> dict:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def goal_from_task_spec(path: str) -> tuple[str, dict, dict]:
    """Read brand + sku1/sku2 class predicates from a taskspec.v0 file (scope + item_exists)."""
    with open(path, encoding="utf-8") as fh:
        spec = json.load(fh)
    if spec.get("schema") != "taskspec.v0":
        raise ValueError(f"{path}: schema must be taskspec.v0, got {spec.get('schema')!r}")
    scope = spec.get("scope") or {}
    if scope.get("kind") != "brand" or not scope.get("value"):
        raise ValueError(f"{path}: scope must be kind=brand with a value")
    slots = {p["slot"]: p["attrs"] for p in spec.get("predicates", []) if p.get("kind") == "item_exists"}
    if "sku1" not in slots or "sku2" not in slots:
        raise ValueError(f"{path}: need item_exists predicates for slot sku1 and sku2")
    return scope["value"], slots["sku1"], slots["sku2"]


def resolve_goal(
    session_name: str,
    run_dirs: list[str],
    manifest: dict | None = None,
) -> tuple[str, dict, dict, str]:
    """Return (brand, sku1_pred, sku2_pred, source).

    Order: the first run in the session that has runs/<id>/task_spec.json; otherwise the
    external goals.json manifest (first prefix match, else default).
    """
    for run in run_dirs:
        path = os.path.join(run, "task_spec.json")
        if os.path.isfile(path):
            brand, s1, s2 = goal_from_task_spec(path)
            return brand, s1, s2, f"task_spec:{os.path.basename(run)}"
    m = manifest if manifest is not None else load_goal_manifest()
    for entry in m["sessions"]:
        if session_name.startswith(entry["match"]):
            return entry["brand"], entry["sku1"], entry["sku2"], f"goals.json:{entry['match']}"
    d = m["default"]
    return d["brand"], d["sku1"], d["sku2"], "goals.json:default"


def replay_session(
    name: str,
    run_dirs: list[str],
    brand: str | None = None,
    sku1_pred: dict | None = None,
    sku2_pred: dict | None = None,
) -> dict:
    g_brand, g_sku1, g_sku2, goal_source = resolve_goal(name, run_dirs)
    led = dual_drink_ledger(brand or g_brand, sku1_pred or g_sku1, sku2_pred or g_sku2)
    steps = 0
    cons_true = cons_false = 0
    badge_agree = badge_disagree = badge_unknown = 0
    drift: list[dict] = []
    halt: str | None = None
    proj_badge_max = 0
    journal_max = 0
    last_obs: dict | None = None
    last_store_brand: str | None = None
    ctx_ok = False
    density_sources: collections.Counter = collections.Counter()

    for run in run_dirs:
        jb = journal_badge_max(run)
        if jb is not None:
            journal_max = max(journal_max, jb)
        density, density_src = density_for_run(run)
        density_sources[density_src] += 1
        for xf in sorted(glob.glob(os.path.join(run, "step-*.xml"))):
            with open(xf, encoding="utf-8") as fh:
                obs = project_xml(fh.read(), PROFILE, density=density).to_dict()
            steps += 1
            last_obs = obs
            if obs["cart_consistent"] is True:
                cons_true += 1
            elif obs["cart_consistent"] is False:
                cons_false += 1
            if obs["cart_badge"] is not None:
                proj_badge_max = max(proj_badge_max, obs["cart_badge"])
                if jb is None:
                    badge_unknown += 1
                elif jb == obs["cart_badge"]:
                    badge_agree += 1
                else:
                    badge_disagree += 1

            # Only the store the user is in counts: lock, brand reject and the context gate below.
            # A store name on store_list / global_search is a search or list result (see project.py).
            store = obs["store"] if obs["surface"] in ENTERED_STORE_SURFACES else None
            if store:
                last_store_brand = store["brand"]
                if not led.bind.brand.matches(store["brand"]):
                    res = led.evaluate({"store_brand": store["brand"]})
                    led.record_forbid_hit("f_brand", {"run": os.path.basename(run), "observed": store["raw"]})
                    halt = res.halt or "f_brand:reject_no_bypass"
                    break
                if led.bind.locked is None:
                    # lock only on a complete store name; truncated names are candidates, not identity
                    if store["complete"]:
                        led.lock_store(f"{store['brand']}|{store['branch']}", store["brand"], store["branch"])
                elif not branch_compatible(led.bind.locked.branch, store["branch"]):
                    drift.append({
                        "run": os.path.basename(run),
                        "from": led.bind.locked.branch,
                        "to": store["branch"],
                    })

            # Store context: once locked, it persists across menu/sheet screens (store name is
            # usually only visible on the header). It ends on a visible leave signal or drift.
            if store and store["complete"] and led.bind.locked and branch_compatible(led.bind.locked.branch, store["branch"]):
                ctx_ok = True
            if obs["surface"] in ("global_search", "store_list"):
                ctx_ok = False
            if store and led.bind.locked and not branch_compatible(led.bind.locked.branch, store["branch"]):
                ctx_ok = False  # drift: a different branch is on screen

            if led.bind.locked and ctx_ok and obs["cart_consistent"] is True:
                for line in obs["cart_lines"]:
                    if not line["name"]:
                        continue
                    # Row identity = name + normalized spec line (same as og/cycle.ingest).
                    # attrs only match the class; they cannot separate same-attrs rows.
                    clean_name = _WS_RE.sub("", line["name"])
                    spec = line.get("spec") or ""
                    sku_id = f"{led.bind.locked.brand}|{clean_name}" + (f"|{spec}" if spec else "")
                    if sku_id in {w.sku_id for w in led.witnesses.values()}:
                        continue  # this row is already a witness for some slot
                    for pid in ("p_sku1", "p_sku2"):
                        if pid in led.witnesses:
                            continue
                        sku = led.bind.sku(pid.replace("p_", ""))
                        if sku.matches(line["attrs"]):
                            try:
                                led.bind_witness(pid, sku_id, line["attrs"])
                            except ValueError:
                                pass
                            break

        if halt:
            break

    # final evaluation on the session's last visible cart state
    verified = bool(last_obs and last_obs["cart_consistent"] and (last_obs["cart_badge"] or 0) >= 2)
    facts = {"store_brand": led.bind.locked.brand if led.bind.locked else last_store_brand, "verified": verified}
    res = led.evaluate(facts)
    return {
        "session": name,
        "goal_source": goal_source,
        "density_sources": dict(density_sources),
        "runs": len(run_dirs),
        "steps": steps,
        "halt": halt,
        "locked_store": led.bind.locked.store_id if led.bind.locked else None,
        "drift": drift,
        "witnesses": {k: w.sku_id for k, w in led.witnesses.items()},
        "badge_max_proj": proj_badge_max,
        "badge_max_journal": journal_max,
        "badge_agree": badge_agree,
        "badge_disagree": badge_disagree,
        "badge_unknown": badge_unknown,
        "consistent_true": cons_true,
        "consistent_false": cons_false,
        "predicates": res.predicates,
        "forbid_triggered": res.forbid_triggered,
        "verified": verified,
        "done": res.done,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--day", default="")
    ap.add_argument("--runs", nargs="*", default=[])
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    if args.runs:
        sessions = [("explicit", [os.path.join(RUNS, r) for r in args.runs])]
    elif args.day:
        sessions = sessions_for_day(args.day)
    else:
        ap.error("need --day or --runs")

    results = [replay_session(n, d) for n, d in sessions]
    if args.json:
        print(json.dumps(results, ensure_ascii=False, indent=2))
        return 0
    for r in results:
        print(f"=== {r['session']}  runs={r['runs']} steps={r['steps']}  goal={r['goal_source']}")
        print(f"  density      : {r['density_sources']}  (journal = recorded by 2i; assumed = reference 480)")
        print(f"  store        : {r['locked_store']}  drift={len(r['drift'])}  halt={r['halt']}")
        print(f"  witnesses    : {r['witnesses']}")
        print(f"  badge max    : proj={r['badge_max_proj']} journal={r['badge_max_journal']}")
        print(f"  badge agree  : ok={r['badge_agree']} disagree={r['badge_disagree']} unknown={r['badge_unknown']}")
        print(f"  consistency  : true={r['consistent_true']} false={r['consistent_false']}")
        print(f"  predicates   : {r['predicates']}  verified={r['verified']}")
        print(f"  DONE         : {r['done']}")
        print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
