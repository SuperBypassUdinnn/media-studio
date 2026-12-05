"""Legacy Kdenlive XML project envelope and flattening helpers.

Purpose:
    Wraps plain MLT timelines in Kdenlive 26.08.2 document/bin/sequence XML
    structures and resolves embedded title font substitutions.

Data & Logic Flow:
    ``Timeline`` -> ``timeline_to_kdenlive_xml`` -> ``flatten_for_kdenlive``
    -> Kdenlive-compatible ``ElementTree`` XML string.

Key Components:
    - ``timeline_to_kdenlive_xml`` / ``flatten_for_kdenlive``
    - ``substitute_title_fonts`` / ``substitute_scene_font``
"""

from __future__ import annotations

from pathlib import Path
from xml.etree import ElementTree

from .. import fonts
from .mlt_xml import (
    _kdenlive_uuid,
    _properties,
    _property,
    _property_value,
    _serialise,
    _set_property,
    _timecode,
    frames,
    kdenlive_profile_name,
)

KDENLIVE_DOCUMENT_VERSION = "1.1"
KDENLIVE_TRACK_HEIGHT = "62"
KDENLIVE_SEQUENCE_TYPE = "17"
KDENLIVE_TITLE_TYPE = "6"
KDENLIVE_SEQUENCE_FOLDER = "2"
KDENLIVE_SEQUENCE_FOLDER_NAME = "Sequences"
KDENLIVE_SEQUENCE_ENTRY_OUT = "00:00:00.000"


