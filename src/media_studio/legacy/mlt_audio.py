"""Legacy MLT audio volume envelopes, speech ducking, and title SVG helpers.

Purpose:
    Generates timeline-level MLT audio gain/ducking curves and Kdenlive title
    XML documents.

Data & Logic Flow:
    ``AudioSegment[]`` / speech spans -> ``envelope_at`` / ``level_segments`` /
    ``ducking_from_speech`` -> MLT keyframe strings; ``Title`` -> Kdenlive XML.

Key Components:
    - ``AudioSegment`` / ``to_decibels`` / ``envelope_at``
    - ``level_segments`` / ``ducking_from_speech`` / ``_title_document``
"""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass
from typing import TYPE_CHECKING
from xml.etree import ElementTree

from .mlt_xml import (
    SILENCE_DB,
    _geometry_offset,
    _kdenlive_colour,
    frames,
)

if TYPE_CHECKING:
    from .mlt_timeline import AudioPlan, Title


def to_decibels(amplitude: float) -> float:
    """Linear amplitude to dB, floored so silence stays a finite number MLT accepts."""

    if amplitude <= 0:
        return SILENCE_DB
    return max(20 * math.log10(amplitude), SILENCE_DB)


@dataclass(frozen=True)
class AudioSegment:
    """A span of constant level: the unit `melt` can actually apply from XML."""

    start_frame: int
    end_frame: int
    level_db: float

    @property
    def length(self) -> int:
        return self.end_frame - self.start_frame


def envelope_at(plan: AudioPlan, frame: int, total: int, fps: float) -> float:
    """Linear amplitude of the plan at one frame, before conversion to dB."""

    level = plan.gain
    if plan.fade_in > 0:
        fade_frames = frames(plan.fade_in, fps)
        if fade_frames and frame < fade_frames:
            level = plan.gain * (frame / fade_frames)
    if plan.fade_out > 0:
        fade_frames = frames(plan.fade_out, fps)
        if fade_frames and frame >= total - fade_frames:
            remaining = max(total - 1 - frame, 0) / max(fade_frames - 1, 1)
            level = min(level, plan.gain * remaining)
    ramp = frames(plan.duck_fade, fps)
    ducked = plan.gain * plan.duck_level
    for begin, end in plan.ducking:
        begin_frame = frames(begin, fps)
        end_frame = frames(end, fps)
        if not ramp:
            if begin_frame <= frame < end_frame:
                level = min(level, ducked)
        elif begin_frame - ramp <= frame < begin_frame:
            progress = (frame - (begin_frame - ramp)) / ramp
            level = min(level, plan.gain + progress * (ducked - plan.gain))
        elif begin_frame <= frame < end_frame:
            level = min(level, ducked)
        elif end_frame <= frame < end_frame + ramp:
            progress = (frame - end_frame) / ramp
            level = min(level, ducked + progress * (plan.gain - ducked))
    return max(level, 0.0)


def _ramp_ranges(plan: AudioPlan, total: int, fps: float) -> list[tuple[int, int]]:
    """Frame ranges that ramp rather than hold, from fades and ducking."""

    ranges: list[tuple[int, int]] = []
    if plan.fade_in > 0:
        ranges.append((0, min(frames(plan.fade_in, fps), total)))
    if plan.fade_out > 0:
        ranges.append((max(total - frames(plan.fade_out, fps), 0), total))
    ramp = frames(plan.duck_fade, fps)
    for begin, end in plan.ducking:
        begin_frame = frames(begin, fps)
        end_frame = frames(end, fps)
        ranges.append((max(begin_frame - ramp, 0), min(begin_frame, total)))
        ranges.append((max(end_frame, 0), min(end_frame + ramp, total)))
    return [(start, stop) for start, stop in ranges if stop > start]


# A ramp is quantised into one step per this many seconds, because each step becomes a separate
# playlist entry; 50 ms keeps a fade smooth without exploding the entry count.
RAMP_STEP_SECONDS = 0.05
MIN_RAMP_STEPS = 4
MAX_RAMP_STEPS = 60


