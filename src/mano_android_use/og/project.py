"""og Sense -> Project: structured observation from a full UI XML dump.

Stdlib only. No device, no mano, no LLM.

Every App-specific value (package, labels, regex patterns, layout windows,
attribute vocabulary) comes from a profile.v0 object. project_xml(xml_text, profile, density=dpi)
is the only entry point that interprets screen semantics; the profile is required.

Reads what is visible on the screen and nothing more:
- cart_badge: the cart content-desc total (count in items)
- cart_lines: per-row stepper quantities (count in portions), with the row name
  recovered by vertical proximity. Steppers under an open spec sheet are reported
  as pending, never as cart lines.
- store: brand and branch when a store name is visible on screen
- surface: coarse screen class. Check order matters and is fixed:
  non_target_app, captcha, checkout, spec_sheet, cart_panel, store_header,
  item_detail, store_menu, global_search, store_search, store_list,
  waimai_home, error, image_viewer, xml_empty, unknown.

The Ledger (bind/lock) decides identity. Projection never invents a store.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Any

from mano_android_use.og.profile import Profile

_BOUNDS = re.compile(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]")
_WS = re.compile(r"[\s\u2000-\u200f\u00a0]+")
_NUMERIC_OR_SYMBOL_ONLY = re.compile(r"[\d\.\s:+\-]+")
_QUOTE_OPEN = ("\u201c", '"')
_QUOTE_CLOSE = ("\u201d", '"')

# Tokens and patterns the projection cannot run without. Checked on every call.
REQUIRED_TOKENS = (
    "spec_sheet_open", "spec_button", "cart_panel_anchor", "store_header", "search_box",
    "checkout_ready", "captcha", "checkout", "error", "image_counter",
    "item_detail_review", "item_detail_cart", "item_detail_recommend",
    "global_search", "store_list", "waimai_home_pair_a", "waimai_home_pair_b",
)
REQUIRED_PATTERNS = ("cart_badge", "stepper_qty", "store_name", "tag_only")
REQUIRED_LAYOUT_DP = ("row_name_window", "row_spec_window", "row_dedupe", "row_name_below")


def _check_profile(profile: Profile) -> None:
    missing_t = [t for t in REQUIRED_TOKENS if t not in profile.tokens]
    missing_p = [p for p in REQUIRED_PATTERNS if p not in profile.patterns]
    missing_l = [k for k in REQUIRED_LAYOUT_DP if k not in profile.layout_dp]
    if missing_t or missing_p or missing_l:
        raise ValueError(
            f"profile {profile.id!r} lacks entries needed by projection: "
            f"tokens={missing_t} patterns={missing_p} layout.dp={missing_l}"
        )


@dataclass
class _Node:
    cls: str
    text: str
    desc: str
    cx: int
    cy: int
    clickable: bool
    package: str = ""


@dataclass
class Observation:
    surface: str
    store: dict[str, Any] | None  # {raw, brand, branch, complete}
    store_header: bool
    sheet_open: bool
    cart_panel: bool
    cart_badge: int | None
    cart_lines: list[dict[str, Any]] = field(default_factory=list)  # {name, qty, cy, attrs, spec, plus}
    cart_qty_sum: int = 0
    cart_consistent: bool | None = None
    pending_qty: list[dict[str, Any]] = field(default_factory=list)
    visible_skus: list[dict[str, Any]] = field(default_factory=list)
    checkout_ready: bool = False
    search_box: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "surface": self.surface,
            "store": self.store,
            "store_header": self.store_header,
            "sheet_open": self.sheet_open,
            "cart_panel": self.cart_panel,
            "cart_badge": self.cart_badge,
            "cart_lines": self.cart_lines,
            "cart_qty_sum": self.cart_qty_sum,
            "cart_consistent": self.cart_consistent,
            "pending_qty": self.pending_qty,
            "visible_skus": self.visible_skus,
            "checkout_ready": self.checkout_ready,
            "search_box": self.search_box,
        }


def _parse_nodes(xml_text: str) -> list[_Node]:
    if not xml_text or not xml_text.strip():
        return []
    root = ET.fromstring(xml_text)
    out: list[_Node] = []
    for el in root.iter("node"):
        m = _BOUNDS.match(el.attrib.get("bounds", ""))
        if not m:
            continue
        left, top, right, bottom = map(int, m.groups())
        if right <= left or bottom <= top:
            continue
        out.append(
            _Node(
                cls=(el.attrib.get("class") or "").rsplit(".", 1)[-1],
                text=(el.attrib.get("text") or "").strip(),
                desc=(el.attrib.get("content-desc") or "").strip(),
                cx=(left + right) // 2,
                cy=(top + bottom) // 2,
                clickable=el.attrib.get("clickable") == "true",
                package=(el.attrib.get("package") or "").strip(),
            )
        )
    return out


def _any_in(text: str, words: tuple[str, ...] | list[str]) -> bool:
    return any(w in text for w in words)


def _is_name_like(text: str, profile: Profile) -> bool:
    if not text or len(text) < 2 or len(text) > 24:
        return False
    if _NUMERIC_OR_SYMBOL_ONLY.fullmatch(text):
        return False
    tag_only = profile.patterns["tag_only"]
    if tag_only.match(text):
        return False
    if text.startswith(_QUOTE_OPEN) or text.endswith(_QUOTE_CLOSE):
        return False
    return not _any_in(text, profile.text_rules.get("desc_like", ()))


def _is_desc_line(text: str, profile: Profile) -> bool:
    """Row sub-line made of separator-joined attribute words."""
    return bool(text) and _any_in(text, profile.text_rules.get("desc_separators", ()))


def sku_attrs(name: str | None, desc: str | None, profile: Profile) -> dict[str, Any]:
    """Structured SKU attributes for class-predicate matching (best effort).

    drink_family: first known family word in the name.
    ice:          True/False from name or row description; None if unknown.
    variant:      name with family and modifiers stripped.
    """
    vocab = profile.attribute_vocab
    name = name or ""
    desc = desc or ""
    family = next((f for f in vocab.get("drink_family", ()) if f in name), None)
    ice_true = vocab.get("ice_true", ())
    ice_false = vocab.get("ice_false", ())
    if _any_in(name, ice_true):
        ice: bool | None = True
    elif _any_in(name, ice_false):
        ice = False
    elif _any_in(desc, ice_true):
        ice = True
    elif _any_in(desc, ice_false):
        ice = False
    else:
        ice = None
    core = name
    if family:
        core = core.replace(family, "", 1)
    for mod in sorted(vocab.get("modifier", ()), key=len, reverse=True):
        core = core.replace(mod, "")
    variant = core.strip() or None
    return {"drink_family": family, "ice": ice, "variant": variant}


def _dedupe_steppers(steppers: list[tuple[_Node, int]], dedupe_px: int) -> list[tuple[_Node, int]]:
    """A row has an outer ViewGroup + an inner TextView with the same qty. Keep one per row."""
    rows: list[tuple[_Node, int]] = []
    for node, qty in sorted(steppers, key=lambda t: t[0].cy):
        if rows and abs(rows[-1][0].cy - node.cy) <= dedupe_px:
            # prefer the TextView carrier (it is the value itself)
            if node.cls == "TextView" and rows[-1][0].cls != "TextView":
                rows[-1] = (node, qty)
            continue
        rows.append((node, qty))
    return rows


def _desc_node_for_row(row: _Node, descs: list[_Node], window: int, below: int) -> _Node | None:
    cands = [d for d in descs if -below <= row.cy - d.cy <= window]
    if not cands:
        return None
    return max(cands, key=lambda d: d.cy)


def _name_for_row(
    row: _Node, names: list[_Node], window: int, below: int, desc: _Node | None = None
) -> _Node | None:
    """Product name for one stepper row.

    A cart row reads top-down as: name, spec line, stepper. When the spec line is known,
    the name is the nearest name strictly above it. A name-like label that sits between
    the spec line and the stepper (for example a user caption) is therefore not taken
    as the product name. Without a spec line, use the nearest name above the stepper.
    """
    if desc is not None:
        cands = [n for n in names if 0 < desc.cy - n.cy <= window]
    else:
        cands = [n for n in names if -below <= row.cy - n.cy <= window]
    if not cands:
        return None
    return max(cands, key=lambda n: n.cy)  # nearest above the anchor


def _plus_for_row(row: _Node, plus_nodes: list[_Node], tol: int) -> _Node | None:
    """The clickable increment control on the same stepper row (nearest vertical centre within tol)."""
    cands = [p for p in plus_nodes if abs(p.cy - row.cy) <= tol]
    if not cands:
        return None
    return min(cands, key=lambda p: abs(p.cy - row.cy))


def _desc_for_row(row: _Node, descs: list[_Node], window: int, below: int) -> str | None:
    node = _desc_node_for_row(row, descs, window, below)
    return node.text if node is not None else None


def normalize_spec(spec: str | None) -> str:
    """Canonical spec line for identity: no whitespace, no trailing ellipsis (truncated display).

    Two cart rows with the same product name but different spec lines (for example
    deep-roast vs Italian-roast) are different units; this text tells them apart.
    """
    if not spec:
        return ""
    s = _WS.sub("", spec)
    return s.rstrip(".\u2026")


def normalize_branch(branch: str | None) -> str:
    """Canonical branch text: no whitespace/thin spaces, no ellipsis, no closing bracket."""
    if not branch:
        return ""
    s = _WS.sub("", branch)
    s = s.rstrip(".\u2026").rstrip(")\uff09")
    return s


def branch_compatible(a: str | None, b: str | None) -> bool:
    """Same store? Truncated names are compatible with the full name.

    Unknown branch on either side is compatible (no evidence of drift).
    """
    na, nb = normalize_branch(a), normalize_branch(b)
    if not na or not nb:
        return True
    if na == nb or na.startswith(nb) or nb.startswith(na):
        return True
    return False


def _store_from(nodes: list[_Node], store_pattern: re.Pattern) -> dict[str, Any] | None:
    for n in nodes:
        for s in (n.text, n.desc):
            m = store_pattern.search(s or "")
            if m:
                brand = m.group("brand")
                raw_branch = m.group("branch")
                branch = normalize_branch(raw_branch)
                # complete = the name closes on screen (closing bracket present, no ellipsis)
                complete = s.rstrip().endswith((")", "\uff09")) and "..." not in s and "\u2026" not in s
                return {
                    "raw": s,
                    "brand": brand,
                    "branch": branch,
                    "complete": complete,
                }
    return None


# Surfaces whose store name is the store the user is in: the header of the store page, or the
# cart drawer of that store. store_list, global_search, store_search and the rest can show a
# store that is only a search or list result, so their store name is not evidence of where the
# user is. Lock, brand reject and the store context all read the store through entered_store().
ENTERED_STORE_SURFACES = frozenset({"store_header", "cart_panel"})


def entered_store(obs: Observation) -> dict[str, Any] | None:
    """The store the user is in, or None when the screen is not a store page or cart drawer."""
    return obs.store if obs.surface in ENTERED_STORE_SURFACES else None


# Surfaces that leave the store the user was in (search or list results replace the store page).
LEAVE_SURFACES = frozenset({"global_search", "store_list"})


class StoreContext:
    """Which branch the screen belongs to, carried from frame to frame (store-switch rule).

    A cart is per store, so a cart frame says nothing about a branch by itself. The context is
    set by a complete entered-store name (store header of a branch) and cleared by a leave
    surface. ``branch`` is None when the context is unknown. Drift to another branch sets it to
    that branch, which makes the cart not attributable to the locked branch.

    Frames are observed in order; observing the same frame twice gives the same result.
    """

    def __init__(self) -> None:
        self.branch: str | None = None

    def observe(self, obs: Observation) -> None:
        store = entered_store(obs)
        if store is not None and store["complete"]:
            self.branch = store["branch"]
        elif obs.surface in LEAVE_SURFACES:
            self.branch = None

    def same_store_as(self, locked_branch: str | None) -> bool:
        """True only when the context is known and is the locked branch (or a truncated form of it)."""
        return (
            locked_branch is not None
            and self.branch is not None
            and branch_compatible(locked_branch, self.branch)
        )


def project_xml(xml_text: str, profile: Profile, *, density: float | None = None) -> Observation:
    """Project one screen. ``density`` (dpi) converts the profile's dp layout to px.

    Required: the layout is in dp, so there is no density-free answer. Callers take it
    from the run's device fingerprint (og 2i) or, for historical runs, label it assumed.
    """
    _check_profile(profile)
    if density is None:
        raise ValueError("project_xml needs the device density (dpi): profile layout is in dp")
    pat = profile.patterns
    tok = profile.tokens
    px = profile.layout_px_at(density)
    pkg = profile.package
    row_name_window = px["row_name_window"]
    row_spec_window = px["row_spec_window"]
    row_dedupe = px["row_dedupe"]
    row_name_below = px["row_name_below"]

    nodes = _parse_nodes(xml_text)
    texts = [n.text for n in nodes if n.text] + [n.desc for n in nodes if n.desc]

    def has(s: str) -> bool:
        return any(s in t for t in texts)

    def has_any(token: str) -> bool:
        return any(has(t) for t in tok[token])

    def has_all(token: str) -> bool:
        return all(has(t) for t in tok[token])

    sheet_open = has_any("spec_sheet_open")
    panel_idx = next(
        (i for i, n in enumerate(nodes) if _any_in(n.text or n.desc, tok["cart_panel_anchor"])),
        None,
    )
    cart_panel = panel_idx is not None
    store_header = has_any("store_header")
    search_box = has_any("search_box")
    checkout_ready = has_any("checkout_ready")

    badge = None
    for n in nodes:
        m = pat["cart_badge"].search(n.desc)
        if m:
            badge = int(m.group(1))
            break

    names = [n for n in nodes if n.cls == "TextView" and _is_name_like(n.text, profile)]
    descs = [n for n in nodes if n.cls == "TextView" and _is_desc_line(n.text, profile)]
    spec_buttons = [n for n in nodes if n.desc in tok["spec_button"]]
    steppers_raw: list[tuple[_Node, int]] = []
    for n in nodes:
        m = pat["stepper_qty"].search(n.desc)  # only trust the content-desc, never a bare digit
        if m:
            steppers_raw.append((n, int(m.group(1))))
    steppers = _dedupe_steppers(steppers_raw, row_dedupe)

    cart_lines: list[dict[str, Any]] = []
    pending: list[dict[str, Any]] = []
    if sheet_open:
        for row, qty in steppers:
            name = _name_for_row(row, names, row_name_window, row_name_below)
            name_text = name.text if name else None
            spec_text = _desc_for_row(row, descs, row_name_window, row_name_below)
            pending.append({
                "name": name_text,
                "qty": qty,
                "cy": row.cy,
                "attrs": sku_attrs(name_text, spec_text, profile),
                "spec": normalize_spec(spec_text),
            })
    elif cart_panel and panel_idx is not None:
        # Android dumps occluded background menu nodes before the foreground drawer in tree order.
        # Slice from the cart-panel anchor onward so only foreground cart drawer rows are read.
        panel_nodes = nodes[panel_idx:]
        panel_names = [n for n in panel_nodes if n.cls == "TextView" and _is_name_like(n.text, profile)]
        panel_descs = [n for n in panel_nodes if n.cls == "TextView" and _is_desc_line(n.text, profile)]
        panel_steppers_raw: list[tuple[_Node, int]] = []
        for n in panel_nodes:
            m = pat["stepper_qty"].search(n.desc)
            if m and int(m.group(1)) >= 1:
                panel_steppers_raw.append((n, int(m.group(1))))
        plus_labels = profile.roles.get("stepper_plus", ())
        plus_nodes = [
            n for n in panel_nodes
            if n.clickable and plus_labels and any(n.desc.startswith(t) for t in plus_labels)
        ]
        for row, qty in _dedupe_steppers(panel_steppers_raw, row_dedupe):
            desc_node = _desc_node_for_row(row, panel_descs, row_name_window, row_name_below)
            name = _name_for_row(row, panel_names, row_name_window, row_name_below, desc=desc_node)
            name_text = name.text if name else None
            spec_text = desc_node.text if desc_node is not None else None
            plus = _plus_for_row(row, plus_nodes, row_dedupe)
            cart_lines.append({
                "name": name_text,
                "qty": qty,
                "cy": row.cy,
                "attrs": sku_attrs(name_text, spec_text, profile),
                "spec": normalize_spec(spec_text),
                # Tap target for "+1" on this row (clickable ViewGroup, content-desc 增加，已添加N份).
                "plus": {"cx": plus.cx, "cy": plus.cy} if plus is not None else None,
            })

    qty_sum = sum(e["qty"] for e in cart_lines)
    if cart_panel and badge is not None:
        consistent: bool | None = qty_sum == badge
    else:
        consistent = None  # cart drawer not open or no badge: cannot judge full cart

    visible: list[dict[str, Any]] = []
    for n in names:
        spec_near = any(abs(b.cy - n.cy) <= row_spec_window for b in spec_buttons)
        stepper_near = any(abs(r.cy - n.cy) <= row_spec_window for r, _ in steppers)
        if spec_near or stepper_near:
            visible.append({"name": n.text, "cy": n.cy, "spec_button": spec_near})

    meituan_nodes = [n for n in nodes if n.package == pkg]
    in_app = not nodes or bool(meituan_nodes)
    app_labeled = [n for n in meituan_nodes if n.text or n.desc]
    xml_empty = bool(meituan_nodes) and not app_labeled

    captcha = has_any("captcha")
    checkout = has_any("checkout")
    error_page = has_any("error")
    image_viewer = (
        bool(app_labeled)
        and len(app_labeled) <= 6
        and any(n.text in tok["image_counter"] for n in app_labeled)
    )
    item_detail = has_any("item_detail_review") or (
        has_any("item_detail_cart") and has_any("item_detail_recommend")
    )
    global_search = has_any("global_search")
    store_list = has_any("store_list")
    waimai_home = has_all("waimai_home_pair_a") or has_all("waimai_home_pair_b")

    if not in_app:
        surface = "non_target_app"
    elif captcha:
        surface = "captcha"
    elif checkout:
        surface = "checkout"
    elif sheet_open:
        surface = "spec_sheet"
    elif cart_panel:
        surface = "cart_panel"
    elif store_header:
        surface = "store_header"
    elif item_detail:
        surface = "item_detail"
    elif spec_buttons or steppers:
        surface = "store_menu"
    elif global_search:
        surface = "global_search"
    elif search_box:
        surface = "store_search"
    elif store_list:
        surface = "store_list"
    elif waimai_home:
        surface = "waimai_home"
    elif error_page:
        surface = "error"
    elif image_viewer:
        surface = "image_viewer"
    elif xml_empty:
        surface = "xml_empty"
    else:
        surface = "unknown"

    return Observation(
        surface=surface,
        store=_store_from(nodes, pat["store_name"]),
        store_header=store_header,
        sheet_open=sheet_open,
        cart_panel=cart_panel,
        cart_badge=badge,
        cart_lines=cart_lines,
        cart_qty_sum=qty_sum,
        cart_consistent=consistent,
        pending_qty=pending,
        visible_skus=visible,
        checkout_ready=checkout_ready,
        search_box=search_box,
    )
