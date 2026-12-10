"""profile.v0 loader and validator.

A profile is the App-specific data that og/ core consumes: package name, text
tokens per surface, regex patterns, roles (retry/back labels), attribute
vocabulary, layout reference, and affordance classes. The core never hardcodes
these values; it reads them from profiles/<app>.json through this module.

project.py, pick.py and cycle.py take the Profile as an explicit argument (2c).
No default profile exists in og/; callers load one with load_profile_by_id.

Layout is in dp (density-independent pixels). layout_px_at(density) converts it
to px for one device: px = dp * density / 160. The reference density (480 for
meituan) is recorded in profile.layout.reference; runtime callers pass the real
density read from adb (og 2i).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Any, Mapping

SCHEMA = "profile.v0"

ID_RE = re.compile(r"^[a-z][a-z0-9_]{1,31}$")
PACKAGE_RE = re.compile(r"^[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)+$")

CATEGORIES = frozenset({"social", "commerce", "ride", "travel", "other"})
PAYMENT_CAPABILITIES = frozenset({"none", "transactional", "transfer", "in_app_purchase"})
AFFORDANCE_CLASSES = frozenset(
    {
        "side_effect.commit",
        "side_effect.social_write",
        "side_effect.system_write",
        "side_effect.delete",
        "side_effect.pay",
    }
)
LAYOUT_UNITS = frozenset({"dp"})
MDPI_BASE = 160  # Android: 1 dp == 1 px at 160 dpi
PX_ROUND = 6  # px decimals kept after conversion; float noise must not move integer px

TOP_KEYS = frozenset(
    {
        "schema",
        "id",
        "package",
        "category",
        "payment_capability",
        "layout",
        "patterns",
        "roles",
        "text_rules",
        "attribute_vocab",
        "tokens",
        "affordances",
        "controls",
    }
)
REQUIRED_KEYS = ("schema", "id", "package", "category", "payment_capability")
LIST_SECTIONS = ("roles", "text_rules", "attribute_vocab", "tokens")
AFFORDANCE_KEYS = frozenset({"class", "carries_payment"})
CONTROL_KEYS = frozenset({"labels", "pattern", "zone", "scope", "effect"})
CONTROL_ZONES = frozenset({"top", "bottom"})
CONTROL_SCOPES = frozenset({"page", "sheet", "cart"})
CONTROL_EFFECTS = frozenset({"observe", "nav", "L0.add", "L0.remove", "commit"})
LAYOUT_KEYS = frozenset({"unit", "reference", "dp"})
REFERENCE_KEYS = frozenset({"width", "height", "density"})


class ProfileError(ValueError):
    """Raised with every problem found, not just the first one."""

    def __init__(self, problems: list[str], source: str = "") -> None:
        self.problems = list(problems)
        self.source = source
        head = f"invalid profile {source}" if source else "invalid profile"
        super().__init__(head + ":\n  " + "\n  ".join(self.problems))


@dataclass(frozen=True)
class Profile:
    id: str
    package: str
    category: str
    payment_capability: str
    layout_unit: str
    layout_reference: Mapping[str, int]
    layout_dp: Mapping[str, float]
    patterns: Mapping[str, re.Pattern]
    roles: Mapping[str, tuple[str, ...]]
    text_rules: Mapping[str, tuple[str, ...]]
    attribute_vocab: Mapping[str, tuple[str, ...]]
    tokens: Mapping[str, tuple[str, ...]]
    affordances: Mapping[str, Mapping[str, Any]]
    source: str = ""
    controls: Mapping[str, Mapping[str, Any]] = field(default_factory=lambda: MappingProxyType({}))

    def layout_px_at(self, density: float) -> dict[str, float]:
        """Layout values in px for a device density (dpi): px = dp * density / 160.

        Rounded to PX_ROUND decimals. Without it, 200 px -> dp -> px can come back as
        199.99999999999997, and a `<=` window comparison at the boundary would flip.
        """
        if isinstance(density, bool) or not isinstance(density, (int, float)) or density <= 0:
            raise ValueError(f"density must be a positive dpi number, got {density!r}")
        return {k: round(v * density / MDPI_BASE, PX_ROUND) for k, v in self.layout_dp.items()}


def _check_str_list(section: str, name: str, value: Any, problems: list[str]) -> None:
    if not isinstance(value, list) or not value:
        problems.append(f"{section}.{name} must be a non-empty list of strings")
        return
    for item in value:
        if not isinstance(item, str) or not item:
            problems.append(f"{section}.{name} contains a non-string or empty item")
            return


def _check_positive_int(where: str, value: Any, problems: list[str]) -> None:
    if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
        problems.append(f"{where} must be a positive integer")


def _check_positive_number(where: str, value: Any, problems: list[str]) -> None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
        problems.append(f"{where} must be a positive number")


def validate(raw: Any) -> list[str]:
    """Return every problem with a decoded profile dict. Empty list means valid."""
    if not isinstance(raw, dict):
        return ["top level must be a JSON object"]

    problems: list[str] = []

    unknown = sorted(set(raw) - TOP_KEYS)
    if unknown:
        problems.append(f"unknown top-level keys: {unknown}")

    for key in REQUIRED_KEYS:
        if key not in raw:
            problems.append(f"missing required key: {key}")

    if raw.get("schema") != SCHEMA:
        problems.append(f"schema must be {SCHEMA!r}, got {raw.get('schema')!r}")

    pid = raw.get("id")
    if "id" in raw and (not isinstance(pid, str) or not ID_RE.match(pid)):
        problems.append(f"id must match {ID_RE.pattern}, got {pid!r}")

    package = raw.get("package")
    if "package" in raw and (not isinstance(package, str) or not PACKAGE_RE.match(package)):
        problems.append(f"package must be a dotted identifier, got {package!r}")

    category = raw.get("category")
    if "category" in raw and category not in CATEGORIES:
        problems.append(f"category must be one of {sorted(CATEGORIES)}, got {category!r}")

    capability = raw.get("payment_capability")
    if "payment_capability" in raw and capability not in PAYMENT_CAPABILITIES:
        problems.append(
            f"payment_capability must be one of {sorted(PAYMENT_CAPABILITIES)}, got {capability!r}"
        )

    problems += _validate_layout(raw.get("layout"))
    problems += _validate_patterns(raw.get("patterns", {}))

    for section in LIST_SECTIONS:
        body = raw.get(section, {})
        if not isinstance(body, dict):
            problems.append(f"{section} must be an object")
            continue
        for name, value in body.items():
            _check_str_list(section, name, value, problems)

    problems += _validate_affordances(raw.get("affordances", {}), capability)
    problems += _validate_controls(raw.get("controls", {}), raw.get("patterns", {}))
    return problems


def _validate_layout(layout: Any) -> list[str]:
    if layout is None:
        return ["missing layout (reference device is required)"]
    if not isinstance(layout, dict):
        return ["layout must be an object"]
    problems: list[str] = []
    unknown = sorted(set(layout) - LAYOUT_KEYS)
    if unknown:
        problems.append(f"unknown layout keys: {unknown}")
    unit = layout.get("unit", "dp")
    if unit not in LAYOUT_UNITS:
        problems.append(f"layout.unit must be 'dp', got {unit!r}")
    reference = layout.get("reference")
    if not isinstance(reference, dict):
        problems.append("layout.reference must be an object with width, height, density")
    else:
        if set(reference) != REFERENCE_KEYS:
            problems.append(f"layout.reference keys must be exactly {sorted(REFERENCE_KEYS)}")
        for key in REFERENCE_KEYS & set(reference):
            _check_positive_int(f"layout.reference.{key}", reference[key], problems)
    dp = layout.get("dp", {})
    if not isinstance(dp, dict):
        problems.append("layout.dp must be an object of name -> positive number")
    else:
        for name, value in dp.items():
            _check_positive_number(f"layout.dp.{name}", value, problems)
    return problems


def _validate_patterns(patterns: Any) -> list[str]:
    if not isinstance(patterns, dict):
        return ["patterns must be an object of name -> regex string"]
    problems: list[str] = []
    for name, regex in patterns.items():
        if not isinstance(regex, str):
            problems.append(f"patterns.{name} must be a string")
            continue
        try:
            re.compile(regex)
        except re.error as exc:
            problems.append(f"patterns.{name} does not compile: {exc}")
    return problems


def _validate_affordances(affordances: Any, capability: Any) -> list[str]:
    if not isinstance(affordances, dict):
        return ["affordances must be an object of label -> {class, carries_payment}"]
    problems: list[str] = []
    for label, spec in affordances.items():
        where = f"affordances[{label!r}]"
        if not isinstance(spec, dict):
            problems.append(f"{where} must be an object")
            continue
        unknown = sorted(set(spec) - AFFORDANCE_KEYS)
        if unknown:
            problems.append(f"{where} unknown keys: {unknown}")
        cls = spec.get("class")
        if cls not in AFFORDANCE_CLASSES:
            problems.append(f"{where}.class must be one of {sorted(AFFORDANCE_CLASSES)}, got {cls!r}")
        carries = spec.get("carries_payment", False)
        if not isinstance(carries, bool):
            problems.append(f"{where}.carries_payment must be a boolean")
        elif carries:
            if cls != "side_effect.commit":
                problems.append(f"{where}: carries_payment is only valid with side_effect.commit")
            if capability == "none":
                problems.append(f"{where}: carries_payment conflicts with payment_capability 'none'")
    return problems


def _validate_controls(controls: Any, patterns: Any) -> list[str]:
    """controls: role -> {labels|pattern, zone?, scope, effect}. A named control is something the
    projection can find on a screen and the candidate step can offer; its effect class decides
    whether it may ever be proposed ("commit" never is)."""
    if not isinstance(controls, dict):
        return ["controls must be an object of role -> spec"]
    problems: list[str] = []
    for role, spec in controls.items():
        where = f"controls[{role!r}]"
        if not isinstance(role, str) or not role:
            problems.append("controls: role must be a non-empty string")
            continue
        if not isinstance(spec, dict):
            problems.append(f"{where} must be an object")
            continue
        unknown = sorted(set(spec) - CONTROL_KEYS)
        if unknown:
            problems.append(f"{where} unknown keys: {unknown}")
        has_labels, has_pattern = "labels" in spec, "pattern" in spec
        if has_labels == has_pattern:
            problems.append(f"{where} needs exactly one of labels, pattern")
        if has_labels:
            _check_str_list(where, "labels", spec["labels"], problems)
        if has_pattern and (not isinstance(patterns, dict) or spec["pattern"] not in patterns):
            problems.append(f"{where}.pattern must name an entry of patterns")
        if "zone" in spec and spec["zone"] not in CONTROL_ZONES:
            problems.append(f"{where}.zone must be one of {sorted(CONTROL_ZONES)}")
        scope = spec.get("scope")
        if not isinstance(scope, list) or not scope or not set(scope) <= CONTROL_SCOPES:
            problems.append(f"{where}.scope must be a non-empty list drawn from {sorted(CONTROL_SCOPES)}")
        if spec.get("effect") not in CONTROL_EFFECTS:
            problems.append(f"{where}.effect must be one of {sorted(CONTROL_EFFECTS)}")
    return problems


def _freeze_list_section(body: dict[str, list[str]]) -> Mapping[str, tuple[str, ...]]:
    return MappingProxyType({k: tuple(v) for k, v in body.items()})


def build(raw: dict[str, Any], source: str = "") -> Profile:
    """Validate and freeze a decoded profile dict. Raises ProfileError on any problem."""
    problems = validate(raw)
    if problems:
        raise ProfileError(problems, source)
    layout = raw["layout"]
    return Profile(
        id=raw["id"],
        package=raw["package"],
        category=raw["category"],
        payment_capability=raw["payment_capability"],
        layout_unit=layout.get("unit", "dp"),
        layout_reference=MappingProxyType(dict(layout["reference"])),
        layout_dp=MappingProxyType(dict(layout.get("dp", {}))),
        patterns=MappingProxyType({k: re.compile(v) for k, v in raw.get("patterns", {}).items()}),
        roles=_freeze_list_section(raw.get("roles", {})),
        text_rules=_freeze_list_section(raw.get("text_rules", {})),
        attribute_vocab=_freeze_list_section(raw.get("attribute_vocab", {})),
        tokens=_freeze_list_section(raw.get("tokens", {})),
        affordances=MappingProxyType(
            {label: MappingProxyType(dict(spec)) for label, spec in raw.get("affordances", {}).items()}
        ),
        source=source,
        controls=MappingProxyType(
            {role: MappingProxyType({k: (tuple(v) if isinstance(v, list) else v) for k, v in spec.items()})
             for role, spec in raw.get("controls", {}).items()}
        ),
    )


def load_profile(path: Path) -> Profile:
    """Load one profile file. Raises ProfileError for JSON or schema problems."""
    path = Path(path)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ProfileError([f"not valid JSON: {exc}"], str(path)) from exc
    return build(raw, source=str(path))


def load_profile_by_id(app_id: str, profiles_dir: Path) -> Profile:
    """Resolve profiles/<app_id>.json. The id is checked before it touches the filesystem."""
    if not ID_RE.match(app_id):
        raise ProfileError([f"app id must match {ID_RE.pattern}, got {app_id!r}"])
    path = Path(profiles_dir) / f"{app_id}.json"
    if not path.is_file():
        raise ProfileError([f"no profile file for app id {app_id!r} under {profiles_dir}"])
    profile = load_profile(path)
    if profile.id != app_id:
        raise ProfileError([f"file id {profile.id!r} does not match requested {app_id!r}"], str(path))
    return profile
