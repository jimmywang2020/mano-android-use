#!/usr/bin/env python3
"""Per-step regression baseline for og/ projection.

The baseline is a frozen gate: the steps it lists are the reference. For each step it
records surface, cart_consistent, cart_panel, cart_badge, and the aggregate counts.

Usage:
  python3 scripts/og_baseline.py --check                  # gate: compare saved steps to current projection
  python3 scripts/og_baseline.py --add RUN_ID [RUN_ID...] # explicitly add a run's steps (must be 480dpi by journal)
  python3 scripts/og_baseline.py --write                  # RESET: regenerate from every run (avoid; changes the frozen set)

--check exits 1 when a saved step changed or disappeared. Steps in runs that are not in
the baseline are reported as NEW (info only); they do not fail the gate.
--add refuses a run unless its journal has a device_fingerprint event with density equal to
the reference density and no Override. Runs recorded before 2i have no such event and cannot be added.
"""

from __future__ import annotations

import argparse
import collections
import glob
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from mano_android_use.og.profile import load_profile_by_id  # noqa: E402
from mano_android_use.og.project import project_xml  # noqa: E402

RUNS = os.path.join(ROOT, "runs")
BASELINE = os.path.join(ROOT, "docs", "og", "baseline", "replay-baseline.json")
PROFILE = load_profile_by_id("meituan", os.path.join(ROOT, "profiles"))
# Fixed reference density: the baseline must not drift when new runs record other densities.
REF_DENSITY = PROFILE.layout_reference["density"]
NOTE = (
    "Frozen gate for scripts/og_baseline.py. Reference device: 1080x2412, density 480 (wm density). "
    "Steps added later come from --add, each backed by a journal device_fingerprint at 480."
)


def _rel(path: str) -> str:
    return os.path.relpath(path, RUNS).replace(os.sep, "/")


def project_file(path: str) -> dict:
    with open(path, encoding="utf-8", errors="replace") as fh:
        obs = project_xml(fh.read(), PROFILE, density=REF_DENSITY)
    return {
        "step": _rel(path),
        "surface": obs.surface,
        "cart_consistent": obs.cart_consistent,
        "cart_panel": obs.cart_panel,
        "cart_badge": obs.cart_badge,
    }


def project_all() -> list[dict]:
    return [project_file(p) for p in sorted(glob.glob(os.path.join(RUNS, "*", "step-*.xml")))]


def aggregate(rows: list[dict]) -> dict:
    surfaces = collections.Counter(r["surface"] for r in rows)
    consistent = collections.Counter(str(r["cart_consistent"]) for r in rows)
    return {
        "total_steps": len(rows),
        "surface": dict(sorted(surfaces.items())),
        "cart_consistent": dict(sorted(consistent.items())),
        "unknown": surfaces.get("unknown", 0),
    }


def _save(steps: list[dict]) -> None:
    steps = sorted(steps, key=lambda r: r["step"])
    doc = {"note": NOTE, "aggregate": aggregate(steps), "steps": steps}
    os.makedirs(os.path.dirname(BASELINE), exist_ok=True)
    with open(BASELINE, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, ensure_ascii=False, indent=1)
        fh.write("\n")
    print(json.dumps(doc["aggregate"], ensure_ascii=False, indent=2))
    print(f"wrote {BASELINE}")


def write() -> int:
    _save(project_all())
    return 0


def _load_saved() -> dict:
    with open(BASELINE, encoding="utf-8") as fh:
        return json.load(fh)


def _diff(saved: dict, rows: list[dict]) -> tuple[list[str], list[str]]:
    """Return (gated problems, informational NEW lines) for the saved steps only."""
    saved_by_step = {r["step"]: r for r in saved["steps"]}
    current = {r["step"]: r for r in rows}
    problems: list[str] = []
    for step, old in saved_by_step.items():
        if step not in current:
            problems.append(f"GONE {step}")
        elif current[step] != old:
            new = current[step]
            problems.append(
                f"DIFF {step}: {old['surface']}/{old['cart_consistent']} -> {new['surface']}/{new['cart_consistent']}"
            )
    new_steps = [f"NEW  {s} (not in baseline; not gated)" for s in sorted(set(current) - set(saved_by_step))]
    return problems, new_steps


def check() -> int:
    saved = _load_saved()
    rows = project_all()
    frozen_rows = [r for r in rows if r["step"] in {s["step"] for s in saved["steps"]}]
    problems, new_steps = _diff(saved, rows)
    now = aggregate(frozen_rows)
    if now != saved["aggregate"]:
        problems.append("AGGREGATE DIFF over saved steps")
        print(" saved:", json.dumps(saved["aggregate"], ensure_ascii=False))
        print(" now  :", json.dumps(now, ensure_ascii=False))
    for line in problems[:50]:
        print(line)
    if len(problems) > 50:
        print(f"... and {len(problems) - 50} more")
    for line in new_steps[:50]:
        print(line)
    if len(new_steps) > 50:
        print(f"... and {len(new_steps) - 50} more NEW")
    ok = not problems
    print("OK: saved steps match baseline" if ok else f"FAIL: {len(problems)} saved step(s) changed")
    if new_steps:
        print(f"info: {len(new_steps)} step(s) not in baseline; add with --add RUN_ID if they should be gated")
    return 0 if ok else 1


def journal_density_check(run_id: str) -> tuple[bool, str]:
    """Only runs whose journal records a 480dpi fingerprint without Override may be added."""
    path = os.path.join(RUNS, run_id, "journal.jsonl")
    if not os.path.isfile(path):
        return False, "no journal.jsonl"
    fingerprint = None
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            try:
                ev = json.loads(line)
            except json.JSONDecodeError:
                continue
            if ev.get("event") == "device_fingerprint":
                fingerprint = ev
    if fingerprint is None:
        return False, "no device_fingerprint event (run predates 2i or did not call begin_run)"
    if fingerprint.get("override_density") is not None:
        return False, f"Override density active ({fingerprint['override_density']})"
    if fingerprint.get("density") != REF_DENSITY:
        return False, f"density {fingerprint.get('density')} != reference {REF_DENSITY}"
    return True, ""


def add(run_ids: list[str]) -> int:
    saved = _load_saved()
    rows = project_all()
    problems, _ = _diff(saved, rows)
    if problems:
        print("refusing to --add: the saved baseline has changes; run --check and resolve first")
        for line in problems[:20]:
            print(line)
        return 1
    existing = {s["step"] for s in saved["steps"]}
    added: list[dict] = []
    for run_id in run_ids:
        ok, why = journal_density_check(run_id)
        if not ok:
            print(f"refusing {run_id}: {why}")
            return 1
        xmls = sorted(glob.glob(os.path.join(RUNS, run_id, "step-*.xml")))
        if not xmls:
            print(f"refusing {run_id}: no step-*.xml")
            return 1
        for path in xmls:
            row = project_file(path)
            if row["step"] in existing:
                continue
            added.append(row)
    _save(saved["steps"] + added)
    print(f"added {len(added)} step(s) from {len(run_ids)} run(s)")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--check", action="store_true")
    g.add_argument("--add", nargs="+", metavar="RUN_ID")
    g.add_argument("--write", action="store_true", help="reset the frozen set from every run (avoid)")
    args = ap.parse_args()
    if args.write:
        return write()
    if args.add:
        return add(args.add)
    return check()


if __name__ == "__main__":
    raise SystemExit(main())
