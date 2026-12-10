#!/usr/bin/env python3
"""Candidate snapshots: one frame per surface and what the candidate generator offers on it.

The snapshots are golden files in tests/fixtures/candidates/: <surface>.xml and <surface>.json.
tests/test_og_candidates.py compares the generator's output to them. A change in the generator or
the profile that changes a snapshot must be a deliberate one: rerun with --write and review the diff.

Usage:
  python3 scripts/og_candidate_snapshots.py --write    # pick frames from runs/ and (re)write all snapshots
  python3 scripts/og_candidate_snapshots.py --check    # compare the saved snapshots with the generator

--write picks, per surface, the frame with the most distinct candidate roles; ties go to the
smaller file, then the name. Frames over MAX_BYTES are used only when nothing smaller exists.
It reads only frames of the frozen replay baseline (reference device, 480 dpi).
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import sys
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from mano_android_use.og.candidates import candidates_for  # noqa: E402
from mano_android_use.og.profile import load_profile_by_id  # noqa: E402

RUNS = os.path.join(ROOT, "runs")
BASELINE = os.path.join(ROOT, "docs", "og", "baseline", "replay-baseline.json")
OUT = os.path.join(ROOT, "tests", "fixtures", "candidates")
PROFILE = load_profile_by_id("meituan", os.path.join(ROOT, "profiles"))
DENSITY = PROFILE.layout_reference["density"]
MAX_BYTES = 90_000

_spec = importlib.util.spec_from_file_location("project_replay", os.path.join(ROOT, "scripts", "project_replay.py"))
_pr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_pr)


def ledger():
    """The dual-drink ledger the snapshots are taken with (brand and two drink classes)."""
    return _pr.dual_drink_ledger()


# Surfaces on which Guard stops the run (or the frame is another app). The generator reads nothing
# from them but the profile tokens, so everything else in the dump (names, phone numbers,
# addresses on an order page) is blanked before the dump is written to the repository.
BLOCKED_SURFACES = frozenset({"captcha", "checkout", "xml_empty", "unknown", "non_target_app"})
PHONE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")


def redact(xml_text: str, surface: str) -> str:
    """The dump with phone numbers masked; on blocked surfaces also every text that is not a profile token."""
    if not xml_text.strip():
        return xml_text
    tokens = [t for words in PROFILE.tokens.values() for t in words]
    root = ET.fromstring(xml_text)
    for el in root.iter("node"):
        for attr in ("text", "content-desc"):
            v = el.attrib.get(attr)
            if not v:
                continue
            v = PHONE.sub("10000000000", v)
            if surface in BLOCKED_SURFACES and not any(t in v for t in tokens):
                v = ""
            el.set(attr, v)
    return ET.tostring(root, encoding="unicode")


def snapshot(xml_text: str) -> dict:
    return candidates_for(xml_text, PROFILE, ledger(), density=DENSITY).to_dict()


def _frames_by_surface() -> dict[str, list[str]]:
    with open(BASELINE, encoding="utf-8") as fh:
        steps = json.load(fh)["steps"]
    out: dict[str, list[str]] = {}
    for s in steps:
        if os.path.exists(os.path.join(RUNS, s["step"])):
            out.setdefault(s["surface"], []).append(s["step"])
    return out


def _read(step: str) -> str:
    with open(os.path.join(RUNS, step), encoding="utf-8", errors="replace") as fh:
        return fh.read()


def write() -> int:
    os.makedirs(OUT, exist_ok=True)
    for surface, steps in sorted(_frames_by_surface().items()):
        scored = []
        for step in steps:
            size = os.path.getsize(os.path.join(RUNS, step))
            try:
                snap = snapshot(_read(step))
            except Exception:  # a frame the projection cannot read is not a snapshot
                continue
            roles = len({c["role"] for c in snap["candidates"]})
            scored.append((size > MAX_BYTES, -roles, size, step))
        if not scored:
            print(f"{surface}: no usable frame")
            continue
        _, _, _, best = min(scored)
        original = _read(best)
        text = redact(original, surface)
        if snapshot(text) != snapshot(original):
            print(f"{surface}: redaction changed the candidates; not written")
            continue
        with open(os.path.join(OUT, f"{surface}.xml"), "w", encoding="utf-8") as fh:
            fh.write(text)
        with open(os.path.join(OUT, f"{surface}.json"), "w", encoding="utf-8") as fh:
            json.dump({"source": best, **snapshot(text)}, fh, ensure_ascii=False, indent=1)
            fh.write("\n")
        print(f"{surface}: {best} ({len(snapshot(text)['candidates'])} candidates)")
    return 0


def check() -> int:
    bad = 0
    for name in sorted(f for f in os.listdir(OUT) if f.endswith(".xml")):
        surface = name[:-4]
        with open(os.path.join(OUT, name), encoding="utf-8") as fh:
            got = snapshot(fh.read())
        with open(os.path.join(OUT, f"{surface}.json"), encoding="utf-8") as fh:
            want = {k: v for k, v in json.load(fh).items() if k != "source"}
        if got != want:
            bad += 1
            print(f"DIFF {surface}")
    print("OK: snapshots match" if not bad else f"FAIL: {bad} snapshot(s) differ")
    return 1 if bad else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--write", action="store_true")
    g.add_argument("--check", action="store_true")
    args = ap.parse_args()
    return write() if args.write else check()


if __name__ == "__main__":
    raise SystemExit(main())
