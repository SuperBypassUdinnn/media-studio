"""The design path: brand tokens to rendered variants, with checks that can fail.

Templates are SVG with placeholders, exported by Inkscape and finished by ImageMagick. The checks
are measurements, not opinions: WCAG contrast from the colours actually written into the file, text
boxes from Inkscape's own geometry query against the template's safe area, the smallest font size
present, and whether the export matches the size the variant asked for.
"""

from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from .fonts import (
    escape,
    family_of,
    font_environment,
    run_inkscape,
)
from .manifest import Project, VariantSpec

TEMPLATE_DIRECTORY = "templates/design"
XLINK_NAMESPACE = "http://www.w3.org/1999/xlink"
DEFAULT_TOKENS = {"primary": "#101010", "accent": "#C8A24A", "ink": "#FFFFFF"}
FONT_ROLES = ("heading", "body")
# The safe area is a fraction of the canvas, so a 9:16 story and a square post keep the
# same optical margin instead of a fixed pixel box that dwarfs a small canvas.
SAFE_RATIOS = {
    "social-post": (0.05, 0.05),
    "video-thumbnail": (0.05, 0.05),
    "poster-a3": (0.08, 0.057),
}
DEFAULT_SAFE_RATIO = (0.05, 0.05)
FIT_PRESERVE = {"contain": "xMidYMid meet", "cover": "xMidYMid slice"}


class DesignError(RuntimeError):
    """Raised when a variant cannot be composed or exported."""


@dataclass(frozen=True)
class DesignReport:
    """What one render produced, and whether it passes."""

    variants: tuple[dict[str, object], ...]
    sheet: Path | None = None
    report_path: Path | None = None
    problems: tuple[str, ...] = field(default=())

    @property
    def ok(self) -> bool:
        return not self.problems and all(bool(item["ok"]) for item in self.variants)


def template_directory() -> Path:
    """The `templates/design` directory inside the checkout."""

    here = Path(__file__).resolve()
    for candidate in here.parents:
        directory = candidate / TEMPLATE_DIRECTORY
        if directory.is_dir() and list(directory.glob("*.svg")):
            return directory
    raise DesignError(
        "no design templates found; run media-studio from its git checkout "
        "(expected <repo>/templates/design/*.svg)"
    )


def load_template(name: str) -> str:
    """Read one template, refusing an unknown or escaping name."""

    path = (template_directory() / f"{name}.svg").resolve()
    if path.parent != template_directory() or not path.is_file():
        raise DesignError(f"no design template {name!r}")
    return path.read_text(encoding="utf-8")


def brand_tokens(project: Project) -> dict[str, str]:
    """Palette entries the templates need, with stated defaults when the manifest is quiet."""

    tokens = dict(DEFAULT_TOKENS)
    for name, value in project.brand.palette.items():
        if name in tokens:
            tokens[name] = value
    return tokens


def font_families(project: Project, environment: dict[str, str]) -> dict[str, str]:
    """Resolve the project's font roles to family names a renderer can ask for."""

    families: dict[str, str] = {}
    for role in FONT_ROLES:
        asset_id = project.design.fonts.get(role) if project.design else None
        if not asset_id:
            continue
        relative = project.assets.get(asset_id)
        if not relative:
            raise DesignError(f"font role {role!r} names asset {asset_id!r}, which is not declared")
        path = project.root / relative
        if not path.is_file():
            raise DesignError(f"font for {role!r} is not staged at {relative}")
        families[role] = family_of(path, environment)
    return families


def safe_box(template: str, width: int, height: int) -> tuple[int, int, int, int]:
    """The template's safe area as a proportional box inside the canvas."""

    x_ratio, y_ratio = SAFE_RATIOS.get(template, DEFAULT_SAFE_RATIO)
    x = round(width * x_ratio)
    y = round(height * y_ratio)
    return x, y, width - 2 * x, height - 2 * y


def _foreground_box(
    width: int,
    height: int,
    safe: tuple[int, int, int, int],
    position: str,
) -> tuple[int, int, int, int]:
    """Where the variant's cutout image sits, inside the safe area."""

    safe_x, safe_y, safe_w, safe_h = safe
    if position == "full":
        return safe_x, safe_y, safe_w, safe_h
    box_w = round(safe_w * 0.5)
    box_h = round(safe_h * 0.5)
    box_y = safe_y + (safe_h - box_h) // 2
    if position == "left":
        return safe_x, box_y, box_w, box_h
    if position == "center":
        return safe_x + (safe_w - box_w) // 2, box_y, box_w, box_h
    return safe_x + safe_w - box_w, box_y, box_w, box_h