def timeline_to_kdenlive_xml(
    self,
    root: Path | None = None,
    *,
    kdenlive_version: str = "",
    document_id: str = "",
) -> str:
    """Serialise the timeline inside the envelope Kdenlive needs to open it as a project.

    The edit itself is identical to `to_xml`; what is added is what Kdenlive looks for before it
    will read a document: a `main_bin` playlist carrying the document properties (including the
    format version it refuses to guess), track properties on the sequence, and a final tractor
    marked as the project tractor.
    """

    header = self._tree(root)
    header.set("producer", "main_bin")
    # The render input deliberately leaves sample aspect out: with it declared as 1:1 this MLT
    # build drops qtblend title composites. Kdenlive reads the field and does integer arithmetic
    # with it, so the handoff document declares it and only the handoff does.
    profile = header.find("profile")
    if profile is not None:
        profile.set("sample_aspect_num", "1")
        profile.set("sample_aspect_den", "1")
    sequence_uuid = _kdenlive_uuid(document_id)
    fps = self.fps
    total = frames(self.duration, fps)
    substitute_title_fonts(self, header)

    for index, producer in enumerate(header.findall("producer")):
        identifier = producer.get("id", f"clip{index}")
        service = _property_value(producer, "mlt_service")
        is_title = service == "kdenlivetitle"
        if is_title:
            clipname = _property_value(producer, "text")
        else:
            clipname = Path(producer.findtext("property[@name='resource']") or identifier).name
        _properties(
            producer,
            (
                # No `kdenlive:uuid` here. Kdenlive reserves that property for sequences: its
                # bin loader sends every entry that carries one down the sequence branch, and an
                # avformat producer there is logged as an "incorrect sequence found in project
                # bin" and skipped, so the clip never reaches the bin index and every timeline
                # instance of it is then removed as "without bin reference found".
                # Kdenlive maps a timeline clip back to its bin clip through this property: the
                # rebuild walks the bin entries, and a timeline instance whose producer has no
                # control uuid here is dropped as "without bin reference found and removed".
                ("kdenlive:control_uuid", _kdenlive_uuid(f"{document_id}/{identifier}")),
                ("kdenlive:clipname", clipname),
                # Kdenlive's Text type is what makes double-clicking the clip open the title
                # editor; anything else loads the clip as ordinary footage.
                ("kdenlive:producer_type", KDENLIVE_TITLE_TYPE if is_title else "2"),
                ("kdenlive:id", str(index + 1)),
                ("kdenlive:clip_type", "0"),
                ("kdenlive:folderid", "-1"),
                ("kdenlive:maxduration", str(total)),
            ),
        )

    # Kdenlive reads the frame rate back from this name, and a document without it is what a
    # zero divisor later in its timeline maths looks like, so it is written whenever known.
    profile_name = kdenlive_profile_name(self.width, self.height, fps)
    bin_playlist = ElementTree.Element("playlist", {"id": "main_bin"})
    # Kdenlive rebuilds the bin from the XML that MLT *retains* for this playlist, so a document
    # without the retain marker opens with an empty bin no matter which entries it lists.
    _properties(
        bin_playlist,
        (
            ("xml_retain", "1"),
            ("kdenlive:docproperties.version", KDENLIVE_DOCUMENT_VERSION),
            ("kdenlive:docproperties.kdenliveversion", kdenlive_version),
            ("kdenlive:docproperties.documentid", document_id),
            ("kdenlive:docproperties.profile", profile_name),
            ("kdenlive:docproperties.patchversion", "1"),
            ("kdenlive:docproperties.uuid", sequence_uuid),
            ("kdenlive:docproperties.activetimeline", sequence_uuid),
            ("kdenlive:docproperties.opensequences", sequence_uuid),
            ("kdenlive:docproperties.sessionid", _kdenlive_uuid(f"{document_id}/session")),
            ("kdenlive:docproperties.enableTimelineZone", "0"),
            ("kdenlive:docproperties.binsort", "0"),
            ("kdenlive:docproperties.audioChannels", "2"),
            ("kdenlive:docproperties.decimalPoint", "."),
            ("kdenlive:docproperties.enableproxy", "0"),
            ("kdenlive:docproperties.generateproxy", "0"),
            ("kdenlive:docproperties.generateimageproxy", "0"),
            ("kdenlive:expandedFolders", ""),
            ("kdenlive:sequenceFolder", KDENLIVE_SEQUENCE_FOLDER),
            (f"kdenlive:folder.-1.{KDENLIVE_SEQUENCE_FOLDER}", KDENLIVE_SEQUENCE_FOLDER_NAME),
            ("kdenlive:extraBins", "project_bin:-1:0"),
            ("kdenlive:binZoom", "4"),
        ),
    )
    media_producers = header.findall("producer")
    for producer in media_producers:
        ElementTree.SubElement(
            bin_playlist,
            "entry",
            {
                "producer": producer.get("id", ""),
                "in": "0",
                "out": producer.get("out", str(max(total - 1, 0))),
            },
        )
    # The sequence is itself a bin clip, and Kdenlive aborts the load with "Could not recover
    # corrupted file." when the active timeline uuid has no clip in the bin.
    ElementTree.SubElement(
        bin_playlist,
        "entry",
        {
            "producer": sequence_uuid,
            "in": KDENLIVE_SEQUENCE_ENTRY_OUT,
            "out": KDENLIVE_SEQUENCE_ENTRY_OUT,
        },
    )

    sequence = header.find("tractor[@id='main']")
    if sequence is None:
        raise ValueError("the timeline has no main tractor to mark as the sequence")
    sequence.set("id", sequence_uuid)
    tracks = flatten_for_kdenlive(self, header, sequence, total)
    _properties(
        sequence,
        (
            ("kdenlive:uuid", sequence_uuid),
            ("kdenlive:clipname", "Sequence 1"),
            ("kdenlive:control_uuid", sequence_uuid),
            ("kdenlive:producer_type", KDENLIVE_SEQUENCE_TYPE),
            ("kdenlive:id", str(len(header.findall("producer")) + 1)),
            ("kdenlive:clip_type", "0"),
            ("kdenlive:file_size", "0"),
            ("kdenlive:folderid", KDENLIVE_SEQUENCE_FOLDER),
            ("kdenlive:sequenceproperties.tracksCount", str(len(tracks))),
            ("kdenlive:sequenceproperties.tracks", str(len(tracks))),
            ("kdenlive:sequenceproperties.hasVideo", "1"),
            ("kdenlive:sequenceproperties.hasAudio", "1" if self.audio_tracks() else "0"),
            ("kdenlive:sequenceproperties.documentuuid", sequence_uuid),
            ("kdenlive:sequenceproperties.activeTrack", "1"),
            ("kdenlive:sequenceproperties.videoTarget", "1"),
            ("kdenlive:sequenceproperties.audioTarget", "1"),
            ("kdenlive:sequenceproperties.position", "0"),
            ("kdenlive:sequenceproperties.scrollPos", "0"),
            ("kdenlive:sequenceproperties.verticalzoom", "1"),
            ("kdenlive:sequenceproperties.disablepreview", "0"),
            ("kdenlive:sequenceproperties.zonein", "0"),
            ("kdenlive:sequenceproperties.zoneout", str(total)),
            ("kdenlive:sequenceproperties.zoom", "8"),
            ("kdenlive:duration", _timecode(total, fps)),
            ("kdenlive:maxduration", str(total)),
            ("kdenlive:sequenceproperties.groups", "[\n]"),
            ("kdenlive:sequenceproperties.guides", "[\n]"),
            ("kdenlive:trackheight", KDENLIVE_TRACK_HEIGHT),
            ("kdenlive:timeline_active", "1"),
        ),
    )
    # The per-track fields belong on the track element itself, and Kdenlive names its tracks
    # after the direction they carry.
    video_count = 0
    audio_count = 0
    for track in tracks:
        if _property_value(track, "kdenlive:audio_track") == "1":
            audio_count += 1
            name = f"A{audio_count}"
        else:
            video_count += 1
            name = f"V{video_count}"
        _properties(
            track,
            (
                ("kdenlive:track_name", name),
                ("kdenlive:trackheight", KDENLIVE_TRACK_HEIGHT),
                ("kdenlive:timeline_active", "1"),
            ),
        )

    # Written last, after the producers its entries reference, which is the order a project
    # Kdenlive saved itself uses.
    header.append(bin_playlist)
    project = ElementTree.SubElement(
        header,
        "tractor",
        {"id": "kdenlive_project", "in": "0", "out": sequence.get("out", "0")},
    )
    _property(project, "kdenlive:projectTractor", "1")
    ElementTree.SubElement(project, "track", {"producer": sequence_uuid})
    return _serialise(header)


