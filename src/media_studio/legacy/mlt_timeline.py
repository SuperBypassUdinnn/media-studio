"""Legacy MLT timeline dataclasses, clip placement, and XML tree assembly.

Purpose:
    Converts clip placements, audio plans, and titles into plain MLT XML
    documents for ``melt`` rendering.

Data & Logic Flow:
    ``Clip[]`` + ``AudioPlan[]`` + ``Title[]`` -> ``Timeline.to_xml`` /
    ``Timeline.to_kdenlive_xml`` -> XML string.

Key Components:
    - ``Clip`` / ``ClipPlacement`` / ``AudioPlan`` / ``Title``
    - ``Timeline`` / ``place_clips`` / ``timeline_seconds``
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path
from xml.etree import ElementTree

from .mlt_audio import _title_document, level_segments
from .mlt_kdenlive import timeline_to_kdenlive_xml
from .mlt_xml import DEFAULT_DUCK_LEVEL, _dissolve, _property, _serialise, frames

MLT_VERSION = "7.42.0"
DEFAULT_TRANSITION = 0.5


@dataclass(frozen=True)
class Clip:
    """One shot. `transition` describes how it enters, relative to the shot before it."""

    resource: Path
    duration: float
    in_point: float = 0.0
    transition: str = "cut"
    crossfade: float | None = None  # overrides the timeline default for this clip
    filters: tuple[tuple[str, dict[str, str]], ...] = ()  # static MLT filters, name then properties

    def out_point(self) -> float:
        return self.in_point + self.duration


@dataclass(frozen=True)
class ClipPlacement:
    """Where one shot lands when cross-fades overlap the shots around it."""

    index: int
    track: int
    start: float
    duration: float
    in_point: float
    crossfade: float


def place_clips(clips: tuple[Clip, ...], crossfade: float) -> list[ClipPlacement]:
    """Lay shots on two alternating tracks, pulling each cross-faded shot earlier.

    A cross-fade overlaps two shots, so the timeline shortens by that overlap; the outgoing shot
    keeps playing on its own track under the incoming one, which is what a `mix` transition needs.
    """

    placements: list[ClipPlacement] = []
    for index, clip in enumerate(clips):
        if not placements:
            placements.append(ClipPlacement(index, 0, 0.0, clip.duration, clip.in_point, 0.0))
            continue
        previous = placements[-1]
        wanted = clip.crossfade if clip.crossfade is not None else crossfade
        overlap = (
            min(wanted, previous.duration, clip.duration)
            if clip.transition == "crossfade" or clip.crossfade
            else 0.0
        )
        # Only a cross-fade needs the other track; a cut continues on the current one, which keeps
        # an all-cuts edit a single playlist a person can still read in Kdenlive.
        placements.append(
            ClipPlacement(
                index=index,
                track=1 - previous.track if overlap else previous.track,
                start=previous.start + previous.duration - overlap,
                duration=clip.duration,
                in_point=clip.in_point,
                crossfade=overlap,
            )
        )
    return placements


def timeline_seconds(clips: tuple[Clip, ...], crossfade: float) -> float:
    """Length of the edit once cross-fades have pulled the shots together."""

    placements = place_clips(clips, crossfade)
    if not placements:
        return 0.0
    last = placements[-1]
    return round(last.start + last.duration, 6)


@dataclass(frozen=True)
class AudioPlan:
    """One audio bed: music or voice, with its level curve inputs."""

    resource: Path
    in_point: float = 0.0
    gain: float = 1.0
    fade_in: float = 0.0
    fade_out: float = 0.0
    ducking: tuple[tuple[float, float], ...] = ()
    duck_level: float = DEFAULT_DUCK_LEVEL
    duck_fade: float = 0.25
    duration: float | None = None


@dataclass(frozen=True)
class Title:
    """Text overlaid on the picture, composited with `qtblend`."""

    text: str
    start: float
    duration: float
    size: int = 64
    colour: str = "#ffffffff"
    outline: str = "#ff000000"
    family: str = "Sans"
    geometry: str = "+0+0"


@dataclass(frozen=True)
class Timeline:
    """A complete edit: shots, an optional music bed, and an optional voice track."""

    width: int
    height: int
    fps: float
    clips: tuple[Clip, ...]
    music: AudioPlan | None = None
    voice: AudioPlan | None = None
    title: str = "media-studio timeline"
    titles: tuple[Title, ...] = field(default=())
    transition_duration: float = DEFAULT_TRANSITION
    extra_audio: tuple[AudioPlan, ...] = field(default=())

    @property
    def duration(self) -> float:
        return timeline_seconds(self.clips, self.transition_duration)

    def to_xml(self, root: Path | None = None) -> str:
        """Serialise the timeline as MLT XML."""

        return _serialise(self._tree(root))

    def to_kdenlive_xml(
        self,
        root: Path | None = None,
        *,
        kdenlive_version: str = "",
        document_id: str = "",
    ) -> str:
        """Render the Kdenlive project XML envelope around this timeline."""
        return timeline_to_kdenlive_xml(
            self, root=root, kdenlive_version=kdenlive_version, document_id=document_id
        )

    def _substitute_title_fonts(self, root: ElementTree.Element, base: Path) -> None:
        from .mlt_kdenlive import substitute_title_fonts

        substitute_title_fonts(self, root, base)

    @staticmethod
    def _substitute_scene_font(producer: ElementTree.Element, scene: str) -> None:
        from .mlt_kdenlive import substitute_scene_font

        substitute_scene_font(producer, scene)

    def _flatten_for_kdenlive(
        self, root: ElementTree.Element
    ) -> tuple[
        dict[str, ElementTree.Element],
        list[ElementTree.Element],
        list[ElementTree.Element],
        dict[str, ElementTree.Element],
    ]:
        from .mlt_kdenlive import flatten_for_kdenlive

        return flatten_for_kdenlive(self, root)

    def _tree(self, root: Path | None = None) -> ElementTree.Element:
        """Build the MLT element tree for this timeline."""

        if not self.clips:
            raise ValueError("a timeline needs at least one clip")
        fps = self.fps
        total = frames(self.duration, fps)
        header = ElementTree.Element(
            "mlt",
            {
                "LC_NUMERIC": "C",
                "version": MLT_VERSION,
                "title": self.title,
                "root": str(root or Path.cwd()),
                "producer": "main",
            },
        )
        gcd = math.gcd(self.width, self.height) or 1
        header.append(
            ElementTree.Element(
                "profile",
                {
                    "description": f"{self.width}x{self.height} {fps:g}fps",
                    "width": str(self.width),
                    "height": str(self.height),
                    "progressive": "1",
                    # The display aspect comes from the canvas, so a square or vertical
                    # deliverable is described correctly. Sample aspect is declared 1:1 so the
                    # rendered file matches the canvas (16:9 here) instead of being pillarboxed to
                    # 256:135; the handoff document declares the same field and only the handoff
                    # needs it for Kdenlive's profile bookkeeping.
                    "sample_aspect_num": "1",
                    "sample_aspect_den": "1",
                    "display_aspect_num": str(self.width // gcd),
                    "display_aspect_den": str(self.height // gcd),
                    "frame_rate_num": f"{fps:g}",
                    "frame_rate_den": "1",
                    "colorspace": "709",
                },
            )
        )

        # Producers come before the playlists that reference them: `melt` resolves an entry's
        # producer while parsing the playlist, so a producer defined later is invisible and the
        # entry renders nothing.
        for index, clip in enumerate(self.clips):
            producer = ElementTree.SubElement(
                header,
                "producer",
                {
                    "id": f"clip{index}",
                    "in": str(frames(clip.in_point, fps)),
                    "out": str(max(frames(clip.out_point(), fps) - 1, 0)),
                },
            )
            _property(producer, "resource", str(clip.resource))
            for service, properties in clip.filters:
                clip_filter = ElementTree.SubElement(
                    producer, "filter", {"id": f"clip{index}_{service}"}
                )
                _property(clip_filter, "mlt_service", service)
                for name, value in properties.items():
                    _property(clip_filter, name, value)

        if self.titles:
            self._title_producers(header)
        audio_tracks = self.audio_tracks()
        for name, plan in audio_tracks:
            producer = ElementTree.SubElement(
                header,
                "producer",
                {"id": f"{name}_producer", "in": "0", "out": str(max(total - 1, 0))},
            )
            _property(producer, "resource", str(plan.resource))

        placements = place_clips(self.clips, self.transition_duration)
        # A cross-fade needs two tracks: the outgoing shot keeps playing under the incoming one
        # while a `mix` transition dissolves between them.
        track_count = max(item.track for item in placements) + 1
        video_tracks = [
            ElementTree.SubElement(header, "playlist", {"id": f"video{track}"})
            for track in range(track_count)
        ]
        cursors = [0] * track_count
        for placement in placements:
            playlist = video_tracks[placement.track]
            start_frame = frames(placement.start, fps)
            gap = start_frame - cursors[placement.track]
            if gap > 0:
                ElementTree.SubElement(playlist, "blank", {"length": str(gap)})
            ElementTree.SubElement(
                playlist,
                "entry",
                {
                    "producer": f"clip{placement.index}",
                    "in": str(frames(placement.in_point, fps)),
                    "out": str(max(frames(placement.in_point + placement.duration, fps) - 1, 0)),
                },
            )
            cursors[placement.track] = start_frame + frames(placement.duration, fps)
        for track, playlist in enumerate(video_tracks):
            tail = total - cursors[track]
            if tail > 0:
                ElementTree.SubElement(playlist, "blank", {"length": str(tail)})

        if track_count == 1:
            video_element = video_tracks[0]
        else:
            video_element = ElementTree.SubElement(
                header, "tractor", {"id": "video_ab", "in": "0", "out": str(max(total - 1, 0))}
            )
            for playlist in video_tracks:
                ElementTree.SubElement(video_element, "track", {"producer": playlist.get("id", "")})
            for placement in placements:
                if not placement.crossfade:
                    continue
                start = frames(placement.start, fps)
                stop = max(frames(placement.start + placement.crossfade, fps) - 1, start)
                _dissolve(
                    video_element,
                    f"cross{placement.index}",
                    start,
                    stop,
                    a_track=1 - placement.track,
                    b_track=placement.track,
                )

        if self.titles:
            # A title needs its own track and an alpha composite over the shots below it.
            title_playlist = self._title_playlist(header, total)
            video_track = ElementTree.SubElement(
                header,
                "tractor",
                {"id": "video_track", "in": "0", "out": str(max(total - 1, 0))},
            )
            ElementTree.SubElement(video_track, "track", {"producer": video_element.get("id", "")})
            ElementTree.SubElement(video_track, "track", {"producer": title_playlist.get("id", "")})
            blend = ElementTree.SubElement(video_track, "transition", {"id": "title_blend"})
            _property(blend, "mlt_service", "qtblend")
            _property(blend, "a_track", "0")
            _property(blend, "b_track", "1")
            _property(blend, "always_active", "1")
            # `compositing=1` blends the title track at a few percent opacity instead of compositing
            # it, which makes the title invisible over a moving picture; `compositing=0` is what
            # Kdenlive writes for the compositions it saves itself, and it draws the title over the
            # tracks below while they keep playing. Verified against a static pair of colour
            # producers (where `compositing=1` returned the lower track's colour essentially
            # unchanged) and against this timeline, where the title reads normally and the picture
            # underneath still advances.
            _property(blend, "compositing", "0")
            _property(blend, "distort", "0")
            _property(blend, "rotate_center", "0")
            video_element = video_track

        tracks = [("video", video_element)]
        for name, plan in audio_tracks:
            tracks.append((name, self._audio_playlist(header, name, plan, total)))

        # A fade from and to black is a pair of `mix` transitions on the composite video.
        tractor = ElementTree.SubElement(
            header, "tractor", {"id": "main", "in": "0", "out": str(max(total - 1, 0))}
        )
        for _name, element in tracks:
            ElementTree.SubElement(tractor, "track", {"producer": element.get("id", "")})
        return header

    def _title_producers(self, header: ElementTree.Element) -> None:
        """One `kdenlivetitle` producer per title, carrying the document Kdenlive's titler saves.

        `qtext` is the wrong producer twice over: it renders only from a `text`/`resource`
        property, so a title written with the service `argument` renders nothing, and it rescales
        its bitmap to whatever the consumer asks for, so a title sized 36 px fills the frame.
        `kdenlivetitle` renders the scene at the frame's own coordinates, which is what
        `Title.geometry` and `Title.size` mean, and it is the producer Kdenlive's own title clips
        use, so the handoff opens as an editable title rather than as a stray text clip.
        """

        for index, title in enumerate(self.titles):
            producer = ElementTree.SubElement(
                header,
                "producer",
                {
                    "id": f"title{index}",
                    "in": "0",
                    "out": str(max(frames(title.duration, self.fps) - 1, 0)),
                },
            )
            _property(producer, "mlt_service", "kdenlivetitle")
            _property(producer, "xmldata", _title_document(title, self.width, self.height))
            _property(producer, "length", str(max(frames(title.duration, self.fps), 1)))

    def _title_playlist(self, header: ElementTree.Element, total: int) -> ElementTree.Element:
        """Titles padded with transparent blanks so each one lands on time."""

        fps = self.fps
        playlist = ElementTree.SubElement(header, "playlist", {"id": "titles"})
        cursor = 0
        for index, title in enumerate(self.titles):
            start = min(frames(title.start, fps), max(total - 1, 0))
            length = max(min(frames(title.duration, fps), max(total - start, 1)), 1)
            if start > cursor:
                ElementTree.SubElement(playlist, "blank", {"length": str(start - cursor)})
            ElementTree.SubElement(
                playlist,
                "entry",
                {"producer": f"title{index}", "in": "0", "out": str(length - 1)},
            )
            cursor = start + length
        if total > cursor:
            ElementTree.SubElement(playlist, "blank", {"length": str(total - cursor)})
        return playlist

    def audio_tracks(self) -> list[tuple[str, AudioPlan]]:
        """Named audio tracks in playback order."""

        tracks: list[tuple[str, AudioPlan]] = []
        if self.voice is not None:
            tracks.append(("voice", self.voice))
        if self.music is not None:
            tracks.append(("music", self.music))
        tracks.extend((f"audio{index}", plan) for index, plan in enumerate(self.extra_audio))
        return tracks

    def _audio_playlist(
        self, header: ElementTree.Element, name: str, plan: AudioPlan, total: int
    ) -> tuple[ElementTree.Element, ElementTree.Element]:
        fps = self.fps
        offset = frames(plan.in_point, fps)
        playlist = ElementTree.SubElement(header, "playlist", {"id": f"{name}_playlist"})
        # A cue that is shorter than the edit stops playing, and a blank keeps the track the
        # length of the picture instead of ending early and shifting later tracks.
        span = total if plan.duration is None else frames(plan.duration, fps)
        span = max(min(span, total), 0)

        # One entry per constant-level span: an XML filter cannot animate, but it can hold a
        # level, and a chain of entries is what turns that into a duck with ramps.
        for index, segment in enumerate(level_segments(plan, span / fps, fps)):
            entry = ElementTree.SubElement(
                playlist,
                "entry",
                {
                    "producer": f"{name}_producer",
                    "in": str(segment.start_frame + offset),
                    "out": str(max(segment.end_frame + offset - 1, segment.start_frame + offset)),
                },
            )
            if abs(segment.level_db) > 0.05:
                audio_filter = ElementTree.SubElement(
                    entry, "filter", {"id": f"{name}_level{index}"}
                )
                _property(audio_filter, "mlt_service", "volume")
                _property(audio_filter, "level", f"{segment.level_db:.2f}")
        if total > span:
            ElementTree.SubElement(playlist, "blank", {"length": str(total - span)})
        return playlist
