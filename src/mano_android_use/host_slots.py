"""Host-side SlotSpec thin lib (Phase M3 + AF pick_affordance).

Orchestration stays on the Host: pick the next unfinished slot, build
``android_run`` args (prefer ``slot_id`` + ``slots_path``), and on DONE
merge ``world`` / ``policy``; ``completed_slots`` only via ``commit_slot``
after verify (Phase AG7). Hints replacement is implicit — each slot
carries its own hints.

Phase AF: ``pick_affordance`` / ``build_stage_from_ui`` force Y-thin default
(list-first C; type_replace only when SKU2 ABSENT) via chrome predicates —
no Meituan FSM / SKU literals inside mau core.

App-agnostic: Meituan vs DiDi differ only by SlotSpec / plan data — no
``if package == meituan`` branches here. mau Guard still enforces ``policy``.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Sequence

from .progress import (
    COMPLETED_SLOTS_KEY,
    VERIFIED_SLOTS_KEY,
    normalize_progress,
    or_merge_progress,
)
from .success_check import is_spec_sheet_open

DEFAULT_BANNED_HINTS_ON_ACQUIRE_DONE = ("已添加", "去结算", "马上抢", "支付", "提交订单")

# Phase AF affordance ids (chrome-level; Host supplies SKU needles).
AFF_ENTER_STORE = "enter_store"
AFF_WAIMAI_CHANNEL = "waimai_channel"
AFF_BRAND_TOPBAR_SEARCH = "brand_topbar_search"
AFF_OPEN_SEARCH = "open_search"
AFF_ACQUIRE_SKU = "acquire_sku"
AFF_DISMISS_SHEET = "dismiss_sheet"
AFF_CONFIRM_ADD = "confirm_add"
AFF_LIST_TAP = "list_tap"
AFF_TYPE_REPLACE = "type_replace"
AFF_NEED_FIND = "need_find"
AFF_VERIFY_CART = "verify_cart"


@dataclass
class SlotSpec:
    """One subgoal slot for Host routing."""

    id: str
    goal: str
    depends_on: list[str] = field(default_factory=list)
    done_when: dict[str, Any] = field(default_factory=dict)
    hints: list[str] = field(default_factory=list)
    forbid_when_done: dict[str, Any] = field(default_factory=dict)
    affordances: list[str] = field(default_factory=list)
    candidates: list[dict[str, Any]] = field(default_factory=list)
    host_notes: dict[str, Any] = field(default_factory=dict)
    package: str | None = None
    max_steps: int = 10
    cold_start: bool = False
    # Phase AG: None = infer from forbid_when_done.sku_keys / host_notes.verify_key|phase_v
    requires_verify: bool | None = None

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "id": self.id,
            "goal": self.goal,
            "max_steps": self.max_steps,
        }
        if self.depends_on:
            out["depends_on"] = list(self.depends_on)
        if self.done_when:
            out["done_when"] = dict(self.done_when)
        if self.hints:
            out["hints"] = list(self.hints)
        if self.forbid_when_done:
            out["forbid_when_done"] = dict(self.forbid_when_done)
        if self.affordances:
            out["affordances"] = list(self.affordances)
        if self.candidates:
            out["candidates"] = [dict(c) for c in self.candidates]
        if self.host_notes:
            out["host_notes"] = dict(self.host_notes)
        if self.package:
            out["package"] = self.package
        if self.cold_start:
            out["cold_start"] = True
        if self.requires_verify is not None:
            out["requires_verify"] = bool(self.requires_verify)
        return out

    @classmethod
    def from_mapping(cls, raw: dict[str, Any]) -> "SlotSpec":
        sid = str(raw.get("id") or raw.get("name") or "").strip()
        goal = str(raw.get("goal") or "").strip()
        if not sid or not goal:
            raise ValueError(f"SlotSpec missing id/goal: {raw!r}")
        done = raw.get("done_when") or raw.get("success_check") or {}
        if not isinstance(done, dict):
            done = {}
        hints = raw.get("hints") or raw.get("tree_hints") or []
        if isinstance(hints, str):
            hints = [p.strip() for p in hints.split(",") if p.strip()]
        depends = raw.get("depends_on") or []
        if isinstance(depends, str):
            depends = [p.strip() for p in depends.split(",") if p.strip()]
        forbid = raw.get("forbid_when_done") or {}
        if not isinstance(forbid, dict):
            forbid = {}
        afford = raw.get("affordances") or []
        if isinstance(afford, str):
            afford = [p.strip() for p in afford.split(",") if p.strip()]
        cands = raw.get("candidates") or []
        if not isinstance(cands, list):
            cands = []
        notes = raw.get("host_notes") or {}
        if not isinstance(notes, dict):
            notes = {}
        pkg = raw.get("package")
        req_raw = raw.get("requires_verify")
        requires: bool | None
        if req_raw is None:
            requires = None
        else:
            requires = bool(req_raw)
        return cls(
            id=sid,
            goal=goal,
            depends_on=[str(x).strip() for x in depends if str(x).strip()],
            done_when=dict(done),
            hints=[str(x).strip() for x in hints if str(x).strip()],
            forbid_when_done=dict(forbid),
            affordances=[str(x).strip() for x in afford if str(x).strip()],
            candidates=[dict(x) for x in cands if isinstance(x, dict)],
            host_notes=dict(notes),
            package=str(pkg).strip() if pkg else None,
            max_steps=max(1, int(raw.get("max_steps") or 10)),
            cold_start=bool(raw.get("cold_start")),
            requires_verify=requires,
        )


@dataclass
class SlotGraph:
    """Ordered slot list + metadata (still Host-owned)."""

    id: str
    slots: list[SlotSpec] = field(default_factory=list)
    description: str = ""

    def by_id(self) -> dict[str, SlotSpec]:
        return {s.id: s for s in self.slots}

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "id": self.id,
            "slots": [s.to_dict() for s in self.slots],
        }
        if self.description:
            out["description"] = self.description
        return out


@dataclass
class AndroidRunArgs:
    """Host-ready android_run parameters (MCP / CLI)."""

    goal: str
    max_steps: int = 10
    tree_hints: list[str] = field(default_factory=list)
    success_check: dict[str, Any] = field(default_factory=dict)
    progress: dict[str, Any] = field(default_factory=dict)
    package: str | None = None
    cold_start: bool = False
    omit_package: bool = True
    slot_id: str = ""
    slots_path: str = ""

    def to_mcp_arguments(self) -> dict[str, Any]:
        """Flatten for MCP ``android_run`` tool arguments."""
        args: dict[str, Any] = {
            "goal": self.goal,
            "max_steps": int(self.max_steps),
            "cold_start": bool(self.cold_start and not self.omit_package),
            "progress_json": json.dumps(
                normalize_progress(self.progress), ensure_ascii=False
            ),
        }
        if self.tree_hints:
            args["tree_hints"] = ",".join(self.tree_hints)
        else:
            args["tree_hints"] = ""
        sc = self.success_check or {}
        if sc.get("package"):
            args["success_package"] = str(sc["package"])
        any_labs = sc.get("labels_any") or []
        all_labs = sc.get("labels_all") or []
        forbid = sc.get("forbid_labels") or sc.get("require_absent") or []
        if any_labs:
            args["success_labels_any"] = ",".join(str(x) for x in any_labs)
        if all_labs:
            args["success_labels_all"] = ",".join(str(x) for x in all_labs)
        if forbid:
            args["success_forbid_labels"] = ",".join(str(x) for x in forbid)
        if self.package and not self.omit_package:
            args["package"] = self.package
        if self.slot_id:
            args["slot_id"] = self.slot_id
        if self.slots_path:
            args["slots_path"] = self.slots_path
        return args

    def to_dict(self) -> dict[str, Any]:
        return {
            "slot_id": self.slot_id,
            "slots_path": self.slots_path,
            "goal": self.goal,
            "max_steps": self.max_steps,
            "tree_hints": list(self.tree_hints),
            "success_check": dict(self.success_check),
            "progress": normalize_progress(self.progress),
            "package": self.package,
            "cold_start": self.cold_start,
            "omit_package": self.omit_package,
            "mcp_arguments": self.to_mcp_arguments(),
        }


def default_luckin_slots_path() -> str:
    """Default dual-drink SlotSpec path (repo-relative from package)."""
    return str(
        Path(__file__).resolve().parents[2]
        / "docs"
        / "examples"
        / "slots"
        / "meituan-luckin-dual-drink.slots.json"
    )


def resolve_slots_path(slots_path: str = "", *, require: bool = False) -> str:
    """Resolve slots JSON path; empty + require → default luckin dual-drink."""
    path = (slots_path or "").strip()
    if path:
        return path
    if require:
        return default_luckin_slots_path()
    return ""


def sanitize_progress_for_slots(
    progress: dict[str, Any] | None,
    graph: SlotGraph | list[SlotSpec],
) -> tuple[dict[str, Any], list[str]]:
    """Phase AG7: strip Host-handwritten unverified ``completed_slots``.

    If a slot ``requires_verify`` appears in ``completed_slots`` but not in
    ``verified_slots``, drop it and emit a warning. Does not reject the run.
    """
    prog = normalize_progress(progress)
    slots = graph.slots if isinstance(graph, SlotGraph) else list(graph)
    by_id = {s.id: s for s in slots}
    verified = set(verified_slot_ids(prog))
    warnings: list[str] = []
    kept: list[str] = []
    stripped: list[str] = []
    for sid in completed_slot_ids(prog):
        slot = by_id.get(sid)
        if slot is not None and slot_requires_verify(slot) and sid not in verified:
            stripped.append(sid)
            continue
        kept.append(sid)
    if not stripped:
        return prog, warnings
    out = dict(prog)
    out[COMPLETED_SLOTS_KEY] = kept
    warnings.append(
        "ag7_sanitize: stripped unverified completed_slots="
        f"{stripped} (use commit_slot after verify_cart)"
    )
    return out, warnings


def prepare_slot_android_run(
    *,
    slots_path: str = "",
    slot_id: str = "",
    progress: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Phase AG7: load graph, sanitize progress, optionally build SlotSpec args.

    Returns keys: ``ok``, ``progress``, ``warnings``, optional ``args`` /
    ``slot`` / ``reason`` / ``slots_path``. When ``slot_id`` is set, SlotSpec
    overrides Host goal/hints/success_check.
    """
    sid = str(slot_id or "").strip()
    path = resolve_slots_path(slots_path, require=bool(sid))
    if not path and not sid:
        return {
            "ok": True,
            "progress": normalize_progress(progress),
            "warnings": [],
            "args": None,
            "slot": None,
            "slots_path": "",
        }
    if not path:
        return {
            "ok": False,
            "reason": "slots_path required when slot_id is set",
            "progress": normalize_progress(progress),
            "warnings": [],
            "args": None,
            "slot": None,
            "slots_path": "",
        }
    try:
        graph = load_slot_graph(path)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        return {
            "ok": False,
            "reason": f"slot_load_error: {exc}",
            "progress": normalize_progress(progress),
            "warnings": [],
            "args": None,
            "slot": None,
            "slots_path": path,
        }
    prog, warnings = sanitize_progress_for_slots(progress, graph)
    if not sid:
        return {
            "ok": True,
            "progress": prog,
            "warnings": warnings,
            "args": None,
            "slot": None,
            "slots_path": path,
            "graph_id": graph.id,
        }
    slot = graph.by_id().get(sid)
    if slot is None:
        return {
            "ok": False,
            "reason": f"unknown slot_id={sid!r} in {path}",
            "progress": prog,
            "warnings": warnings,
            "args": None,
            "slot": None,
            "slots_path": path,
            "graph_id": graph.id,
        }
    args = build_android_run_args(slot, prog)
    args.slots_path = path
    return {
        "ok": True,
        "progress": args.progress,
        "warnings": warnings,
        "args": args,
        "slot": slot,
        "slots_path": path,
        "graph_id": graph.id,
    }


