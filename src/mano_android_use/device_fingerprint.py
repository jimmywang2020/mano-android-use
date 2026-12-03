"""Device fingerprint from adb: ``wm size`` and ``wm density`` (og 2i).

Never guesses. If the Physical line is missing or unparseable, this raises
``FingerprintError``; callers must fail instead of falling back to 1080x2400.

Android prints an optional ``Override`` line when a size or density override is
active. The override is what the screen actually uses, so it is the effective
value; the physical value is kept alongside it for audit.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Protocol


class FingerprintError(RuntimeError):
    """Device size/density could not be read or parsed."""


_SIZE_RE = re.compile(r"^\s*(Physical|Override) size:\s*(\d+)x(\d+)\s*$", re.M)
_DENSITY_RE = re.compile(r"^\s*(Physical|Override) density:\s*(\d+)\s*$", re.M)


class _Shell(Protocol):
    def shell(self, *args: str) -> str: ...


def parse_wm_size(text: str) -> tuple[tuple[int, int], tuple[int, int] | None]:
    """Return (physical, override) from ``adb shell wm size`` output."""
    phys: tuple[int, int] | None = None
    over: tuple[int, int] | None = None
    for kind, w, h in _SIZE_RE.findall(text or ""):
        if kind == "Physical":
            phys = (int(w), int(h))
        else:
            over = (int(w), int(h))
    if phys is None:
        raise FingerprintError(f"wm size: no 'Physical size' line in {text!r}")
    if phys[0] <= 0 or phys[1] <= 0:
        raise FingerprintError(f"wm size: non-positive physical size {phys}")
    return phys, over


def parse_wm_density(text: str) -> tuple[int, int | None]:
    """Return (physical, override) density in dpi from ``adb shell wm density``."""
    phys: int | None = None
    over: int | None = None
    for kind, d in _DENSITY_RE.findall(text or ""):
        if kind == "Physical":
            phys = int(d)
        else:
            over = int(d)
    if phys is None:
        raise FingerprintError(f"wm density: no 'Physical density' line in {text!r}")
    if phys <= 0:
        raise FingerprintError(f"wm density: non-positive physical density {phys}")
    return phys, over


@dataclass(frozen=True)
class DeviceFingerprint:
    serial: str
    physical_size: tuple[int, int]
    override_size: tuple[int, int] | None
    physical_density: int
    override_density: int | None

    @property
    def size(self) -> tuple[int, int]:
        """Effective size: the override when present, else the physical size."""
        return self.override_size or self.physical_size

    @property
    def density(self) -> int:
        """Effective density (dpi): the override when present, else the physical density."""
        return self.override_density or self.physical_density

    def to_dict(self) -> dict[str, Any]:
        return {
            "serial": self.serial,
            "size": list(self.size),
            "density": self.density,
            "physical_size": list(self.physical_size),
            "override_size": list(self.override_size) if self.override_size else None,
            "physical_density": self.physical_density,
            "override_density": self.override_density,
            "source": "adb_wm",
        }


def read_fingerprint(adb: _Shell, serial: str) -> DeviceFingerprint:
    """Read ``wm size`` and ``wm density`` through the given adb shell. Raises FingerprintError."""
    try:
        size_text = adb.shell("wm", "size")
        density_text = adb.shell("wm", "density")
    except Exception as exc:  # noqa: BLE001 — surface as one fingerprint error
        raise FingerprintError(f"adb wm failed: {str(exc)[:200]}") from exc
    phys, over_size = parse_wm_size(size_text)
    pdens, odens = parse_wm_density(density_text)
    return DeviceFingerprint(
        serial=serial,
        physical_size=phys,
        override_size=over_size,
        physical_density=pdens,
        override_density=odens,
    )