def level_segments(plan: AudioPlan, duration: float, fps: float) -> list[AudioSegment]:
    """Split a track into spans of constant level in dB.

    MLT applies XML-declared filters statically (its XML module keeps nested properties as a
    string, so an animated `level` never reaches the filter), therefore a duck is expressed as
    consecutive entries: a short stepped ramp down, the ducked hold, then a stepped ramp back.
    """

    total = frames(duration, fps)
    if total <= 0:
        return []
    ramps = _ramp_ranges(plan, total, fps)

    boundaries = {0, total}
    for start, stop in ramps:
        boundaries.update({start, stop})
    ordered = sorted(boundaries)

    segments: list[AudioSegment] = []
    for left, right in itertools.pairwise(ordered):
        if right <= left:
            continue
        ramping = any(left < stop and right > start for start, stop in ramps)
        if ramping:
            seconds = (right - left) / fps
            pieces = max(MIN_RAMP_STEPS, min(MAX_RAMP_STEPS, round(seconds / RAMP_STEP_SECONDS)))
            pieces = min(pieces, right - left)
        else:
            pieces = 1
        for index in range(max(pieces, 1)):
            start = left + (right - left) * index // max(pieces, 1)
            stop = left + (right - left) * (index + 1) // max(pieces, 1)
            if stop <= start:
                continue
            if start == 0 and plan.fade_in > 0:
                level = envelope_at(plan, 0, total, fps)  # a fade must begin at silence
            elif stop >= total and plan.fade_out > 0:
                level = envelope_at(plan, total - 1, total, fps)  # and end at silence
            else:
                middle = start + (stop - start) // 2
                level = envelope_at(plan, middle, total, fps)
            segments.append(AudioSegment(start, stop, to_decibels(level)))

    merged: list[AudioSegment] = []
    for segment in segments:
        if (
            merged
            and merged[-1].end_frame == segment.start_frame
            and abs(merged[-1].level_db - segment.level_db) < 0.05
        ):
            previous = merged[-1]
            merged[-1] = AudioSegment(previous.start_frame, segment.end_frame, previous.level_db)
        else:
            merged.append(segment)
    return merged


def ducking_from_speech(
    speech: list[tuple[float, float]],
    duration: float,
    *,
    lead: float = 0.2,
    tail: float = 0.4,
    minimum_gap: float = 0.3,
) -> tuple[tuple[float, float], ...]:
    """Turn speech segments into duck intervals, merging anything too short to hear.

    `lead` opens the duck slightly before the voice starts and `tail` holds it after the voice
    stops, so words are never clipped by the ramp.
    """

    merged: list[list[float]] = []
    for start, end in sorted(speech):
        begin = max(start - lead, 0.0)
        finish = min(end + tail, duration)
        if merged and begin - merged[-1][1] < minimum_gap:
            merged[-1][1] = max(merged[-1][1], finish)
        else:
            merged.append([begin, finish])
    return tuple((round(begin, 3), round(finish, 3)) for begin, finish in merged)


def _title_document(title: Title, width: int, height: int) -> str:
    """The title scene Kdenlive's titler writes, which is what `kdenlivetitle` renders.

    The producer draws this XML with Qt at the frame's own coordinates, so the text keeps the pixel
    size and the corner it was asked for. Only the single text item a `Title` describes is written;
    `box-width` is left out on purpose, which is the shape the MLT title wrapper reads as "measure
    the text yourself".
    """

    root = ElementTree.Element(
        "kdenlivetitle",
        {"width": str(width), "height": str(height), "LC_NUMERIC": "C"},
    )
    item = ElementTree.SubElement(root, "item", {"type": "QGraphicsTextItem"})
    content = ElementTree.SubElement(
        item,
        "content",
        {
            "font": title.family,
            "font-weight": "50",
            "font-pixel-size": str(title.size),
            "font-italic": "0",
            "font-underline": "0",
            "letter-spacing": "0",
            "font-color": _kdenlive_colour(title.colour),
            "font-outline": "2",
            "font-outline-color": _kdenlive_colour(title.outline),
            "shadow": "0;#64000000;3;3;1",
            "typewriter": "0;2;1;0;0",
        },
    )
    content.text = title.text
    x, y = _geometry_offset(title.geometry)
    position = ElementTree.SubElement(item, "position", {"x": f"{x}", "y": f"{y}"})
    ElementTree.SubElement(position, "transform").text = "1,0,0,0,1,0,0,0,1"
    # A title is an overlay, so its own background is fully transparent.
    ElementTree.SubElement(root, "background", {"color": "0,0,0,0"})
    return ElementTree.tostring(root, encoding="unicode")
