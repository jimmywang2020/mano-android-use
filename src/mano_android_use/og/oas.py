"""og OAS (P1): generic object tree for the parts of a screen the projection already names.

Stdlib only. No device, no mano, no LLM. Every App word comes from the Profile.

P1 slice 1 covers the spec sheet:

    spec_sheet
      option_group (label = group header)
        option (label, selected, cx, cy)

Why this exists: accessibility flags on option nodes are useless (clickable, selected and
checked are all false on every option in the corpus). The sheet's own summary line ("selected
spec: a, b, c") is the readable state. Selection is therefore derived from that summary, not
from node flags. Anything the summary does not mention stays ``selected=False`` and any summary
token that matches no option is reported in ``state["unmatched_summary"]``; the projection never
invents a selection.

An option's tap point is the centre of its text node. The node itself is not clickable, but the
touch lands on the clickable parent, so the text centre is a valid point.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Any

from mano_android_use.og.profile import Profile

_BOUNDS = re.compile(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]")
_PRICE_OR_COUNT = re.compile(r"[\d\.\s]*")
_CURRENCY = frozenset("\u00a5\uffe5")
_FOLD = str.maketrans({"\uff08": "(", "\uff09": ")", "\uff1a": ":"})
_WS = re.compile(r"[\s\u2000-\u200f\u00a0]+")

KIND_SPEC_SHEET = "spec_sheet"
KIND_OPTION_GROUP = "option_group"
KIND_OPTION = "option"

REQUIRED_SPEC_TOKENS = ("spec_summary", "spec_group_headers", "spec_group_tags")
REQUIRED_SPEC_RULES = ("spec_summary_colons", "spec_summary_seps", "spec_note_marks")


@dataclass(frozen=True)
class ObjNode:
    """One object on the screen. ``state`` values may be None when the screen does not say."""

    kind: str
    label: str
    cx: int
    cy: int
    attrs: dict[str, Any] = field(default_factory=dict)
    state: dict[str, Any] = field(default_factory=dict)
    children: tuple["ObjNode", ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "label": self.label,
            "xy": [self.cx, self.cy],
            "attrs": self.attrs,
            "state": self.state,
            "children": [c.to_dict() for c in self.children],
        }

    def walk(self):
        yield self
        for c in self.children:
            yield from c.walk()


def check_spec_profile(profile: Profile) -> None:
    missing_t = [t for t in REQUIRED_SPEC_TOKENS if t not in profile.tokens]
    missing_r = [r for r in REQUIRED_SPEC_RULES if r not in profile.text_rules]
    if missing_t or missing_r:
        raise ValueError(
            f"profile {profile.id!r} lacks entries needed by spec-sheet projection: "
            f"tokens={missing_t} text_rules={missing_r}"
        )


def norm_label(text: str) -> str:
    """Fold width variants and drop whitespace so a summary token and an option label compare equal."""
    return _WS.sub("", text).translate(_FOLD)


@dataclass(frozen=True)
class _TextNode:
    text: str
    left: int
    top: int
    right: int
    bottom: int

    @property
    def cx(self) -> int:
        return (self.left + self.right) // 2

    @property
    def cy(self) -> int:
        return (self.top + self.bottom) // 2


def _node_of(el: ET.Element) -> _TextNode | None:
    m = _BOUNDS.match(el.attrib.get("bounds", ""))
    if not m:
        return None
    left, top, right, bottom = map(int, m.groups())
    if right <= left or bottom <= top:
        return None
    text = (el.attrib.get("text") or el.attrib.get("content-desc") or "").strip()
    if not text:
        return None
    return _TextNode(text, left, top, right, bottom)


def _sheet_nodes(
    xml_text: str, summary_prefixes: tuple[str, ...], header_words: set[str]
) -> tuple[list[_TextNode], _TextNode | None]:
    """Text nodes of the spec sheet's own subtree, and its summary node.

    The dump also carries the page behind the sheet (menu rows, prices, buttons) interleaved by
    position, so a geometric slice would mix them in. The sheet is one subtree: the smallest
    ancestor of the summary node that also holds a group header. Only that subtree is read.
    """
    if not xml_text or not xml_text.strip():
        return [], None
    root = ET.fromstring(xml_text)
    parent = {child: p for p in root.iter() for child in p}

    def label(el: ET.Element) -> str:
        return (el.attrib.get("text") or el.attrib.get("content-desc") or "").strip()

    summary_el = next(
        (el for el in root.iter("node") if any(label(el).startswith(p) for p in summary_prefixes)),
        None,
    )
    if summary_el is None:
        return [], None
    container: ET.Element | None = summary_el
    while container is not None and not any(label(el) in header_words for el in container.iter("node")):
        container = parent.get(container)
    scope = container if container is not None else summary_el
    nodes = [n for el in scope.iter("node") if (n := _node_of(el)) is not None]
    summary = _node_of(summary_el)
    return nodes, summary


def summary_tokens(raw: str, profile: Profile) -> tuple[str, ...]:
    """Split the summary line into its selected labels, e.g. 'label: a, b, c' -> (a, b, c)."""
    body = raw
    for colon in profile.text_rules["spec_summary_colons"]:
        if colon in body:
            body = body.split(colon, 1)[1]
            break
    seps = profile.text_rules["spec_summary_seps"]
    parts = [body]
    for sep in seps:
        parts = [p for chunk in parts for p in chunk.split(sep)]
    return tuple(p.strip() for p in parts if p.strip())


def _is_noise(text: str, profile: Profile) -> bool:
    if all(ch in _CURRENCY for ch in text):
        return True
    if _PRICE_OR_COUNT.fullmatch(text):
        return True
    if text in profile.tokens["spec_group_tags"]:
        return True
    return any(mark in text for mark in profile.text_rules["spec_note_marks"])


def project_spec_sheet(xml_text: str, profile: Profile) -> ObjNode | None:
    """Spec sheet object tree, or None when the screen has no spec summary line."""
    check_spec_profile(profile)
    header_words = set(profile.tokens["spec_group_headers"])
    nodes, summary = _sheet_nodes(xml_text, tuple(profile.tokens["spec_summary"]), header_words)
    if summary is None:
        return None

    selected = summary_tokens(summary.text, profile)
    selected_norm = {norm_label(t) for t in selected}
    headers = sorted(
        (n for n in nodes if n.text in header_words and n.cy < summary.cy),
        key=lambda n: n.cy,
    )
    if not headers:
        return ObjNode(
            KIND_SPEC_SHEET, summary.text, summary.cx, summary.cy,
            state={"selected": list(selected), "unmatched_summary": list(selected)},
        )

    groups: dict[int, list[_TextNode]] = {i: [] for i in range(len(headers))}
    for n in nodes:
        if n.cy <= headers[0].cy or n.cy >= summary.cy or n.text in header_words:
            continue
        if _is_noise(n.text, profile):
            continue
        idx = max(i for i, h in enumerate(headers) if h.cy < n.cy)
        groups[idx].append(n)

    matched: set[str] = set()
    group_nodes: list[ObjNode] = []
    for i, h in enumerate(headers):
        opts: list[ObjNode] = []
        for n in sorted(groups[i], key=lambda n: (n.cy, n.cx)):
            is_sel = norm_label(n.text) in selected_norm
            if is_sel:
                matched.add(norm_label(n.text))
            opts.append(ObjNode(KIND_OPTION, n.text, n.cx, n.cy, state={"selected": is_sel}))
        group_nodes.append(
            ObjNode(
                KIND_OPTION_GROUP, h.text, h.cx, h.cy,
                state={"selected": [o.label for o in opts if o.state["selected"]]},
                children=tuple(opts),
            )
        )

    unmatched = [t for t in selected if norm_label(t) not in matched]
    return ObjNode(
        KIND_SPEC_SHEET, summary.text, summary.cx, summary.cy,
        state={"selected": list(selected), "unmatched_summary": unmatched},
        children=tuple(group_nodes),
    )
