"""L0 DeviceSession: mano ADB observe/act/journal without requiring a Pack."""

from __future__ import annotations

import json
import os
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from mano.adb_executor import Adb, execute_action, find_adb
from mano.errors import ManoError
from mano.media import png_size
from mano.observation import capture_observation
from mano.text_input import OpenAtxAdbKeyboardBackend

from .apply_action import VIA_L0_DIRECT
from .device_fingerprint import DeviceFingerprint, FingerprintError, read_fingerprint
from .display import ensure_awake, screen_state
from .observe_backend import (
    ENV_OBSERVE_BACKEND,
    U2ObserveBackend,
    probe_u2,
    resolve_backend,
    unique_attachment,
)
from .orchestration_gate import (
    DEFAULT_L0_AFTER_STUCK_QUOTA,
    EVENT_GATE_ARM,
    EVENT_GATE_DISARM,
    EVENT_L0_BLOCKED,
    EVENT_L0_FORCE,
    STATUS_STUCK,
    blocked_payload,
)
from .safety import SafetyDecision, SafetyGateway
from .tips import build_tips
from .trace_ops import active_tracer, forward_event, trace_ui_refresh, traced_device
from .trace_report import EVENT_L0_STEP, build_step_span
from .tracing import (
    LEGACY_JOURNAL,
    current_run,
    new_thread_id,
    new_trace_id,
    normalize_legacy_row,
    read_trace_records,
    resolve_traces_root,
    trace_dir_for,
    validate_thread_id,
)
from .tree import compact_nodes, find_by_text, summarize
from .uia_reap import reap_stale_uiautomator

# Phase Q2: skip redundant ui_dump before act when observe XML is still fresh.
# Wireless ADB often OOMs (exit 137) on a second dump seconds after full observe.
ENV_UI_REFRESH_MAX_AGE_MS = "MAU_UI_REFRESH_MAX_AGE_MS"
_DEFAULT_UI_REFRESH_MAX_AGE_MS = 8000


def _now_ms() -> int:
    return int(time.time() * 1000)


def _ui_refresh_max_age_ms() -> int:
    raw = (os.getenv(ENV_UI_REFRESH_MAX_AGE_MS) or "").strip()
    if not raw:
        return _DEFAULT_UI_REFRESH_MAX_AGE_MS
    try:
        return max(0, int(raw))
    except ValueError:
        return _DEFAULT_UI_REFRESH_MAX_AGE_MS