def completed_slot_ids(progress: dict[str, Any] | None) -> list[str]:
    prog = normalize_progress(progress)
    raw = prog.get(COMPLETED_SLOTS_KEY) or []
    return [str(x).strip() for x in raw if str(x).strip()]


def verified_slot_ids(progress: dict[str, Any] | None) -> list[str]:
    prog = normalize_progress(progress)
    raw = prog.get(VERIFIED_SLOTS_KEY) or []
    return [str(x).strip() for x in raw if str(x).strip()]


def slot_requires_verify(slot: SlotSpec) -> bool:
    """Phase AG: slots need verify (cart or surface) before completed_slots."""
    if slot.requires_verify is not None:
        return bool(slot.requires_verify)
    fw = dict(slot.forbid_when_done or {})
    skus = fw.get("sku_keys") or []
    if isinstance(skus, (list, tuple)) and any(str(x).strip() for x in skus):
        return True
    if isinstance(skus, str) and skus.strip():
        return True
    notes = dict(slot.host_notes or {})
    if notes.get("verify_key") or notes.get("phase_v") or notes.get("verify_mode"):
        return True
    return False


def slot_verify_mode(slot: SlotSpec) -> str:
    """``cart`` | ``surface`` | ``none`` — how commit_slot proves the slot."""
    notes = dict(slot.host_notes or {})
    raw = str(notes.get("verify_mode") or "").strip().lower()
    if raw in ("cart", "surface", "none"):
        return raw
    fw = dict(slot.forbid_when_done or {})
    skus = fw.get("sku_keys") or []
    has_sku = False
    if isinstance(skus, str) and skus.strip():
        has_sku = True
    elif isinstance(skus, (list, tuple)) and any(str(x).strip() for x in skus):
        has_sku = True
    if has_sku or fw.get("cart_count") is not None or notes.get("phase_v"):
        return "cart"
    if notes.get("verify_key"):
        # Historic acquire path: verify_key meant cart SKU.
        return "cart"
    if slot_requires_verify(slot):
        return "surface"
    return "none"


