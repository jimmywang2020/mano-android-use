"""Reap device-side uiautomator processes left behind by killed ``uiautomator dump``.

When the host kills ``adb shell uiautomator dump`` (exit 137), the device-side
``app_process`` (owned by ``shell``) can survive and keep the UiAutomation
registration. Every later dump then fails with
``UiAutomation ... already registered!`` and observe degrades to screenshot-only,
which silently disables the tree-first path.

Only ``shell``-owned ``app_process`` is touched. Apps (Meituan, WeChat, IME, …)
run under their own ``u0_a*`` users and are never signalled here.
"""

from __future__ import annotations

import re
from typing import Any

# toybox ps default columns: USER PID PPID VSZ RSS WCHAN ADDR S NAME
_REAP_SCRIPT = (
    "n=0; "
    "for p in $(ps -A 2>/dev/null | awk '$1==\"shell\" && $NF==\"app_process\" {print $2}'); "
    "do kill $p 2>/dev/null && n=$((n+1)); done; "
    "echo reaped=$n"
)
_REAPED_RE = re.compile(r"reaped=(\d+)")


def reap_stale_uiautomator(adb: Any) -> int:
    """Kill stale shell-owned uiautomator ``app_process``; best-effort, returns count."""
    try:
        out = adb.shell(_REAP_SCRIPT)
    except Exception:  # noqa: BLE001 — cleanup must never break observe
        return 0
    m = _REAPED_RE.search(str(out or ""))
    return int(m.group(1)) if m else 0
