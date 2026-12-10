"""Pure design measurement and validation helpers.

Purpose:
    Measures WCAG colour contrast, minimum font size, Inkscape-queried text
    overflow, and manifest validity for graphic design variants without
    rendering or creating side effects.

Data & Logic Flow:
    SVG markup / ``Project`` manifest -> pure XML & WCAG checks + isolated
    Inkscape ``query_box`` -> problem lists, contact sheets, and variant checks
    re-exported via ``media_studio.design`` proxy lookups.

Key Components:
    - ``contrast_ratio`` / ``check_contrast`` / ``check_min_font_size``
    - ``query_box`` / ``check_overflow`` / ``check_variant``
    - ``contact_sheet`` / ``validate_design``
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from xml.etree import ElementTree

from .fonts import _inkscape_environment
from .manifest import Project

SVG_NAMESPACE = "http://www.w3.org/2000/svg"
MIN_FONT_SIZE = 18.0
MIN_BODY_CONTRAST = 4.5
MIN_LARGE_CONTRAST = 3.0
LARGE_TEXT_SIZE = 32.0


def text_elements(svg_text: str) -> list[dict[str, object]]:
    """Every element the checks care about: text, background, and safe area."""

    root = ElementTree.fromstring(svg_text)
    found: list[dict[str, object]] = []
    for element in root.iter():
        tag = element.tag.replace(f"{{{SVG_NAMESPACE}}}", "")
        if tag not in ("text", "rect"):
            continue
        found.append(
            {
                "tag": tag,
                "id": element.get("id") or "",
                "role": element.get("data-role") or "",
                "background": element.get("data-bg") == "true",
                "safe": element.get("data-safe") == "true",
                "fill": element.get("fill") or "",
                "font_size": float(element.get("font-size") or 0),
            }
        )
    return found


def relative_luminance(colour: str) -> float:
    """WCAG relative luminance of ``#rrggbb`` or ``#rrggbbaa``."""

    from .design import DesignError

    text = colour.strip().lstrip("#")
    if len(text) not in (6, 8):
        raise DesignError(f"cannot read colour {colour!r}")
    channels = [int(text[index : index + 2], 16) / 255 for index in (0, 2, 4)]
    linear = [
        value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4
        for value in channels
    ]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast_ratio(first: str, second: str) -> float:
    """WCAG contrast ratio between two colours."""

    one, two = relative_luminance(first), relative_luminance(second)
    lighter, darker = max(one, two), min(one, two)
    return (lighter + 0.05) / (darker + 0.05)


def check_contrast(svg_text: str) -> list[str]:
    """Every text element must be readable against the canvas behind it."""

    elements = text_elements(svg_text)
    background = next((item["fill"] for item in elements if item["background"]), "")
    if not background:
        return ["no background element carries data-bg, so contrast cannot be measured"]

    problems: list[str] = []
    for item in elements:
        if item["role"] != "text":
            continue
        fill = str(item["fill"])
        if not fill.startswith("#"):
            continue
        wanted = MIN_LARGE_CONTRAST if item["font_size"] >= LARGE_TEXT_SIZE else MIN_BODY_CONTRAST
        ratio = contrast_ratio(fill, str(background))
        if ratio < wanted:
            problems.append(
                f"{item['id'] or 'text'}: contrast {ratio:.2f}:1 is below {wanted}:1 "
                f"({fill} on {background})"
            )
    return problems


def check_min_font_size(svg_text: str, minimum: float = MIN_FONT_SIZE) -> list[str]:
    """No text may be too small to read on the target medium."""

    return [
        f"{item['id'] or 'text'}: font size {item['font_size']:.0f} is below {minimum:.0f}"
        for item in text_elements(svg_text)
        if item["role"] == "text" and 0 < item["font_size"] < minimum
    ]


def query_box(svg_path: Path, element_id: str) -> tuple[float, float, float, float] | None:
    """Inkscape's own bounding box for one element.

    Runs in an isolated Inkscape environment (see ``_inkscape_environment``) and
    retries once on a transient ``Gio::DBus::Error`` / SIGABRT (exit 134) crash.
    """

    arguments = [
        "inkscape",
        f"--query-id={element_id}",
        "--query-x",
        "--query-y",
        "--query-width",
        "--query-height",
        str(svg_path),
    ]
    for _attempt in range(2):
        with _inkscape_environment() as env:
            completed = subprocess.run(
                arguments,
                capture_output=True,
                text=True,
                check=False,
                env=env,
            )
        if completed.returncode == 0:
            values = [line.strip() for line in completed.stdout.splitlines() if line.strip()]
            if len(values) >= 4:
                try:
                    x, y, width, height = (float(value) for value in values[:4])
                except ValueError:
                    return None
                return x, y, width, height
            return None
        stderr = completed.stderr or ""
        if "Gio::DBus::Error" not in stderr and completed.returncode != 134:
            break
    return None


