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
from mano_android_use.og.project import (
    LEAVE_SURFACES,
    Observation,
    _Node,
    _store_from,
    project_xml,
    sku_attrs,
)

_BOUNDS = re.compile(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]")
_PRICE_OR_COUNT = re.compile(r"[\d\.\s]*")
_CURRENCY = frozenset("\u00a5\uffe5")
_FOLD = str.maketrans({"\uff08": "(", "\uff09": ")", "\uff1a": ":"})
_WS = re.compile(r"[\s\u2000-\u200f\u00a0]+")

KIND_SCREEN = "screen"
KIND_SPEC_SHEET = "spec_sheet"
KIND_OPTION_GROUP = "option_group"
KIND_OPTION = "option"
KIND_ITEM_ROW = "item_row"
KIND_ITEM_BUTTON = "item_button"
KIND_SEARCH_BOX = "search_box"
KIND_CART_LINE = "cart_line"
KIND_CONTROL = "control"
KIND_STORE_CARD = "store_card"

ROLE_STORE_ENTER = "store.enter"
CARD_CLIMB = 4  # levels above the store-name node searched for the clickable card

ZONE_TOP_FRAC = 0.15  # top 15% of the screen height
ZONE_BOTTOM_FRAC = 0.70  # below 70% of the screen height

ROLE_OPEN_SPEC = "open_spec"
ROLE_OPEN_SET = "open_set"
ROLE_PLUS = "plus"

REQUIRED_SPEC_TOKENS = ("spec_summary", "spec_group_headers", "spec_group_tags")
REQUIRED_SPEC_RULES = ("spec_summary_colons", "spec_summary_seps", "spec_note_marks")
REQUIRED_ROW_TOKENS = ("spec_button", "set_button", "search_box")
REQUIRED_ROW_PATTERNS = ("stepper_qty", "tag_only")
REQUIRED_ROW_ROLES = ("stepper_plus",)
REQUIRED_ROW_RULES = ("row_badge_prefixes",)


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


# ---------------------------------------------------------------------------
# Item rows and the search box (P1 slice 2)
# ---------------------------------------------------------------------------

_PRICE_PIECE = re.compile(r"\.?\d+(?:\.\d+)?")
_PRICE_ONE = re.compile(r"[\u00a5\uffe5](\d+(?:\.\d+)?)")


@dataclass(frozen=True)
class _El:
    """One XML node with everything the row/search-box projection reads."""

    el: ET.Element
    label: str
    cls: str
    clickable: bool
    focused: bool
    left: int
    top: int
    right: int
    bottom: int
    has_text_attr: bool

    @property
    def cx(self) -> int:
        return (self.left + self.right) // 2

    @property
    def cy(self) -> int:
        return (self.top + self.bottom) // 2


def _el_of(el: ET.Element) -> _El | None:
    m = _BOUNDS.match(el.attrib.get("bounds", ""))
    if not m:
        return None
    left, top, right, bottom = map(int, m.groups())
    if right <= left or bottom <= top:
        return None
    text = (el.attrib.get("text") or "").strip()
    desc = (el.attrib.get("content-desc") or "").strip()
    return _El(
        el=el,
        label=text or desc,
        cls=(el.attrib.get("class") or "").rsplit(".", 1)[-1],
        clickable=el.attrib.get("clickable") == "true",
        focused=el.attrib.get("focused") == "true",
        left=left, top=top, right=right, bottom=bottom,
        has_text_attr=bool(text),
    )


def _control_of(el: ET.Element, parent: dict[ET.Element, ET.Element]) -> ET.Element | None:
    """The clickable element a labelled node belongs to: itself, or a clickable ancestor at most two
    levels up (the label is often a child of the control)."""
    node: ET.Element | None = el
    for _ in range(3):
        if node is None:
            return None
        if node.attrib.get("clickable") == "true":
            return node
        node = parent.get(node)
    return None


def check_row_profile(profile: Profile) -> None:
    missing = (
        [t for t in REQUIRED_ROW_TOKENS if t not in profile.tokens]
        + [p for p in REQUIRED_ROW_PATTERNS if p not in profile.patterns]
        + [r for r in REQUIRED_ROW_ROLES if r not in profile.roles]
        + [r for r in REQUIRED_ROW_RULES if r not in profile.text_rules]
    )
    if missing:
        raise ValueError(f"profile {profile.id!r} lacks entries needed by row projection: {missing}")


