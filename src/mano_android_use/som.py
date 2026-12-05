"""Set-of-Mark helpers: number tree-hint targets so the VLM picks an id, not pixels.

When tree_shortcut misses (or is skipped) but a11y still has the Host's
``tree_hints``, we list those hits as ``1..N`` and ask the Grounder to return
``{"action":"click","som":k}``. Pixel coords stay as a fallback.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .tree import resolve_tap_target


def build_som_targets(
    xml: str,
    queries: list[str],
    *,
    package: str | None = None,
    limit: int = 8,
) -> list[dict[str, Any]]:
    """Resolve each query once; return ``[{id, query, x, y, label}, ...]`` (1-based)."""
    out: list[dict[str, Any]] = []
    seen: set[tuple[int, int]] = set()
    for raw in queries:
        q = str(raw or "").strip()
        if not q:
            continue
        hit = resolve_tap_target(xml, q, package=package, limit=8)
        if not hit:
            continue
        xy = (int(hit["x"]), int(hit["y"]))
        if xy in seen:
            continue
        seen.add(xy)
        label = ""
        node = hit.get("hit") if isinstance(hit.get("hit"), dict) else {}
        if isinstance(node, dict):
            label = str(node.get("text") or node.get("desc") or "").strip()
        out.append(
            {
                "id": len(out) + 1,
                "query": q,
                "x": xy[0],
                "y": xy[1],
                "label": label or q,
            }
        )
        if len(out) >= limit:
            break
    return out


def format_som_instruction(targets: list[dict[str, Any]]) -> str:
    if not targets:
        return ""
    lines = [
        "Set-of-Mark candidates (prefer these over free-pixel clicks):",
    ]
    for t in targets:
        lines.append(
            f"{int(t['id'])}. 「{t.get('label') or t.get('query')}」 "
            f"at approx ({int(t['x'])},{int(t['y'])})"
        )
    lines.append(
        'To tap one, return {"action":"click","som":<id>} with the number above. '
        "Only use free coordinate clicks if none of the candidates match the goal."
    )
    return "\n".join(lines)


def resolve_som_action(
    action: dict[str, Any] | None,
    targets: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """If ``action`` names a SoM id, return a click action with pixel coords."""
    if not action or not targets:
        return None
    raw = action.get("som")
    if raw is None:
        raw = action.get("target_id")
    if raw is None and str(action.get("action") or "") == "click":
        # Some models put the id in text: "1" / "som:2"
        text = str(action.get("text") or "").strip()
        if text.isdigit():
            raw = text
        elif text.lower().startswith("som:"):
            raw = text.split(":", 1)[1].strip()
    if raw is None:
        return None
    try:
        sid = int(raw)
    except (TypeError, ValueError):
        return None
    for t in targets:
        if int(t["id"]) == sid:
            return {
                "action": "click",
                "som": sid,
                "text": str(t.get("label") or t.get("query") or ""),
                "pixel": [int(t["x"]), int(t["y"])],
            }
    return None


def overlay_som(
    image: Path,
    targets: list[dict[str, Any]],
) -> Path:
    """Draw numbered markers on a copy of ``image``. Falls back to original if PIL missing."""
    if not targets or not image.is_file():
        return image
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        return image
    try:
        im = Image.open(image).convert("RGB")
    except OSError:
        return image
    draw = ImageDraw.Draw(im)
    font = ImageFont.load_default()
    for t in targets:
        x, y = int(t["x"]), int(t["y"])
        r = 22
        draw.ellipse((x - r, y - r, x + r, y + r), outline=(255, 0, 0), width=3)
        draw.rectangle((x - r, y - r - 28, x + r, y - r), fill=(255, 0, 0))
        draw.text((x - 6, y - r - 26), str(int(t["id"])), fill=(255, 255, 255), font=font)
    out = image.with_name(f"{image.stem}-som{image.suffix or '.png'}")
    try:
        im.save(out)
    except OSError:
        return image
    return out if out.is_file() else image