@dataclass
class DeviceSession:
    serial: str
    trace_dir: Path
    adb: Adb
    safety: SafetyGateway = field(default_factory=SafetyGateway)
    step: int = 0
    trace_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    last_xml: str = ""
    last_package: str = ""
    last_size: tuple[int, int] = (0, 0)
    # 2i: wm size/density read at begin_trace; None until the first run reads it.
    fingerprint: DeviceFingerprint | None = None
    _journal: list[dict[str, Any]] = field(default_factory=list)
    _u2: U2ObserveBackend | None = field(default=None, repr=False)
    _last_xml_ms: int = 0
    # Phase R: Host L0 after STUCK (MCP-process local; cleared on reload).
    last_run_status: str = ""
    _orch_gate_armed: bool = False
    _l0_after_stuck_remaining: int = 0
    traces_root: Path | None = None
    thread_id: str = ""
    _trace_open: bool = field(default=False, repr=False)
    _trace_claimed: bool = field(default=False, repr=False)
    _legacy_journal: bool = field(default=False, repr=False)

    def __post_init__(self) -> None:
        self.trace_dir = Path(self.trace_dir)
        if self.traces_root is not None:
            self.traces_root = Path(self.traces_root)
        elif self.thread_id and self.trace_dir.parent.name == self.thread_id:
            self.traces_root = self.trace_dir.parent.parent
        else:
            self.traces_root = self.trace_dir.parent
        self.thread_id = validate_thread_id(self.thread_id) if self.thread_id else new_thread_id()

    @classmethod
    def open(
        cls,
        serial: str | None = None,
        *,
        traces_root: Path | str | None = None,
        unicode_text: bool = True,
        safety: SafetyGateway | None = None,
    ) -> "DeviceSession":
        serial = serial or os.getenv("MANO_DEVICE_SERIAL", "").strip()
        if not serial:
            raise ManoError("MANO_DEVICE_SERIAL (or serial=) is required")
        # Touch adb early so doctor fails closed.
        find_adb()
        root = Path(traces_root) if traces_root else resolve_traces_root()
        thread_id = new_thread_id()
        trace_id = new_trace_id()
        trace_dir = trace_dir_for(root, thread_id, trace_id)
        trace_dir.mkdir(parents=True, exist_ok=True)
        text_backend = OpenAtxAdbKeyboardBackend() if unicode_text else None
        adb = Adb(serial, text_backend=text_backend)
        return cls(
            serial=serial,
            trace_dir=trace_dir,
            adb=adb,
            safety=safety or SafetyGateway(),
            trace_id=trace_id,
            traces_root=root,
            thread_id=thread_id,
        )

    def begin_trace(self, *, traces_root: Path | str | None = None) -> dict[str, Any]:
        """Open a fresh trace_id/trace_dir for the next android_run / plan.

        Keeps the ADB connection, safety gateway, and last observe cache so a
        warm resume does not force-stop the app. Prevents Host cost_report from
        accumulating prior MCP tasks that shared one long-lived session.
        """
        if self._trace_open and traces_root is None:
            # An entry wrapper already opened this call's trace dir.
            trace_id, trace_dir = self.trace_id, self.trace_dir
        else:
            if traces_root is not None:
                self.traces_root = Path(traces_root)
            trace_id, trace_dir = self._rotate_trace_dir()
        # Legacy event name; only og still writes journal.jsonl.
        self.disarm_orchestration_gate(reason="begin_run")
        self.log_event({"event": "begin_run", "run_id": trace_id, "run_dir": str(trace_dir)})
        self._refresh_fingerprint()
        return {"trace_id": trace_id, "trace_dir": str(trace_dir)}

    def _rotate_trace_dir(self) -> tuple[str, Path]:
        trace_id = new_trace_id()
        trace_dir = trace_dir_for(self.traces_root, self.thread_id, trace_id)
        trace_dir.mkdir(parents=True, exist_ok=True)
        self.trace_id = trace_id
        self.trace_dir = trace_dir
        self.step = 0
        self._journal = []
        return trace_id, trace_dir

    def open_trace(self) -> Path:
        """Switch to a fresh trace dir for one call.

        Leaves the STUCK→L0 gate and the cached device fingerprint untouched;
        only ``begin_trace`` resets those.
        """
        seed = (
            not self._trace_claimed
            and self.trace_dir.parent.parent == self.traces_root
            and not self._journal
            and self.trace_dir.is_dir()
            and not any(self.trace_dir.iterdir())
        )
        if not (seed and self.trace_dir.parent.name == self.thread_id):
            if seed:
                old = self.trace_dir
                try:
                    old.rmdir()
                    old.parent.rmdir()
                except OSError:
                    pass
            self._rotate_trace_dir()
        self._trace_claimed = True
        self._trace_open = True
        self._legacy_journal = False
        return self.trace_dir

    def close_trace(self) -> None:
        self._trace_open = False

    # Legacy aliases for the paused og channel only.
    @property
    def run_id(self) -> str:
        return self.trace_id

    @property
    def run_dir(self) -> Path:
        return self.trace_dir

    def use_legacy_journal(self) -> None:
        """og keeps writing journal.jsonl."""
        self._legacy_journal = True

    def begin_run(self, *, runs_root: Path | str | None = None) -> dict[str, Any]:
        self.use_legacy_journal()
        out = self.begin_trace(traces_root=runs_root)
        return {"run_id": out["trace_id"], "run_dir": out["trace_dir"]}

    def _refresh_fingerprint(self) -> None:
        """Read wm size/density for this run and journal it (2i).

        Raises FingerprintError when the device cannot be fingerprinted. There is
        no default size: a guessed density would silently change layout math (2h).
        """
        try:
            fp = read_fingerprint(self.adb, self.serial)
        except FingerprintError as exc:
            self.fingerprint = None
            self.log_event({"event": "device_fingerprint_error", "error": str(exc)[:300]})
            raise
        self.fingerprint = fp
        self.log_event({"event": "device_fingerprint", **fp.to_dict()})

    def disarm_orchestration_gate(self, *, reason: str = "") -> None:
        """Clear STUCK→L0 arm (new android_run or non-STUCK terminal)."""
        was = self._orch_gate_armed
        self._orch_gate_armed = False
        self._l0_after_stuck_remaining = 0
        if was or reason:
            self._log(
                {
                    "event": EVENT_GATE_DISARM,
                    "reason": reason or "disarm",
                    "was_armed": was,
                }
            )

    def arm_orchestration_gate_after_stuck(
        self, *, quota: int = DEFAULT_L0_AFTER_STUCK_QUOTA
    ) -> None:
        """Allow ``quota`` Host L0 taps after STUCK, then block."""
        self._orch_gate_armed = True
        self._l0_after_stuck_remaining = max(0, int(quota))
        self.last_run_status = STATUS_STUCK
        self._log(
            {
                "event": EVENT_GATE_ARM,
                "status": STATUS_STUCK,
                "remaining": self._l0_after_stuck_remaining,
            }
        )

    def note_android_run_begin(self) -> None:
        """Call at every ``android_run`` start (including ``new_trace=False`` stages)."""
        self.disarm_orchestration_gate(reason="android_run_begin")

    def note_android_run_terminal(self, status: str) -> None:
        """Arm only on STUCK; any other terminal disarms."""
        st = (status or "").strip()
        self.last_run_status = st
        if st == STATUS_STUCK:
            self.arm_orchestration_gate_after_stuck()
        else:
            self.disarm_orchestration_gate(reason=f"terminal:{st or 'unknown'}")

    def _l0_orchestration_gate(
        self,
        *,
        via: str | None,
        force_l0: bool = False,
        skip: bool = False,
    ) -> dict[str, Any] | None:
        """Return deny dict if Host L0 blocked; else None (may consume quota)."""
        if skip or via != VIA_L0_DIRECT:
            return None
        if not self._orch_gate_armed:
            return None
        if self._l0_after_stuck_remaining > 0:
            self._l0_after_stuck_remaining -= 1
            self._log(
                {
                    "event": "l0_after_stuck_consume",
                    "remaining": self._l0_after_stuck_remaining,
                    "force_l0": bool(force_l0),
                }
            )
            return None
        if force_l0:
            self._log({"event": EVENT_L0_FORCE, "remaining": 0})
            return None
        payload = blocked_payload(remaining=0)
        self._log({"event": EVENT_L0_BLOCKED, **payload})
        return payload

    def doctor(self) -> dict[str, Any]:
        adb_bin = find_adb()
        try:
            state = self.adb.shell("getprop", "ro.build.version.release")
            fg = self.adb.foreground_package()
            ok = True
            err = ""
        except Exception as exc:  # noqa: BLE001 — surface to host
            state, fg, ok, err = "", "", False, str(exc)[:500]
        fp_out: dict[str, Any] | None = None
        fp_err = ""
        try:
            fp_out = read_fingerprint(self.adb, self.serial).to_dict()
        except FingerprintError as exc:
            fp_err = str(exc)[:300]
        if fp_err:
            ok = False
            err = err or fp_err
        return {
            "ok": ok,
            "adb": adb_bin,
            "serial": self.serial,
            "android_release": state,
            "foreground": fg,
            "fingerprint": fp_out,
            "trace_dir": str(self.trace_dir),
            "trace_id": self.trace_id,
            "error": err or None,
        }

    def screen(self) -> dict[str, Any]:
        """Current display wakefulness (Consumer preflight)."""
        return screen_state(self.adb)

    def ensure_awake(self, *, auto_wake: bool = True) -> dict[str, Any]:
        """Wake once with KEYCODE_WAKEUP if asleep; does not unlock keyguard."""
        return ensure_awake(self.adb, auto_wake=auto_wake)

    def ready(self) -> dict[str, Any]:
        info = self.doctor()
        if not info["ok"]:
            info["ready"] = False
            info["tips"] = build_tips(include_playbook=True)
            return info
        info["screen"] = self.screen()
        # Optional unicode IME preflight — warn only.
        try:
            if self.adb.text_backend is None:
                info["text_backend"] = {
                    "available": False,
                    "unicode": False,
                    "reason": "unicode_text disabled for this session",
                }
            else:
                cap = self.adb.text_backend.preflight(self.adb)
                info["text_backend"] = {
                    "name": cap.name,
                    "available": cap.available,
                    "unicode": cap.unicode,
                    "reason": cap.reason,
                }
        except Exception as exc:  # noqa: BLE001
            info["text_backend"] = {"available": False, "reason": str(exc)[:300]}
        requested = resolve_backend()
        info["observe_backend"] = {"requested": requested, "available": True, "reason": ""}
        if requested == "u2":
            info["observe_backend"] = probe_u2(self.serial)
        info["tips"] = build_tips(
            screen=info.get("screen"),
            text_backend=info.get("text_backend"),
            observe_backend=info.get("observe_backend"),
            include_playbook=True,
        )
        # Device reachable counts as ready; IME/screen issues are tips, not hard fail.
        info["ready"] = True
        return info

    def _u2_backend(self) -> U2ObserveBackend:
        if self._u2 is None:
            self._u2 = U2ObserveBackend(self.serial)
        return self._u2

    def _capture_frame(self, adb: Adb, path: Path) -> tuple[int, int]:
        return adb.screenshot(path)

    @staticmethod
    def capture_mode_for_detail(detail: str) -> str:
        """Map host-facing detail to Core capture_observation mode."""
        d = (detail or "tree").strip().lower()
        if d == "tree":
            return "tree"
        if d == "screenshot":
            return "shot"
        return "full"  # both / unknown → full

    @traced_device("observe")
    def observe(
        self,
        *,
        detail: str = "tree",
        max_nodes: int = 80,
        bump_step: bool = True,
        capture_mode: str | None = None,
    ) -> dict[str, Any]:
        """Observe device.

        ``detail`` controls host payload *and* (unless ``capture_mode`` is set)
        Core capture cost: ``tree`` → dump only, ``screenshot`` → PNG only,
        ``both`` → full. Pass ``bump_step=False`` when upgrading the same logical
        step (e.g. tree gate then shot/full before VLM).
        """
        mode = (capture_mode or self.capture_mode_for_detail(detail)).strip().lower()
        if mode not in {"full", "tree", "shot"}:
            mode = "full"
        if bump_step:
            self.step += 1
        elif self.step <= 0:
            self.step = 1
        fallback = self.last_size if self.last_size[0] > 0 and self.last_size[1] > 0 else None
        requested = resolve_backend()
        observe_backend = "adb"
        u2_error = ""

        def _capture_adb(m: str):
            def _once():
                return capture_observation(
                    self.adb,
                    self.trace_dir,
                    self.step,
                    capture_frame=self._capture_frame,
                    mode=m,  # type: ignore[arg-type]
                    fallback_size=fallback,
                )

            try:
                return _once()
            except Exception as exc:  # noqa: BLE001
                if str(getattr(exc, "code", "") or "") != "UI_DUMP_KILLED":
                    raise
                # A killed dump can leave a shell-owned uiautomator holding the
                # UiAutomation registration; reap it once and retry this dump.
                reaped = reap_stale_uiautomator(self.adb)
                self._log(
                    {
                        "event": "uiautomator_reap",
                        "reaped": reaped,
                        "error": str(exc)[:160],
                    }
                )
                return _once()

        degrade_from = ""
        obs: Any = None
        if requested == "u2":
            try:
                obs = self._u2_backend().capture(
                    self.trace_dir,
                    self.step,
                    mode=mode,  # type: ignore[arg-type]
                    fallback_size=fallback,
                )
                observe_backend = "u2"
            except Exception as exc:  # noqa: BLE001 — always allow ADB fallback
                u2_error = str(exc)[:300]
                self._u2 = None
                self._log(
                    {
                        "event": "observe_backend_fallback",
                        "from_backend": "u2",
                        "to_backend": "adb",
                        "error": u2_error,
                        "env": ENV_OBSERVE_BACKEND,
                    }
                )
                observe_backend = "u2_fallback_adb"

        if obs is None:
            try:
                obs = _capture_adb(mode)
            except Exception as exc:  # noqa: BLE001 — dump spikes / OOM must fail fast or degrade
                err = str(exc)[:300]
                code = str(getattr(exc, "code", "") or "")
                # tree dump failed → shot (skip gate); full dump failed → shot then re-raise.
                if mode == "tree":
                    degrade_from = "tree"
                    self._log(
                        {
                            "event": "observe_degrade",
                            "from_mode": "tree",
                            "to_mode": "shot",
                            "error": err,
                            "code": code,
                        }
                    )
                    try:
                        obs = _capture_adb("shot")
                    except Exception as exc2:  # noqa: BLE001
                        raise ManoError(
                            f"observe dump failed (tree→shot): {exc2}"
                        ) from exc2
                elif mode == "full":
                    degrade_from = "full"
                    self._log(
                        {
                            "event": "observe_degrade",
                            "from_mode": "full",
                            "to_mode": "shot",
                            "error": err,
                            "code": code,
                        }
                    )
                    try:
                        obs = _capture_adb("shot")
                    except Exception as exc2:  # noqa: BLE001
                        raise ManoError(
                            f"observe dump failed (full→shot): {exc2}"
                        ) from exc2
                else:
                    raise ManoError(f"observe failed ({mode}): {err}") from exc
            if observe_backend != "u2_fallback_adb":
                observe_backend = "adb"

        # Partial modes must not wipe the other modality's last_* cache.
        if obs.xml:
            self.last_xml = obs.xml
            self._last_xml_ms = _now_ms()
        if obs.foreground:
            self.last_package = obs.foreground
        if obs.width > 0 and obs.height > 0:
            self.last_size = (obs.width, obs.height)
        # shot-only: new PNG may not match last_xml — mark summary stale so Host
        # does not treat channel/list chrome as live after L0 navigated elsewhere.
        xml_fresh = bool(obs.xml)
        xml_for_tree = obs.xml if obs.xml else self.last_xml
        summary_stale = bool(obs.xml_skipped) and (not xml_fresh) and bool(self.last_xml)
        package = obs.foreground or self.last_package
        nodes = (
            compact_nodes(xml_for_tree, max_nodes=max_nodes, package=package)
            if xml_for_tree
            else []
        )
        summary = summarize(package, nodes)
        danger = self.safety.screen_looks_dangerous(
            " ".join(
                str(n.get("text") or n.get("desc") or "") for n in nodes
            )
        )
        shot_name, xml_name = obs.screenshot, obs.xml_path
        run = current_run() if active_tracer(self) is not None else None
        if run is not None and run.name == "observe":
            shot_name = unique_attachment(self.trace_dir, shot_name, self.step, run.run_id)
            xml_name = unique_attachment(self.trace_dir, xml_name, self.step, run.run_id)
        shot_path = str(self.trace_dir / shot_name) if shot_name else ""
        xml_path = str(self.trace_dir / xml_name) if xml_name else ""
        breakdown = {
            "capture_mode": obs.capture_mode,
            "screenshot_ms": int(obs.screenshot_ms),
            "xml_ms": int(obs.xml_ms),
            "skew_ms": int(obs.skew_ms),
            "capture_attempt": int(obs.capture_attempt),
            "screenshot_skipped": bool(obs.screenshot_skipped),
            "xml_skipped": bool(obs.xml_skipped),
            "summary_stale": summary_stale,
            "observe_backend": observe_backend,
        }
        if degrade_from:
            breakdown["degraded_from"] = degrade_from
        if u2_error:
            breakdown["u2_error"] = u2_error
        payload: dict[str, Any] = {
            "step": self.step,
            "observation_id": obs.observation_id,
            "package": package,
            "stability": obs.stability,
            "size": [self.last_size[0], self.last_size[1]],
            "summary": summary,
            "summary_stale": summary_stale,
            "summary_source": "fresh_xml" if xml_fresh else ("last_xml" if xml_for_tree else "none"),
            "tree_compact": nodes,
            "safety": danger.to_dict(),
            "screenshot_path": shot_path,
            "xml_path": xml_path,
            "capture_mode": obs.capture_mode,
            "observe_backend": observe_backend,
            "observe_breakdown": breakdown,
        }
        if detail in {"screenshot", "both"} or mode in {"shot", "full"}:
            # Host-facing: path only by default; raw base64 is expensive — expose path.
            payload["screenshot_for_host"] = bool(shot_path)
            if shot_path:
                note = (
                    "Screenshot saved on disk for debugging; prefer android_run "
                    "(or propose_action for one-shot debug) instead of feeding PNG to the host model."
                )
                if summary_stale:
                    note += (
                        " summary_stale=true: PNG is new but a11y summary/tree still from "
                        "last_xml — use detail=both (or tree) after L0 before trusting labels."
                    )
                payload["note"] = note
        else:
            payload["screenshot_for_host"] = False
        self._log(
            {
                "event": "observe",
                "step": payload["step"],
                "package": payload["package"],
                "summary": payload["summary"],
                "summary_stale": summary_stale,
                "stability": payload["stability"],
                **breakdown,
            }
        )
        return payload

    def find(
        self, query: str, *, limit: int = 10, fresh: bool = True
    ) -> dict[str, Any]:
        """Substring search over a11y text/desc/resource-id.

        ``fresh=True`` (default): run Phase Q2 ``_refresh_ui_snapshot`` so a
        dump older than ``MAU_UI_REFRESH_MAX_AGE_MS`` is replaced — Host calls
        after human UI changes no longer silently reuse a prior cart tree.
        ``fresh=False``: keep the old cheap path (dump only when ``last_xml``
        is empty). Within the TTL window, reuse still applies; call
        ``observe(detail=tree)`` first if the UI changed outside mau.
        """
        if fresh:
            self._refresh_ui_snapshot()
        elif not self.last_xml:
            self.observe(detail="tree")
        hits = find_by_text(
            self.last_xml,
            query,
            limit=limit,
            package=self.last_package or None,
        )
        return {"query": query, "count": len(hits), "hits": hits, "fresh": fresh}

    @traced_device("launch")
    def launch(self, package: str, *, cold: bool = False) -> dict[str, Any]:
        """Bring ``package`` to foreground.

        Default ``cold=False`` (warm): if already foreground, no-op; otherwise
        launcher intent without ``force-stop``. Pass ``cold=True`` only when a
        true relaunch is required (force-stop + start).
        """
        decision = self.safety.check_package(package)
        if not decision.allow:
            return {"ok": False, **decision.to_dict()}
        pkg = (package or "").strip()
        if not cold:
            try:
                fg = self.adb.foreground_package()
            except Exception:  # noqa: BLE001
                fg = ""
            if fg == pkg:
                self._log(
                    {
                        "event": "launch",
                        "package": pkg,
                        "mode": "already_foreground",
                        "cold": False,
                    }
                )
                return {"ok": True, "package": pkg, "mode": "already_foreground"}
            # Warm bring-to-front: prefer Core warm_start when available.
            warm = getattr(self.adb, "warm_start", None)
            if callable(warm):
                warm(pkg)
            else:
                self.adb.shell(
                    "monkey",
                    "-p",
                    pkg,
                    "-c",
                    "android.intent.category.LAUNCHER",
                    "1",
                )
                time.sleep(1.5)
            self._log({"event": "launch", "package": pkg, "mode": "warm", "cold": False})
            return {"ok": True, "package": pkg, "mode": "warm"}
        self.adb.cold_start(pkg)
        self._log({"event": "launch", "package": pkg, "mode": "cold", "cold": True})
        return {"ok": True, "package": pkg, "mode": "cold"}

    def _log_l0_span_if_direct(self, *, action: str, act_ms: int, via: str | None) -> None:
        """Bypass timing span for direct L0 only (not android_run / propose_execute)."""
        if via != VIA_L0_DIRECT:
            return
        span = build_step_span(
            step=self.step,
            model="",
            observe_ms=0,
            grounder_ms=0,
            act_ms=max(0, int(act_ms)),
            action=action,
            via=VIA_L0_DIRECT,
            event=EVENT_L0_STEP,
        )
        self._log(span)

    @traced_device("press")
    def press(
        self, button: str, *, via: str | None = None, force_l0: bool = False
    ) -> dict[str, Any]:
        gate = self._l0_orchestration_gate(via=via, force_l0=force_l0)
        if gate is not None:
            return gate
        action = {"action": "system_button", "button": button.upper()}
        return self._act(
            action,
            semantic_hint=button,
            via=via,
            force_l0=force_l0,
            skip_orch_gate=True,
        )

    @traced_device("tap")
    def tap(
        self,
        x: int,
        y: int,
        *,
        semantic_hint: str = "",
        via: str | None = None,
        force_l0: bool = False,
    ) -> dict[str, Any]:
        gate = self._l0_orchestration_gate(via=via, force_l0=force_l0)
        if gate is not None:
            return gate
        self._refresh_ui_snapshot()
        action = {"action": "click", "coordinate": [x, y], "_pixel": True}
        return self._act_pixels(
            action,
            x,
            y,
            semantic_hint=semantic_hint,
            via=via,
            force_l0=force_l0,
            skip_orch_gate=True,
        )

    @traced_device("swipe")
    def swipe(
        self,
        x1: int,
        y1: int,
        x2: int,
        y2: int,
        *,
        duration_ms: int = 700,
        semantic_hint: str = "",
        via: str | None = None,
        force_l0: bool = False,
    ) -> dict[str, Any]:
        gate = self._l0_orchestration_gate(via=via, force_l0=force_l0)
        if gate is not None:
            return gate
        self._refresh_ui_snapshot()
        action = {
            "action": "swipe",
            "coordinate": [x1, y1],
            "coordinate2": [x2, y2],
            "duration_ms": duration_ms,
            "_pixel": True,
        }
        decision = self.safety.check_action(
            action,
            package=self.last_package,
            ui_blob=self.last_xml,
            semantic_hint=semantic_hint,
        )
        if not decision.allow:
            row = {"event": "swipe_blocked", **decision.to_dict()}
            if via:
                row["via"] = via
            self._log(row)
            out = {"ok": False, **decision.to_dict()}
            if via:
                out["via"] = via
            return out
        t0 = time.perf_counter()
        self.adb.swipe(x1, y1, x2, y2, duration_ms=duration_ms)
        act_ms = int((time.perf_counter() - t0) * 1000)
        row = {"event": "swipe", "from": [x1, y1], "to": [x2, y2], "act_ms": act_ms}
        if via:
            row["via"] = via
        self._log(row)
        self._log_l0_span_if_direct(action="swipe", act_ms=act_ms, via=via)
        out: dict[str, Any] = {"ok": True, "act_ms": act_ms}
        if via:
            out["via"] = via
        return out

    @traced_device("type_text")
    def type_text(
        self,
        text: str,
        *,
        semantic_hint: str = "",
        via: str | None = None,
        force_l0: bool = False,
    ) -> dict[str, Any]:
        from .safety import sanitize_type_text

        gate = self._l0_orchestration_gate(via=via, force_l0=force_l0)
        if gate is not None:
            return gate
        clean = sanitize_type_text(text)
        action = {"action": "type", "text": clean}
        return self._act(
            action,
            semantic_hint=semantic_hint or clean,
            via=via,
            force_l0=force_l0,
            skip_orch_gate=True,
        )

    def _refresh_ui_snapshot(self, *, force: bool = False) -> None:
        """XML + package before safety.

        Phase Q2: if ``last_xml`` from a recent observe is still within
        ``MAU_UI_REFRESH_MAX_AGE_MS`` (default 8s), skip ``ui_dump`` — a second
        dump on wireless ADB often exits 137 and burns 10–14s while keeping the
        old XML anyway. Package is still refreshed (cheap). Set force=True or
        max-age 0 to always dump.
        """
        max_age = _ui_refresh_max_age_ms()
        age = (_now_ms() - self._last_xml_ms) if self._last_xml_ms else None
        reuse = (
            not force
            and max_age > 0
            and bool(self.last_xml.strip())
            and age is not None
            and age <= max_age
        )
        try:
            self.last_package = self.adb.foreground_package()
        except Exception as exc:  # noqa: BLE001
            self._log(
                {"event": "ui_refresh_error", "error": ("foreground: " + str(exc))[:300]}
            )
        if reuse:
            self._log(
                {
                    "event": "ui_refresh_skipped",
                    "reason": "fresh_xml",
                    "age_ms": age,
                    "max_age_ms": max_age,
                }
            )
        else:
            with trace_ui_refresh(self) as refresh:
                try:
                    self.last_xml = self.adb.ui_dump().decode("utf-8", errors="replace")
                    self._last_xml_ms = _now_ms()
                    if refresh is not None:
                        refresh.outputs["ok"] = True
                except Exception as exc:  # noqa: BLE001
                    code = getattr(exc, "code", None) or ""
                    if refresh is not None:
                        refresh.outputs["ok"] = False
                        refresh.fail(str(code) or "UI_REFRESH_ERROR", exc, "device")
                    self._log(
                        {
                            "event": "ui_refresh_error",
                            "error": str(exc)[:300],
                            "code": str(code) if code else None,
                            "kept_prior_xml": bool(self.last_xml.strip()),
                        }
                    )
        if self.last_size == (0, 0):
            shot = self.trace_dir / f"size-{self.step or 0}.png"
            try:
                self.last_size = self.adb.screenshot(shot)
            except Exception as exc:  # noqa: BLE001
                self._log({"event": "size_refresh_error", "error": str(exc)[:300]})

    def _act(
        self,
        action: dict[str, Any],
        *,
        semantic_hint: str = "",
        via: str | None = None,
        force_l0: bool = False,
        skip_orch_gate: bool = False,
    ) -> dict[str, Any]:
        gate = self._l0_orchestration_gate(
            via=via, force_l0=force_l0, skip=skip_orch_gate
        )
        if gate is not None:
            return gate
        self._refresh_ui_snapshot()
        decision = self.safety.check_action(
            action,
            package=self.last_package,
            ui_blob=self.last_xml,
            semantic_hint=semantic_hint,
        )
        if not decision.allow:
            row = {"event": "act_blocked", "action": action, **decision.to_dict()}
            if via:
                row["via"] = via
            self._log(row)
            out = {"ok": False, **decision.to_dict()}
            if via:
                out["via"] = via
            return out
        w, h = self.last_size
        if w <= 0 or h <= 0:
            shot = self.trace_dir / f"size-{self.step}.png"
            w, h = self.adb.screenshot(shot)
            self.last_size = (w, h)
        # Map pixel-less normalized actions: for type/key use as-is.
        t0 = time.perf_counter()
        try:
            if action.get("action") == "type":
                execute_action(self.adb, {"action": "type", "text": action.get("text", "")}, w, h)
            elif action.get("action") == "system_button":
                execute_action(
                    self.adb,
                    {"action": "system_button", "button": str(action.get("button", "BACK")).upper()},
                    w,
                    h,
                )
            elif action.get("action") == "key":
                execute_action(self.adb, action, w, h)
            else:
                execute_action(self.adb, action, w, h)
        except ManoError as exc:
            act_ms = int((time.perf_counter() - t0) * 1000)
            row = {"event": "act_error", "error": str(exc)[:500], "act_ms": act_ms}
            if via:
                row["via"] = via
            self._log(row)
            out = {"ok": False, "code": "ACT_ERROR", "reason": str(exc)[:500], "act_ms": act_ms}
            if via:
                out["via"] = via
            return out
        act_ms = int((time.perf_counter() - t0) * 1000)
        kind = str(action.get("action") or "act")
        row = {
            "event": "act",
            "action": {k: v for k, v in action.items() if not str(k).startswith("_")},
            "act_ms": act_ms,
        }
        if via:
            row["via"] = via
        self._log(row)
        self._log_l0_span_if_direct(action=kind, act_ms=act_ms, via=via)
        out = {"ok": True, "act_ms": act_ms}
        if via:
            out["via"] = via
        return out

    def _act_pixels(
        self,
        action: dict[str, Any],
        x: int,
        y: int,
        *,
        semantic_hint: str = "",
        via: str | None = None,
        force_l0: bool = False,
        skip_orch_gate: bool = False,
    ) -> dict[str, Any]:
        gate = self._l0_orchestration_gate(
            via=via, force_l0=force_l0, skip=skip_orch_gate
        )
        if gate is not None:
            return gate
        decision = self.safety.check_action(
            action,
            package=self.last_package,
            ui_blob=self.last_xml,
            semantic_hint=semantic_hint,
        )
        if not decision.allow:
            row = {"event": "tap_blocked", "xy": [x, y], **decision.to_dict()}
            if via:
                row["via"] = via
            self._log(row)
            out = {"ok": False, **decision.to_dict()}
            if via:
                out["via"] = via
            return out
        t0 = time.perf_counter()
        self.adb.tap(x, y)
        act_ms = int((time.perf_counter() - t0) * 1000)
        row = {"event": "tap", "xy": [x, y], "hint": semantic_hint or None, "act_ms": act_ms}
        if via:
            row["via"] = via
        self._log(row)
        self._log_l0_span_if_direct(action="click", act_ms=act_ms, via=via)
        out: dict[str, Any] = {"ok": True, "act_ms": act_ms}
        if via:
            out["via"] = via
        return out

    def _log(self, row: dict[str, Any]) -> None:
        row = {"ts_ms": _now_ms(), "run_id": self.trace_id, **row}
        self._journal.append(row)
        if self._legacy_journal:
            path = self.trace_dir / LEGACY_JOURNAL
            with path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        forward_event(self, row)

    def journal_tail(self, n: int = 20) -> list[dict[str, Any]]:
        """Last N records of the current trace; in-memory events when none were written."""
        if n <= 0:
            return []
        if not self._legacy_journal:
            records = read_trace_records(self.trace_dir)
            if records:
                return records[-n:]
        return [normalize_legacy_row(row) for row in self._journal[-n:]]

    def log_event(self, row: dict[str, Any]) -> None:
        """Public journal append for higher-level loops (android_run).

        Phase R: ``android_run_stop`` updates the STUCK→L0 orchestration gate.
        """
        self._log(row)
        if (row or {}).get("event") == "android_run_stop":
            self.note_android_run_terminal(str(row.get("status") or ""))