def slot_verify_spec(slot: SlotSpec) -> dict[str, Any]:
    """needs_verify + commit_slot payload (cart sku_keys or surface done_when)."""
    fw = dict(slot.forbid_when_done or {})
    notes = dict(slot.host_notes or {})
    mode = slot_verify_mode(slot)
    skus: list[str] = []
    raw_skus = fw.get("sku_keys") or []
    if isinstance(raw_skus, str):
        skus = [p.strip() for p in raw_skus.split(",") if p.strip()]
    elif isinstance(raw_skus, (list, tuple)):
        skus = [str(x).strip() for x in raw_skus if str(x).strip()]
    vk = notes.get("verify_key")
    if (
        mode == "cart"
        and vk
        and str(vk).strip()
        and str(vk).strip() not in skus
    ):
        skus.append(str(vk).strip())
    min_count = fw.get("cart_count")
    try:
        min_count_i = int(min_count) if min_count is not None else None
    except (TypeError, ValueError):
        min_count_i = None
    out: dict[str, Any] = {
        "slot_id": slot.id,
        "requires_verify": True,
        "verify_mode": mode,
        "sku_keys": skus if mode == "cart" else [],
    }
    if mode == "cart" and min_count_i is not None:
        out["min_count"] = min_count_i
    if mode == "surface":
        out["done_when"] = dict(slot.done_when or {})
        out["tool"] = "commit_slot"
        out["hint"] = (
            "Surface verify: commit_slot re-checks done_when on live UI "
            "(no cart drawer)."
        )
    return out


def next_slot(
    graph: SlotGraph | list[SlotSpec],
    progress: dict[str, Any] | None = None,
) -> SlotSpec | None:
    """First slot whose deps are done and id is not yet in ``completed_slots``.

    Phase AG: ``pending_verify`` without commit keeps the gun on that slot
    (it is not in ``completed_slots``).
    """
    slots = graph.slots if isinstance(graph, SlotGraph) else list(graph)
    done = set(completed_slot_ids(progress))
    for slot in slots:
        if slot.id in done:
            continue
        deps = [d for d in slot.depends_on if d]
        if all(d in done for d in deps):
            return slot
    return None


