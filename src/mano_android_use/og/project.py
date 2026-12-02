"""og Sense -> Project (M1): structured observation from a full UI XML dump.

Stdlib only. No device, no mano, no LLM.

Reads what is visible on the screen and nothing more:
- cart_badge:  the "购物车，已添加N件商品" content-desc (total items, 件)
- cart_lines:  per-row steppers "已添加N份" (per-SKU qty, 份), with the row name
               recovered by vertical proximity. Steppers under an open spec
               sheet are reported as pending, never as cart lines.
- store:       brand + branch when a store name is visible on screen
- surface:     coarse screen class (captcha / checkout / spec_sheet /
               cart_panel / store_header / item_detail / store_menu /
               store_search / global_search / store_list / waimai_home /
               error / image_viewer / xml_empty / non_target_app / unknown)

The Ledger (bind/lock) decides identity. Projection never invents a store.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Any

_BOUNDS = re.compile(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]")
_BADGE = re.compile(r"购物车，已添加(\d+)件商品")
_STEPPER = re.compile(r"已添加(\d+)份")
_STORE = re.compile(r"(?P<brand>[\u4e00-\u9fff]{1,3}咖啡)\s*[（(](?P<branch>[^）)]{1,30})")

# Row geometry (device px). Cart rows are ~280px apart; name sits ~40-80px above its stepper.
ROW_NAME_WINDOW = 260
ROW_SPEC_WINDOW = 200
ROW_DEDUPE_PX = 40

_DESC_LIKE = (
    "·", "、", "默认", "一件即送", "月售", "¥", "折后价", "优惠", "已添加", "选规格",
    "加购", "到手", "配送", "距您", "起送", "共减", "再减", "再买", "再享", "装入",
    "选用后", "包含打包费", "官方补贴", "温馨提示", "免配送", "免打包", "店内销量",
    "店内复购", "回头客", "评分", "综合排序", "历史搜索", "猜你想搜", "热门搜索",
    # tags / badges that sit beside product names but are not SKU names
    "热销", "已售罄", "打包费", "招牌", "推荐", "售罄", "新品", "限时",
    "已加购商品", "清空",
)
_TAG_ONLY = re.compile(r"^(\d+\s*(克|g|ml|毫升|份|人份|件)|起)$")
_MEITUAN_PKG = "com.sankuai.meituan"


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
    cart_lines: list[dict[str, Any]] = field(default_factory=list)  # {name, qty, cy, attrs}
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


_DRINK_FAMILIES = ("美式", "拿铁", "摩卡", "卡布奇诺", "澳白", "茶", "柠檬茶")
_MODIFIERS = ("全冰", "冰", "热", "大杯", "中杯", "小杯", "超大杯")


def _is_name_like(text: str) -> bool:
    if not text or len(text) < 2 or len(text) > 24:
        return False
    if re.fullmatch(r"[\d\.\s:+\-]+", text):
        return False
    if _TAG_ONLY.match(text):
        return False
    if text.startswith(("“", "\"")) or text.endswith(("”", "\"")):
        return False
    return not any(k in text for k in _DESC_LIKE)


def _is_desc_line(text: str) -> bool:
    """Row sub-line like '默认·大杯·默认浓度、冰、不另外加糖'."""
    return bool(text) and ("·" in text or "、" in text)


def sku_attrs(name: str | None, desc: str | None = None) -> dict[str, Any]:
    """Structured SKU attributes for class-predicate matching (best effort).

    drink_family: first known family word in the name.
    ice:          True/False from name or row description ('冰' / '热'); None if unknown.
    variant:      name with family + modifiers stripped ('全冰经典拿铁' -> '经典').
    """
    name = name or ""
    desc = desc or ""
    family = next((f for f in _DRINK_FAMILIES if f in name), None)
    if "冰" in name:
        ice: bool | None = True
    elif "热" in name:
        ice = False
    elif "冰" in desc:
        ice = True
    elif "热" in desc:
        ice = False
    else:
        ice = None
    core = name
    if family:
        core = core.replace(family, "", 1)
    for mod in sorted(_MODIFIERS, key=len, reverse=True):
        core = core.replace(mod, "")
    variant = core.strip() or None
    return {"drink_family": family, "ice": ice, "variant": variant}


def _dedupe_steppers(steppers: list[tuple[_Node, int]]) -> list[tuple[_Node, int]]:
    """A row has an outer ViewGroup + an inner TextView with the same qty. Keep one per row."""
    rows: list[tuple[_Node, int]] = []
    for node, qty in sorted(steppers, key=lambda t: t[0].cy):
        if rows and abs(rows[-1][0].cy - node.cy) <= ROW_DEDUPE_PX:
            # prefer the TextView carrier (it is the value itself)
            if node.cls == "TextView" and rows[-1][0].cls != "TextView":
                rows[-1] = (node, qty)
            continue
        rows.append((node, qty))
    return rows


def _name_for_row(row: _Node, names: list[_Node]) -> _Node | None:
    cands = [n for n in names if -40 <= row.cy - n.cy <= ROW_NAME_WINDOW]
    if not cands:
        return None
    return max(cands, key=lambda n: n.cy)  # nearest name above the stepper


def _desc_for_row(row: _Node, descs: list[_Node]) -> str | None:
    cands = [d for d in descs if -40 <= row.cy - d.cy <= ROW_NAME_WINDOW]
    if not cands:
        return None
    return max(cands, key=lambda d: d.cy).text


_WS = re.compile(r"[\s\u2000-\u200f\u00a0]+")


def normalize_branch(branch: str | None) -> str:
    """Canonical branch text: no whitespace/thin spaces, no ellipsis, no closing bracket."""
    if not branch:
        return ""
    s = _WS.sub("", branch)
    s = s.rstrip(".…").rstrip(")）")
    return s


def branch_compatible(a: str | None, b: str | None) -> bool:
    """Same store? Truncated names ('凯达尔集', '凯达尔集...') are compatible with the full name.

    Unknown branch on either side is compatible (no evidence of drift).
    """
    na, nb = normalize_branch(a), normalize_branch(b)
    if not na or not nb:
        return True
    if na == nb or na.startswith(nb) or nb.startswith(na):
        return True
    return False


def _store_from(nodes: list[_Node]) -> dict[str, Any] | None:
    for n in nodes:
        for s in (n.text, n.desc):
            m = _STORE.search(s or "")
            if m:
                brand = m.group("brand")
                raw_branch = m.group("branch")
                branch = normalize_branch(raw_branch)
                # complete = the name closes on screen (')' present, no ellipsis)
                complete = s.rstrip().endswith((")", "）")) and "..." not in s and "…" not in s
                return {
                    "raw": s,
                    "brand": brand,
                    "branch": branch,
                    "complete": complete,
                }
    return None


def project_xml(xml_text: str) -> Observation:
    nodes = _parse_nodes(xml_text)
    texts = [n.text for n in nodes if n.text] + [n.desc for n in nodes if n.desc]

    def has(s: str) -> bool:
        return any(s in t for t in texts)

    sheet_open = has("关闭选规格") or has("已选规格")
    panel_idx = next(
        (i for i, n in enumerate(nodes) if "已加购商品" in (n.text or n.desc)),
        None,
    )
    cart_panel = panel_idx is not None
    store_header = has("商家背景墙")
    search_box = has("请输入商品名")
    checkout_ready = has("去结算")
    in_meituan = not nodes or any(n.package == _MEITUAN_PKG for n in nodes)

    badge = None
    for n in nodes:
        m = _BADGE.search(n.desc)
        if m:
            badge = int(m.group(1))
            break

    names = [n for n in nodes if n.cls == "TextView" and _is_name_like(n.text)]
    descs = [n for n in nodes if n.cls == "TextView" and _is_desc_line(n.text)]
    spec_buttons = [n for n in nodes if n.desc == "选规格"]
    steppers_raw: list[tuple[_Node, int]] = []
    for n in nodes:
        m = _STEPPER.search(n.desc)  # only trust the content-desc, never a bare digit
        if m:
            steppers_raw.append((n, int(m.group(1))))
    steppers = _dedupe_steppers(steppers_raw)

    cart_lines: list[dict[str, Any]] = []
    pending: list[dict[str, Any]] = []
    if sheet_open:
        for row, qty in steppers:
            name = _name_for_row(row, names)
            name_text = name.text if name else None
            pending.append({
                "name": name_text,
                "qty": qty,
                "cy": row.cy,
                "attrs": sku_attrs(name_text, _desc_for_row(row, descs)),
            })
    elif cart_panel and panel_idx is not None:
        # Android dumps occluded background menu nodes before the foreground drawer in tree order.
        # Slice from the "已加购商品" header onward so only foreground cart drawer rows are read.
        panel_nodes = nodes[panel_idx:]
        panel_names = [n for n in panel_nodes if n.cls == "TextView" and _is_name_like(n.text)]
        panel_descs = [n for n in panel_nodes if n.cls == "TextView" and _is_desc_line(n.text)]
        panel_steppers_raw: list[tuple[_Node, int]] = []
        for n in panel_nodes:
            m = _STEPPER.search(n.desc)
            if m and int(m.group(1)) >= 1:
                panel_steppers_raw.append((n, int(m.group(1))))
        for row, qty in _dedupe_steppers(panel_steppers_raw):
            name = _name_for_row(row, panel_names)
            name_text = name.text if name else None
            cart_lines.append({
                "name": name_text,
                "qty": qty,
                "cy": row.cy,
                "attrs": sku_attrs(name_text, _desc_for_row(row, panel_descs)),
            })

    qty_sum = sum(e["qty"] for e in cart_lines)
    if cart_panel and badge is not None:
        consistent: bool | None = qty_sum == badge
    else:
        consistent = None  # cart drawer not open or no badge: cannot judge full cart

    visible: list[dict[str, Any]] = []
    for n in names:
        spec_near = any(abs(b.cy - n.cy) <= ROW_SPEC_WINDOW for b in spec_buttons)
        stepper_near = any(abs(r.cy - n.cy) <= ROW_SPEC_WINDOW for r, _ in steppers)
        if spec_near or stepper_near:
            visible.append({"name": n.text, "cy": n.cy, "spec_button": spec_near})

    meituan_nodes = [n for n in nodes if n.package == _MEITUAN_PKG]
    in_meituan = not nodes or bool(meituan_nodes)
    meituan_labeled = [n for n in meituan_nodes if n.text or n.desc]
    xml_empty = bool(meituan_nodes) and not meituan_labeled

    captcha = (
        has("身份核实")
        or has("请依次点击下图图标")
        or has("请拖动下方滑块")
        or has("请向右滑动滑块")
        or has("请输入图片中的内容")
    )
    checkout = has("立即支付") or has("去支付") or has("确认付款") or has("提交订单")
    error_page = has("云端数据错误") or has("请求异常") or has("重新加载")
    image_viewer = (
        bool(meituan_labeled)
        and len(meituan_labeled) <= 6
        and any(n.text == "/" for n in meituan_labeled)
    )

    if not in_meituan:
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
    elif has("商品评价") or has("点评网友推荐") or (has("加入购物车") and has("本店推荐")):
        surface = "item_detail"
    elif spec_buttons or steppers:
        surface = "store_menu"
    elif has("历史搜索") or has("猜你想搜"):
        surface = "global_search"
    elif search_box:
        surface = "store_search"
    elif has("综合排序") or has("起送"):
        surface = "store_list"
    elif (has("甜点饮品") and has("美食")) or (has("外卖") and has("团购")):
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
        store=_store_from(nodes),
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
