"""Low-level MLT/Kdenlive XML primitives, UUIDs, timecodes, and colour helpers.

Purpose:
    Provides pure XML node builders and frame/timecode helpers shared across
    ``legacy.mlt_timeline``, ``legacy.mlt_kdenlive``, and ``legacy.mlt_audio``.

Data & Logic Flow:
    Timeline metadata & elements -> ``ElementTree`` property helpers ->
    formatted MLT/Kdenlive XML strings.

Key Components:
    - ``frames`` / ``SILENCE_DB`` / ``_dissolve`` / ``_serialise``
    - ``_property`` / ``_properties`` / ``_property_value`` / ``_set_property``
    - ``kdenlive_profile_name`` / ``_timecode`` / ``_kdenlive_uuid``
"""

from __future__ import annotations

import re
import uuid
from xml.etree import ElementTree

SILENCE_DB = -120.0
DEFAULT_DUCK_LEVEL = 0.3
KDENLIVE_PROFILE_PRESETS = {
    (1280, 720, 24.0): "atsc_720p_24",
    (1280, 720, 25.0): "atsc_720p_25",
    (1280, 720, 30.0): "atsc_720p_30",
    (1280, 720, 50.0): "atsc_720p_50",
    (1280, 720, 60.0): "atsc_720p_60",
    (1920, 1080, 24.0): "atsc_1080p_24",
    (1920, 1080, 25.0): "atsc_1080p_25",
    (1920, 1080, 30.0): "atsc_1080p_30",
    (1920, 1080, 50.0): "atsc_1080p_50",
    (1920, 1080, 60.0): "atsc_1080p_60",
}


def frames(seconds: float, fps: float) -> int:
    """Seconds to whole frames, never negative."""

    return max(0, round(seconds * fps))


def _dissolve(
    parent: ElementTree.Element,
    identifier: str,
    start: int,
    stop: int,
    *,
    a_track: int,
    b_track: int,
) -> ElementTree.Element:
    """A video dissolve over a frame window, expressed the way `melt` honours it.

    The window belongs on the element: `mix` is an audio-only transition, and the `start`/`end`
    properties of a transition are levels, not a time range.
    """

    transition = ElementTree.SubElement(
        parent, "transition", {"id": identifier, "in": str(start), "out": str(stop)}
    )
    _property(transition, "mlt_service", "luma")
    _property(transition, "a_track", str(a_track))
    _property(transition, "b_track", str(b_track))
    return transition


def kdenlive_profile_name(width: int, height: int, fps: float) -> str:
    """The MLT preset name for a canvas, or "" when it is not one this toolkit can name.

    Kdenlive reads the document's frame rate back from this name, so a size outside the table gets
    nothing instead of a plausible-looking invention.
    """

    return KDENLIVE_PROFILE_PRESETS.get((width, height, float(fps)), "")


def _geometry_offset(geometry: str) -> tuple[int, int]:
    """The x and y of an MLT `+x+y` geometry, as the title scene wants them."""

    numbers = re.findall(r"[-+]?\d+", geometry or "")
    if len(numbers) < 2:
        return 0, 0
    return int(numbers[0]), int(numbers[1])


def _kdenlive_colour(colour: str) -> str:
    """An MLT `#aarrggbb` colour as the `r,g,b,a` component list the titler writes."""

    value = (colour or "").lstrip("#")
    if len(value) == 6:
        value = f"ff{value}"
    if len(value) != 8:
        return "255,255,255,255"
    alpha, red, green, blue = (int(value[index : index + 2], 16) for index in range(0, 8, 2))
    return f"{red},{green},{blue},{alpha}"


def _timecode(frames_count: int, fps: float) -> str:
    """A timecode in the `HH:MM:SS:FF` form Kdenlive writes for a duration."""

    rate = max(round(fps), 1)
    seconds, remainder = divmod(max(frames_count, 0), rate)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}:{remainder:02d}"


def _kdenlive_uuid(seed: str) -> str:
    """A stable UUID in the braces Kdenlive writes, derived from the document instead of random."""

    return "{" + str(uuid.uuid5(uuid.NAMESPACE_URL, f"media-studio/{seed}")) + "}"


def _properties(parent: ElementTree.Element, pairs: tuple[tuple[str, str], ...]) -> None:
    """Emit the pairs that carry a value, which is how every Kdenlive property block is written."""

    for name, value in pairs:
        if value:
            _property(parent, name, value)


def _property(parent: ElementTree.Element, name: str, value: str) -> ElementTree.Element:
    element = ElementTree.SubElement(parent, "property", {"name": name})
    element.text = value
    return element


def _property_value(element: ElementTree.Element, name: str) -> str:
    """The value of one property on an element, or an empty string when it carries none."""

    for item in element.findall("property"):
        if item.get("name") == name:
            return item.text or ""
    return ""


def _set_property(element: ElementTree.Element, name: str, value: str) -> None:
    """Rewrite one property in place, adding it when the element has none of that name."""

    for item in element.findall("property"):
        if item.get("name") == name:
            item.text = value
            return
    _property(element, name, value)


def _serialise(root: ElementTree.Element) -> str:
    ElementTree.indent(root, space="  ")
    body = ElementTree.tostring(root, encoding="unicode")
    return f'<?xml version="1.0" encoding="utf-8"?>\n{body}\n'