def _row_price(labels: list[str]) -> float | None:
    """First price shown in a row. A price is split over nodes (currency sign, integer, fraction)."""
    for i, text in enumerate(labels):
        one = _PRICE_ONE.fullmatch(text)
        if one:
            return float(one.group(1))
        if text and all(ch in _CURRENCY for ch in text):
            digits = ""
            for piece in labels[i + 1 : i + 3]:
                if _PRICE_PIECE.fullmatch(piece):
                    digits += piece
                else:
                    break
            if digits:
                return float(digits)
    return None


def _button_role(e: _El, profile: Profile) -> str | None:
    """Role of a labelled node. Clickability is resolved by the caller (the label may sit on a
    non-clickable child of the clickable control)."""
    if e.label in profile.tokens["spec_button"]:
        return ROLE_OPEN_SPEC
    if e.label in profile.tokens["set_button"]:
        return ROLE_OPEN_SET
    if any(e.label.startswith(w) for w in profile.roles["stepper_plus"]):
        return ROLE_PLUS
    return None


def _is_row_noise(text: str, profile: Profile) -> bool:
    return (
        not text
        or len(text) < 2
        or text[0] in _CURRENCY
        or bool(_PRICE_OR_COUNT.fullmatch(text))
        or bool(profile.patterns["tag_only"].match(text))
        or text in profile.tokens["spec_button"]
        or text in profile.tokens["set_button"]
        or any(text.startswith(w) for w in profile.text_rules["row_badge_prefixes"])
    )


def project_item_rows(xml_text: str, profile: Profile) -> list[ObjNode]:
    """Menu/search-result rows: name, price and the buttons that act on the row.

    A row is the smallest ancestor of an action button that holds a price and a name. Reading the
    subtree (not a position window) keeps rows from neighbouring rows and from the page behind a
    sheet out of it. Quantity comes from the stepper's own description.
    """
    check_row_profile(profile)
    if not xml_text or not xml_text.strip():
        return []
    root = ET.fromstring(xml_text)
    parent = {child: p for p in root.iter() for child in p}
    qty_pat = profile.patterns["stepper_qty"]

    def labels_in(container: ET.Element) -> list[str]:
        out = []
        for el in container.iter("node"):
            e = _el_of(el)
            if e is not None and e.label:
                out.append(e.label)
        return out

    def name_of(texts: list[str]) -> str | None:
        return next((t for t in texts if not _is_row_noise(t, profile)), None)

    def has_price_and_name(container: ET.Element) -> bool:
        texts = labels_in(container)
        priced = any((t and all(ch in _CURRENCY for ch in t)) or _PRICE_ONE.fullmatch(t) for t in texts)
        return priced and name_of(texts) is not None

    def card_of(button: ET.Element) -> ET.Element | None:
        """The row card: the nearest clickable ancestor that holds a name and a price.

        Cards are clickable (tap opens the item). When no ancestor is clickable, fall back to
        the smallest ancestor that holds a name and a price.
        """
        fallback: ET.Element | None = None
        node = parent.get(button)
        while node is not None:
            if has_price_and_name(node):
                if node.attrib.get("clickable") == "true":
                    return node
                if fallback is None:
                    fallback = node
            node = parent.get(node)
        return fallback

    rows: dict[ET.Element, list[tuple[_El, str]]] = {}
    order: list[ET.Element] = []
    for el in root.iter("node"):
        e = _el_of(el)
        if e is None:
            continue
        role = _button_role(e, profile)
        if role is None:
            continue
        control = _control_of(el, parent)
        ce = _el_of(control) if control is not None else None
        if ce is None:
            continue
        container = card_of(control)
        if container is None:
            continue
        if container not in rows:
            rows[container] = []
            order.append(container)
        rows[container].append((_El(**{**ce.__dict__, "label": e.label}), role))

    out: list[ObjNode] = []
    for container in order:
        texts = labels_in(container)
        name = name_of(texts)
        if name is None:
            continue
        buttons: list[ObjNode] = []
        qty: int | None = None
        seen: set[tuple[str, int, int]] = set()
        for b, role in rows[container]:
            key = (role, b.cx, b.cy)
            if key in seen:
                continue
            seen.add(key)
            if role == ROLE_PLUS:
                m = qty_pat.search(b.label)
                qty = int(m.group(1)) if m else qty
            buttons.append(ObjNode(KIND_ITEM_BUTTON, b.label, b.cx, b.cy, attrs={"role": role}))
        box = _el_of(container)
        cx, cy = (box.cx, box.cy) if box else (0, 0)
        combo = any(b.attrs["role"] == ROLE_OPEN_SET for b in buttons) or "+" in name
        out.append(
            ObjNode(
                KIND_ITEM_ROW, name, cx, cy,
                attrs={**sku_attrs(name, None, profile), "price": _row_price(texts), "combo": combo},
                state={"qty": qty},
                children=tuple(sorted(buttons, key=lambda n: (n.cy, n.cx))),
            )
        )
    return sorted(out, key=lambda n: n.cy)


