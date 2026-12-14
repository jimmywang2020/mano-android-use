"""Optional external success verifier for android_run (Muse-style checker).

Model ``terminate:success`` is only a candidate; package/label assertions can
veto or confirm. Also used to early-stop when the screen already matches.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from .tree import label_index

# Phase AG: store-footer cart count and the markers that prove we are on a store page.
_CART_COUNT_RE = re.compile(r"已添加\d+件")
_STORE_PAGE_MARKERS: tuple[str, ...] = ("点菜", "商家背景墙")
_CART_DRAWER_MARKER = "已加购商品"

# Phase Z1: 「选规格」on waimai shop-list chrome is not enter-store DONE.
# Prefer strong list markers — bare「起送」also appears on in-store cart bars.
_LIST_CHROME_NEEDLES: tuple[str, ...] = (
    "综合排序",
    "0元起送",
    "减配送费",
    "30分钟送达",
)
_INSTORE_PROOF_NEEDLES: tuple[str, ...] = (
    "请输入商品名",
    "请输入商品",
    "点菜",
    "加入购物车",
)
# Phase AB: strong store-arrive only (AA weak「堂食店」list badge removed).
_STORE_TAB_NEEDLES: tuple[str, ...] = ("外送", "自取")
_ARRIVE_ORIENTED_NEEDLES: tuple[str, ...] = (
    "请输入商品名",
    "请输入商品",
    "商家背景墙",
    "堂食店",
    "外送",
    "自取",
)
_WEAK_STORE_BADGES: tuple[str, ...] = ("堂食店",)

# Phase U2: bare cart chrome alone must not count as acquire DONE (残车假 GOAL).
# Counted「已添加N件」is allowed as intentional cart-size proof; bare「已添加」/「去结算」is not.
_CART_CHROME_WEAK_EXACT: frozenset[str] = frozenset(
    {"已添加", "去结算", "结算", "购物车", "起送"}
)

# Phase AD3: SKU list/search DONE while a prior spec sheet still occludes the UI.
_SPEC_SHEET_MARKERS: tuple[str, ...] = ("份量", "杯型", "已选规格")
# Phase AD4: convenience/supermarket chrome ≠ cafe/store-arrive.
_WRONG_STORE_CHROME: tuple[str, ...] = ("便利店", "超市")
# Home / waimai-channel tiles that contain「超市」but are not inside a 超市店.
_WRONG_STORE_HOME_OR_CHANNEL: tuple[str, ...] = (
    "团购",
    "闪购",
    "酒店",
    "小象超市",
    "pop_dialog_area_kingkong",
    "拼好饭",
    "甜点饮品",
    "超市便利",
)


def arrive_proof_ok(blob: str) -> bool:
    """Strong store-arrive: in-store search box OR header wall + 外送/自取."""
    b = blob or ""
    if "请输入商品名" in b or "请输入商品" in b:
        return True
    if "商家背景墙" in b and ("外送" in b or "自取" in b):
        return True
    return False


def is_spec_sheet_open(blob: str) -> bool:
    """True when Meituan-class SKU spec sheet chrome is visible."""
    b = blob or ""
    return any(m in b for m in _SPEC_SHEET_MARKERS)


def wrong_store_chrome(blob: str) -> bool:
    """便利店/超市 chrome without strong cafe/in-store arrive proof.

    Phase AF: home tiles / ads mentioning 超市 must not veto when in-store
    chrome（选规格/点菜/加入购物车）is already visible.

    f3o/f3p: Meituan home「小象超市」and waimai kingkong「超市便利」also embed
    the substring「超市」— those are channel chrome, not wrong-store pages.
    """
    b = blob or ""
    if not any(m in b for m in _WRONG_STORE_CHROME):
        return False
    if arrive_proof_ok(b):
        return False
    if any(m in b for m in ("选规格", "点菜", "加入购物车", "份量", "杯型")):
        return False
    if any(m in b for m in _WRONG_STORE_HOME_OR_CHANNEL):
        return False
    return True


def _check_targets_sheet_or_cart(check: "SuccessCheck") -> bool:
    """Host intentionally finishing open_spec / confirm_add / cart-count."""
    labs = [str(x) for x in (check.labels_any or [])] + [
        str(x) for x in (check.labels_all or [])
    ]
    for lab in labs:
        if any(m in lab for m in _SPEC_SHEET_MARKERS):
            return True
        if "加入购物车" in lab or lab in {"选好了", "加购"}:
            return True
        if "已添加" in lab and any(ch.isdigit() for ch in lab):
            return True
    return False


def _is_weak_cart_chrome(needle: str) -> bool:
    n = (needle or "").strip()
    if not n:
        return False
    if n in _CART_CHROME_WEAK_EXACT:
        return True
    if n.startswith("差¥") or n.startswith("差￥"):
        return True
    if "起送" in n and "已添加" not in n:
        return True
    # Bare「已添加」without a digit (not「已添加1件」)
    if n.startswith("已添加") and not any(ch.isdigit() for ch in n):
        return True
    return False


@dataclass
class SuccessCheck:
    """Declarative screen assertions (recipe gate).

    - ``package``: foreground package must equal this (exact).
    - ``labels_any``: at least one substring must appear in the search blob.
    - ``labels_all``: every substring must appear (prefer for terminal stages).
    - ``forbid_labels`` / ``require_absent``: none of these substrings may appear
      (e.g. ``请输入终点`` so dest-name hits on the search sheet cannot pass).
    - ``use_xml``: if True, search full accessibility XML (noisy; can false-hit
      buried promo nodes).
    - ``use_foreground_tree``: if True (default), also search systemui-filtered
      :func:`label_index` labels (y-banded, text-first, needle force-keep) so
      deep trees still surface cart/fare bars. Not the Host ``compact_nodes``
      prefix. Ignored when ``use_xml`` is True (full XML already covers it).
    """

    package: str | None = None
    labels_any: list[str] = field(default_factory=list)
    labels_all: list[str] = field(default_factory=list)
    forbid_labels: list[str] = field(default_factory=list)
    use_xml: bool = False
    use_foreground_tree: bool = True

    def is_empty(self) -> bool:
        return (
            not self.package
            and not self.labels_any
            and not self.labels_all
            and not self.forbid_labels
        )

    def has_positive_assertion(self) -> bool:
        """True when Host gave package / labels_any / labels_all (not forbid-only)."""
        return bool(self.package or self.labels_any or self.labels_all)

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        if self.package:
            out["package"] = self.package
        if self.labels_any:
            out["labels_any"] = list(self.labels_any)
        if self.labels_all:
            out["labels_all"] = list(self.labels_all)
        if self.forbid_labels:
            out["forbid_labels"] = list(self.forbid_labels)
        if self.use_xml:
            out["use_xml"] = True
        if not self.use_foreground_tree:
            out["use_foreground_tree"] = False
        return out

    @classmethod
    def from_mapping(cls, raw: dict[str, Any] | None) -> "SuccessCheck | None":
        if not raw:
            return None
        package = raw.get("package")
        labels_any = raw.get("labels_any") or raw.get("labels") or []
        labels_all = raw.get("labels_all") or []
        forbid = (
            raw.get("forbid_labels")
            or raw.get("require_absent")
            or raw.get("labels_forbid")
            or []
        )
        if isinstance(labels_any, str):
            labels_any = [p.strip() for p in labels_any.split(",") if p.strip()]
        if isinstance(labels_all, str):
            labels_all = [p.strip() for p in labels_all.split(",") if p.strip()]
        if isinstance(forbid, str):
            forbid = [p.strip() for p in forbid.split(",") if p.strip()]
        use_fg = raw.get("use_foreground_tree")
        check = cls(
            package=str(package).strip() if package else None,
            labels_any=[str(x) for x in labels_any if str(x).strip()],
            labels_all=[str(x) for x in labels_all if str(x).strip()],
            forbid_labels=[str(x) for x in forbid if str(x).strip()],
            use_xml=bool(raw.get("use_xml")),
            use_foreground_tree=True if use_fg is None else bool(use_fg),
        )
        return None if check.is_empty() else check


@dataclass
class SuccessVerdict:
    ok: bool
    reasons: list[str] = field(default_factory=list)
    matched: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"ok": self.ok, "reasons": self.reasons}
        if self.matched:
            out["matched"] = list(self.matched)
        return out


def _search_blob(
    check: SuccessCheck,
    *,
    package: str,
    summary: str,
    xml: str,
) -> str:
    blob = summary or ""
    if check.use_xml and xml:
        return f"{blob}\n{xml}"
    if check.use_foreground_tree and xml:
        fg = (package or check.package or "").strip() or None
        needles = list(check.labels_any) + list(check.labels_all) + list(check.forbid_labels)
        labels = label_index(
            xml,
            package=fg,
            max_labels=96,
            per_band=36,
            needles=needles,
        )
        if labels:
            blob = f"{blob}\n" + " ".join(labels)
    return blob


def evaluate_success(
    check: SuccessCheck | None,
    *,
    package: str = "",
    summary: str = "",
    xml: str = "",
) -> SuccessVerdict:
    """Return ok=True when check is None/empty or all assertions hold."""
    if check is None or check.is_empty():
        return SuccessVerdict(True, [])

    blob = _search_blob(check, package=package, summary=summary, xml=xml)
    reasons: list[str] = []
    matched: list[str] = []

    def _present(needle: str) -> bool:
        return needle in blob

    if check.package:
        if (package or "").strip() != check.package.strip():
            reasons.append(
                f"package want={check.package!r} got={package!r}"
            )

    for needle in check.labels_all:
        if not _present(needle):
            reasons.append(f"labels_all missing {needle!r}")
        else:
            matched.append(needle)

    if check.labels_any:
        hit = next((n for n in check.labels_any if _present(n)), None)
        if hit is None:
            reasons.append(
                "labels_any none of "
                + ",".join(repr(n) for n in check.labels_any)
            )
        else:
            matched.append(hit)
            # Phase AG: 「已添加N件」 on the store-page footer is residual-cart
            # chrome, not acquire proof, unless the cart drawer marker or a
            # labels_all SKU backs it (false GOAL seen when no sheet was open).
            if (
                _CART_COUNT_RE.fullmatch(hit)
                and not check.labels_all
                and any(_present(m) for m in _STORE_PAGE_MARKERS)
                and not _present(_CART_DRAWER_MARKER)
            ):
                reasons.append(
                    "store_footer_cart_count ≠ acquire "
                    "(已添加N件 on store page; open cart drawer 已加购商品 "
                    "or add a labels_all sku)"
                )
            # Soft gate: bare 已添加/去结算 alone ≠ acquire (Phase U2 残车假 GOAL).
            if _is_weak_cart_chrome(hit):
                alt_sku = next(
                    (
                        n
                        for n in check.labels_any
                        if n != hit and _present(n) and not _is_weak_cart_chrome(n)
                    ),
                    None,
                )
                if alt_sku is not None:
                    matched.append(alt_sku)
                elif check.labels_all:
                    pass
                else:
                    reasons.append(
                        "cart_chrome_alone ≠ acquire "
                        "(need sku in labels_all, or non-chrome labels_any; "
                        "裸已添加/去结算 is residual-cart chrome)"
                    )
            # Soft gate Phase Z1: 选规格 on shop-list chrome ≠ enter-store.
            if hit == "选规格" or "选规格" in hit:
                list_chrome = any(_present(m) for m in _LIST_CHROME_NEEDLES)
                instore = any(_present(m) for m in _INSTORE_PROOF_NEEDLES)
                if list_chrome and not instore:
                    reasons.append(
                        "list_chrome+选规格 ≠ enter-store "
                        "(need 请输入商品名/点菜/加入购物车; "
                        "外卖列表卡片选规格 alone is not menu)"
                    )
            # Soft gate Phase AB: list badge「堂食店」alone ≠ arrive (AA5 regression).
            if any(hit == b or b in hit for b in _WEAK_STORE_BADGES):
                if not arrive_proof_ok(blob):
                    reasons.append(
                        "weak_store_badge ≠ arrive "
                        "(堂食店 on waimai list cards is not store-arrive; "
                        "need 请输入商品名 or 商家背景墙+(外送|自取))"
                    )
            # Soft gate: 外送/自取 alone ≠ arrive.
            if any(hit == t or t in hit for t in _STORE_TAB_NEEDLES):
                if not arrive_proof_ok(blob):
                    reasons.append(
                        "store_tab_alone ≠ arrive "
                        "(need 商家背景墙+(外送|自取) or 请输入商品名)"
                    )

    # Phase AB1: arrive-oriented checks must pass strong proof even if a weak
    # needle matched first (e.g. Host OR'd 堂食店 with stronger labels).
    arrive_oriented = any(
        any(n == x or n in x for n in _ARRIVE_ORIENTED_NEEDLES)
        for x in (check.labels_any or [])
    ) or any(
        any(n == x or n in x for n in _ARRIVE_ORIENTED_NEEDLES)
        for x in (check.labels_all or [])
    )
    if arrive_oriented and not arrive_proof_ok(blob):
        # Avoid duplicate reasons when weak_badge already fired.
        if not any("≠ arrive" in r for r in reasons):
            reasons.append(
                "arrive_proof_weak ≠ store-arrive "
                "(need 请输入商品名 or 商家背景墙+(外送|自取))"
            )

    # Phase AD4: 便利店/超市 chrome must not pass arrive-oriented checks.
    if arrive_oriented and wrong_store_chrome(blob):
        if not any("wrong_store" in r for r in reasons):
            reasons.append(
                "wrong_store_chrome ≠ arrive "
                "(便利店/超市 without 请输入商品名 or 商家背景墙+(外送|自取))"
            )

    # Phase AD3: list/search success while spec sheet still open is false DONE
    # (AC5 #5: 美式弹层下透出「金烘拿铁/选规格」≠ 搜框/列表阶段完成).
    if (
        is_spec_sheet_open(blob)
        and not _check_targets_sheet_or_cart(check)
        and not check.is_empty()
    ):
        reasons.append(
            "spec_sheet_open ≠ list/search DONE "
            "(dismiss 份量/杯型/已选规格 sheet before list/search success; "
            "or set success to 加入购物车/已添加N件/份量)"
        )

    # Forbid labels are vetoes, not proof: a check with only forbid labels must
    # not pass just because the forbidden text is absent (false GOAL_REACHED at
    # step 1 / VLM terminate with no positive evidence).
    if (
        check.forbid_labels
        and not check.package
        and not check.labels_all
        and not check.labels_any
    ):
        reasons.append(
            "forbid-only success check ≠ done "
            "(add a positive label in labels_all or labels_any)"
        )

    for needle in check.forbid_labels:
        if _present(needle):
            reasons.append(f"forbid_labels present {needle!r}")

    return SuccessVerdict(ok=not reasons, reasons=reasons, matched=matched)


def progress_from_verdict(
    check: SuccessCheck | None,
    verdict: SuccessVerdict | None,
) -> dict[str, Any]:
    """Merge-OR progress bits from a successful (or partial) check."""
    out: dict[str, Any] = {}
    if not check or check.is_empty() or not verdict:
        return out
    if verdict.ok:
        out["goal_matched"] = True
    for lab in verdict.matched or []:
        key = f"saw:{lab}"
        out[key] = True
        # Common task bits for Host TaskState
        if lab in {"元", "一口价", "预估", "到手约"} or "元" in lab or "一口价" in lab:
            out["fare_seen"] = True
        if lab in {"加入购物车", "去结算", "结算", "购物车"} or "已添加" in lab:
            out["cart_seen"] = True
    return out
