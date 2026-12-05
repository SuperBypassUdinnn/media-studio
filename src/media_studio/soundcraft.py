"""Headless SoundCraft DAW integration via CraftAppAdapter.

Purpose:
    Automates SoundCraft v0.21+ multitrack audio mixing, synth stinger
    generation, bus routing, compressor/EQ/reverb inserts, breakpoint ducking
    automation, discrete stem bouncing, and editable ``.scraft`` session
    persistence on top of ``CraftAppAdapter("soundcraft")``.

Data & Logic Flow:
    ``SoundCraftMixSpec`` -> ``build_mix_commands`` (ordered SoundCraft engine
    command dicts) -> ``CraftAppAdapter.build_script_payload`` (``ID JSON``
    lines) -> ``CraftAppAdapter.run_commands`` -> persisted ``.scraft`` session,
    bounced stem WAVs, and master WAV wrapped in ``SoundCraftMixResult``.

Key Components:
    - ``SoundCraftError``: Domain error inheriting from ``CraftError``.
    - ``SoundCraftMixSpec``: Declarative multitrack mix & synth stinger spec.
    - ``SoundCraftMixResult``: Execution result with script payload and paths.
    - ``build_mix_commands``: Compiles a mix spec into SoundCraft commands.
    - ``build_and_bounce_mix``: Executes commands via ``CraftAppAdapter``.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from media_studio import library, sfx
from media_studio.craft_adapter import CraftAppAdapter, CraftCommandResult, CraftError
from media_studio.library import LIBRARY_ROOT
from media_studio.sfx import SfxCue


class SoundCraftError(CraftError):
    """Raised when building or executing a SoundCraft DAW mix fails."""


@dataclass(frozen=True)
class SoundCraftMixSpec:
    """Declarative multitrack mix specification for SoundCraft v0.21+."""

    session_name: str = "promo-mix"
    bgm_path: Path | None = None
    sfx_cues: Sequence[SfxCue] = ()
    vo_path: Path | None = None
    bpm: float = 120.0
    sample_rate: int = 48000
    bit_depth: int = 24
    bgm_gain_db: float = -3.0
    vo_gain_db: float = 0.0
    sfx_gain_db: float = -2.0
    sfx_reverb_send_db: float = -10.0
    duck_db: float = -6.0
    total_duration: float | None = None
    synth_stingers: Sequence[dict[str, Any]] = ()
    library_root: Path = LIBRARY_ROOT


@dataclass(frozen=True)
class SoundCraftMixResult:
    """Outcome of a ``build_and_bounce_mix`` execution."""

    commands: tuple[dict[str, Any], ...]
    script_payload: str
    session_path: Path | None
    master_wav_path: Path | None
    stems_dir: Path | None
    result: CraftCommandResult


def _scraft_time(seconds: float) -> str:
    """Format non-negative seconds as SoundCraft ``M:SS.mmm`` timecode."""

    total_ms = round(max(0.0, float(seconds)) * 1000.0)
    mins, rem_ms = divmod(total_ms, 60_000)
    secs, ms = divmod(rem_ms, 1000)
    return f"{mins}:{secs:02d}.{ms:03d}"


def _resolve_sfx_path(path_or_id: str, library_root: Path) -> Path:
    """Resolve an SFX cue path or ID against filesystem, pack, and library."""

    candidate = Path(path_or_id)
    if candidate.is_file():
        return candidate.resolve()
    try:
        return sfx._resolve_cue(path_or_id).resolve()
    except sfx.SfxError:
        pass
    hits = library.search_assets(query=path_or_id, type="audio", tags=["sfx"], root=library_root)
    if hits:
        return hits[0].file_path.resolve()
    raise SoundCraftError(f"SFX asset not found: {path_or_id}")


def _c(cmd_id: str, params: dict[str, Any]) -> dict[str, Any]:
    return {"id": cmd_id, "params": params}


def _synth_cmds(spec: SoundCraftMixSpec) -> tuple[list[dict[str, Any]], list[str]]:
    """Build instrument tracks, MIDI clips, and notes grouped by ``(plugin, params)``."""

    groups: list[tuple[str, dict[str, Any], list[dict[str, Any]]]] = []
    index_by_key: dict[tuple[str, str], int] = {}
    for stinger in spec.synth_stingers:
        pl = str(stinger.get("plugin") or "subtractive_synth")
        prm = dict(stinger["params"]) if isinstance(stinger.get("params"), dict) else {}
        key = (pl, repr(sorted(prm.items())))
        if key not in index_by_key:
            index_by_key[key] = len(groups)
            groups.append((pl, prm, []))
        groups[index_by_key[key]][2].append(stinger)

    out: list[dict[str, Any]] = []
    track_names: list[str] = []
    clen = _scraft_time(max(1.0, float(spec.total_duration or 4.0)))
    tps = (float(spec.bpm) / 60.0) * 480.0
    # In a blank session created immediately before `_synth_cmds`, each
    # (track.new, midi.new_clip) pair consumes two monotonic object IDs: 1/2, 3/4, ...
    for g_idx, (pl, prm, items) in enumerate(groups):
        tname = "Synth-SFX" if g_idx == 0 else f"Synth-SFX-{g_idx + 1}"
        track_names.append(tname)
        out.append(
            _c(
                "track.new",
                {"name": tname, "kind": "instrument", "format": "stereo", "instrument": pl},
            )
        )
        if prm:
            out.append(_c("mix.instrument", {"track": tname, "plugin": pl, "params": prm}))
        out.append(_c("midi.new_clip", {"track": tname, "start": "0:00.000", "length": clen}))
        default_clip = 2 * g_idx + 2
        for s in items:
            out.append(
                _c(
                    "midi.note_add",
                    {
                        "clip": int(s.get("clip", default_clip)),
                        "pitch": int(s.get("pitch", 72)),
                        "start_ticks": max(0, round(float(s.get("at", 0.0)) * tps)),
                        "length_ticks": max(60, round(float(s.get("duration", 0.25)) * tps)),
                        "velocity": int(s.get("velocity", 96)),
                    },
                )
            )
    return out, track_names


def build_mix_commands(
    spec: SoundCraftMixSpec,
    *,
    session_path: Path | None = None,
    master_wav_path: Path | None = None,
    stems_dir: Path | None = None,
) -> list[dict[str, Any]]:
    """Compile ``SoundCraftMixSpec`` into ordered SoundCraft engine commands."""

    if spec.bpm <= 0.0:
        raise SoundCraftError(f"bpm must be positive, got {spec.bpm}")
    if spec.total_duration is not None and spec.total_duration <= 0.0:
        raise SoundCraftError(f"total_duration must be positive, got {spec.total_duration}")

    cues = [(cue, _resolve_sfx_path(cue.path_or_id, spec.library_root)) for cue in spec.sfx_cues]
    sr, bd = int(spec.sample_rate), int(spec.bit_depth)
    sess = {"name": spec.session_name, "sample_rate": sr, "bit_depth": bd, "template": "blank"}
    cmds: list[dict[str, Any]] = [
        _c("session.new", sess),
        _c("event.tempo", {"bpm": round(float(spec.bpm), 2)}),
    ]
    synth_tracks: list[str] = []
    if spec.synth_stingers:
        scmds, synth_tracks = _synth_cmds(spec)
        cmds.extend(scmds)
    for cond, name in ((spec.bgm_path, "BGM"), (spec.vo_path, "VO"), (cues, "SFX")):
        if cond:
            cmds.append(_c("track.new", {"name": name, "kind": "audio", "format": "stereo"}))

    def imp(p: Path, tr: str, at_s: float) -> dict[str, Any]:
        pr = {"path": str(p), "track": tr, "at": _scraft_time(at_s), "new_tracks": False}
        return _c("file.import_audio", pr)

    def ins(tr: str, pl: str, pr: dict[str, Any]) -> dict[str, Any]:
        return _c("mix.insert", {"track": tr, "slot": "a", "plugin": pl, "params": pr})

    def auto(tr: str, at_s: float, val: float) -> dict[str, Any]:
        return _c(
            "automation.set_point",
            {"track": tr, "param": "volume", "at": _scraft_time(at_s), "value": val},
        )

    def send(tr: str, db: float) -> dict[str, Any]:
        return _c("mix.send", {"track": tr, "slot": "a", "bus": "SFX-Verb-Bus", "level_db": db})

    def vol(tr: str, db: float) -> dict[str, Any]:
        return _c("mix.volume", {"tracks": [tr], "db": float(db)})

    cmds += [
        _c("mix.new_bus", {"name": "SFX-Verb-Bus", "format": "stereo"}),
        _c("track.new", {"name": "SFX-Verb-Aux", "kind": "aux", "format": "stereo"}),
        _c("track.input", {"tracks": ["SFX-Verb-Aux"], "input": "SFX-Verb-Bus"}),
        ins("SFX-Verb-Aux", "room_reverb", {"mix": 100.0, "decay": 1.1, "size": 45.0}),
        _c("track.new", {"name": "Master-Mix", "kind": "master", "format": "stereo"}),
        ins("Master-Mix", "maximizer", {"threshold": -1.5, "ceiling": -1.5, "release": 50.0}),
    ]
    if spec.bgm_path is not None:
        comp = {"threshold": -18.0, "ratio": 2.4, "attack": 15.0, "release": 250.0}
        cmds += [
            imp(Path(spec.bgm_path), "BGM", 0.0),
            ins("BGM", "compressor", comp),
            vol("BGM", spec.bgm_gain_db),
        ]
    if spec.vo_path is not None:
        cmds += [
            imp(Path(spec.vo_path), "VO", 0.0),
            ins("VO", "eq_7band", {"hpf_on": 1.0, "hpf_freq": 80.0}),
            vol("VO", spec.vo_gain_db),
        ]
    if cues:
        for cue, cue_path in cues:
            cmds.append(imp(cue_path, "SFX", max(0.0, float(cue.at) - max(0.0, cue.lead_in_sec))))
        cmds += [
            ins("SFX", "eq_7band", {"high_shelf_freq": 3500.0, "high_shelf_gain": 2.5}),
            send("SFX", float(spec.sfx_reverb_send_db)),
            vol("SFX", spec.sfx_gain_db),
        ]
    for st_name in synth_tracks:
        cmds.append(send(st_name, float(spec.sfx_reverb_send_db)))
    if spec.bgm_path is not None:
        ducked = max(-144.0, min(12.0, float(spec.bgm_gain_db) + float(spec.duck_db)))
        restore_db = ducked if spec.vo_path is not None else float(spec.bgm_gain_db)
        impact_db = max(-144.0, ducked - 2.0) if spec.vo_path is not None else ducked
        if spec.vo_path is not None:
            cmds.append(auto("BGM", 0.0, ducked))
        for cue, _ in cues:
            if cue.layer == "impact":
                t_hit = max(0.0, float(cue.at))
                cmds += [auto("BGM", t_hit, impact_db), auto("BGM", t_hit + 0.35, restore_db)]

    rng = (
        {"start": "0:00.000", "end": _scraft_time(spec.total_duration)}
        if spec.total_duration
        else {}
    )
    if stems_dir is not None:
        cmds.append(
            _c(
                "file.bounce_stems",
                {"dir": str(stems_dir), "format": "wav", "bit_depth": bd, **rng},
            )
        )
    if master_wav_path is not None:
        cmds.append(
            _c(
                "file.bounce_mix",
                {"path": str(master_wav_path), "format": "wav", "bit_depth": bd, **rng},
            )
        )
    if session_path is not None:
        cmds.append(_c("session.save_as", {"path": str(session_path), "replace": True}))
    return cmds


def build_and_bounce_mix(
    spec: SoundCraftMixSpec,
    *,
    session_path: Path | None = None,
    master_wav_path: Path | None = None,
    stems_dir: Path | None = None,
    adapter: CraftAppAdapter | None = None,
) -> SoundCraftMixResult:
    """Execute a ``SoundCraftMixSpec`` script via ``CraftAppAdapter("soundcraft")``."""

    active = adapter or CraftAppAdapter("soundcraft")
    for p in (session_path, master_wav_path):
        if p is not None:
            Path(p).parent.mkdir(parents=True, exist_ok=True)
    if stems_dir is not None:
        Path(stems_dir).mkdir(parents=True, exist_ok=True)

    cmds = build_mix_commands(
        spec, session_path=session_path, master_wav_path=master_wav_path, stems_dir=stems_dir
    )
    payload = active.build_script_payload(cmds)
    out = session_path if session_path is not None else master_wav_path
    res = active.run_commands(cmds, output_path=out)
    return SoundCraftMixResult(
        commands=tuple(cmds),
        script_payload=payload,
        session_path=Path(session_path) if session_path is not None else None,
        master_wav_path=Path(master_wav_path) if master_wav_path is not None else None,
        stems_dir=Path(stems_dir) if stems_dir is not None else None,
        result=res,
    )