def project_search_box(xml_text: str, profile: Profile) -> ObjNode | None:
    """The search field, in either form.

    - collapsed: a plain node whose description is the hint; tapping it opens the field.
    - editable: an EditText. Its text is the hint while empty and the query once typed.
    ``state.query`` is the typed text, or None when the field is empty or collapsed.
    """
    check_row_profile(profile)
    if not xml_text or not xml_text.strip():
        return None
    hints = set(profile.tokens["search_box"])
    cands: list[_El] = []
    for el in ET.fromstring(xml_text).iter("node"):
        e = _el_of(el)
        if e is None:
            continue
        if e.cls == "EditText" or e.label in hints:
            cands.append(e)
    if not cands:
        return None
    editable = [c for c in cands if c.cls == "EditText"]
    pick = editable[0] if editable else cands[0]
    query = pick.label if pick.cls == "EditText" and pick.label and pick.label not in hints else None
    return ObjNode(
        KIND_SEARCH_BOX, pick.label, pick.cx, pick.cy,
        state={"editable": pick.cls == "EditText", "focused": pick.focused, "query": query},
    )


def cart_line_nodes(obs: Observation) -> list[ObjNode]:
    """Cart rows from an already projected observation, as the same kind of object as everything else.

    Row parsing stays in project.py (it is gated by the replay baseline); this only re-expresses it.
    ``cx`` is the plus control's x when the row has one, else 0: a cart row has no tap point of its own.
    ``attrs.spec`` is the row's spec line, the evidence a witness binds to.
    """
    out: list[ObjNode] = []
    for line in obs.cart_lines:
        plus = line.get("plus")
        buttons = (
            (ObjNode(KIND_ITEM_BUTTON, "", plus["cx"], plus["cy"], attrs={"role": ROLE_PLUS}),) if plus else ()
        )
        out.append(
            ObjNode(
                KIND_CART_LINE, line["name"], plus["cx"] if plus else 0, line["cy"],
                attrs={**(line.get("attrs") or {}), "spec": line.get("spec")},
                state={"qty": line["qty"]},
                children=buttons,
            )
        )
    return out


def project_controls(xml_text: str, profile: Profile, *, scope: str) -> list[ObjNode]:
    """Named controls offered in ``scope`` ("page", "sheet" or "cart"), from the profile's ``controls``.

    A control is found by label (or by a profile pattern) and resolved to the clickable element it
    belongs to; its tap point is that element's centre. ``zone`` limits a control to the top or bottom
    band of the screen (fractions of the screen height, so no pixel values). ``attrs.effect`` is the
    profile's effect class: a ``commit`` control is reported as an object but is never offered later.
    """
    if not xml_text or not xml_text.strip():
        return []
    root = ET.fromstring(xml_text)
    parent = {child: p for p in root.iter() for child in p}
    els = [(el, e) for el in root.iter("node") if (e := _el_of(el)) is not None]
    height = max((e.bottom for _, e in els), default=0)
    out: list[ObjNode] = []
    seen: set[tuple[str, int, int]] = set()
    for role, spec in profile.controls.items():
        if scope not in spec["scope"]:
            continue
        labels = spec.get("labels")
        pattern = profile.patterns[spec["pattern"]] if "pattern" in spec else None
        for el, e in els:
            if not e.label:
                continue
            if labels is not None and e.label not in labels:
                continue
            if pattern is not None and not pattern.search(e.label):
                continue
            control = _control_of(el, parent)
            ce = _el_of(control) if control is not None else None
            if ce is None:
                continue
            zone = spec.get("zone")
            if zone == "top" and ce.top >= ZONE_TOP_FRAC * height:
                continue
            if zone == "bottom" and ce.top <= ZONE_BOTTOM_FRAC * height:
                continue
            key = (role, ce.cx, ce.cy)
            if key in seen:
                continue
            seen.add(key)
            out.append(ObjNode(KIND_CONTROL, e.label, ce.cx, ce.cy, attrs={"role": role, "effect": spec["effect"]}))
    return sorted(out, key=lambda n: (n.cy, n.cx))