def substitute_title_fonts(self, header: ElementTree.Element) -> None:
    """Name the family fontconfig actually resolves, so the load reports no clip problem.

    A text producer carries a family name and its renderer silently substitutes a missing one.
    Kdenlive turns that substitution into a "Clip Problems" dialog it makes the user dismiss
    before the project is opened, which is exactly the kind of surprise a handoff should not
    hand over. The render document keeps the requested family; only the handoff renames it. A
    title keeps its family inside the `xmldata` scene rather than in a property of its own, so
    both places are rewritten.
    """

    for producer in header.findall("producer"):
        family = producer.findtext("property[@name='family']")
        if family is not None:
            resolved = fonts.resolved_family(family)
            if resolved and resolved != family:
                for property_element in producer.findall("property[@name='family']"):
                    property_element.text = resolved
        scene = producer.findtext("property[@name='xmldata']")
        if not scene:
            continue
        substitute_scene_font(producer, scene)


def substitute_scene_font(producer: ElementTree.Element, scene: str) -> None:
    """Rewrite the font in a title scene when fontconfig resolves it differently."""

    try:
        document = ElementTree.fromstring(scene)
    except ElementTree.ParseError:
        return
    changed = False
    for content in document.iter("content"):
        family = content.get("font", "")
        resolved = fonts.resolved_family(family)
        if resolved and resolved != family:
            content.set("font", resolved)
            changed = True
    if not changed:
        return
    for property_element in producer.findall("property[@name='xmldata']"):
        property_element.text = ElementTree.tostring(document, encoding="unicode")


