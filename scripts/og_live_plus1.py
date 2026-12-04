#!/usr/bin/env python3
"""Live og run: same-SKU two cups by "+1" on the cart row (taskspec 10.2 item 6).

Two calls, because the cart drawer does not name the store on this app build (the store
context must come from the store header first):

  anchor     on the store page (store header visible): lock the branch from the header.
  increment  with the cart drawer open: run_cycle taps "+1" on the matching row until the
             class_count is met, then reports DONE on the verified, attributable cart.

State between the two calls is kept in runs/og-live-<id>/state.json.

Safety: the cycle never taps checkout or pay. Guard hands checkout off (HANDOFF) and Pick only
emits "+1" taps on a verified, attributable cart row.

Usage:
  .venv/bin/python scripts/og_live_plus1.py anchor    [--serial S] [--run-id ID]
  .venv/bin/python scripts/og_live_plus1.py increment [--serial S] [--run-id ID] [--n 2]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from mano_android_use.og import Bind, BrandBind, Forbid, Ledger, Predicate, SkuBind, Stop, Target  # noqa: E402
from mano_android_use.og.cycle import Limits, run_cycle  # noqa: E402
from mano_android_use.og.profile import load_profile_by_id  # noqa: E402
from mano_android_use.og.project import StoreContext, project_xml  # noqa: E402

PROFILE = load_profile_by_id("meituan", Path(ROOT) / "profiles")
DEFAULT_SERIAL = "192.168.31.16:34939"


def count_ledger(n: int) -> Ledger:
    """N iced americanos at the locked brand (class_count, no witness)."""
    bind = Bind(
        brand=BrandBind("瑞幸", "nl_explicit", "hard", aliases=["瑞幸", "瑞幸咖啡"]),
        skus=[SkuBind("sku1", {"drink_family": "美式", "ice": True}, "nl_explicit", "hard")],
    )
    target = Target(
        predicates=[
            Predicate("p_store", "store", "brand_match", True, ref="bind.store.brand"),
            Predicate("p_sku1_n", "cart", "class_count", True, ref="bind.skus[slot=sku1].class_pred", n=n),
        ],
        forbid=[Forbid("f_brand", "brand_mismatch", "reject_no_bypass")],
        stop=Stop(),
    )
    return Ledger(bind=bind, target=target)


class U2Device:
    """Real phone through uiautomator2 (the same agent mau uses). Every dump is kept as evidence.

    Every device call is timed (``calls``: op, ms) so the og wall clock can be split into
    device time vs runtime time and compared with mau's observe/act breakdown.
    """

    def __init__(self, serial: str, shots: str) -> None:
        import uiautomator2 as u2

        self.d = u2.connect(serial)
        self.shots = shots
        self.n = 0
        self.taps: list[tuple[int, int]] = []
        self.calls: list[tuple[str, float]] = []

    def _timed(self, op: str, fn, *args, **kwargs):
        t0 = time.perf_counter()
        try:
            return fn(*args, **kwargs)
        finally:
            self.calls.append((op, round((time.perf_counter() - t0) * 1000, 1)))

    def dump(self) -> str:
        self.n += 1
        xml = self._timed("dump", self.d.dump_hierarchy, compressed=False)
        with open(os.path.join(self.shots, f"frame-{self.n:02d}.xml"), "w", encoding="utf-8") as fh:
            fh.write(xml)
        return xml

    def screenshot(self) -> str:
        path = os.path.join(self.shots, f"frame-{self.n:02d}.png")
        self._timed("screenshot", self.d.screenshot, path)
        return path

    def tap(self, x: int, y: int) -> None:
        self.taps.append((x, y))
        self._timed("tap", self.d.click, x, y)

    def timing(self, wall_ms: float) -> dict:
        by_op: dict[str, float] = {}
        count: dict[str, int] = {}
        for op, ms in self.calls:
            by_op[op] = round(by_op.get(op, 0.0) + ms, 1)
            count[op] = count.get(op, 0) + 1
        device_ms = round(sum(by_op.values()), 1)
        return {
            "wall_ms": round(wall_ms, 1),
            "device_ms": device_ms,
            "runtime_ms": round(wall_ms - device_ms, 1),
            "device_ms_by_op": by_op,
            "calls_by_op": count,
        }


def density_of(serial: str) -> float:
    out = subprocess.run(["adb", "-s", serial, "shell", "wm", "density"], capture_output=True, text=True).stdout
    m = re.search(r"Override density:\s*(\d+)", out) or re.search(r"Physical density:\s*(\d+)", out)
    if not m:
        raise SystemExit(f"cannot read density from adb: {out!r}")
    return float(m.group(1))


def summarize(res, dev: U2Device, ctx: StoreContext, led: Ledger) -> dict:
    last = None
    if dev.n:
        with open(os.path.join(dev.shots, f"frame-{dev.n:02d}.xml"), encoding="utf-8") as fh:
            last = project_xml(fh.read(), PROFILE, density=dev.density)
    return {
        "status": res.status,
        "reason": res.reason,
        "taps": dev.taps,
        "ctx_branch": ctx.branch,
        "locked": led.bind.locked.store_id if led.bind.locked else None,
        "steps": res.steps,
        "last_frame": {
            "surface": last.surface if last else None,
            "badge": last.cart_badge if last else None,
            "cart_consistent": last.cart_consistent if last else None,
            "cart_lines": [
                {"name": l["name"], "spec": l["spec"], "qty": l["qty"], "ice": l["attrs"].get("ice"),
                 "family": l["attrs"].get("drink_family"), "plus": l["plus"]}
                for l in (last.cart_lines if last else [])
            ],
        },
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("phase", choices=["anchor", "increment"])
    ap.add_argument("--serial", default=os.environ.get("MANO_DEVICE_SERIAL", DEFAULT_SERIAL))
    ap.add_argument("--run-id", default="")
    ap.add_argument("--n", type=int, default=2)
    ap.add_argument("--variant", default="", help="increment: pin the SKU variant, e.g. 小黄油")
    args = ap.parse_args()

    run_id = args.run_id or f"og-live-{time.strftime('%Y%m%d-%H%M%S')}"
    base = os.path.join(ROOT, "runs", run_id)
    os.makedirs(base, exist_ok=True)
    state_path = os.path.join(base, "state.json")

    if args.phase == "anchor":
        led = count_ledger(args.n)
        ctx = StoreContext()
    else:
        with open(state_path, encoding="utf-8") as fh:
            state = json.load(fh)
        led = Ledger.from_dict(state["ledger"])
        ctx = StoreContext()
        ctx.branch = state["ctx_branch"]
        if args.variant:
            # Pin the same SKU (not just "iced americano"): swap only the class_pred of sku1.
            led.bind.skus = [SkuBind("sku1", {"drink_family": "美式", "ice": True, "variant": args.variant},
                                     "nl_explicit", "hard")]

    dev = U2Device(args.serial, base)
    dev.density = density_of(args.serial)
    t_wall0 = time.perf_counter()
    res = run_cycle(dev, led, profile=PROFILE, density=dev.density, limits=Limits(max_steps=4), ctx=ctx)
    wall_ms = (time.perf_counter() - t_wall0) * 1000
    summary = summarize(res, dev, ctx, led)
    summary["timing"] = dev.timing(wall_ms)
    summary["phase"] = args.phase
    summary["run_id"] = run_id
    summary["density"] = dev.density

    if args.phase == "anchor":
        with open(state_path, "w", encoding="utf-8") as fh:
            json.dump({"ledger": led.to_dict(), "ctx_branch": ctx.branch, "run_id": run_id}, fh, ensure_ascii=False)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
