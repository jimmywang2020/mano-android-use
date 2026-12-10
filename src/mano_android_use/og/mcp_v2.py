"""M3: 2.0 MCP tool surface — bound ``og_run`` / ``og_inspect`` vs unbound ``debug_act``.

Keeps dual-channel isolation:
- Main channel (``og_run``): every device act is ``bound: true`` (via Pick/cycle).
- Debug channel (``debug_act``): every act is ``unbound: true`` and bumps
  ``ledger.unbound_count`` (violation KPI for M4).

Journal events:
- ``og_transition`` — before/after/delta/witness for bound steps
- ``og_debug_act`` — unbound acts with ``unbound: true``
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from mano_android_use.apply_action import VIA_L0_DIRECT
from mano_android_use.og.cycle import Limits, run_cycle
from mano_android_use.og.guard import guard
from mano_android_use.og.ledger import Ledger
from mano_android_use.og.profile import Profile, load_profile_by_id
from mano_android_use.og.project import StoreContext, project_xml
from mano_android_use.og.taskspec import CompiledTask, TaskSpecError, compile_taskspec

VIA_OG_RUN = "og_run"
CHANNEL_BOUND = "og_run"
CHANNEL_DEBUG = "debug"


def _profiles_root() -> Path:
    return Path(__file__).resolve().parents[3] / "profiles"


def _density_of(session: Any) -> float:
    fp = getattr(session, "fingerprint", None)
    if fp is not None and getattr(fp, "density", None):
        return float(fp.density)
    # Fall back to a fresh fingerprint read when begin_run has not run yet.
    try:
        from mano_android_use.device_fingerprint import read_fingerprint

        fresh = read_fingerprint(session.adb, session.serial)
        session.fingerprint = fresh
        return float(fresh.density)
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"device density required for og (2i): {exc}") from exc


@dataclass
class OgRuntime:
    """Per-MCP-process 2.0 state (Ledger + store context across short calls)."""

    ledger: Ledger | None = None
    compiled: CompiledTask | None = None
    profile: Profile | None = None
    ctx: StoreContext = field(default_factory=StoreContext)
    taskspec: dict[str, Any] | None = None


_RUNTIME = OgRuntime()


def get_runtime() -> OgRuntime:
    return _RUNTIME


def reset_runtime() -> None:
    global _RUNTIME
    _RUNTIME = OgRuntime()


class SessionDevice:
    """Adapt ``DeviceSession`` to the og ``Device`` protocol (bound channel)."""

    def __init__(self, session: Any, *, via: str = VIA_OG_RUN) -> None:
        self.session = session
        self.via = via

    def dump(self) -> str:
        self.session.observe(
            detail="tree",
            max_nodes=120,
            bump_step=False,
            capture_mode="tree",
        )
        return getattr(self.session, "last_xml", "") or ""

    def screenshot(self) -> str:
        obs = self.session.observe(
            detail="screenshot",
            max_nodes=40,
            bump_step=False,
            capture_mode="shot",
        )
        return str(obs.get("screenshot_path") or "")

    def tap(self, x: int, y: int) -> None:
        self.session.tap(int(x), int(y), semantic_hint="og_run", via=self.via)

    # Only a model-chosen scroll or text entry uses these; the session's safety check applies to both.
    def swipe(self, x1: int, y1: int, x2: int, y2: int) -> None:
        self.session.swipe(int(x1), int(y1), int(x2), int(y2), semantic_hint="og_run", via=self.via)

    def type_text(self, text: str) -> None:
        self.session.type_text(str(text), semantic_hint="og_run", via=self.via)


def _load_taskspec(
    *,
    taskspec_json: str = "",
    taskspec_path: str = "",
) -> dict[str, Any]:
    if taskspec_json.strip():
        data = json.loads(taskspec_json)
        if not isinstance(data, dict):
            raise TaskSpecError("invalid", ["taskspec_json must be an object"])
        return data
    path = Path(taskspec_path.strip())
    if not path.is_file():
        root = Path(__file__).resolve().parents[3]
        alt = root / taskspec_path.strip()
        path = alt if alt.is_file() else path
    if not path.is_file():
        raise TaskSpecError("invalid", [f"taskspec_path not found: {taskspec_path!r}"])
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise TaskSpecError("invalid", ["taskspec file must contain a JSON object"])
    return data


def _ensure_compiled(
    *,
    taskspec_json: str = "",
    taskspec_path: str = "",
    reuse: bool = True,
) -> CompiledTask:
    rt = get_runtime()
    if reuse and rt.compiled is not None and not (taskspec_json.strip() or taskspec_path.strip()):
        return rt.compiled
    spec = _load_taskspec(taskspec_json=taskspec_json, taskspec_path=taskspec_path)
    app_id = str((spec.get("app") or {}).get("id") or "").strip()
    if not app_id:
        raise TaskSpecError("invalid", ["app.id is required"])
    profile = load_profile_by_id(app_id, _profiles_root())
    compiled = compile_taskspec(spec, profile)
    rt.taskspec = spec
    rt.compiled = compiled
    rt.profile = profile
    rt.ledger = compiled.ledger
    rt.ctx = StoreContext()
    return compiled


def og_inspect(
    session: Any,
    *,
    taskspec_json: str = "",
    taskspec_path: str = "",
) -> dict[str, Any]:
    """Sense + project + guard (+ evaluate if a Ledger is loaded). Read-only."""
    rt = get_runtime()
    if taskspec_json.strip() or taskspec_path.strip() or rt.ledger is None:
        try:
            _ensure_compiled(
                taskspec_json=taskspec_json,
                taskspec_path=taskspec_path,
                reuse=False,
            )
        except TaskSpecError as exc:
            return {
                "ok": False,
                "status": "ERROR",
                "reason": f"taskspec:{exc.code}",
                "problems": list(exc.problems),
            }
    assert rt.ledger is not None and rt.profile is not None
    density = _density_of(session)
    device = SessionDevice(session)
    xml = device.dump()
    obs = project_xml(xml, rt.profile, density=density)
    rt.ctx.observe(obs)
    dec = guard(obs, rt.ledger, reobserve_done=True)
    from mano_android_use.og.cycle import cart_attributable, frame_facts, ingest
    from mano_android_use.og.guard import VERDICT_PROCEED

    events: list[str] = []
    eval_out: dict[str, Any] | None = None
    if dec.verdict == VERDICT_PROCEED:
        events = ingest(obs, rt.ledger, rt.ctx)
        res = rt.ledger.evaluate(frame_facts(obs, rt.ledger, rt.ctx))
        eval_out = {
            "done": res.done,
            "hard_ok": res.hard_ok,
            "predicates": dict(res.predicates),
            "forbid_triggered": list(res.forbid_triggered),
            "halt": res.halt,
            "cart_attributable": cart_attributable(rt.ledger, rt.ctx),
        }
    return {
        "ok": True,
        "status": "OK",
        "channel": CHANNEL_BOUND,
        "surface": obs.surface,
        "verdict": dec.verdict,
        "reason": dec.reason,
        "ingest": events,
        "evaluate": eval_out,
        "store_context": {"branch": rt.ctx.branch},
        "ledger": {
            "seq": rt.ledger.seq,
            "locked": rt.ledger.bind.locked.to_dict() if rt.ledger.bind.locked else None,
            "witnesses": {k: w.to_dict() for k, w in rt.ledger.witnesses.items()},
            "violations": {
                "unbound_count": rt.ledger.unbound_count,
                "forbid_hits": len(rt.ledger.forbid_hits),
            },
        },
        "run_id": getattr(session, "run_id", None),
    }


def og_run(
    session: Any,
    *,
    taskspec_json: str = "",
    taskspec_path: str = "",
    max_steps: int | None = None,
    max_wall_s: float | None = None,
    new_run: bool = False,
    policy_factory: Callable[[Any], Any] | None = None,
) -> dict[str, Any]:
    """Bound main channel: compile TaskSpec (optional) and drive ``run_cycle``.

    ``policy_factory(session)`` is called once the run is open (so it may use ``session.run_dir``) and returns
    an object with ``.policy`` (a ``Policy`` or None for the default) and ``.summary()``; the summary is
    reported under ``"policy"``.
    """
    t0 = time.perf_counter()
    try:
        compiled = _ensure_compiled(
            taskspec_json=taskspec_json,
            taskspec_path=taskspec_path,
            reuse=not (taskspec_json.strip() or taskspec_path.strip()),
        )
    except TaskSpecError as exc:
        return {
            "ok": False,
            "status": "ERROR",
            "reason": f"taskspec:{exc.code}",
            "problems": list(exc.problems),
        }
    rt = get_runtime()
    assert rt.ledger is not None and rt.profile is not None

    if new_run and hasattr(session, "begin_run"):
        session.begin_run()
    elif hasattr(session, "note_android_run_begin"):
        session.note_android_run_begin()

    density = _density_of(session)
    limits = compiled.limits
    if max_steps is not None or max_wall_s is not None:
        limits = Limits(
            max_steps=int(max_steps) if max_steps is not None else limits.max_steps,
            max_wall_s=float(max_wall_s) if max_wall_s is not None else limits.max_wall_s,
        )

    transitions: list[dict[str, Any]] = []

    def _on_transition(row: dict[str, Any]) -> None:
        transitions.append(row)
        session.log_event({"event": "og_transition", **row})

    session.log_event(
        {
            "event": "og_run_start",
            "channel": CHANNEL_BOUND,
            "intent": compiled.intent,
            "package": compiled.package,
            "limits": {"max_steps": limits.max_steps, "max_wall_s": limits.max_wall_s},
        }
    )

    device = SessionDevice(session, via=VIA_OG_RUN)
    built = policy_factory(session) if policy_factory is not None else None
    result = run_cycle(
        device,
        rt.ledger,
        profile=rt.profile,
        density=density,
        limits=limits,
        ctx=rt.ctx,
        on_transition=_on_transition,
        on_event=session.log_event,  # og_policy_* / og_assess / og_candidates rows
        policy=getattr(built, "policy", None),
        intent=compiled.intent,
    )
    wall_ms = max(0, int((time.perf_counter() - t0) * 1000))
    session.log_event(
        {
            "event": "og_run_stop",
            "status": result.status,
            "reason": result.reason,
            "channel": CHANNEL_BOUND,
            "unbound_count": rt.ledger.unbound_count,
            "forbid_hits": len(rt.ledger.forbid_hits),
            "wall_ms": wall_ms,
        }
    )
    # All main-channel acts must be bound.
    unbound_in_steps = [s for s in result.steps if s.get("bound") is False]
    return {
        "ok": result.status in {"DONE", "HANDOFF", "NO_ACTION"},
        "status": result.status,
        "reason": result.reason,
        "channel": CHANNEL_BOUND,
        "steps": result.steps,
        "transitions": transitions,
        "wall_ms": wall_ms,
        "intent": compiled.intent,
        "ledger": {
            "seq": rt.ledger.seq,
            "locked": rt.ledger.bind.locked.to_dict() if rt.ledger.bind.locked else None,
            "witnesses": {k: w.to_dict() for k, w in rt.ledger.witnesses.items()},
            "violations": {
                "unbound_count": rt.ledger.unbound_count,
                "forbid_hits": len(rt.ledger.forbid_hits),
                "repairs_used": rt.ledger.repairs_used,
            },
        },
        "run_id": getattr(session, "run_id", None),
        "run_dir": str(getattr(session, "run_dir", "") or ""),
        "isolation_ok": len(unbound_in_steps) == 0,
        **({"policy": built.summary()} if built is not None else {}),
    }


def debug_act(
    session: Any,
    *,
    kind: str = "tap",
    x: int = 0,
    y: int = 0,
    text: str = "",
    note: str = "",
) -> dict[str, Any]:
    """Debug channel: Host L0 that **must** record ``unbound: true`` on the Ledger."""
    rt = get_runtime()
    if rt.ledger is None:
        return {
            "ok": False,
            "status": "ERROR",
            "reason": "no Ledger loaded — call og_inspect/og_run with a taskspec first",
            "unbound": True,
            "channel": CHANNEL_DEBUG,
        }
    kind_l = (kind or "tap").strip().lower()
    before_seq = rt.ledger.seq
    before_unbound = rt.ledger.unbound_count
    rt.ledger.record_unbound(note or f"{kind_l}:{x},{y}")

    exec_out: dict[str, Any]
    if kind_l == "tap":
        exec_out = session.tap(
            int(x),
            int(y),
            semantic_hint=note or "debug_act",
            via=VIA_L0_DIRECT,
            force_l0=True,
        )
    elif kind_l == "type":
        exec_out = session.type_text(
            text,
            semantic_hint=note or "debug_act",
            via=VIA_L0_DIRECT,
            force_l0=True,
        )
    elif kind_l in {"back", "home", "enter"}:
        exec_out = session.press(
            kind_l,
            via=VIA_L0_DIRECT,
            force_l0=True,
        )
    else:
        return {
            "ok": False,
            "status": "ERROR",
            "reason": f"unsupported debug_act kind={kind_l!r}",
            "unbound": True,
            "channel": CHANNEL_DEBUG,
        }

    row = {
        "event": "og_debug_act",
        "channel": CHANNEL_DEBUG,
        "unbound": True,
        "bound": False,
        "kind": kind_l,
        "xy": [int(x), int(y)] if kind_l == "tap" else None,
        "text": text if kind_l == "type" else None,
        "note": note,
        "before_seq": before_seq,
        "after_seq": rt.ledger.seq,
        "unbound_count": rt.ledger.unbound_count,
        "execution": exec_out,
    }
    session.log_event(row)
    return {
        "ok": bool(exec_out.get("ok")),
        "status": "UNBOUND_ACT",
        "unbound": True,
        "bound": False,
        "channel": CHANNEL_DEBUG,
        "kind": kind_l,
        "unbound_count": rt.ledger.unbound_count,
        "unbound_delta": rt.ledger.unbound_count - before_unbound,
        "execution": exec_out,
        "run_id": getattr(session, "run_id", None),
    }
