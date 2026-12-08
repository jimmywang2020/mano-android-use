"""M3: og MCP dual-channel — bound og_run vs unbound debug_act + journal transitions."""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path

import pytest

from mano_android_use.og import compile_taskspec
from mano_android_use.og.cycle import run_cycle
from mano_android_use.og.mcp_v2 import (
    CHANNEL_BOUND,
    CHANNEL_DEBUG,
    debug_act,
    get_runtime,
    og_inspect,
    og_run,
    reset_runtime,
)
from mano_android_use.og.profile import load_profile_by_id

import test_og_cycle as T

ROOT = Path(__file__).resolve().parents[1]
PROFILE = load_profile_by_id("meituan", ROOT / "profiles")
DOC = ROOT / "docs" / "og" / "taskspec.md"


def _doc_example_a() -> dict:
    for block in re.findall(r"```json\n(.*?)```", DOC.read_text(encoding="utf-8"), flags=re.S):
        try:
            obj = json.loads(block)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict) and obj.get("schema") == "taskspec.v0":
            return copy.deepcopy(obj)
    raise AssertionError("no taskspec.v0 example in docs")


class _FakeSession:
    """Minimal DeviceSession stand-in for mcp_v2 (journals + tap/type/press)."""

    def __init__(self, dumps: list[str]) -> None:
        self._dumps = list(dumps)
        self.taps: list[tuple[int, int]] = []
        self.events: list[dict] = []
        self.last_xml = dumps[0] if dumps else ""
        self.run_id = "fake-run"
        self.run_dir = Path("/tmp/fake-og")
        self.serial = "fake"
        self.fingerprint = type("FP", (), {"density": 480.0})()
        self.adb = object()

    def observe(self, detail="tree", max_nodes=80, bump_step=True, capture_mode=None):
        self.last_xml = self._dumps.pop(0) if len(self._dumps) > 1 else self._dumps[0]
        return {
            "package": T.MT,
            "summary": "fake",
            "screenshot_path": "",
            "capture_mode": capture_mode or "tree",
        }

    def tap(self, x, y, *, semantic_hint="", via=None, force_l0=False):
        self.taps.append((int(x), int(y), via, force_l0))
        return {"ok": True, "via": via}

    def type_text(self, text, *, semantic_hint="", via=None, force_l0=False):
        return {"ok": True, "via": via, "text": text}

    def press(self, button, *, via=None, force_l0=False):
        return {"ok": True, "via": via, "button": button}

    def log_event(self, row):
        self.events.append(dict(row))

    def begin_run(self):
        return {"run_id": self.run_id}

    def note_android_run_begin(self):
        return None


@pytest.fixture(autouse=True)
def _reset():
    reset_runtime()
    yield
    reset_runtime()


def _done_cart_xml() -> str:
    rows = [
        *T._row("埃塞金烘美式", 1700, 1, desc_line="默认·超大杯·默认浓度、冰、不另外加糖"),
        *T._row("金奖深烘拿铁", 2000, 1, desc_line="默认·大杯·默认浓度、冰、不另外加糖"),
    ]
    return T._cart_panel(*rows, badge=2)


def test_og_run_bound_channel_journals_transitions():
    """Main channel: DONE on dual cart; every act bound; og_transition has before/after/delta/witness."""
    # Already-satisfied cart → DONE on first sense (transition with done=true, no tap).
    session = _FakeSession([_done_cart_xml()])
    spec = _doc_example_a()
    out = og_run(session, taskspec_json=json.dumps(spec, ensure_ascii=False), max_steps=4)
    assert out["status"] == "DONE"
    assert out["channel"] == CHANNEL_BOUND
    assert out["isolation_ok"] is True
    assert out["ledger"]["violations"]["unbound_count"] == 0
    trans = [e for e in session.events if e.get("event") == "og_transition"]
    assert trans, "expected og_transition journal rows"
    for row in trans:
        assert row.get("bound") is True
        assert row.get("channel") == CHANNEL_BOUND
        assert "before" in row and "after" in row and "delta" in row and "witness" in row
        assert set(row.keys()) >= {"before", "after", "delta", "witness", "bound"}


def test_debug_act_must_mark_unbound_and_bump_kpi():
    spec = _doc_example_a()
    session = _FakeSession([T._store_header()])
    insp = og_inspect(session, taskspec_json=json.dumps(spec, ensure_ascii=False))
    assert insp["ok"] is True
    before = get_runtime().ledger.unbound_count
    out = debug_act(session, kind="tap", x=10, y=20, note="host nudge")
    assert out["unbound"] is True
    assert out["bound"] is False
    assert out["channel"] == CHANNEL_DEBUG
    assert out["unbound_count"] == before + 1
    assert out["unbound_delta"] == 1
    dbg = [e for e in session.events if e.get("event") == "og_debug_act"]
    assert dbg and dbg[0]["unbound"] is True and dbg[0]["bound"] is False
    # Force-L0 via on the device side
    assert session.taps and session.taps[0][2] == "l0_direct"


def test_run_cycle_on_transition_marks_bound_true():
    """Cycle callback always reports bound:true (isolation property) including DONE."""
    seen: list[dict] = []
    device = T.FakeDevice([_done_cart_xml()])
    ledger = compile_taskspec(_doc_example_a(), PROFILE).ledger
    res = run_cycle(
        device,
        ledger,
        profile=PROFILE,
        density=480,
        limits=T.Limits(max_steps=4, max_wall_s=30),
        on_transition=seen.append,
    )
    assert res.status == "DONE"
    assert seen
    assert all(t.get("bound") is True for t in seen)
    assert ledger.unbound_count == 0
    # Also cover a bound tap path (error retry).
    seen.clear()
    device2 = T.FakeDevice([T.ERROR, T._store_header()])
    ledger2 = compile_taskspec(_doc_example_a(), PROFILE).ledger
    res2 = run_cycle(
        device2,
        ledger2,
        profile=PROFILE,
        density=480,
        limits=T.Limits(max_steps=3, max_wall_s=30),
        on_transition=seen.append,
    )
    assert res2.status in {"NO_ACTION", "BUDGET_EXHAUSTED", "ESCALATE"}
    if seen:
        assert all(t.get("bound") is True and t.get("delta", {}).get("bound") is True for t in seen)
        assert any(t.get("delta", {}).get("xy") for t in seen)
    assert ledger2.unbound_count == 0