def _layout(variant: VariantSpec, template: str) -> dict[str, str]:
    """Canvas-dependent anchors and type sizes, resolved from the safe-area box."""

    width, height = variant.width, variant.height
    safe_x, safe_y, safe_w, safe_h = safe_box(template, width, height)
    headline_size = variant.headline_size or round(height * 0.08)
    subhead_size = variant.subhead_size or round(height * 0.037)
    layout = {
        "safe_x": str(safe_x),
        "safe_y": str(safe_y),
        "safe_w": str(safe_w),
        "safe_h": str(safe_h),
        "headline_size": str(headline_size),
        "subhead_size": str(subhead_size),
        "headline_y": str(safe_y + round(safe_h * 0.48)),
        "subhead_y": str(safe_y + round(safe_h * 0.648)),
        "bar_y": str(safe_y + round(safe_h * 0.565)),
        "bar_w": str(round(safe_w * 0.185)),
        "bar_h": str(max(round(height * 0.011), 1)),
        "logo_x": str(safe_x),
        "logo_y": str(safe_y + round(safe_h * 0.78)),
        "logo_w": str(round(safe_w * 0.235)),
        "logo_h": str(round(safe_w * 0.235)),
        "band_y": str(safe_y + round(safe_h * 0.66)),
        "band_h": str(height - (safe_y + round(safe_h * 0.66))),
    }
    if template == "video-thumbnail":
        logo_size = round(safe_h * 0.235)
        layout.update(
            headline_y=str(safe_y + round(safe_h * 0.40)),
            subhead_y=str(safe_y + round(safe_h * 0.82)),
            logo_x=str(safe_x + safe_w - logo_size),
            logo_y=str(safe_y),
            logo_w=str(logo_size),
            logo_h=str(logo_size),
        )
    elif template == "poster-a3":
        layout.update(
            rule_y=str(safe_y + round(safe_h * 0.69)),
            rule_w=str(round(safe_w * 0.204)),
            rule_h=str(max(round(height * 0.002), 1)),
            logo_y=str(safe_y + round(safe_h * 0.90)),
            logo_w=str(round(safe_w * 0.163)),
            logo_h=str(round(safe_h * 0.055)),
        )
    return layout


def _asset_href(project: Project, asset_id: str, role: str) -> str:
    relative = project.assets.get(asset_id)
    if not relative:
        raise DesignError(f"{role} names asset {asset_id!r}, which is undeclared")
    path = project.root / relative
    if not path.is_file():
        raise DesignError(f"{role} is not staged at {relative}")
    return path.as_uri()


def compose(project: Project, variant: VariantSpec, environment: dict[str, str]) -> str:
    """Substitute a template with brand tokens, fonts, and the variant's words."""

    tokens = brand_tokens(project)
    families = font_families(project, environment)
    if not families.get("heading") or not families.get("body"):
        # Falling back to a family every machine has keeps a render possible, and the report says
        # which family was actually used.
        families.setdefault("heading", "sans-serif")
        families.setdefault("body", "sans-serif")

    logo_href = ""
    if project.design is not None and project.design.logo:
        logo_href = _asset_href(project, project.design.logo, "design.logo")

    foreground_href = ""
    if variant.image:
        foreground_href = _asset_href(
            project, variant.image, f"design.variants[{variant.id}].image"
        )

    values = {
        "width": str(variant.width),
        "height": str(variant.height),
        "headline": escape(variant.headline),
        "subhead": escape(variant.subhead),
        "primary": tokens["primary"],
        "accent": tokens["accent"],
        "ink": tokens["ink"],
        "font_heading": families["heading"],
        "font_body": families["body"],
        "logo_href": logo_href,
        "foreground_href": foreground_href,
        "foreground_preserve": FIT_PRESERVE[variant.image_fit],
        **_layout(variant, variant.template),
    }
    foreground_x, foreground_y, foreground_w, foreground_h = _foreground_box(
        variant.width,
        variant.height,
        safe_box(variant.template, variant.width, variant.height),
        variant.image_position,
    )
    values.update(
        {
            "foreground_x": str(foreground_x),
            "foreground_y": str(foreground_y),
            "foreground_w": str(foreground_w),
            "foreground_h": str(foreground_h),
        }
    )
    composed = load_template(variant.template)
    for name, value in values.items():
        composed = composed.replace(f"{{{{{name}}}}}", value)

    if not logo_href:
        # Drop the image element rather than leave an empty href behind.
        composed = re.sub(r"<image id=\"logo\".*?/>", "", composed, flags=re.DOTALL)
    if not foreground_href:
        composed = re.sub(r"<image id=\"foreground\".*?/>", "", composed, flags=re.DOTALL)
    return composed


