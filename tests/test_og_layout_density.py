"""2h: profile layout is dp; projection and cycle need the device density explicitly."""

from __future__ import annotations

import inspect
from pathlib import Path

import pytest

from mano_android_use.og.cycle import run_cycle
from mano_android_use.og.profile import load_profile_by_id
from mano_android_use.og.project import project_xml

PROFILE = load_profile_by_id("meituan", Path(__file__).resolve().parents[1] / "profiles")

XML = '<hierarchy><node package="com.sankuai.meituan" text="x" bounds="[0,0][1080,2412]"/></hierarchy>'


def test_project_xml_requires_density():
    with pytest.raises(ValueError, match="needs the device density"):
        project_xml(XML, PROFILE)


def test_project_xml_density_is_keyword_only_and_accepted():
    assert project_xml(XML, PROFILE, density=480).surface is not None


def test_run_cycle_density_is_required_keyword():
    sig = inspect.signature(run_cycle)
    assert sig.parameters["density"].kind is inspect.Parameter.KEYWORD_ONLY
    assert sig.parameters["density"].default is inspect.Parameter.empty


def test_dp_scales_window_with_density():
    """A device at 420 dpi has smaller px windows for the same dp layout (not a silent 480 fallback)."""
    at_480 = PROFILE.layout_px_at(480)
    at_420 = PROFILE.layout_px_at(420)
    assert at_420["row_name_window"] == pytest.approx(at_480["row_name_window"] * 420 / 480)
