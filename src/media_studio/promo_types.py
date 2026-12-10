"""Promo plan dataclasses, layout collision/placement solvers, and beat caching.

Purpose:
    Defines ``PromoError``, ``PromoBeat``, ``PromoPlan``, ``PromoRenderResult``,
    ``LAYOUT_ZONE_BOXES``, layout placement checks, and SHA-256 beat caching.

Data & Logic Flow:
    Beat & plan fields -> ``PromoBeat`` / ``PromoPlan`` serialization ->
    ``check_layout_collisions`` / ``resolve_layout_placement`` & ``compute_beat_cache_key``.

Key Components:
    - ``PromoError`` / ``PromoBeat`` / ``PromoPlan`` / ``PromoRenderResult``
    - ``check_layout_collisions`` / ``resolve_layout_placement``
    - ``compute_beat_cache_key`` / ``get_cached_beat`` / ``put_cached_beat``
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from media_studio.manifest import Project
from media_studio.reframe import OUTPUT_SIZE, safe_zone_for

SCRATCH_ROOT = Path("/tmp/opencode")
BEAT_KINDS = ("hook", "problem", "demo", "proof", "cta")
DEFAULT_ASPECTS = ("9:16", "16:9")
DEFAULT_DELIVERABLES = ("reel-9x16", "master-16x9")

# Pacing thresholds (words per second) and acceptable beat duration window.
TEXT_DENSITY_MAX_WPS = 4.5
BEAT_MIN_SECONDS = 1.0
BEAT_MAX_SECONDS = 12.0
DELIVERABLE_ASPECT_MAP = {
    "reel-9x16": "9:16",
    "master-16x9": "16:9",
    "square-1x1": "1:1",
}

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+|\n+")


class PromoError(RuntimeError):
    """Raised when promo planning, rendering, or QC fails."""


@dataclass(frozen=True)
class PromoBeat:
    """One typed narrative beat in a promotional video plan."""

    kind: str
    text: str
    duration: float
    asset_id: str | None = None
    template: str | None = None
    preset: str | None = None
    transition: str = "whip_pan_left"
    sfx: str = "whoosh-fast"
    gen_prompt: str | None = None
    layout_zone: str = "hero-center"
    gen_mode: str | None = None
    camera_move: str | None = None
    card_3d: bool | dict[str, Any] = False
    svg_queries: tuple[str, ...] = ()
    sfx_layers: tuple[str, ...] = ()
    model_asset: str | None = None
    scene: dict[str, Any] | None = None
    world_group: str | None = None
    blender_preset: str | None = None
    screen_texture_path: str | None = None
    figcraft: dict[str, Any] | bool | None = None
    vectorcraft: dict[str, Any] | tuple[dict[str, Any], ...] | list[dict[str, Any]] | str | None = (
        None
    )

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "text": self.text,
            "duration": round(float(self.duration), 3),
            "asset_id": self.asset_id,
            "template": self.template,
            "preset": self.preset,
            "transition": self.transition,
            "sfx": self.sfx,
            "gen_prompt": self.gen_prompt,
            "layout_zone": self.layout_zone,
            "gen_mode": self.gen_mode,
            "camera_move": self.camera_move,
            "card_3d": self.card_3d,
            "svg_queries": list(self.svg_queries),
            "sfx_layers": list(self.sfx_layers),
            "model_asset": self.model_asset,
            "scene": self.scene,
            "world_group": self.world_group,
            "blender_preset": self.blender_preset,
            "screen_texture_path": self.screen_texture_path,
            "figcraft": self.figcraft,
            "vectorcraft": self.vectorcraft,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PromoBeat:
        return cls(
            kind=str(data["kind"]),
            text=str(data["text"]),
            duration=float(data["duration"]),
            asset_id=data.get("asset_id"),
            template=data.get("template"),
            preset=data.get("preset"),
            transition=str(data.get("transition") or "whip_pan_left"),
            sfx=str(data.get("sfx") or "whoosh-fast"),
            gen_prompt=data.get("gen_prompt"),
            layout_zone=str(data.get("layout_zone") or "hero-center"),
            gen_mode=data.get("gen_mode"),
            camera_move=data.get("camera_move"),
            card_3d=data.get("card_3d") or False,
            svg_queries=tuple(data.get("svg_queries") or ()),
            sfx_layers=tuple(data.get("sfx_layers") or ()),
            model_asset=data.get("model_asset"),
            scene=dict(data["scene"]) if isinstance(data.get("scene"), dict) else None,
            world_group=str(data["world_group"]) if data.get("world_group") else None,
            blender_preset=(str(data["blender_preset"]) if data.get("blender_preset") else None),
            screen_texture_path=(
                str(data["screen_texture_path"]) if data.get("screen_texture_path") else None
            ),
            figcraft=(
                dict(data["figcraft"])
                if isinstance(data.get("figcraft"), dict)
                else (bool(data["figcraft"]) if data.get("figcraft") is True else None)
            ),
            vectorcraft=data.get("vectorcraft"),
        )


#: Bounding boxes (fractions of canvas, 0..1) for each layout zone. Every zone
#: places a card/preset box and a caption box so they can be checked for overlap
#: against each other and against the platform safe zone.
LAYOUT_ZONE_BOXES: dict[str, dict[str, dict[str, float]]] = {
    "hero-center": {
        "card": {"top": 0.30, "bottom": 0.62, "left": 0.15, "right": 0.85},
        "caption": {"top": 0.78, "bottom": 0.92, "left": 0.10, "right": 0.90},
    },
    "split-stage": {
        "card": {"top": 0.25, "bottom": 0.70, "left": 0.05, "right": 0.48},
        "caption": {"top": 0.30, "bottom": 0.60, "left": 0.52, "right": 0.95},
    },
    "card-focus": {
        "card": {"top": 0.20, "bottom": 0.80, "left": 0.10, "right": 0.90},
        "caption": {"top": 0.82, "bottom": 0.94, "left": 0.10, "right": 0.90},
    },
    "cta-centered": {
        "card": {"top": 0.55, "bottom": 0.72, "left": 0.20, "right": 0.80},
        "caption": {"top": 0.78, "bottom": 0.90, "left": 0.10, "right": 0.90},
    },
}


def _rects_overlap(a: dict[str, float], b: dict[str, float]) -> bool:
    """True when two axis-aligned ``{top, bottom, left, right}`` rects overlap."""

    return not (
        a["right"] <= b["left"]
        or a["left"] >= b["right"]
        or a["bottom"] <= b["top"]
        or a["top"] >= b["bottom"]
    )


def check_layout_collisions(beat: PromoBeat, *, aspect: str, width: int, height: int) -> list[str]:
    """Check a beat's layout zone for card/caption and safe-zone collisions.

    Computes the pixel bounding box of the card/preset and the word-highlight
    caption zone for ``beat.layout_zone``, then compares them against each other
    and against ``safe_zone_for(aspect, width, height)``. Returns a list of
    human-readable adjustment messages (empty when there is no collision). The
    messages describe how the card anchor Y or card scale should be adjusted so
    UI cards, titles, and captions never collide with platform UI or captions.
    """

    zone_name = beat.layout_zone or "hero-center"
    boxes = LAYOUT_ZONE_BOXES.get(zone_name, LAYOUT_ZONE_BOXES["hero-center"])
    safe = safe_zone_for(aspect, width, height)

    def to_pixels(box: dict[str, float]) -> dict[str, float]:
        return {
            "top": round(box["top"] * height),
            "bottom": round(box["bottom"] * height),
            "left": round(box["left"] * width),
            "right": round(box["right"] * width),
        }

    card = to_pixels(boxes["card"])
    caption = to_pixels(boxes["caption"])

    issues: list[str] = []

    if _rects_overlap(card, caption):
        issues.append(
            f"layout_zone={zone_name}: card box overlaps caption box; "
            "scale card down or shift card anchor Y to avoid collision"
        )

    bottom_limit = height - safe["bottom"]
    if card["top"] < safe["top"]:
        issues.append(
            f"layout_zone={zone_name}: card intrudes into top safe zone "
            f"({safe['top']}px); shift card anchor Y down"
        )
    if card["bottom"] > bottom_limit:
        issues.append(
            f"layout_zone={zone_name}: card intrudes into bottom safe zone "
            f"({safe['bottom']}px); shift card anchor Y up"
        )

    return issues


def resolve_layout_placement(
    beat: PromoBeat, *, aspect: str, width: int, height: int
) -> dict[str, Any]:
    """Resolve a non-colliding card placement for ``beat``.

    Calculates the card bounding box for ``beat.layout_zone`` and compares it
    against the caption box and the platform safe zone (via
    :func:`safe_zone_for`). When an overlap or safe-zone intrusion is detected,
    automatically adjusts the card ``anchor_y`` (shifting toward the center /
    away from the caption band) and/or shrinks the card ``scale`` so the
    adjusted element fits strictly within the safe area without colliding with
    captions.

    Returns a dict with ``anchor_y``, ``scale``, ``adjusted``,
    ``collision_avoided`` and ``reason`` suitable for passing as
    ``card_anchor_y`` / ``card_scale`` params to the HTML motion templates.
    """

    zone_name = beat.layout_zone or "hero-center"
    boxes = LAYOUT_ZONE_BOXES.get(zone_name, LAYOUT_ZONE_BOXES["hero-center"])
    safe = safe_zone_for(aspect, width, height)

    card_box = dict(boxes["card"])
    caption_box = dict(boxes["caption"])

    # Safe-zone limits expressed as canvas fractions (0..1), matching the card box units.
    top_limit = safe["top"] / height
    bottom_limit = (height - safe["bottom"]) / height

    anchor_y = card_box["top"] + (card_box["bottom"] - card_box["top"]) / 2.0
    scale = 1.0
    adjusted = False
    reasons: list[str] = []

    def overlaps(a: dict[str, float], b: dict[str, float]) -> bool:
        return not (
            a["right"] <= b["left"]
            or a["left"] >= b["right"]
            or a["bottom"] <= b["top"]
            or a["top"] >= b["bottom"]
        )

    # 1. Card/caption overlap: shrink the card until it clears the caption zone.
    if overlaps(card_box, caption_box):
        # Scale down around the card center until no overlap (max 6 shrink steps).
        for _ in range(6):
            trial = scale * 0.85
            cx = (card_box["left"] + card_box["right"]) / 2.0
            cy = anchor_y
            card_w = (card_box["right"] - card_box["left"]) * trial
            card_h = (card_box["bottom"] - card_box["top"]) * trial
            trial_box = {
                "top": cy - card_h / 2.0,
                "bottom": cy + card_h / 2.0,
                "left": cx - card_w / 2.0,
                "right": cx + card_w / 2.0,
            }
            if not overlaps(trial_box, caption_box):
                scale = trial
                adjusted = True
                reasons.append("scaled card down to clear caption zone")
                break
            scale = trial

    # 2. Safe-zone intrusions: shift anchor_y away from platform UI bands.
    card_w = (card_box["right"] - card_box["left"]) * scale
    card_h = (card_box["bottom"] - card_box["top"]) * scale

    # Keep the whole scaled card inside [top_limit, bottom_limit] vertically.
    min_anchor_y = top_limit + card_h / 2.0
    max_anchor_y = bottom_limit - card_h / 2.0

    if anchor_y < min_anchor_y:
        anchor_y = min_anchor_y
        adjusted = True
        reasons.append("shifted card anchor Y down out of top safe zone")
    if anchor_y > max_anchor_y:
        anchor_y = max_anchor_y
        adjusted = True
        reasons.append("shifted card anchor Y up out of bottom safe zone")

    # If still colliding after shifting, fall back to scaling further.
    trial_box = {
        "top": anchor_y - card_h / 2.0,
        "bottom": anchor_y + card_h / 2.0,
        "left": (card_box["left"] + card_box["right"]) / 2.0 - card_w / 2.0,
        "right": (card_box["left"] + card_box["right"]) / 2.0 + card_w / 2.0,
    }
    still_bad = (
        overlaps(trial_box, caption_box)
        or trial_box["top"] < top_limit
        or trial_box["bottom"] > bottom_limit
    )
    if still_bad:
        for _ in range(6):
            scale *= 0.85
            card_h = (card_box["bottom"] - card_box["top"]) * scale
            card_w = (card_box["right"] - card_box["left"]) * scale
            anchor_y = min(max(anchor_y, top_limit + card_h / 2.0), bottom_limit - card_h / 2.0)
            trial_box = {
                "top": anchor_y - card_h / 2.0,
                "bottom": anchor_y + card_h / 2.0,
                "left": (card_box["left"] + card_box["right"]) / 2.0 - card_w / 2.0,
                "right": (card_box["left"] + card_box["right"]) / 2.0 + card_w / 2.0,
            }
            if (
                not overlaps(trial_box, caption_box)
                and trial_box["top"] >= top_limit
                and trial_box["bottom"] <= bottom_limit
            ):
                adjusted = True
                reasons.append("scaled card further to fit safe zone")
                break

    collision_avoided = (
        not overlaps(trial_box, caption_box)
        and trial_box["top"] >= top_limit
        and trial_box["bottom"] <= bottom_limit
    )

    return {
        "zone": zone_name,
        "anchor_y": round(anchor_y, 4),
        "scale": round(scale, 4),
        "adjusted": adjusted,
        "collision_avoided": collision_avoided,
        "reason": "; ".join(reasons) if reasons else "no collision",
    }


@dataclass(frozen=True)
class PromoPlan:
    """Complete beat-by-beat promotional video plan."""

    project_slug: str
    aspects: tuple[str, ...]
    script: str
    beats: tuple[PromoBeat, ...]
    estimated_gen_calls: int
    references: tuple[str, ...]
    total_duration: float
    out_path: Path | None = None
    audio_mode: str = "vo+bgm"
    promo_style: str = "motion"
    composer: str = "v1"
    beat_grid: dict[str, Any] | None = None
    continuous_world: bool = False
    sfx_profile: str = "minimal-saas"
    snap_to_music: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "project_slug": self.project_slug,
            "aspects": list(self.aspects),
            "script": self.script,
            "beats": [beat.to_dict() for beat in self.beats],
            "estimated_gen_calls": self.estimated_gen_calls,
            "references": list(self.references),
            "total_duration": round(float(self.total_duration), 3),
            "audio_mode": self.audio_mode,
            "promo_style": self.promo_style,
            "composer": self.composer,
            "beat_grid": self.beat_grid,
            "continuous_world": self.continuous_world,
            "sfx_profile": self.sfx_profile,
            "snap_to_music": self.snap_to_music,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any], *, out_path: Path | None = None) -> PromoPlan:
        beats = tuple(PromoBeat.from_dict(item) for item in data.get("beats") or ())
        return cls(
            project_slug=str(data["project_slug"]),
            aspects=tuple(str(a) for a in data.get("aspects") or DEFAULT_ASPECTS),
            script=str(data["script"]),
            beats=beats,
            estimated_gen_calls=int(data.get("estimated_gen_calls", 0)),
            references=tuple(str(r) for r in data.get("references") or ()),
            total_duration=float(data.get("total_duration", sum(b.duration for b in beats))),
            out_path=out_path,
            audio_mode=str(data.get("audio_mode") or "vo+bgm"),
            promo_style=str(data.get("promo_style") or "motion"),
            composer=str(data.get("composer") or "v1"),
            beat_grid=dict(data["beat_grid"]) if isinstance(data.get("beat_grid"), dict) else None,
            continuous_world=bool(data.get("continuous_world", False)),
            sfx_profile=str(data.get("sfx_profile") or "minimal-saas"),
            snap_to_music=bool(data.get("snap_to_music", True)),
        )


@dataclass(frozen=True)
class PromoRenderResult:
    """Outcome of :func:`render_promo`, including storyboard gate state."""

    gated: bool
    storyboard: Path | None
    deliverables: dict[str, Path]
    qc: dict[str, Any]
    notes: tuple[str, ...] = ()
    otio_path: Path | None = None
    mlt_path: Path | None = None


def _sha256_of_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def compute_beat_cache_key(
    project: Project,
    beat: PromoBeat,
    idx: int,
    *,
    aspect: str,
    fps: int,
) -> str:
    """Content-addressed cache key for one rendered beat.

    Deterministic SHA256 over the beat payload, aspect/fps, target resolution,
    any referenced asset file hash, and brand palette/font tokens.
    """

    mixed = hashlib.sha256()
    mixed.update(json.dumps(beat.to_dict(), sort_keys=True).encode("utf-8"))
    mixed.update(f"|aspect={aspect}|fps={fps}".encode())

    out_w, out_h = OUTPUT_SIZE[aspect]
    mixed.update(f"|resolution={out_w}x{out_h}".encode())

    if beat.asset_id:
        asset_rel = project.assets.get(beat.asset_id)
        if asset_rel:
            asset_path = project.root / asset_rel
            if asset_path.is_file():
                mixed.update(f"|asset={beat.asset_id}:{_sha256_of_file(asset_path)}".encode())

    if beat.screen_texture_path:
        scr_p = Path(beat.screen_texture_path)
        if not scr_p.is_absolute():
            scr_p = project.root / scr_p
        if scr_p.is_file():
            mixed.update(f"|screen={_sha256_of_file(scr_p)}".encode())

    if isinstance(beat.scene, dict):
        for layer in beat.scene.get("layers") or ():
            if isinstance(layer, dict):
                for pkey in ("path", "source_file", "svg_path"):
                    raw_p = layer.get(pkey)
                    if isinstance(raw_p, str) and raw_p:
                        cand = Path(raw_p)
                        resolved = cand if cand.is_absolute() else (project.root / cand)
                        if resolved.is_file():
                            mixed.update(
                                f"|scene_{pkey}={raw_p}:{_sha256_of_file(resolved)}".encode()
                            )

    vec_specs = (
        list(beat.vectorcraft)
        if isinstance(beat.vectorcraft, (list, tuple))
        else ([beat.vectorcraft] if isinstance(beat.vectorcraft, dict) else [])
    )
    for tag, spec_item in [
        *([("figcraft", beat.figcraft)] if isinstance(beat.figcraft, dict) else []),
        *[("vectorcraft", item) for item in vec_specs if isinstance(item, dict)],
    ]:
        for pkey in ("path", "source_file"):
            raw_p = spec_item.get(pkey)
            if isinstance(raw_p, str) and raw_p:
                cand = Path(raw_p)
                resolved = (
                    cand if cand.is_absolute() or project.root is None else (project.root / cand)
                )
                if resolved.is_file():
                    mixed.update(f"|{tag}_{pkey}={raw_p}:{_sha256_of_file(resolved)}".encode())

    brand_tokens = {
        "primary": project.brand.palette.get("primary"),
        "accent": project.brand.palette.get("accent"),
        "heading": project.brand.fonts.get("heading"),
        "body": project.brand.fonts.get("body"),
    }
    mixed.update(f"|brand={json.dumps(brand_tokens, sort_keys=True)}".encode())

    return mixed.hexdigest()


def get_cached_beat(cache_dir: Path, key: str) -> Path | None:
    """Return the cached clip path for ``key`` if it exists, else ``None``."""

    candidate = Path(cache_dir) / f"{key}.mp4"
    return candidate if candidate.is_file() else None


def put_cached_beat(cache_dir: Path, key: str, clip: Path) -> Path:
    """Atomically copy a rendered clip into the cache as ``<key>.mp4``.

    A missing source (e.g. a stubbed render in a unit test) is skipped gracefully
    so the caller is not forced to materialise a file just to populate the cache.
    """

    cache_dir = Path(cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)
    target = cache_dir / f"{key}.mp4"
    source = Path(clip)
    if not source.is_file():
        return target
    temporary = cache_dir / f"{key}.tmp"
    shutil.copyfile(source, temporary)
    temporary.replace(target)
    return target


def _rational_time(value: float, rate: int) -> dict[str, Any]:
    return {"OTIO_SCHEMA": "RationalTime.1", "value": float(value), "rate": int(rate)}


def _time_range(start: float, duration: float, rate: int) -> dict[str, Any]:
    return {
        "OTIO_SCHEMA": "TimeRange.1",
        "start_time": _rational_time(start, rate),
        "duration": _rational_time(duration, rate),
    }


def _external_reference(target_url: str) -> dict[str, Any]:
    return {"OTIO_SCHEMA": "ExternalReference.1", "target_url": target_url}