def render_variant(
    project: Project, variant: VariantSpec, environment: dict[str, str]
) -> dict[str, object]:
    """Compose, export, and check one variant."""

    images = project.root / "out" / "images"
    images.mkdir(parents=True, exist_ok=True)
    svg_path = images / f"{variant.id}.svg"
    composed = compose(project, variant, environment)
    svg_path.write_text(composed, encoding="utf-8")

    png_path = images / f"{variant.id}.png"
    pdf_path = images / f"{variant.id}.pdf"
    for export, extra in (
        (png_path, [f"--export-width={variant.width}"]),
        (pdf_path, []),
    ):
        kind = export.suffix.lstrip(".")
        completed = run_inkscape(
            [
                f"--export-type={kind}",
                f"--export-filename={export}",
                *extra,
                str(svg_path),
            ],
            destination=export,
            environment=environment,
        )
        if completed.returncode != 0 or not export.is_file():
            raise DesignError(
                f"inkscape could not export {kind} for {variant.id}: "
                f"{completed.stderr.strip()[:200]}"
            )

    problems: list[str] = []
    problems.extend(check_contrast(composed))
    problems.extend(check_min_font_size(composed))
    problems.extend(check_overflow(svg_path, composed))
    actual = _png_size(png_path)
    if actual != (variant.width, variant.height):
        problems.append(
            f"export is {actual[0]}x{actual[1]}, expected {variant.width}x{variant.height}"
        )

    finish = {
        "trim": variant.trim,
        "pad": variant.pad,
        "profile": variant.profile,
        "final_size": [variant.width, variant.height],
    }
    if variant.trim or variant.pad or variant.profile is not None:
        command: list[str] = ["magick", str(png_path)]
        if variant.trim:
            command.extend(["-trim", "+repage"])
        if variant.pad:
            command.extend(["-bordercolor", "none", "-border", str(variant.pad)])
        if variant.profile == "srgb":
            command.extend(["-colorspace", "sRGB"])
        command.append(str(png_path))
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            check=False,
        )
        if completed.returncode != 0 or not png_path.is_file():
            problems.append(
                f"magick could not finish {variant.id}: {completed.stderr.strip()[:2000]}"
            )
        else:
            finish["final_size"] = list(_png_size(png_path))

    return {
        "id": variant.id,
        "template": variant.template,
        "size": [variant.width, variant.height],
        "finish": finish,
        "export": {
            "svg": str(svg_path.relative_to(project.root)),
            "png": str(png_path.relative_to(project.root)),
            "pdf": str(pdf_path.relative_to(project.root)),
        },
        "checks": {
            "contrast": [problem for problem in problems if "contrast" in problem],
            "overflow": [
                problem for problem in problems if "safe area" in problem or "measured" in problem
            ],
            "font_size": [problem for problem in problems if "font size" in problem],
            "resolution": [problem for problem in problems if "expected" in problem],
        },
        "problems": problems,
        "ok": not problems,
    }


def _png_size(path: Path) -> tuple[int, int]:
    completed = subprocess.run(
        ["magick", "identify", "-format", "%w %h", str(path)],
        capture_output=True,
        text=True,
        check=False,
    )
    try:
        width, height = (int(value) for value in completed.stdout.split()[:2])
    except (ValueError, IndexError):
        return (0, 0)
    return (width, height)


def render(
    project: Project,
    variant_id: str | None = None,
    *,
    check_only: bool = False,
) -> DesignReport:
    """Render every declared variant, or just one, and report the measurements."""

    if project.design is None or not project.design.variants:
        raise DesignError(
            "project.yaml has no design.variants; add a design section naming a template and size"
        )
    variants = [
        variant
        for variant in project.design.variants
        if variant_id is None or variant.id == variant_id
    ]
    if not variants:
        raise DesignError(f"no variant {variant_id!r} in project.yaml")

    environment = font_environment(project)
    results: list[dict[str, object]] = []
    problems: list[str] = []
    if check_only:
        for variant in variants:
            svg_path = project.root / "out" / "images" / f"{variant.id}.svg"
            if not svg_path.is_file():
                problems.append(f"{variant.id}: nothing rendered yet")
                continue
            composed = svg_path.read_text(encoding="utf-8")
            found = [
                *check_contrast(composed),
                *check_min_font_size(composed),
                *check_overflow(svg_path, composed),
            ]
            results.append({"id": variant.id, "problems": found, "ok": not found, "export": {}})
            problems.extend(found)
    else:
        for variant in variants:
            result = render_variant(project, variant, environment)
            results.append(result)
            problems.extend(str(problem) for problem in result["problems"])

    tuple_results = tuple(results)
    sheet = None if check_only else contact_sheet(project, tuple_results)
    report = {
        "generated_at": datetime.now(UTC).replace(microsecond=0).isoformat(),
        "project": project.slug,
        "variants": list(tuple_results),
        "sheet": str(sheet.relative_to(project.root)) if sheet else None,
        "problems": list(problems),
        "ok": not problems,
    }
    report_path = project.root / "out" / "reports" / f"{project.slug}-design-qc.json"
    if not check_only:
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return DesignReport(
        variants=tuple_results,
        sheet=sheet,
        report_path=None if check_only else report_path,
        problems=tuple(problems),
    )


from .design_checks import (  # noqa: E402  (module-level re-export facade; see design_checks docstring)
    check_contrast,
    check_min_font_size,
    check_overflow,
    check_variant,  # noqa: F401  (re-exported monkeypatch target)
    contact_sheet,
    contrast_ratio,  # noqa: F401  (re-exported monkeypatch target)
    query_box,  # noqa: F401  (re-exported monkeypatch target)
    validate_design,  # noqa: F401  (re-exported monkeypatch target)
)