def flatten_for_kdenlive(
    self, header: ElementTree.Element, sequence: ElementTree.Element, total: int
) -> list[ElementTree.Element]:
    """Rewrite the edit into the flat track model Kdenlive rebuilds, and return its tracks.

    Kdenlive rebuilds a sequence from tracks that are each a "double track": a tractor over
    exactly two playlists. It still reads a bare playlist track, but it then converts it during
    the rebuild, and that path is where its timeline refresh recurses without bound on these
    documents; a document already shaped the way Kdenlive saves its own loads cleanly. The
    render document nests tractors on purpose - a dissolve needs two playlists under one
    composite, and a title needs a composite of its own - so the same edit is flattened here:
    every playlist becomes a track of its own, and the transitions that joined them move onto
    the sequence with their track numbers rewritten to the new positions.
    """

    # A project Kdenlive writes starts the sequence with a black producer under the reserved
    # black track name, and every other track sits above it.
    black = ElementTree.Element(
        "producer", {"id": "producer0", "in": "0", "out": str(max(total - 1, 0))}
    )
    for name, value in (
        ("resource", "black"),
        ("mlt_service", "color"),
        ("kdenlive:playlistid", "black_track"),
        ("set.test_audio", "0"),
    ):
        _property(black, name, value)

    audio_ids = {f"{name}_playlist" for name, _plan in self.audio_tracks()}
    playlists: list[ElementTree.Element] = []
    moved: list[tuple[ElementTree.Element, ElementTree.Element, int, int]] = []
    collapsed: list[ElementTree.Element] = []

    def expand(element: ElementTree.Element) -> list[int]:
        """Flatten one sequence track into the positions it occupies, bottom track first."""

        if element.tag == "playlist":
            playlists.append(element)
            return [len(playlists)]
        collapsed.append(element)
        blocks = [
            expand(target)
            for target in (
                header.find(f"*[@id='{track.get('producer', '')}']")
                for track in element.findall("track")
            )
            if target is not None
        ]
        for transition in element.findall("transition"):
            a_track = int(_property_value(transition, "a_track") or 0)
            b_track = int(_property_value(transition, "b_track") or 0)
            # A transition inside a composite can name that composite as its background; the
            # flattened equivalent is the topmost track the block expanded into, which is what
            # Kdenlive composites a title with as well.
            background = blocks[a_track][-1] if a_track < len(blocks) and blocks[a_track] else 0
            foreground = blocks[b_track][-1] if b_track < len(blocks) and blocks[b_track] else 0
            moved.append((element, transition, background, foreground))
        return [position for block in blocks for position in block]

    for track in list(sequence.findall("track")):
        target = header.find(f"*[@id='{track.get('producer', '')}']")
        if target is not None:
            expand(target)

    for track in list(sequence.findall("track")):
        sequence.remove(track)
    for element in collapsed:
        header.remove(element)
    header.insert(list(header).index(sequence), black)
    ElementTree.SubElement(sequence, "track", {"producer": black.get("id", "")})

    # Each track becomes the double-track tractor Kdenlive saves itself: two playlists under one
    # tractor, the second reserved for a clip that overlaps during a same-track transition. A
    # bare playlist track is still read, but the timeline rebuild then has to convert it, and on
    # a document like this one that conversion is where MLT's refresh starts recursing until the
    # stack dies. The companion playlist is declared before the tractor that references it: MLT
    # resolves a track producer while parsing, and an id it has not seen yet stays unresolved.
    tractors: list[ElementTree.Element] = []
    for playlist in playlists:
        identifier = playlist.get("id", "")
        is_audio = identifier in audio_ids
        companion = ElementTree.Element("playlist", {"id": f"{identifier}_b"})
        if is_audio:
            for element in (playlist, companion):
                _property(element, "kdenlive:audio_track", "1")
        tractor = ElementTree.Element("tractor", {"id": f"tractor_{identifier}", "in": "0"})
        if is_audio:
            _property(tractor, "kdenlive:audio_track", "1")
        for producer_id in (identifier, companion.get("id", "")):
            ElementTree.SubElement(
                tractor,
                "track",
                {"hide": "video" if is_audio else "audio", "producer": producer_id},
            )
        index = list(header).index(sequence)
        header.insert(index, companion)
        header.insert(index + 1, tractor)
        ElementTree.SubElement(sequence, "track", {"producer": tractor.get("id", "")})
        tractors.append(tractor)

    for parent, transition, background, foreground in moved:
        parent.remove(transition)
        service = _property_value(transition, "mlt_service")
        if (
            background > foreground
            and service == "luma"
            and not _property_value(transition, "resource")
        ):
            # Kdenlive reads a composition as one track drawn over another and reports any
            # other direction as "compositing with track N was set to forced track". MLT does
            # not care, and for a plain dissolve the two directions are the same frames with
            # the ramp inverted, so the pair is swapped and the ramp reversed instead.
            background, foreground = foreground, background
            _set_property(
                transition,
                "reverse",
                "0" if _property_value(transition, "reverse") == "1" else "1",
            )
        _set_property(transition, "a_track", str(background))
        _set_property(transition, "b_track", str(foreground))
        # Kdenlive names a composition from this property; without it the load reports a
        # transition without an id even though it recovers the name from the service.
        if not _property_value(transition, "kdenlive_id"):
            _set_property(transition, "kdenlive_id", _property_value(transition, "mlt_service"))
        sequence.append(transition)
    return tractors
