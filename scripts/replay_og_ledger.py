#!/usr/bin/env python3
"""Offline replay of historical runs/ journals against the og.v0 Object-Graph Ledger.

Validates:
  - bind: brand (hard + aliases), branch (soft), locked-on-enter, inferred_hints (soft only)
  - target: predicates (brand_match, class_exists, distinct_witnesses, state), forbid, stop
  - witnesses: class_pred -> bound concrete SKU instance
  - violations: unbound_count (L0 / raw tap/BACK), unlicensed_repair_count (auto BACK), forbid_hits
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import re
import sys
from dataclasses import dataclass, field
from typing import Any

BRAND_ALIASES: dict[str, list[str]] = {
    "瑞幸": ["瑞幸", "瑞幸咖啡", "luckin", "luckin coffee"],
    "库迪": ["库迪", "库迪咖啡", "cotti", "cotti coffee"],
}

STORE_PATTERN = re.compile(
    r"((?:瑞幸|库迪)咖啡\s*[（(][^）)]{1,24}[）)])"
)
CART_COUNT_PATTERN = re.compile(r"已添加\s*(\d+)\s*件")

# Class-predicate attribute extractors (semantic family, not literal substring)
DRINK_FAMILY_RULES: dict[str, list[str]] = {
    "美式": ["美式", "americano"],
    "拿铁": ["拿铁", "latte"],
}


def detect_brand(text: str) -> str | None:
    low = text.lower()
    for canon, aliases in BRAND_ALIASES.items():
        if any(a.lower() in low for a in aliases):
            return canon
    return None


def extract_instore_entity(summary: str) -> dict[str, str] | None:
    """Only treat a store name as 'entered' when in-store chrome is present."""
    if not summary:
        return None
    in_store_chrome = any(
        k in summary
        for k in ("商家背景墙", "外送", "点菜", "选规格", "请输入商品名", "加入购物车", "去结算")
    )
    is_search_list = ("综合排序" in summary or "更多好价" in summary) and "商家背景墙" not in summary
    if not in_store_chrome or is_search_list:
        return None
    m = STORE_PATTERN.search(summary)
    if not m:
        return None
    raw = re.sub(r"\s+", "", m.group(1))
    brand = detect_brand(raw)
    bm = re.search(r"[（(]([^）)]+)[）)]", raw)
    branch = bm.group(1) if bm else ""
    if not brand:
        return None
    return {"raw": raw, "brand": brand, "branch": branch, "store_id": f"{brand}|{branch}"}


def extract_labels(summary: str) -> list[str]:
    m = re.search(r"labels=\[(.*)\]", summary)
    if not m:
        return []
    return [x.strip() for x in m.group(1).split(",") if x.strip()]


def match_class_pred(label: str, pred: dict[str, Any]) -> bool:
    """Match a UI SKU label against a semantic class_pred."""
    clean = re.sub(r"\s+", "", label)
    low = clean.lower()
    fam = pred.get("drink_family")
    if fam:
        keys = DRINK_FAMILY_RULES.get(fam, [fam])
        if not any(k in low for k in keys):
            return False
    # Exclude obvious non-SKU chrome/combos
    if any(bad in clean for bad in ("双杯", "坚果", "套餐", "兑换券", "咖啡豆", "咖啡液", "瓶装")):
        return False
    variant = pred.get("variant")
    if variant and variant not in clean:
        # Allow generic "拿铁" if variant is "经典" and label explicitly says 经典拿铁
        return False
    if pred.get("ice") is True:
        # In-store menu items like "标准美式" / "金奖深烘美式" satisfy ice=true once ice spec is chosen
        # or if label contains 冰/美式 (since ice is a spec option inside the sheet).
        if "热" in clean and "冰" not in clean:
            return False
    return True


@dataclass
class Ledger:
    brand: str
    skus: list[dict[str, Any]]
    inferred_brand: str | None = None
    seq: int = 0
    locked_store: dict[str, Any] | None = None
    witnesses: dict[str, dict[str, Any]] = field(default_factory=dict)
    cart_count: int = 0
    ready_to_checkout: bool = False
    pay_submitted: bool = False
    unbound_count: int = 0
    unlicensed_repair_count: int = 0
    forbid_hits: list[dict[str, Any]] = field(default_factory=list)
    events: list[dict[str, Any]] = field(default_factory=list)
    halted_reason: str | None = None

    def bind_doc(self) -> dict[str, Any]:
        aliases = BRAND_ALIASES.get(self.brand, [self.brand])
        inferred = []
        if self.inferred_brand:
            conflict = self.inferred_brand not in aliases
            inferred.append(
                {
                    "field": "store.brand",
                    "value": self.inferred_brand,
                    "source": "host_inferred",
                    "strength": "soft",
                    "status": "rejected_by_hard_bind" if conflict else "accepted",
                }
            )
        return {
            "store": {
                "brand": {
                    "value": self.brand,
                    "aliases": aliases,
                    "source": "nl_explicit",
                    "strength": "hard",
                },
                "branch": {"value": None, "source": None, "strength": "soft"},
                "locked": self.locked_store,
            },
            "skus": self.skus,
            "inferred_hints": inferred,
        }

    def eval_target(self, observed_brand: str | None = None) -> dict[str, Any]:
        aliases = BRAND_ALIASES.get(self.brand, [self.brand])
        p_store = bool(self.locked_store and self.locked_store["brand"] in aliases)
        p_sku1 = "p_sku1" in self.witnesses
        p_sku2 = "p_sku2" in self.witnesses
        p_distinct = (
            p_sku1
            and p_sku2
            and self.witnesses["p_sku1"]["sku_id"] != self.witnesses["p_sku2"]["sku_id"]
        )
        f_brand = bool(self.forbid_hits) or bool(observed_brand and observed_brand not in aliases)
        f_pay = self.pay_submitted

        all_hard_ok = p_store and p_sku1 and p_sku2 and p_distinct
        any_forbid = f_brand or f_pay
        verified = all_hard_ok and self.cart_count >= 2
        return {
            "predicates_eval": {
                "p_store": p_store,
                "p_sku1": p_sku1,
                "p_sku2": p_sku2,
                "p_distinct": p_distinct,
                "p_surface": self.ready_to_checkout,
            },
            "forbid_eval": {"f_pay": f_pay, "f_brand": f_brand},
            "stop_eval": {
                "all_hard_ok": all_hard_ok,
                "any_forbid": any_forbid,
                "verified": verified,
                "done": all_hard_ok and (not any_forbid) and verified,
            },
        }

    def ingest_event(self, run_id: str, ev: dict[str, Any]) -> None:
        if self.halted_reason:
            return
        etype = ev.get("event", "")

        # 1. Track unbound L0 / unlicensed auto-BACK
        if etype in ("l0_step", "l0_tap", "l0_press_button"):
            self.unbound_count += 1
        elif etype == "act":
            act = ev.get("action") or {}
            if act.get("action") == "press_button" and str(act.get("button", "")).upper() == "BACK":
                self.unlicensed_repair_count += 1
        elif etype == "unchanged_recover" and "back" in str(ev.get("action", "")).lower():
            self.unlicensed_repair_count += 1

        # 2. Observe -> project store / cart / SKU witnesses
        if etype == "observe":
            summary = ev.get("summary", "")
            if "去结算" in summary:
                self.ready_to_checkout = True
            cm = CART_COUNT_PATTERN.search(summary)
            if cm:
                self.cart_count = max(self.cart_count, int(cm.group(1)))

            store = extract_instore_entity(summary)
            if store:
                aliases = BRAND_ALIASES.get(self.brand, [self.brand])
                if store["brand"] not in aliases:
                    self.seq += 1
                    hit = {
                        "seq": self.seq,
                        "run_id": run_id,
                        "code": "BIND_BRAND_MISMATCH",
                        "observed_store": store,
                        "action": "reject_no_bypass",
                    }
                    self.forbid_hits.append(hit)
                    self.events.append(hit)
                    self.halted_reason = f"forbid:f_brand ({store['raw']} != {self.brand})"
                    return
                if self.locked_store is None:
                    self.seq += 1
                    self.locked_store = {**store, "locked_at_seq": self.seq}
                    self.events.append(
                        {"seq": self.seq, "run_id": run_id, "event": "lock_store", "store": self.locked_store}
                    )

            # Bind SKU witnesses when we are in a locked store and see real SKU cards (skip search-box echo)
            if self.locked_store and (
                "加入购物车" in summary or "已添加" in summary or "选规格" in summary or "去结算" in summary
            ):
                raw_labels = extract_labels(summary)
                # Exclude search-box input text immediately following "请输入商品名" and before "搜索"
                candidate_labels: list[str] = []
                skip_until_search = False
                for lab in raw_labels:
                    if lab == "请输入商品名":
                        skip_until_search = True
                        continue
                    if skip_until_search:
                        if lab == "搜索":
                            skip_until_search = False
                        continue
                    candidate_labels.append(lab)

                for idx, sku_spec in enumerate(self.skus, start=1):
                    pid = f"p_sku{idx}"
                    if pid in self.witnesses:
                        continue
                    for lab in candidate_labels:
                        if match_class_pred(lab, sku_spec["class_pred"]):
                            self.seq += 1
                            clean_lab = re.sub(r"\s+", "", lab)
                            sku_id = f"{self.locked_store['brand']}|{clean_lab}"
                            self.witnesses[pid] = {
                                "sku_id": sku_id,
                                "label": lab,
                                "matched_pred": sku_spec["class_pred"],
                                "bound_at_run": run_id,
                            }
                            self.events.append(
                                {
                                    "seq": self.seq,
                                    "run_id": run_id,
                                    "event": "bind_witness",
                                    "predicate": pid,
                                    "witness": self.witnesses[pid],
                                }
                            )
                            break

        elif etype == "verify_cart":
            # Also check verify_cart result if present
            if ev.get("cart_count"):
                self.cart_count = max(self.cart_count, int(ev["cart_count"]))


def default_dual_drink_skus() -> list[dict[str, Any]]:
    return [
        {"slot": "sku1", "class_pred": {"drink_family": "美式", "ice": True}, "source": "nl_explicit", "strength": "hard"},
        {"slot": "sku2", "class_pred": {"drink_family": "拿铁", "variant": "经典"}, "source": "nl_explicit", "strength": "hard"},
    ]


PRESETS: dict[str, dict[str, Any]] = {
    "W5": {
        "brand": "瑞幸",
        "prefixes": ["20261130-1649", "20261130-165"],
    },
    "Y5": {
        "brand": "瑞幸",
        "prefixes": ["20261130-231"],
    },
    "AF6_luckin": {
        "brand": "瑞幸",
        "inferred_brand": "库迪咖啡",
        "prefixes": ["20261202-0026", "20261202-0027", "20261202-0028", "20261202-0029", "20261202-003", "20261202-004"],
    },
    "AF6_cotti": {
        "brand": "库迪",
        "prefixes": ["20261202-0026", "20261202-0027", "20261202-0028", "20261202-0029", "20261202-003", "20261202-004"],
    },
}


def collect_run_dirs(runs_root: str, prefixes: list[str]) -> list[str]:
    dirs: list[str] = []
    for p in prefixes:
        dirs.extend(glob.glob(os.path.join(runs_root, f"{p}*")))
    uniq = sorted({d for d in dirs if os.path.isfile(os.path.join(d, "journal.jsonl"))})
    return uniq


def split_day_sessions(runs_root: str, day_prefix: str, gap_sec: int = 300) -> list[tuple[str, list[str]]]:
    """Group all runs matching day_prefix (e.g. 20261201) into sessions separated by >gap_sec."""
    import datetime

    dirs = sorted(
        d for d in glob.glob(os.path.join(runs_root, f"{day_prefix}-*"))
        if os.path.isfile(os.path.join(d, "journal.jsonl"))
    )
    sessions: list[list[str]] = []
    last_dt: datetime.datetime | None = None
    for d in dirs:
        base = os.path.basename(d)
        try:
            dt = datetime.datetime.strptime(base[:15], "%Y%m%d-%H%M%S")
        except ValueError:
            continue
        if last_dt is None or (dt - last_dt).total_seconds() > gap_sec:
            sessions.append([d])
        else:
            sessions[-1].append(d)
        last_dt = dt
    out: list[tuple[str, list[str]]] = []
    for i, s in enumerate(sessions, start=1):
        start_t = os.path.basename(s[0])[9:13]
        end_t = os.path.basename(s[-1])[9:13]
        out.append((f"{day_prefix}_S{i:02d}({start_t}-{end_t})", s))
    return out


def replay_dirs(name: str, run_dirs: list[str], brand: str = "瑞幸", inferred_brand: str | None = None) -> dict[str, Any]:
    ledger = Ledger(
        brand=brand,
        skus=default_dual_drink_skus(),
        inferred_brand=inferred_brand,
    )
    processed_runs = 0
    for d in run_dirs:
        if ledger.halted_reason:
            break
        run_id = os.path.basename(d)
        processed_runs += 1
        with open(os.path.join(d, "journal.jsonl"), encoding="utf-8") as fh:
            for line in fh:
                try:
                    ev = json.loads(line)
                except json.JSONDecodeError:
                    continue
                ledger.ingest_event(run_id, ev)
                if ledger.halted_reason:
                    break

    eval_res = ledger.eval_target()
    return {
        "scenario": name,
        "total_runs_in_window": len(run_dirs),
        "processed_runs": processed_runs,
        "halted_reason": ledger.halted_reason,
        "bind": ledger.bind_doc(),
        "witnesses": ledger.witnesses,
        "cart_count_observed": ledger.cart_count,
        "target_eval": eval_res,
        "violations": {
            "unbound_count": ledger.unbound_count,
            "unlicensed_repair_count": ledger.unlicensed_repair_count,
            "forbid_hits": len(ledger.forbid_hits),
        },
        "key_events": ledger.events,
    }


def replay(runs_root: str, name: str, cfg: dict[str, Any]) -> dict[str, Any]:
    run_dirs = collect_run_dirs(runs_root, cfg["prefixes"])
    return replay_dirs(name, run_dirs, brand=cfg["brand"], inferred_brand=cfg.get("inferred_brand"))


def main() -> int:
    ap = argparse.ArgumentParser(description="Replay runs/ journals against og.v0 Ledger.")
    ap.add_argument("--runs-dir", default="runs", help="Path to runs/ directory")
    ap.add_argument("--scenario", choices=["all", *PRESETS.keys()], default="all")
    ap.add_argument("--day", default="", help="Auto-split all runs of a day (e.g. 20261201) into sessions")
    ap.add_argument("--json", action="store_true", help="Emit full JSON")
    args = ap.parse_args()

    if args.day:
        sessions = split_day_sessions(args.runs_dir, args.day)
        results = [replay_dirs(name, dirs, brand="瑞幸") for name, dirs in sessions]
    else:
        names = list(PRESETS.keys()) if args.scenario == "all" else [args.scenario]
        results = [replay(args.runs_dir, n, PRESETS[n]) for n in names]

    if args.json:
        print(json.dumps(results, ensure_ascii=False, indent=2))
        return 0

    for r in results:
        te = r["target_eval"]
        v = r["violations"]
        print(f"=== {r['scenario']} (processed {r['processed_runs']}/{r['total_runs_in_window']} runs) ===")
        print(f"  halted_reason : {r['halted_reason']}")
        print(f"  locked_store  : {r['bind']['store']['locked']}")
        print(f"  inferred_hints: {r['bind']['inferred_hints']}")
        print(f"  witnesses     : { {k: w['sku_id'] for k, w in r['witnesses'].items()} }")
        print(f"  cart_count    : {r['cart_count_observed']}")
        print(f"  predicates    : {te['predicates_eval']}")
        print(f"  forbid        : {te['forbid_eval']}")
        print(f"  stop          : {te['stop_eval']}")
        print(f"  violations    : {v}")
        print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