def _commit_patch(
    slot: SlotSpec,
    *,
    sku_keys: list[str] | None = None,
    cart_count: int | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build progress patch that marks slot completed + verified."""
    patch: dict[str, Any] = {
        COMPLETED_SLOTS_KEY: [slot.id],
        VERIFIED_SLOTS_KEY: [slot.id],
        "pending_verify": "",
    }
    fw = dict(slot.forbid_when_done or {})
    policy: dict[str, Any] = {}
    world: dict[str, Any] = {}
    banned_acts = fw.get("banned_act_classes") or []
    banned_hints = fw.get("banned_hint_labels") or []
    if banned_acts:
        policy["banned_act_classes"] = list(banned_acts)
    if banned_hints:
        policy["banned_hint_labels"] = list(banned_hints)
    skus = [
        str(x).strip()
        for x in (
            sku_keys if sku_keys is not None else fw.get("sku_keys") or []
        )
        if str(x).strip()
    ]
    notes_key = (slot.host_notes or {}).get("verify_key")
    if (
        slot_verify_mode(slot) == "cart"
        and notes_key
        and str(notes_key).strip()
        and str(notes_key).strip() not in skus
    ):
        skus.append(str(notes_key).strip())
    if skus:
        world["sku_keys"] = skus
    count = cart_count if cart_count is not None else fw.get("cart_count")
    if count is not None:
        try:
            world["cart_count"] = int(count)
        except (TypeError, ValueError):
            pass
    if policy:
        patch["policy"] = policy
    if world:
        patch["world"] = world
        if "cart_count" in world or skus:
            patch["cart_seen"] = True
    if extra:
        patch = or_merge_progress(patch, extra)
    return patch


def on_done(
    progress: dict[str, Any] | None,
    slot: SlotSpec,
    *,
    sku_keys: list[str] | None = None,
    cart_count: int | None = None,
    extra: dict[str, Any] | None = None,
    verified: bool = False,
) -> dict[str, Any]:
    """Merge slot completion into progress.

    Phase AG: if ``slot_requires_verify(slot)`` and ``verified`` is False,
    do **not** append ``completed_slots`` — only set ``pending_verify`` /
    ``needs_verify`` / ``active_slot``. Call ``commit_slot`` after
    ``verify_cart`` VERIFIED (or pass ``verified=True``).
    """
    if slot_requires_verify(slot) and not verified:
        spec = slot_verify_spec(slot)
        if sku_keys is not None:
            spec["sku_keys"] = [str(x).strip() for x in sku_keys if str(x).strip()]
        if cart_count is not None:
            try:
                spec["min_count"] = int(cart_count)
            except (TypeError, ValueError):
                pass
        patch: dict[str, Any] = {
            "pending_verify": slot.id,
            "needs_verify": spec,
            "active_slot": spec,
        }
        # Strip accidental completed for this slot if Host OR-merged early.
        prog = normalize_progress(progress)
        done = [s for s in completed_slot_ids(prog) if s != slot.id]
        if done != completed_slot_ids(prog):
            patch[COMPLETED_SLOTS_KEY] = done
        if extra:
            patch = or_merge_progress(patch, extra)
        out = or_merge_progress(prog, patch)
        # or_merge unions completed_slots — force drop this slot id
        out[COMPLETED_SLOTS_KEY] = [s for s in completed_slot_ids(out) if s != slot.id]
        return out

    patch = _commit_patch(
        slot, sku_keys=sku_keys, cart_count=cart_count, extra=extra
    )
    out = or_merge_progress(progress, patch)
    # Clear pending when committed
    if out.get("pending_verify") == slot.id:
        out["pending_verify"] = ""
    if isinstance(out.get("needs_verify"), dict):
        nv = out["needs_verify"]
        if str(nv.get("slot_id") or "") == slot.id:
            out.pop("needs_verify", None)
    return out


def commit_slot(
    progress: dict[str, Any] | None,
    slot: SlotSpec,
    *,
    sku_keys: list[str] | None = None,
    cart_count: int | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Mark slot completed after product verify (Phase AG)."""
    return on_done(
        progress,
        slot,
        sku_keys=sku_keys,
        cart_count=cart_count,
        extra=extra,
        verified=True,
    )


def apply_goal_verify_gate(
    progress: dict[str, Any] | None,
    *,
    status: str,
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """On GOAL_REACHED, strip completed for active requires_verify slot.

    Returns ``(progress, needs_verify|None)`` for task_patch / resume.do.
    """
    prog = normalize_progress(progress)
    if str(status or "") != "GOAL_REACHED":
        return prog, None
    active = prog.get("active_slot")
    if not isinstance(active, dict):
        pending = str(prog.get("pending_verify") or "").strip()
        nv = prog.get("needs_verify")
        if pending and isinstance(nv, dict):
            return prog, dict(nv)
        return prog, None
    if not active.get("requires_verify"):
        return prog, None
    sid = str(active.get("slot_id") or active.get("id") or "").strip()
    if not sid:
        return prog, None
    spec = {
        "slot_id": sid,
        "requires_verify": True,
        "sku_keys": [
            str(x).strip()
            for x in (active.get("sku_keys") or [])
            if str(x).strip()
        ],
    }
    if active.get("min_count") is not None:
        try:
            spec["min_count"] = int(active["min_count"])
        except (TypeError, ValueError):
            pass
    prog = dict(prog)
    prog[COMPLETED_SLOTS_KEY] = [s for s in completed_slot_ids(prog) if s != sid]
    prog["pending_verify"] = sid
    prog["needs_verify"] = spec
    prog["active_slot"] = spec
    return prog, spec


def build_android_run_args(
    slot: SlotSpec,
    progress: dict[str, Any] | None = None,
    *,
    force_package: bool = False,
) -> AndroidRunArgs:
    """Build next ``android_run`` call; always uses **this slot's** hints (replace)."""
    prog = normalize_progress(progress)
    done = completed_slot_ids(prog)
    # Warm package only for the first slot (or explicit force / cold_start).
    use_package = bool(slot.package) and (
        force_package or slot.cold_start or not done
    )
    # Phase AG: seed active_slot so GOAL_REACHED can emit needs_verify.
    if slot_requires_verify(slot):
        prog = or_merge_progress(prog, {"active_slot": slot_verify_spec(slot)})
    else:
        prog = dict(prog)
        prog["active_slot"] = {
            "slot_id": slot.id,
            "requires_verify": False,
        }
    return AndroidRunArgs(
        goal=slot.goal,
        max_steps=slot.max_steps,
        tree_hints=list(slot.hints),
        success_check=dict(slot.done_when or {}),
        progress=prog,
        package=slot.package if use_package else None,
        cold_start=bool(slot.cold_start and use_package),
        omit_package=not use_package,
        slot_id=slot.id,
        slots_path="",
    )


def _ui_blob(ui: dict[str, Any] | str | None) -> str:
    if ui is None:
        return ""
    if isinstance(ui, str):
        return ui
    for key in ("blob", "screen_digest", "digest", "summary"):
        val = ui.get(key)
        if isinstance(val, str) and val.strip():
            return val
    labels = ui.get("labels") or ui.get("label_index") or []
    if isinstance(labels, list):
        parts: list[str] = []
        for item in labels:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                t = item.get("text") or item.get("label") or ""
                if t:
                    parts.append(str(t))
        if parts:
            return "\n".join(parts)
    return ""


def normalize_ui_snapshot(ui: dict[str, Any] | str | None) -> dict[str, Any]:
    """Chrome predicates for ``pick_affordance`` (Host or mau digest)."""
    blob = _ui_blob(ui)
    sheet = False
    searchbox = False
    sku2_visible: bool | None = None
    sku2_absent = False
    if isinstance(ui, dict):
        if "sheet_open" in ui:
            sheet = bool(ui.get("sheet_open"))
        else:
            sheet = is_spec_sheet_open(blob)
        if "searchbox_open" in ui:
            searchbox = bool(ui.get("searchbox_open"))
        else:
            searchbox = "请输入商品名" in blob
        if "sku2_visible" in ui:
            raw = ui.get("sku2_visible")
            if raw is None:
                sku2_visible = None
            else:
                sku2_visible = bool(raw)
        if ui.get("sku2_absent") is True:
            sku2_absent = True
            sku2_visible = False
    else:
        sheet = is_spec_sheet_open(blob)
        searchbox = "请输入商品名" in blob
    return {
        "blob": blob,
        "sheet_open": sheet,
        "searchbox_open": searchbox,
        "sku2_visible": sku2_visible,
        "sku2_absent": sku2_absent,
    }


def _needles_visible(blob: str, needles: Sequence[str]) -> bool:
    b = blob or ""
    for n in needles:
        lab = str(n).strip()
        if lab and lab in b:
            return True
    return False


def _slot_kind(slot: SlotSpec) -> str:
    sid = (slot.id or "").lower()
    goal = slot.goal or ""
    if sid.startswith("a1") or "open_search" in sid or (
        "顶栏" in goal and "搜索" in goal
    ):
        return "a1"
    if sid.startswith("a") and ("enter" in sid or "打开" in goal[:12]):
        return "a"
    if sid.startswith("c") or "第2" in goal or "第二" in goal:
        return "c"
    if sid.startswith("d") or "verify" in sid:
        return "d"
    if sid.startswith("b"):
        return "b"
    return "other"


def _candidate_by_id(slot: SlotSpec, aff: str) -> dict[str, Any] | None:
    for c in slot.candidates:
        cid = str(c.get("id") or c.get("affordance") or "").strip()
        if cid == aff:
            return c
    return None


def pick_affordance(
    slot: SlotSpec,
    ui: dict[str, Any] | str | None = None,
    *,
    sku2_needles: Sequence[str] | None = None,
) -> str:
    """Pick the single default affordance for this gun (Phase AF Y-thin).

    C decision table (chrome only; needles from Host):
    sheet → dismiss_sheet (or confirm_add if candidate says so);
    SKU2 visible → list_tap;
    SKU2 absent → type_replace;
    unknown → need_find (Host must find, not fire android_run).
    """
    snap = normalize_ui_snapshot(ui)
    kind = _slot_kind(slot)
    needles = [str(x).strip() for x in (sku2_needles or []) if str(x).strip()]
    if not needles and kind == "c":
        # Prefer non-chrome hints as SKU2 needles (Host slot data).
        chrome = {"选规格", "加入购物车", "选好了", "搜索", "请输入商品名"}
        needles = [h for h in slot.hints if h and h not in chrome]

    if kind == "a1":
        if snap["searchbox_open"]:
            return AFF_OPEN_SEARCH  # skip/early GOAL path
        return AFF_OPEN_SEARCH
    if kind == "a":
        # Fixed arrive: 外卖频道 → 顶栏搜品牌 → 点店卡 (forbid kingkong/promo).
        blob = snap["blob"]
        strong = ("请输入商品名" in blob and "请输入商家或商品名称" not in blob) or (
            "商家背景墙" in blob and ("外送" in blob or "自取" in blob)
        )
        if strong:
            return AFF_ENTER_STORE
        if "请输入商家或商品名称" in blob or (
            "特价饮品" not in blob and "起送" in blob and _candidate_by_id(slot, AFF_ENTER_STORE)
        ):
            # Waimai feed / brand-result list: top-bar type then tap store row.
            chrome = {
                "外卖",
                "搜索",
                "请输入商家或商品名称",
                "起送",
                "选规格",
                "加入购物车",
            }
            brand_needles = [h for h in slot.hints if h and h not in chrome]
            on_results = bool(
                brand_needles
                and _needles_visible(blob, brand_needles)
                and "起送" in blob
                and "特价饮品" not in blob
                and "请输入商家或商品名称" not in blob
            )
            if on_results and _candidate_by_id(slot, AFF_ENTER_STORE):
                return AFF_ENTER_STORE
            if _candidate_by_id(slot, AFF_BRAND_TOPBAR_SEARCH):
                return AFF_BRAND_TOPBAR_SEARCH
        if "外卖" in blob and "请输入商家或商品名称" not in blob:
            if _candidate_by_id(slot, AFF_WAIMAI_CHANNEL):
                return AFF_WAIMAI_CHANNEL
        if _candidate_by_id(slot, AFF_BRAND_TOPBAR_SEARCH):
            return AFF_BRAND_TOPBAR_SEARCH
        return AFF_ENTER_STORE
    if kind == "d":
        return AFF_VERIFY_CART
    if kind == "b":
        if snap["sheet_open"] and _candidate_by_id(slot, AFF_CONFIRM_ADD):
            return AFF_CONFIRM_ADD
        return AFF_ACQUIRE_SKU

    if kind == "c":
        if snap["sheet_open"]:
            # Residual sheet after B: dismiss first (list-first); confirm_add only if no dismiss cand.
            if _candidate_by_id(slot, AFF_DISMISS_SHEET) or not _candidate_by_id(
                slot, AFF_CONFIRM_ADD
            ):
                return AFF_DISMISS_SHEET
            return AFF_CONFIRM_ADD
        visible = snap["sku2_visible"]
        # Auto-detect only positive hits — miss ≠ ABSENT (avoid AE7 false type_replace).
        if visible is None and needles and snap["blob"] and _needles_visible(
            snap["blob"], needles
        ):
            visible = True
        if snap["sku2_absent"] or visible is False:
            return AFF_TYPE_REPLACE
        if visible is True:
            return AFF_LIST_TAP
        return AFF_NEED_FIND

    if slot.affordances:
        return str(slot.affordances[0])
    return AFF_ACQUIRE_SKU


def _stage_overrides_for_affordance(
    slot: SlotSpec,
    aff: str,
    *,
    sku2_needles: Sequence[str] | None = None,
) -> tuple[str, list[str], dict[str, Any]]:
    """goal, hints, success_check overrides from candidates or Y-thin templates."""
    cand = _candidate_by_id(slot, aff)
    if cand:
        goal = str(cand.get("goal") or slot.goal)
        hints = cand.get("hints") or cand.get("tree_hints") or slot.hints
        if isinstance(hints, str):
            hints = [p.strip() for p in hints.split(",") if p.strip()]
        success = cand.get("done_when") or cand.get("success_check") or slot.done_when
        if not isinstance(success, dict):
            success = dict(slot.done_when or {})
        return goal, [str(x).strip() for x in hints if str(x).strip()], dict(success)

    needles = [str(x).strip() for x in (sku2_needles or []) if str(x).strip()]
    if not needles:
        chrome = {"选规格", "加入购物车", "选好了", "搜索", "请输入商品名"}
        needles = [h for h in slot.hints if h and h not in chrome]
    sku = needles[0] if needles else "目标商品"

    if aff == AFF_DISMISS_SHEET:
        return (
            "规格弹层仍开：关掉弹层（勿点去结算/支付），露出店内列表后停。不要改搜。",
            ["关闭", "选规格"],
            dict(slot.done_when or {}),
        )
    if aff == AFF_LIST_TAP:
        return (
            f"同一店内列表已见「{sku}」：直接点其「选规格」→「加入购物车」。"
            f"不要改搜、不要回搜重进。成功须见「已添加2件」。不要支付。",
            [sku, "选规格", "加入购物车"],
            dict(slot.done_when or {}),
        )
    if aff == AFF_TYPE_REPLACE:
        return (
            f"店内确认「{sku}」ABSENT 后一枪改搜该品 →「选规格」→「加入购物车」。"
            f"成功须「已添加2件」。不要支付。",
            [sku, "请输入商品名", "选规格", "加入购物车"],
            dict(slot.done_when or {}),
        )
    if aff == AFF_CONFIRM_ADD:
        return (
            "规格弹层已开：只点「加入购物车/选好了」，直到「已添加N件」。不要改搜。",
            ["加入购物车", "选好了"],
            dict(slot.done_when or {}),
        )
    if aff == AFF_NEED_FIND:
        return (
            slot.goal,
            list(slot.hints),
            dict(slot.done_when or {}),
        )
    if aff == AFF_WAIMAI_CHANNEL:
        return (
            "点首页「外卖」进入美团外卖频道，直到顶栏出现「请输入商家或商品名称」。"
            "不要点金刚分类、特价饮品、运营大卡或拼单。不要支付。",
            ["外卖", "请输入商家或商品名称"],
            {
                "package": (slot.done_when or {}).get("package") or slot.package,
                "labels_any": ["请输入商家或商品名称"],
                "forbid_labels": ["立即支付", "确认支付", "特价饮品"],
            },
        )
    if aff == AFF_BRAND_TOPBAR_SEARCH:
        chrome = {
            "外卖",
            "搜索",
            "请输入商家或商品名称",
            "起送",
            "选规格",
            "加入购物车",
        }
        brand_needles = [h for h in (sku2_needles or []) if str(h).strip()]
        if not brand_needles:
            brand_needles = [h for h in slot.hints if h and h not in chrome]
        brand = brand_needles[0] if brand_needles else "目标品牌"
        # f3n: bare 起送/品牌( on waimai feed is vacuous — forbid kingkong/feed chrome
        # and in-store arrive labels (those belong to enter_store only).
        return (
            f"外卖页只点顶栏「请输入商家或商品名称」，输入「{brand}」并搜索；"
            f"须见搜结果店列「{brand}(…店)」后停。附近商家 feed 的起送/店名不算搜成。"
            f"禁止金刚分类/特价饮品/运营大卡/拼单。不要进店、不要支付。"
            f"不要以请输入商品名/商家背景墙为本枪成功。",
            ["请输入商家或商品名称", brand],
            {
                "package": (slot.done_when or {}).get("package") or slot.package,
                "labels_any": [f"{brand}("],
                "forbid_labels": [
                    "立即支付",
                    "确认支付",
                    "特价饮品",
                    "请输入商家或商品名称",
                    "美食",
                    "拼好饭",
                    "限时秒杀",
                    "猜你想搜",
                    "请输入商品名",
                    "商家背景墙",
                ],
            },
        )
    if aff == AFF_ENTER_STORE:
        chrome = {
            "外卖",
            "搜索",
            "请输入商家或商品名称",
            "起送",
            "选规格",
            "加入购物车",
        }
        brand_needles = [h for h in (sku2_needles or []) if str(h).strip()]
        if not brand_needles:
            brand_needles = [h for h in slot.hints if h and h not in chrome]
        brand = brand_needles[0] if brand_needles else "目标品牌"
        return (
            f"在顶栏搜「{brand}」的店列中点任意一家「{brand}(…店)」进店；"
            f"须见「请输入商品名」或「商家背景墙」+「外送/自取」。不要点金刚/特价饮品/拼单。不要支付。",
            [brand, f"{brand}("] if brand != "目标品牌" else [brand],
            dict(slot.done_when or {}),
        )
    return slot.goal, list(slot.hints), dict(slot.done_when or {})


def build_stage_from_ui(
    slot: SlotSpec,
    ui: dict[str, Any] | str | None = None,
    progress: dict[str, Any] | None = None,
    *,
    sku2_needles: Sequence[str] | None = None,
    affordance: str | None = None,
    force_package: bool = False,
) -> AndroidRunArgs:
    """Y-thin stage builder: ``pick_affordance`` then narrow goal/hints (replace).

    If affordance is ``need_find``, Host should call ``find`` and **not** fire
    ``android_run`` until SKU2 visibility is known (args still returned for peek).
    """
    aff = affordance or pick_affordance(slot, ui, sku2_needles=sku2_needles)
    goal, hints, success = _stage_overrides_for_affordance(
        slot, aff, sku2_needles=sku2_needles
    )
    base = build_android_run_args(slot, progress, force_package=force_package)
    base.goal = goal
    base.tree_hints = list(hints)
    base.success_check = dict(success)
    return base


def host_step_from_ui(
    graph: SlotGraph | list[SlotSpec],
    progress: dict[str, Any] | None = None,
    ui: dict[str, Any] | str | None = None,
    *,
    sku2_needles: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Convenience: next slot + pick_affordance + build_stage_from_ui."""
    slot = next_slot(graph, progress)
    if slot is None:
        return {
            "done": True,
            "slot": None,
            "args": None,
            "affordance": None,
            "progress": normalize_progress(progress),
        }
    aff = pick_affordance(slot, ui, sku2_needles=sku2_needles)
    args = build_stage_from_ui(
        slot, ui, progress, sku2_needles=sku2_needles, affordance=aff
    )
    return {
        "done": False,
        "slot": slot.to_dict(),
        "args": args.to_dict(),
        "affordance": aff,
        "fire_android_run": aff != AFF_NEED_FIND,
        "progress": normalize_progress(progress),
    }


def slots_from_plan_stages(
    stages: list[dict[str, Any]],
    *,
    linear_depends: bool = True,
) -> list[SlotSpec]:
    """Convert ``android_run_plan`` stages → SlotSpecs (optional linear depends_on)."""
    out: list[SlotSpec] = []
    prev_id = ""
    for raw in stages:
        if not isinstance(raw, dict):
            continue
        data = dict(raw)
        if linear_depends and prev_id and "depends_on" not in data:
            data["depends_on"] = [prev_id]
        # Map plan field names
        if "done_when" not in data and "success_check" in data:
            data["done_when"] = data.get("success_check")
        if "hints" not in data and "tree_hints" in data:
            data["hints"] = data.get("tree_hints")
        slot = SlotSpec.from_mapping(data)
        out.append(slot)
        prev_id = slot.id
    return out


def load_slot_graph(path: str | Path) -> SlotGraph:
    """Load a SlotGraph JSON (``slots`` array) or a run-plan JSON (``stages``)."""
    p = Path(path)
    raw = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"slot graph must be a JSON object: {p}")
    gid = str(raw.get("id") or p.stem)
    desc = str(raw.get("description") or "")
    if isinstance(raw.get("slots"), list):
        slots = [SlotSpec.from_mapping(x) for x in raw["slots"] if isinstance(x, dict)]
    elif isinstance(raw.get("stages"), list):
        slots = slots_from_plan_stages(raw["stages"], linear_depends=True)
    else:
        raise ValueError(f"no slots/stages in {p}")
    return SlotGraph(id=gid, slots=slots, description=desc)


def host_step(
    graph: SlotGraph | list[SlotSpec],
    progress: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Convenience: ``{slot, args, done}`` for the next Host MCP call."""
    slot = next_slot(graph, progress)
    if slot is None:
        return {
            "done": True,
            "slot": None,
            "args": None,
            "progress": normalize_progress(progress),
        }
    args = build_android_run_args(slot, progress)
    return {
        "done": False,
        "slot": slot.to_dict(),
        "args": args.to_dict(),
        "progress": normalize_progress(progress),
    }


def suggested_find_needles(slot: SlotSpec) -> list[str]:
    """Labels Host should ``find`` before the next short run / after STUCK."""
    dw = slot.done_when or {}
    out: list[str] = []
    seen: set[str] = set()
    for key in ("labels_all", "labels_any"):
        raw = dw.get(key) or []
        if isinstance(raw, str):
            raw = [p.strip() for p in raw.split(",") if p.strip()]
        for item in raw:
            lab = str(item).strip()
            if lab and lab not in seen:
                seen.add(lab)
                out.append(lab)
    return out


def slot_peek(
    graph: SlotGraph | list[SlotSpec],
    progress: dict[str, Any] | None = None,
    *,
    slots_path: str = "",
) -> dict[str, Any]:
    """Phase P4 / O3: next-slot args + suggested ``find`` needles (read-only).

    After STUCK / TIME_BUDGET: Host should ``find(suggested_find)``, replace
    ``tree_hints`` if the page is wrong, then short ``android_run`` from ``args``.
    Phase AG7: sanitizes handwritten unverified ``completed_slots`` first.
    """
    prog, sanitize_warnings = sanitize_progress_for_slots(progress, graph)
    pending = str(prog.get("pending_verify") or "").strip()
    step = host_step(graph, prog)
    if step.get("done"):
        tip = "All slots complete — verify with find then stop-before-pay."
        if sanitize_warnings:
            tip = sanitize_warnings[0] + " | " + tip
        return {
            **step,
            "progress": prog,
            "suggested_find": [],
            "warnings": sanitize_warnings,
            "tip": tip,
        }
    if pending:
        tip = (
            f"Phase AG7: pending_verify={pending} — call commit_slot "
            f"(or verify_cart then commit_slot) before next android_run / next_slot."
        )
        if sanitize_warnings:
            tip = sanitize_warnings[0] + " | " + tip
        args_raw = step.get("args")
        if isinstance(args_raw, dict) and slots_path:
            args_raw = dict(args_raw)
            args_raw["slots_path"] = slots_path
            mcp = dict(args_raw.get("mcp_arguments") or {})
            mcp["slots_path"] = slots_path
            if args_raw.get("slot_id"):
                mcp["slot_id"] = args_raw["slot_id"]
            args_raw["mcp_arguments"] = mcp
            step = {**step, "args": args_raw}
        return {
            **step,
            "progress": prog,
            "suggested_find": [],
            "warnings": sanitize_warnings,
            "tip": tip,
        }
    slot_raw = step.get("slot") or {}
    # Rebuild SlotSpec for needle helper (slot dict already normalized).
    slot = SlotSpec.from_mapping(slot_raw) if isinstance(slot_raw, dict) else None
    needles = suggested_find_needles(slot) if slot else []
    tip = (
        "Phase AG7: prefer android_run(slot_id=…, slots_path=…) or echo "
        "args.mcp_arguments (incl. slot_id). After GOAL with needs_verify → "
        "commit_slot before next_slot. After STUCK/TIME_BUDGET: find → "
        "replace hints → short resume."
    )
    if sanitize_warnings:
        tip = sanitize_warnings[0] + " | " + tip
    if slot is not None:
        args_obj = build_android_run_args(slot, prog)
        if slots_path:
            args_obj.slots_path = slots_path
        step = {**step, "args": args_obj.to_dict(), "progress": prog}
    return {
        **step,
        "progress": prog,
        "suggested_find": needles,
        "warnings": sanitize_warnings,
        "tip": tip,
    }
