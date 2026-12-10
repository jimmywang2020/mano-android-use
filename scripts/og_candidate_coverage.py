#!/usr/bin/env python3
"""How many real taps were reachable through the candidate set?

For every tap in the run journals whose frame is in the frozen replay baseline, rebuild the
candidate set of the frame the tap was made on and ask: is there a tap or type candidate within
RADIUS_FRAC of the screen width of the tapped point? This measures risk 2 of docs/og/oas.md
(the correct action must be in the set). It is a report, not a gate: the journals hold a lot of
VLM guesses and one-off corrections that a policy should not repeat.

A tap is matched to the last observation before it (journal event "observe", file step-NN.xml).
Swipes and system buttons are not counted.

Usage:
  python3 scripts/og_candidate_coverage.py [--json OUT.json]
"""

from __future__ import annotations

import argparse
import glob
import json
import math
import os
import sys
from collections import Counter, defaultdict
from typing import Any

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from mano_android_use.og.candidates import candidates_for  # noqa: E402
from mano_android_use.og.profile import load_profile_by_id  # noqa: E402
from og_candidate_snapshots import ledger as default_ledger  # noqa: E402

RUNS = os.path.join(ROOT, "runs")
BASELINE = os.path.join(ROOT, "docs", "og", "baseline", "replay-baseline.json")
PROFILE = load_profile_by_id("meituan", os.path.join(ROOT, "profiles"))
DENSITY = PROFILE.layout_reference["density"]
RADIUS_FRAC = 0.1
EXAMPLES = 5
# Frames where no candidate set is expected: Guard stops them or they are another app.
BLOCKED_SURFACES = frozenset({"captcha", "checkout", "xml_empty", "unknown", "non_target_app"})


def journal_taps(path: str) -> list[dict[str, Any]]:
    """Taps of one journal, each with the step of the observation it was made on."""
    events: list[dict[str, Any]] = []
    with open(path, encoding="utf-8", errors="replace") as fh:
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
        before = [step for ts, step in observed if ts <= e["ts_ms"]]
        if before:
            out.append({"xy": e["xy"], "step": before[-1], "hint": e.get("hint") or "", "via": e.get("via") or ""})
    return out


def coverage(runs_dir: str, frozen: set[str], ledger, profile=PROFILE, density: float = DENSITY) -> dict[str, Any]:
    cache: dict[str, Any] = {}
    total = covered = skipped = 0
    by_surface: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    by_role: Counter = Counter()
    misses: dict[str, list[str]] = defaultdict(list)
    for jp in sorted(glob.glob(os.path.join(runs_dir, "*", "journal.jsonl"))):
        run = os.path.basename(os.path.dirname(jp))
        for tap in journal_taps(jp):
            rel = f"{run}/step-{tap['step']:02d}.xml"
            path = os.path.join(runs_dir, rel)
            if rel not in frozen or not os.path.exists(path):
                skipped += 1
                continue
            if rel not in cache:
                with open(path, encoding="utf-8", errors="replace") as fh:
                    cache[rel] = candidates_for(fh.read(), profile, ledger, density=density)
            cs = cache[rel]
            width = cs.size[0]
            near = [
                (math.dist(c.xy, tap["xy"]), c) for c in cs.candidates
                if c.xy is not None and c.action in ("tap", "type")
            ]
            best = min(near, key=lambda t: t[0], default=None)
            hit = bool(best and width and best[0] <= RADIUS_FRAC * width)
            total += 1
            covered += hit
            by_surface[cs.surface][0] += 1
            by_surface[cs.surface][1] += hit
            if hit:
                by_role[best[1].role] += 1
            elif len(misses[cs.surface]) < EXAMPLES:
                misses[cs.surface].append(f"{rel} {tap['xy']} {tap['hint'][:30]!r}")
    on_set = [v for k, v in by_surface.items() if k not in BLOCKED_SURFACES]
    set_taps, set_cov = sum(v[0] for v in on_set), sum(v[1] for v in on_set)
    return {
        "taps": total,
        "covered": covered,
        "taps_on_frames_with_a_set": set_taps,
        "covered_on_frames_with_a_set": set_cov,
        "rate_on_frames_with_a_set": round(set_cov / set_taps, 4) if set_taps else None,
        "skipped_not_in_baseline": skipped,
        "rate": round(covered / total, 4) if total else None,
        "by_surface": {k: {"taps": v[0], "covered": v[1], "rate": round(v[1] / v[0], 3)} for k, v in sorted(by_surface.items())},
        "covered_by_role": dict(by_role.most_common()),
        "miss_examples": {k: v for k, v in sorted(misses.items())},
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--json", help="write the report to this path")
    args = ap.parse_args()
    with open(BASELINE, encoding="utf-8") as fh:
        frozen = {s["step"] for s in json.load(fh)["steps"]}
    rep = coverage(RUNS, frozen, default_ledger())
    print(f"taps considered {rep['taps']}, covered {rep['covered']} ({rep['rate']}); "
          f"skipped (frame not in baseline) {rep['skipped_not_in_baseline']}")
    print(f"on frames that have a candidate set: {rep['covered_on_frames_with_a_set']}/"
          f"{rep['taps_on_frames_with_a_set']} ({rep['rate_on_frames_with_a_set']})")
    print(f"{'surface':<16}{'taps':>6}{'covered':>9}{'rate':>7}")
    for k, v in rep["by_surface"].items():
        print(f"{k:<16}{v['taps']:>6}{v['covered']:>9}{v['rate']:>7}")
    print("covered by role:", rep["covered_by_role"])
    if args.json:
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump(rep, fh, ensure_ascii=False, indent=1)
            fh.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