def project_store_cards(xml_text: str, profile: Profile) -> list[ObjNode]:
    """Store results on a list or search page: one clickable card per store name the profile recognises.

    The card is the nearest clickable ancestor of the name (at most ``CARD_CLIMB`` levels up); its
    centre is the tap point. ``attrs`` carries ``brand``, ``branch`` and ``complete`` (the name
    closes on screen), the same reading the Ledger uses for a store header. Names are not trusted
    as the store the user is in; that is decided by ``entered_store``, not here.
    """
    pattern = profile.patterns.get("store_name")
    if pattern is None:
        raise ValueError(f"profile {profile.id!r} has no store_name pattern needed by store cards")
    if not xml_text or not xml_text.strip():
        return []
    root = ET.fromstring(xml_text)
    parent = {child: p for p in root.iter() for child in p}
    out: list[ObjNode] = []
    seen: set[tuple[int, int]] = set()
    for el in root.iter("node"):
        e = _el_of(el)
        if e is None or not e.label:
            continue
        found = _store_from([_Node("", el.attrib.get("text") or "", el.attrib.get("content-desc") or "", 0, 0, False)], pattern)
        if found is None:
            continue
        node: ET.Element | None = el
        for _ in range(CARD_CLIMB + 1):
            if node is None or node.attrib.get("clickable") == "true":
                break
            node = parent.get(node)
        card = _el_of(node) if node is not None and node.attrib.get("clickable") == "true" else None
        if card is None or (card.cx, card.cy) in seen:
            continue
        seen.add((card.cx, card.cy))
        out.append(
            ObjNode(
                KIND_STORE_CARD, found["raw"], card.cx, card.cy,
                attrs={
                    "brand": found["brand"], "branch": found["branch"], "complete": found["complete"],
                    "role": ROLE_STORE_ENTER, "effect": "nav",
                },
            )
        )
    return sorted(out, key=lambda n: (n.cy, n.cx))


def project_screen(
    xml_text: str, profile: Profile, *, density: float, obs: Observation | None = None
) -> ObjNode:
    """Object tree of one frame. A spec sheet or the cart drawer is modal: the page behind it is not offered.

    ``density`` (dpi) is needed for the cart rows (their layout windows are dp). ``state`` carries the
    surface class, the cart badge and whether the drawer's rows add up to the badge (None when unknown).
    Pass ``obs`` when the caller already projected the frame, to avoid parsing it twice.
    """
    if obs is None:
        obs = project_xml(xml_text, profile, density=density)
    base = {"surface": obs.surface, "cart_badge": obs.cart_badge, "cart_consistent": obs.cart_consistent}
    sheet = project_spec_sheet(xml_text, profile)
    if sheet is not None:
        controls = project_controls(xml_text, profile, scope="sheet")
        return ObjNode(
            KIND_SCREEN, "", 0, 0, state={**base, "modal": KIND_SPEC_SHEET}, children=(sheet, *controls)
        )
    if obs.cart_panel:
        controls = project_controls(xml_text, profile, scope="cart")
        return ObjNode(
            KIND_SCREEN, "", 0, 0, state={**base, "modal": "cart_panel"},
            children=(*cart_line_nodes(obs), *controls),
        )
    children: list[ObjNode] = []
    box = project_search_box(xml_text, profile)
    if box is not None:
        children.append(box)
    children.extend(project_item_rows(xml_text, profile))
    if obs.surface in LEAVE_SURFACES and "store_name" in profile.patterns:
        children.extend(project_store_cards(xml_text, profile))
    children.extend(project_controls(xml_text, profile, scope="page"))
    return ObjNode(KIND_SCREEN, "", 0, 0, state={**base, "modal": None}, children=tuple(children))