def check_overflow(svg_path: Path, svg_text: str, *, tolerance: float = 1.5) -> list[str]:
    """Text must sit inside the template's safe area, measured by the renderer itself."""

    elements = text_elements(svg_text)
    safe_id = next((item["id"] for item in elements if item["safe"] and item["id"]), "")
    if not safe_id:
        return ["no element carries data-safe, so overflow cannot be measured"]
    safe = query_box(svg_path, safe_id)
    if safe is None:
        return [f"could not measure the safe area {safe_id!r}"]

    problems: list[str] = []
    for item in elements:
        if item["role"] != "text" or not item["id"]:
            continue
        box = query_box(svg_path, str(item["id"]))
        if box is None:
            problems.append(f"{item['id']}: could not be measured")
            continue
        x, y, width, height = box
        if (
            x < safe[0] - tolerance
            or y < safe[1] - tolerance
            or x + width > safe[0] + safe[2] + tolerance
            or y + height > safe[1] + safe[3] + tolerance
        ):
            problems.append(
                f"{item['id']}: text box {x:.0f},{y:.0f} {width:.0f}x{height:.0f} leaves the "
                f"safe area at {safe[0]:.0f},{safe[1]:.0f} {safe[2]:.0f}x{safe[3]:.0f}"
            )
    return problems


def check_variant(svg_text: str, svg_path: Path | None = None) -> list[str]:
    """Aggregate the pure variant checks: contrast, min font size, overflow.

    ``svg_path`` is optional; when given the renderer-measured overflow check runs
    against the exported SVG, otherwise only the text-only checks apply.
    """

    problems: list[str] = []
    problems.extend(check_contrast(svg_text))
    problems.extend(check_min_font_size(svg_text))
    if svg_path is not None:
        problems.extend(check_overflow(svg_path, svg_text))
    return problems


def contact_sheet(project: Project, variants: tuple[dict[str, object], ...]) -> Path | None:
    """One image covering every variant, so the set can be reviewed at a glance."""

    pngs = [
        project.root / str(item["export"]["png"])  # type: ignore[index]
        for item in variants
        if isinstance(item.get("export"), dict)
    ]
    if not pngs:
        return None
    sheet = project.root / "out" / "images" / "design-sheet.png"
    completed = subprocess.run(
        [
            "magick",
            "montage",
            *[str(path) for path in pngs],
            "-label",
            "%f",
            "-tile",
            "3x",
            "-geometry",
            "420x420+10+10",
            "-background",
            "#222222",
            "-fill",
            "white",
            "-pointsize",
            "16",
            str(sheet),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    return sheet if completed.returncode == 0 and sheet.is_file() else None


def validate_design(project: Project) -> list[str]:
    """Problems a manifest can have before anything is rendered."""

    from .design import FONT_ROLES, DesignError, load_template

    if project.design is None:
        return []
    problems: list[str] = []
    seen: set[str] = set()
    for variant in project.design.variants:
        if variant.id in seen:
            problems.append(f"design.variants: duplicate id {variant.id!r}")
        seen.add(variant.id)
        try:
            load_template(variant.template)
        except DesignError as error:
            problems.append(f"design.variants[{variant.id}]: {error}")
        if not 0 <= variant.pad <= 1000:
            problems.append(
                f"design.variants[{variant.id}]: pad {variant.pad} "
                "is outside the allowed range 0 to 1000"
            )
        if not variant.headline and not variant.subhead:
            problems.append(f"design.variants[{variant.id}]: needs a headline or a subhead")
    for role, asset_id in project.design.fonts.items():
        if role not in FONT_ROLES and role != "mono":
            problems.append(f"design.fonts: {role!r} is not a known role")
        if asset_id not in project.assets:
            problems.append(
                f"design.fonts.{role}: asset {asset_id!r} is not declared under assets:"
            )
    if project.design.logo and project.design.logo not in project.assets:
        problems.append(f"design.logo: asset {project.design.logo!r} is not declared under assets:")
    return problems
