"""CLI for L0 smoke: doctor / observe / tap / propose."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path


def _print(data: object) -> None:
    from .tracing import current_run

    root = current_run()
    if root is not None and root.parent_run_id is None:
        from .trace_entry import record_outcome

        try:
            record_outcome(root, data)
        except Exception:  # noqa: BLE001 — tracing must never break the CLI
            pass
    print(json.dumps(data, ensure_ascii=False, indent=2))


def main(argv: list[str] | None = None) -> int:
    from .envfile import load_dotenv

    load_dotenv()

    parser = argparse.ArgumentParser(prog="mau", description="mano-android-use CLI")
    parser.add_argument("--serial", default=os.getenv("MANO_DEVICE_SERIAL", ""))
    parser.add_argument("--traces", default="", help="Traces root (default: MAU_TRACES_DIR or traces)")
    parser.add_argument("--runs", default="", help="Deprecated: legacy runs root; new traces go beside it")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("doctor", help="Check adb + device")
    sub.add_parser("ready", help="Doctor + text backend preflight")
    p_obs = sub.add_parser("observe", help="Capture compact tree (default no host screenshot)")
    p_obs.add_argument("--detail", choices=("tree", "screenshot", "both"), default="tree")
    p_find = sub.add_parser("find", help="Find nodes by substring")
    p_find.add_argument("query")
    p_find.add_argument(
        "--no-fresh",
        action="store_true",
        help="Search cached last_xml only (default refreshes via Phase Q2 TTL)",
    )
    p_tap = sub.add_parser("tap", help="Tap pixel coordinates")
    p_tap.add_argument("x", type=int)
    p_tap.add_argument("y", type=int)
    p_tap.add_argument(
        "--force-l0",
        action="store_true",
        help="Phase R: allow L0 after STUCK quota exhausted",
    )
    p_type = sub.add_parser("type", help="Type text")
    p_type.add_argument("text")
    p_type.add_argument("--force-l0", action="store_true", help="Phase R: force L0 after STUCK")
    p_press = sub.add_parser("press", help="Press BACK/HOME/ENTER")
    p_press.add_argument("button")
    p_press.add_argument("--force-l0", action="store_true", help="Phase R: force L0 after STUCK")
    p_launch = sub.add_parser("launch", help="Cold-start package")
    p_launch.add_argument("package")
    p_prop = sub.add_parser(
        "propose",
        help="Debug: one-shot Grounder (default: do not execute; prefer mau run)",
    )
    p_prop.add_argument("instruction")
    p_prop.add_argument("--model", default=os.getenv("MAU_GROUNDER_MODEL", ""))
    p_prop.add_argument("--image", default="", help="Existing PNG path; else observe first")
    p_prop.add_argument(
        "--execute",
        action="store_true",
        help="DEPRECATED: execute mapped action (requires MAU_ALLOW_PROPOSE_EXECUTE=1)",
    )
    p_run = sub.add_parser("run", help="PRIMARY: bounded android_run(goal) loop")
    p_run.add_argument(
        "goal",
        nargs="?",
        default="",
        help="Natural-language goal (optional when --slot-id supplies SlotSpec goal)",
    )
    p_run.add_argument("--max-steps", type=int, default=25)
    p_run.add_argument("--model", default=os.getenv("MAU_GROUNDER_MODEL", ""))
    p_run.add_argument(
        "--package",
        default="",
        help="Optional package to ensure before loop (warm by default; see --cold-start)",
    )
    p_run.add_argument(
        "--cold-start",
        action="store_true",
        help="With --package: force-stop then launch (default is warm ensure)",
    )
    p_run.add_argument(
        "--success-package",
        default="",
        help="success_check: require foreground package",
    )
    p_run.add_argument(
        "--success-label",
        action="append",
        default=[],
        dest="success_labels",
        help="success_check: labels_any substring (repeatable)",
    )
    p_run.add_argument(
        "--success-label-all",
        action="append",
        default=[],
        dest="success_labels_all",
        help="success_check: labels_all substring (repeatable)",
    )
    p_run.add_argument(
        "--success-forbid-label",
        action="append",
        default=[],
        dest="success_forbid_labels",
        help="success_check: forbid_labels / require_absent (repeatable)",
    )
    p_run.add_argument(
        "--tree-hint",
        action="append",
        default=[],
        dest="tree_hints",
        help="Tree-first find label before VLM (repeatable); also uses「quoted」in goal",
    )
    p_run.add_argument(
        "--stuck-same-summary",
        type=int,
        default=-1,
        help="Unchanged-screen threshold (default 3; 0=off). Skip VLM / recover / STUCK",
    )
    p_run.add_argument(
        "--wall-budget-ms",
        type=int,
        default=0,
        help="Soft wall budget (ms); 0=off. MCP-like resume demos use e.g. 45000",
    )
    p_run.add_argument(
        "--progress-json",
        default="",
        help='Host TaskState progress seed, e.g. \'{"fare_seen":true}\'',
    )
    p_run.add_argument(
        "--context-forbid-label",
        action="append",
        default=[],
        dest="context_forbid_labels",
        help="Phase S: wrong-context if label appears (repeatable; not success_forbid)",
    )
    p_run.add_argument(
        "--context-expect-label",
        action="append",
        default=[],
        dest="context_expect_any",
        help="Phase S: wrong-context if none of these labels appear (repeatable)",
    )
    p_run.add_argument(
        "--no-progress-k",
        type=int,
        default=-1,
        help="Phase S: cart-stage no-progress streak before recover/STUCK (default 3; 0=off)",
    )
    p_run.add_argument(
        "--force-stage",
        action="store_true",
        help="Phase AE: bypass stage↔ui preflight once (journaled)",
    )
    p_run.add_argument(
        "--slots",
        default="",
        dest="slots_path",
        help="Phase AG7: SlotSpec JSON path (sanitize + optional --slot-id)",
    )
    p_run.add_argument(
        "--slot-id",
        default="",
        help="Phase AG7: run this SlotSpec (overrides goal/hints/success; seeds active_slot)",
    )
    p_plan = sub.add_parser(
        "run-plan",
        help="Run a staged plan JSON (generic A/B/C + per-stage success_check)",
    )
    p_plan.add_argument(
        "plan",
        help="Path to plan JSON (e.g. docs/examples/plans/ctrip-beijing-homestay.json)",
    )
    p_plan.add_argument("--model", default=os.getenv("MAU_GROUNDER_MODEL", ""))
    p_trace = sub.add_parser(
        "trace",
        help="Summarize android_run step timings/tokens and run tree from a trace dir (trace.jsonl)",
    )
    p_trace.add_argument(
        "target",
        nargs="?",
        default="",
        help="trace_id, trace dir, or trace.jsonl (default: newest trace)",
    )
    p_trace.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Print full trace JSON instead of a table",
    )
    p_trace.add_argument(
        "--thread",
        default="",
        help="Summarize every trace of this thread_id (timing, tokens, gaps)",
    )
    p_stats = sub.add_parser("trace-stats", help="Success rate, latency, and tokens across recent threads")
    p_stats.add_argument("--days", type=float, default=7, help="Look-back window (0 = all)")
    p_clean = sub.add_parser("trace-clean", help="List thread dirs older than --days; --apply deletes them")
    p_clean.add_argument("--days", type=float, required=True, help="Keep threads active within this many days")
    p_clean.add_argument("--apply", action="store_true", help="Actually delete (default: dry run)")
    p_fb = sub.add_parser("trace-feedback", help="Attach a human verdict to a trace")
    p_fb.add_argument("target", help="trace_id or trace dir")
    p_fb.add_argument("value", help="Verdict, e.g. PASS or FAIL")
    p_fb.add_argument("--key", default="human")
    p_fb.add_argument("--comment", default="")
    p_kpi = sub.add_parser(
        "kpi",
        help="Anti-redo KPIs (guard_noop / redo_same_act_class / l0_share) from a trace dir",
    )
    p_kpi.add_argument(
        "target",
        nargs="?",
        default="",
        help="trace_id, trace dir, or trace.jsonl (default: newest trace)",
    )
    p_kpi.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Print KPI JSON instead of a table",
    )
    p_resume = sub.add_parser(
        "resume-from-trace",
        aliases=["resume-from-run"],
        help="Phase O4: draft TaskState/ResumeSpec from trace.jsonl after lost MCP (-32001)",
    )
    p_resume.add_argument(
        "target",
        nargs="?",
        default="",
        help="trace_id, trace dir, or trace.jsonl (default: newest trace)",
    )
    p_resume.add_argument(
        "--slots",
        default="",
        help="Optional slots/plan JSON for heuristic completed_slots (needs_confirm)",
    )
    p_resume.add_argument(
        "--goal",
        default="",
        help="Optional next-slot goal to embed in resume.do",
    )
    p_explore = sub.add_parser(
        "explore-list",
        help="Phase V: swipe list until target FOUND or ABSENT_AFTER_EXPLORE",
    )
    p_explore.add_argument(
        "--targets",
        required=True,
        help="Comma-separated target substrings (priority order)",
    )
    p_explore.add_argument(
        "--forbid",
        default="",
        help="Comma-separated near-miss rows to skip",
    )
    p_explore.add_argument("--max-swipes", type=int, default=5)
    p_explore.add_argument(
        "--dismiss-ime",
        action="store_true",
        help="Press BACK to dismiss keyboard first (Phase W default: off; can leave store menus)",
    )
    p_explore.add_argument(
        "--no-dismiss-ime",
        action="store_true",
        help="Deprecated alias: default is already no BACK (Phase W)",
    )
    p_verify = sub.add_parser(
        "verify-cart",
        help="Phase V: verify cart sku_keys / forbid / min_count",
    )
    p_verify.add_argument(
        "--sku-keys",
        default="",
        help="Comma-separated required SKU substrings",
    )
    p_verify.add_argument("--forbid", default="", help="Comma-separated forbidden substrings")
    p_verify.add_argument(
        "--min-count",
        type=int,
        default=-1,
        help="Require 已添加N件 count >= this (-1=omit)",
    )
    p_commit = sub.add_parser(
        "commit-slot",
        help="Phase AG: verify_cart then write completed_slots for a SlotSpec id",
    )
    p_commit.add_argument("slot_id", help="SlotSpec id (e.g. B_add_americano)")
    p_commit.add_argument(
        "--slots",
        default="docs/examples/slots/meituan-luckin-dual-drink.slots.json",
        help="slots JSON path",
    )
    p_commit.add_argument(
        "--progress-json",
        default="",
        help="Host TaskState.progress JSON",
    )
    p_commit.add_argument("--sku-keys", default="", help="Override verify sku_keys")
    p_commit.add_argument(
        "--min-count",
        type=int,
        default=-1,
        help="Override min cart count (-1=slot default)",
    )
    p_commit.add_argument(
        "--skip-verify",
        action="store_true",
        help="Skip device verify (Host already VERIFIED)",
    )
    p_slot = sub.add_parser(
        "slot-next",
        help="Phase P4/O3: peek next SlotSpec args + suggested find needles (no device)",
    )
    p_slot.add_argument(
        "slots_path",
        help="slots JSON or run-plan JSON (stages → slots)",
    )
    p_slot.add_argument(
        "--progress-json",
        default="",
        help="Host TaskState.progress JSON (completed_slots / world / policy)",
    )

    from .trace_entry import CLI_ROOTS, TRACE_PARAMS, check_thread_id, trace_call

    for cmd in CLI_ROOTS:
        sp = sub.choices[cmd]
        sp.add_argument("--thread-id", default="", help="Thread to log this call under")
        sp.add_argument("--stage", default="", help="Stage label for this trace")
        sp.add_argument("--new-thread", action="store_true", help="Start a new thread")

    args = parser.parse_args(argv)
    from .tracing import resolve_legacy_root, resolve_traces_root, traces_root_beside

    if args.traces:
        traces_root = args.traces
    elif args.runs:
        traces_root = traces_root_beside(args.runs)
    else:
        traces_root = resolve_traces_root()
    legacy_root = args.runs if args.runs else resolve_legacy_root(traces_root)

    # Read-only: no device session required.
    if args.cmd == "trace-stats":
        from .trace_admin import trace_stats

        _print(trace_stats(traces_root, days=args.days))
        return 0
    if args.cmd == "trace-clean":
        from .trace_admin import clean_traces

        try:
            _print(clean_traces(traces_root, days=args.days, apply=args.apply))
        except ValueError as exc:
            _print({"ok": False, "code": "BAD_DAYS", "reason": str(exc)})
            return 1
        return 0
    if args.cmd == "trace-feedback":
        from .trace_admin import write_feedback
        from .trace_report import resolve_trace_target
        from .tracing import thread_id_of

        try:
            trace_dir = resolve_trace_target(args.target, traces_root=traces_root)
        except FileNotFoundError as exc:
            _print({"ok": False, "code": "TRACE_NOT_FOUND", "reason": str(exc)})
            return 1
        if not thread_id_of(trace_dir, traces_root):
            _print({"ok": False, "code": "NO_THREAD", "reason": str(trace_dir)})
            return 1
        _print(write_feedback(trace_dir.parent, target_trace_id=trace_dir.name, key=args.key,
                              value=args.value, comment=args.comment))
        return 0
    if args.cmd == "trace" and args.thread:
        from .tracing import summarize_thread, validate_thread_id

        try:
            thread_dir = Path(traces_root) / validate_thread_id(args.thread)
        except ValueError as exc:
            _print({"ok": False, "code": "BAD_THREAD_ID", "reason": str(exc)})
            return 1
        if not thread_dir.is_dir():
            _print({"ok": False, "code": "THREAD_NOT_FOUND", "reason": str(thread_dir)})
            return 1
        summary = summarize_thread(thread_dir)
        if args.as_json:
            _print(summary)
        else:
            from .trace_cost import format_thread_summary

            print(format_thread_summary(summary))
        return 0
    if args.cmd == "trace":
        from .kpi import format_kpi_table, kpis_from_spans
        from .trace_report import format_trace_table, load_trace, resolve_trace_target

        try:
            trace_dir = resolve_trace_target(args.target or None, traces_root=traces_root, legacy_root=legacy_root)
            doc = load_trace(trace_dir)
        except FileNotFoundError as exc:
            _print({"ok": False, "code": "TRACE_NOT_FOUND", "reason": str(exc)})
            return 1
        kpis = kpis_from_spans(list(doc.get("steps") or []))
        from .trace_cost import format_trace_tree
        from .tracing import read_trace_records

        records = read_trace_records(trace_dir)
        if args.as_json:
            out = dict(doc)
            out["kpis"] = kpis
            if records:
                out["runs"] = [r for r in records if r.get("kind") == "run"]
            _print(out)
        else:
            print(format_trace_table(doc))
            tree = format_trace_tree(records)
            if tree:
                print()
                print(tree)
            print()
            print(format_kpi_table(kpis))
        return 0
    if args.cmd == "kpi":
        from .kpi import format_kpi_table, kpis_from_spans
        from .trace_report import load_trace, resolve_trace_target

        try:
            trace_dir = resolve_trace_target(args.target or None, traces_root=traces_root, legacy_root=legacy_root)
            doc = load_trace(trace_dir)
        except FileNotFoundError as exc:
            _print({"ok": False, "code": "TRACE_NOT_FOUND", "reason": str(exc)})
            return 1
        kpis = kpis_from_spans(list(doc.get("steps") or []))
        if args.as_json:
            _print({"trace_dir": str(trace_dir), "kpis": kpis})
        else:
            print(format_kpi_table(kpis))
        return 0
    if args.cmd in {"resume-from-trace", "resume-from-run"}:
        from .resume_from_trace import resume_from_trace

        out = resume_from_trace(
            args.target or None,
            traces_root=traces_root,
            legacy_root=legacy_root,
            slots_path=args.slots or None,
            goal=args.goal or "",
        )
        _print(out)
        return 0 if out.get("ok") else 1
    if args.cmd == "slot-next":
        from .host_slots import load_slot_graph, slot_peek

        prog: dict = {}
        raw = (args.progress_json or "").strip()
        if raw:
            try:
                loaded = json.loads(raw)
                if isinstance(loaded, dict):
                    prog = loaded
            except json.JSONDecodeError as exc:
                _print({"ok": False, "code": "BAD_PROGRESS_JSON", "reason": str(exc)})
                return 1
        try:
            graph = load_slot_graph(args.slots_path)
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            _print({"ok": False, "code": "SLOT_LOAD_ERROR", "reason": str(exc)})
            return 1
        out = slot_peek(graph, prog)
        out["ok"] = True
        out["graph_id"] = graph.id
        _print(out)
        return 0

    if args.cmd in CLI_ROOTS:
        try:
            args.thread_id = check_thread_id(args.thread_id)
        except ValueError as exc:
            _print({"ok": False, "code": "BAD_THREAD_ID", "reason": str(exc)})
            return 1

    from mano.errors import ManoError

    from .session import DeviceSession

    try:
        session = DeviceSession.open(args.serial or None, traces_root=traces_root)
    except ManoError as exc:
        _print({"ok": False, "code": "SESSION_ERROR", "reason": str(exc)})
        return 1

    root_name = CLI_ROOTS.get(args.cmd)
    if root_name is None:
        return _dispatch(args, session)
    skip = {"cmd", "serial", "traces", "runs", *TRACE_PARAMS}
    call_args = {k: v for k, v in vars(args).items() if k not in skip}
    if "slots" in call_args:
        call_args["slots_path"] = call_args.pop("slots")
    if "plan" in call_args:
        call_args["plan_path"] = call_args.pop("plan")
    with trace_call(session, root_name, call_args, entry="cli", thread_id=args.thread_id,
                    stage=args.stage, new_thread=args.new_thread):
        return _dispatch(args, session)


def _dispatch(args: argparse.Namespace, session) -> int:
    if args.cmd == "doctor":
        info = session.doctor()
        _print(info)
        return 0 if info.get("ok") else 1
    if args.cmd == "ready":
        info = session.ready()
        _print(info)
        return 0 if info.get("ready") else 1
    if args.cmd == "observe":
        _print(session.observe(detail=args.detail))
        return 0
    if args.cmd == "find":
        _print(session.find(args.query, fresh=not args.no_fresh))
        return 0
    if args.cmd == "explore-list":
        from .explore_list import explore_list as _explore

        def _split(raw: str) -> list[str]:
            return [p.strip() for p in (raw or "").split(",") if p.strip()]

        out = _explore(
            session,
            targets=_split(args.targets),
            forbid=_split(args.forbid),
            max_swipes=int(args.max_swipes),
            dismiss_ime=bool(getattr(args, "dismiss_ime", False)),
            via="explore_list",
        )
        _print(out)
        return 0 if out.get("status") == "FOUND" else 1
    if args.cmd == "verify-cart":
        from .verify_cart import verify_cart as _verify

        def _split(raw: str) -> list[str]:
            return [p.strip() for p in (raw or "").split(",") if p.strip()]

        mc = None if int(args.min_count) < 0 else int(args.min_count)
        out = _verify(
            session,
            sku_keys=_split(args.sku_keys),
            forbid=_split(args.forbid),
            min_count=mc,
        )
        _print(out)
        return 0 if out.get("ok") else 1
    if args.cmd == "commit-slot":
        from .host_slots import commit_slot as _commit
        from .host_slots import (
            load_slot_graph,
            slot_requires_verify,
            slot_verify_mode,
            slot_verify_spec,
        )
        from .run_loop import parse_progress_json
        from .verify_cart import verify_cart as _verify_cart
        from .verify_surface import verify_surface as _verify_surface

        def _split(raw: str) -> list[str]:
            return [p.strip() for p in (raw or "").split(",") if p.strip()]

        graph = load_slot_graph(Path(args.slots))
        slot = graph.by_id().get(str(args.slot_id).strip())
        if slot is None:
            _print({"ok": False, "reason": f"unknown slot_id={args.slot_id!r}"})
            return 1
        try:
            progress = parse_progress_json(args.progress_json) or {}
        except Exception as exc:  # noqa: BLE001
            _print({"ok": False, "reason": f"progress_json: {exc}"})
            return 1
        spec = slot_verify_spec(slot) if slot_requires_verify(slot) else {}
        mode = slot_verify_mode(slot) if slot_requires_verify(slot) else "none"
        keys = _split(args.sku_keys) or list(spec.get("sku_keys") or [])
        mc = None if int(args.min_count) < 0 else int(args.min_count)
        if mc is None and spec.get("min_count") is not None:
            mc = int(spec["min_count"])
        verify_out: dict = {"ok": True, "status": "SKIPPED", "skipped": True, "mode": mode}
        if slot_requires_verify(slot) and not args.skip_verify:
            if mode == "surface":
                verify_out = _verify_surface(session, success_check=slot.done_when)
            else:
                verify_out = _verify_cart(
                    session, sku_keys=keys, forbid=[], min_count=mc
                )
            if not verify_out.get("ok"):
                _print({"ok": False, "status": "MISMATCH", "verify": verify_out})
                return 1
        cart_count = verify_out.get("cart_count")
        if cart_count is None and mc is not None:
            cart_count = mc
        new_prog = _commit(
            progress,
            slot,
            sku_keys=keys or None if mode == "cart" else None,
            cart_count=int(cart_count) if cart_count is not None else None,
        )
        _print(
            {
                "ok": True,
                "status": "COMMITTED",
                "slot_id": slot.id,
                "progress": new_prog,
                "verify": verify_out,
            }
        )
        return 0
    if args.cmd == "tap":
        from .apply_action import VIA_L0_DIRECT

        out = session.tap(
            args.x, args.y, via=VIA_L0_DIRECT, force_l0=bool(args.force_l0)
        )
        _print(out)
        return 0 if out.get("ok", True) else 1
    if args.cmd == "type":
        from .apply_action import VIA_L0_DIRECT

        out = session.type_text(
            args.text, via=VIA_L0_DIRECT, force_l0=bool(args.force_l0)
        )
        _print(out)
        return 0 if out.get("ok", True) else 1
    if args.cmd == "press":
        from .apply_action import VIA_L0_DIRECT

        out = session.press(
            args.button, via=VIA_L0_DIRECT, force_l0=bool(args.force_l0)
        )
        _print(out)
        return 0 if out.get("ok", True) else 1
    if args.cmd == "launch":
        _print(session.launch(args.package))
        return 0
    if args.cmd == "propose":
        import time

        from .apply_action import VIA_PROPOSE_EXECUTE, apply_action
        from .grounder import Grounder, pixel_from_normalized
        from .trace_report import EVENT_PROPOSE_STEP, build_step_span, cost_report_from_doc

        observe_ms = 0
        if args.image:
            image = Path(args.image)
            # Ensure size known
            if session.last_size == (0, 0):
                t0 = time.perf_counter()
                session.observe(detail="tree")
                observe_ms = int((time.perf_counter() - t0) * 1000)
        else:
            t0 = time.perf_counter()
            obs = session.observe(detail="tree")
            observe_ms = int((time.perf_counter() - t0) * 1000)
            image = Path(obs["screenshot_path"])
        grounder = Grounder(args.model or None)
        t1 = time.perf_counter()
        from .trace_grounder import traced_propose

        result = traced_propose(grounder, image, args.instruction)
        grounder_ms = int(result.latency_ms or ((time.perf_counter() - t1) * 1000))
        out = result.to_dict()
        mapped = None
        via = "propose"
        act_ms = 0
        action_name = ""
        if result.ok and result.action and session.last_size[0] > 0:
            action_name = str(result.action.get("action") or "")
            mapped = pixel_from_normalized(
                result.action, session.last_size[0], session.last_size[1]
            )
            out["mapped"] = mapped
        if args.execute:
            out["execute_deprecated"] = True
            allowed = os.getenv("MAU_ALLOW_PROPOSE_EXECUTE", "").strip().lower() in {
                "1",
                "true",
                "yes",
                "on",
            }
            if not allowed:
                out["execution"] = {
                    "ok": False,
                    "code": "EXECUTE_DEPRECATED",
                    "reason": (
                        "mau propose --execute is deprecated; use mau run or L0 tap. "
                        "Set MAU_ALLOW_PROPOSE_EXECUTE=1 to force."
                    ),
                    "via": VIA_PROPOSE_EXECUTE,
                }
            elif result.ok and result.action and mapped is not None:
                via = VIA_PROPOSE_EXECUTE
                t2 = time.perf_counter()
                out["execution"] = apply_action(
                    session,
                    result.action,
                    mapped,
                    semantic_hint=args.instruction[:120],
                    via=VIA_PROPOSE_EXECUTE,
                )
                act_ms = int((time.perf_counter() - t2) * 1000)
        timing = build_step_span(
            step=session.step,
            model=grounder.model,
            observe_ms=observe_ms,
            grounder_ms=grounder_ms,
            act_ms=act_ms,
            prompt_tokens=int(result.prompt_tokens or 0),
            completion_tokens=int(result.completion_tokens or 0),
            grounder_calls=int(result.call_count or 1),
            action=action_name,
            via=via,
            event=EVENT_PROPOSE_STEP,
        )
        session.log_event(dict(timing))
        out["timing"] = timing
        from .trace_cost import live_propose_step

        out["cost_fragment"] = cost_report_from_doc({"steps": [live_propose_step(session, timing)]})
        _print(out)
        return 0 if result.ok else 1
    if args.cmd == "run":
        from .host_slots import prepare_slot_android_run
        from .run_loop import TERMINAL_OK, android_run, parse_progress_json
        from .success_check import SuccessCheck

        check = SuccessCheck(
            package=args.success_package or None,
            labels_any=list(args.success_labels or []),
            labels_all=list(args.success_labels_all or []),
            forbid_labels=list(args.success_forbid_labels or []),
        )
        stuck_arg = None if int(args.stuck_same_summary) < 0 else int(args.stuck_same_summary)
        try:
            seeded = parse_progress_json(args.progress_json)
        except Exception as exc:  # noqa: BLE001
            _print({"status": "ERROR", "reason": f"progress_json: {exc}"})
            return 1
        npk = None if int(args.no_progress_k) < 0 else int(args.no_progress_k)
        run_goal = args.goal
        run_hints = list(args.tree_hints or [])
        run_package = args.package or None
        run_cold = bool(args.cold_start)
        max_steps = args.max_steps
        sanitize_warnings: list[str] = []
        sid = str(getattr(args, "slot_id", "") or "").strip()
        spath = str(getattr(args, "slots_path", "") or "").strip()
        if sid or spath:
            prepared = prepare_slot_android_run(
                slots_path=spath,
                slot_id=sid,
                progress=seeded or {},
            )
            if not prepared.get("ok"):
                _print(
                    {
                        "status": "ERROR",
                        "reason": prepared.get("reason") or "slot prepare failed",
                    }
                )
                return 1
            seeded = prepared.get("progress") or seeded
            sanitize_warnings = list(prepared.get("warnings") or [])
            from .trace_entry import note_android_run_inputs

            note_android_run_inputs(slots_path=str(prepared.get("slots_path") or spath))
            slot_args = prepared.get("args")
            if slot_args is not None:
                run_goal = slot_args.goal
                run_hints = list(slot_args.tree_hints)
                run_package = slot_args.package
                run_cold = bool(slot_args.cold_start and not slot_args.omit_package)
                max_steps = int(slot_args.max_steps or max_steps)
                sc = SuccessCheck.from_mapping(slot_args.success_check)
                check = sc if sc is not None else SuccessCheck()
                seeded = slot_args.progress
        if not str(run_goal or "").strip():
            _print(
                {
                    "status": "ERROR",
                    "reason": "goal required (or pass --slot-id with --slots)",
                }
            )
            return 1
        result = android_run(
            session,
            run_goal,
            max_steps=max_steps,
            model=args.model or None,
            package=run_package,
            success_check=None if check.is_empty() else check,
            tree_hints=run_hints,
            stuck_same_summary=stuck_arg,
            cold_start=run_cold,
            wall_budget_ms=int(args.wall_budget_ms or 0),
            initial_progress=seeded or None,
            context_forbid_labels=list(args.context_forbid_labels or []) or None,
            context_expect_any=list(args.context_expect_any or []) or None,
            no_progress_k=npk,
            force_stage=bool(getattr(args, "force_stage", False)),
        )
        out = result.to_dict()
        if sanitize_warnings:
            patch = out.get("task_patch")
            if isinstance(patch, dict):
                warn = list(patch.get("warnings") or [])
                patch["warnings"] = list(dict.fromkeys(warn + sanitize_warnings))
            out["ag7_warnings"] = sanitize_warnings
        _print(out)
        return 0 if result.status == TERMINAL_OK else 1
    if args.cmd == "run-plan":
        from .run_loop import TERMINAL_OK
        from .run_plan import android_run_plan, load_plan

        plan_id, stages = load_plan(args.plan)
        result = android_run_plan(
            session, stages, plan_id=plan_id, model=args.model or None
        )
        _print(result.to_dict())
        return 0 if result.status == TERMINAL_OK else 1

    return 2


if __name__ == "__main__":
    sys.exit(main())
