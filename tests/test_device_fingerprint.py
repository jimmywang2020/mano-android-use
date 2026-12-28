"""2i: device fingerprint from wm size/density; no guessed screen defaults."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from mano_android_use import session as session_mod
from mano_android_use.device_fingerprint import (
    DeviceFingerprint,
    FingerprintError,
    parse_wm_density,
    parse_wm_size,
    read_fingerprint,
)
from mano_android_use.explore_list import _screen_size
from mano_android_use.session import DeviceSession
from mano_android_use.tree import _screen_height


# --- parsing -----------------------------------------------------------------


def test_parse_size_physical_only():
    assert parse_wm_size("Physical size: 1080x2412\n") == ((1080, 2412), None)


def test_parse_size_override_wins_as_effective():
    phys, over = parse_wm_size("Physical size: 1080x2412\nOverride size: 1080x2400\n")
    assert phys == (1080, 2412)
    assert over == (1080, 2400)
    fp = DeviceFingerprint("s", phys, over, 480, None)
    assert fp.size == (1080, 2400)


def test_parse_size_missing_physical_raises():
    with pytest.raises(FingerprintError, match="Physical size"):
        parse_wm_size("Override size: 1080x2400\n")
    with pytest.raises(FingerprintError):
        parse_wm_size("")


def test_parse_density_physical_and_override():
    assert parse_wm_density("Physical density: 480\n") == (480, None)
    phys, over = parse_wm_density("Physical density: 480\nOverride density: 440\n")
    assert (phys, over) == (480, 440)
    assert DeviceFingerprint("s", (1, 1), None, phys, over).density == 440


def test_parse_density_missing_physical_raises():
    with pytest.raises(FingerprintError, match="Physical density"):
        parse_wm_density("garbage")


# --- read through an adb-like shell ------------------------------------------


class _Adb:
    def __init__(self, size_text: str, density_text: str, fail: bool = False, fail_wm_only: bool = False):
        self.size_text = size_text
        self.density_text = density_text
        self.fail = fail
        self.fail_wm_only = fail_wm_only
        self.calls: list[tuple[str, ...]] = []

    def shell(self, *args: str) -> str:
        self.calls.append(args)
        if self.fail or (self.fail_wm_only and args[:1] == ("wm",)):
            raise RuntimeError("device offline")
        if args == ("wm", "size"):
            return self.size_text
        if args == ("wm", "density"):
            return self.density_text
        if args == ("getprop", "ro.build.version.release"):
            return "14"
        raise AssertionError(f"unexpected shell call {args}")

    def foreground_package(self) -> str:
        return "com.sankuai.meituan"


def test_read_fingerprint_reads_both_and_returns_effective_values():
    adb = _Adb("Physical size: 1080x2412", "Physical density: 480")
    fp = read_fingerprint(adb, "ABC")
    assert fp.serial == "ABC"
    assert fp.size == (1080, 2412)
    assert fp.density == 480
    assert fp.to_dict()["source"] == "adb_wm"
    assert ("wm", "size") in adb.calls and ("wm", "density") in adb.calls


def test_read_fingerprint_adb_failure_is_fingerprint_error():
    with pytest.raises(FingerprintError, match="adb wm failed"):
        read_fingerprint(_Adb("", "", fail=True), "ABC")


# --- session wiring ----------------------------------------------------------


def test_begin_trace_journals_fingerprint(tmp_path: Path):
    adb = _Adb("Physical size: 1080x2412", "Physical density: 480")
    s = DeviceSession(serial="ABC", trace_dir=tmp_path / "seed", adb=adb)
    s.begin_trace(traces_root=tmp_path)
    assert s.fingerprint is not None and s.fingerprint.density == 480
    rows = [json.loads(line) for line in (Path(s.trace_dir) / "journal.jsonl").read_text().splitlines()]
    fp_rows = [r for r in rows if r.get("event") == "device_fingerprint"]
    assert len(fp_rows) == 1
    assert fp_rows[0]["size"] == [1080, 2412]
    assert fp_rows[0]["density"] == 480


def test_begin_trace_fails_closed_without_fingerprint(tmp_path: Path):
    adb = _Adb("", "", fail=True)
    s = DeviceSession(serial="ABC", trace_dir=tmp_path / "seed", adb=adb)
    with pytest.raises(FingerprintError):
        s.begin_trace(traces_root=tmp_path)
    assert s.fingerprint is None
    rows = [json.loads(line) for line in (Path(s.trace_dir) / "journal.jsonl").read_text().splitlines()]
    assert any(r.get("event") == "device_fingerprint_error" for r in rows)
    assert not any(r.get("event") == "device_fingerprint" for r in rows)


def test_doctor_reports_fingerprint_and_fails_when_unknown(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(session_mod, "find_adb", lambda: "adb")
    ok_adb = _Adb("Physical size: 1080x2412", "Physical density: 480")
    s = DeviceSession(serial="ABC", trace_dir=tmp_path, adb=ok_adb)
    out = s.doctor()
    assert out["ok"] is True
    assert out["fingerprint"]["density"] == 480

    bad = DeviceSession(serial="ABC", trace_dir=tmp_path, adb=_Adb("", "", fail_wm_only=True))
    out = bad.doctor()
    assert out["ok"] is False  # adb itself answers; only the fingerprint is missing
    assert out["fingerprint"] is None
    assert "adb wm failed" in (out["error"] or "")


# --- removed defaults --------------------------------------------------------


def test_tree_height_no_longer_defaults_to_2400():
    with pytest.raises(ValueError, match="screen height"):
        _screen_height([{"bottom": 0}])
    assert _screen_height([{"bottom": 2412}]) == 2412


def test_explore_size_no_longer_defaults_or_clamps():
    class _S:
        last_size = (0, 0)

    with pytest.raises(ValueError, match="observe the screen"):
        _screen_size(_S())

    class _NoAttr:
        pass

    with pytest.raises(ValueError, match="observe the screen"):
        _screen_size(_NoAttr())
    _S.last_size = (1080, 2412)
    assert _screen_size(_S()) == (1080, 2412)
