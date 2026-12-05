"""Tests for the SoundCraft headless multitrack DAW integration."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from unittest import mock

import pytest

from media_studio.craft_adapter import CraftAppAdapter, CraftCommandResult
from media_studio.sfx import SfxCue
from media_studio.soundcraft import (
    SoundCraftError,
    SoundCraftMixResult,
    SoundCraftMixSpec,
    build_and_bounce_mix,
    build_mix_commands,
)


def _make_sine_wav(path: Path, *, freq: int = 220, duration: float = 1.5) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency={freq}:sample_rate=48000:duration={duration}",
            "-af",
            "volume=-14dB",
            "-c:a",
            "pcm_s16le",
            str(path),
        ],
        check=True,
    )
    return path


def test_build_mix_commands_routes_tracks_bus_inserts_sends_and_automation(tmp_path: Path) -> None:
    bgm = tmp_path / "bgm.wav"
    vo = tmp_path / "vo.wav"
    sfx_wav = tmp_path / "pop.wav"
    for wav in (bgm, vo, sfx_wav):
        wav.write_bytes(b"RIFF....WAVE")

    spec = SoundCraftMixSpec(
        session_name="PulseFlowMix",
        bgm_path=bgm,
        vo_path=vo,
        sfx_cues=(
            SfxCue(path_or_id=str(sfx_wav), at=1.25, gain_db=-2.0, layer="impact"),
            SfxCue(path_or_id="ui-pop", at=2.5, lead_in_sec=0.1, gain_db=-4.0, layer="foley"),
        ),
        bpm=161.5,
        total_duration=4.0,
        synth_stingers=({"pitch": 76, "at": 0.5, "duration": 0.2, "plugin": "subtractive_synth"},),
    )

    session_path = tmp_path / "out" / "mix.scraft"
    master_wav = tmp_path / "out" / "master.wav"
    stems_dir = tmp_path / "out" / "stems"

    cmds = build_mix_commands(
        spec,
        session_path=session_path,
        master_wav_path=master_wav,
        stems_dir=stems_dir,
    )
    ids = [c["id"] for c in cmds]

    assert ids[0] == "session.new"
    assert "event.tempo" in ids
    assert "mix.new_bus" in ids
    assert "track.input" in ids
    assert "mix.send" in ids
    assert "mix.insert" in ids
    assert "mix.volume" in ids
    assert "automation.set_point" in ids
    assert "midi.new_clip" in ids
    assert "midi.note_add" in ids
    assert "file.bounce_stems" in ids
    assert "file.bounce_mix" in ids
    assert "session.save_as" in ids

    imports = [c["params"] for c in cmds if c["id"] == "file.import_audio"]
    assert any(p["track"] == "BGM" and p["at"] == "0:00.000" for p in imports)
    assert any(p["track"] == "VO" and p["at"] == "0:00.000" for p in imports)
    assert any(p["track"] == "SFX" and p["at"] == "0:01.250" for p in imports)
    assert any(p["track"] == "SFX" and p["at"] == "0:02.400" for p in imports)

    auto_pts = [c["params"] for c in cmds if c["id"] == "automation.set_point"]
    assert any(p["track"] == "BGM" and p["at"] == "0:01.250" for p in auto_pts)


def test_build_and_bounce_mix_emits_soundcraft_script_and_calls_adapter(tmp_path: Path) -> None:
    bgm = tmp_path / "bgm.wav"
    bgm.write_bytes(b"RIFF....WAVE")
    spec = SoundCraftMixSpec(
        session_name="AdapterTest",
        bgm_path=bgm,
        sfx_cues=(SfxCue(path_or_id="ui-pop", at=0.8, gain_db=-3.0, layer="impact"),),
        bpm=128.0,
        total_duration=2.5,
    )

    session_path = tmp_path / "out" / "session.scraft"
    master_wav = tmp_path / "out" / "master.wav"
    stems_dir = tmp_path / "out" / "stems"

    adapter = CraftAppAdapter("soundcraft")
    fake_result = CraftCommandResult(
        ok=True,
        returncode=0,
        argv=["soundcraft-cli", "script", "script.txt", "--save", str(session_path)],
        stdout='{"audio_files_written":1}\n',
        stderr="",
        parsed={"audio_files_written": 1},
    )

    with mock.patch.object(adapter, "run_commands", return_value=fake_result) as mock_run:
        res = build_and_bounce_mix(
            spec,
            session_path=session_path,
            master_wav_path=master_wav,
            stems_dir=stems_dir,
            adapter=adapter,
        )

    assert isinstance(res, SoundCraftMixResult)
    assert res.session_path == session_path
    assert res.master_wav_path == master_wav
    assert res.stems_dir == stems_dir
    assert res.result is fake_result

    mock_run.assert_called_once()
    call_kwargs = mock_run.call_args.kwargs
    assert call_kwargs["output_path"] == session_path

    # Validate soundcraft-cli script wire format: `ID JSON` per line
    lines = [ln for ln in res.script_payload.splitlines() if ln.strip()]
    assert len(lines) == len(res.commands)
    for line in lines:
        cmd_id, json_blob = line.split(" ", 1)
        assert "." in cmd_id
        assert isinstance(json.loads(json_blob), dict)


def test_build_mix_commands_validates_duration_and_missing_sfx(tmp_path: Path) -> None:
    bgm = tmp_path / "bgm.wav"
    bgm.write_bytes(b"RIFF....WAVE")

    with pytest.raises(SoundCraftError, match="total_duration"):
        build_mix_commands(SoundCraftMixSpec(bgm_path=bgm, total_duration=0.0))

    bad_cue = SfxCue(path_or_id="definitely-missing-sfx-id-xyz", at=0.5)
    with pytest.raises(SoundCraftError, match="not found"):
        build_mix_commands(
            SoundCraftMixSpec(bgm_path=bgm, sfx_cues=(bad_cue,), library_root=tmp_path)
        )


@pytest.mark.skipif(
    not CraftAppAdapter("soundcraft").is_available(),
    reason="soundcraft-cli not installed",
)
def test_build_and_bounce_mix_live_soundcraft_cli_smoke(tmp_path: Path) -> None:
    bgm = _make_sine_wav(tmp_path / "bgm.wav", freq=220, duration=1.5)
    vo = _make_sine_wav(tmp_path / "vo.wav", freq=440, duration=1.0)
    spec = SoundCraftMixSpec(
        session_name="LiveSmoke",
        bgm_path=bgm,
        vo_path=vo,
        sfx_cues=(SfxCue(path_or_id="ui-pop", at=0.5, gain_db=-4.0, layer="impact"),),
        bpm=161.5,
        total_duration=1.5,
        synth_stingers=(
            {"pitch": 72, "at": 0.25, "duration": 0.25, "plugin": "subtractive_synth"},
        ),
    )

    session_path = tmp_path / "out" / "promo.scraft"
    master_wav = tmp_path / "out" / "master.wav"
    stems_dir = tmp_path / "out" / "stems"

    res = build_and_bounce_mix(
        spec,
        session_path=session_path,
        master_wav_path=master_wav,
        stems_dir=stems_dir,
    )

    assert res.result.ok is True
    assert session_path.is_file() and session_path.stat().st_size > 0
    assert master_wav.is_file() and master_wav.stat().st_size > 0
    stem_files = list(stems_dir.glob("*.wav"))
    assert len(stem_files) >= 3

    info_proc = subprocess.run(
        [str(CraftAppAdapter("soundcraft").resolve_binary()), "info", str(session_path)],
        capture_output=True,
        text=True,
        check=True,
    )
    assert "SESSION NAME:" in info_proc.stdout
    assert "48000" in info_proc.stdout


def test_vo_duck_persists_after_impact_and_multi_plugin_stingers(tmp_path: Path) -> None:
    bgm = tmp_path / "bgm.wav"
    vo = tmp_path / "vo.wav"
    bgm.write_bytes(b"RIFF....WAVE")
    vo.write_bytes(b"RIFF....WAVE")
    spec = SoundCraftMixSpec(
        bgm_path=bgm,
        vo_path=vo,
        bgm_gain_db=-3.0,
        duck_db=-6.0,
        sfx_cues=(SfxCue(path_or_id="ui-pop", at=1.0, gain_db=-3.0, layer="impact"),),
        synth_stingers=(
            {"pitch": 72, "at": 0.2, "plugin": "subtractive_synth", "params": {"cutoff": 1200}},
            {"pitch": 36, "at": 1.0, "plugin": "drum_synth", "params": {"decay": 0.4}},
        ),
        total_duration=3.0,
    )
    cmds = build_mix_commands(spec)
    bgm_pts = [
        c["params"]
        for c in cmds
        if c["id"] == "automation.set_point" and c["params"]["track"] == "BGM"
    ]
    # VO duck (-9.0 dB) must remain active after impact release (never jump back to -3.0 dB).
    assert bgm_pts[0]["value"] == pytest.approx(-9.0)
    assert bgm_pts[-1]["value"] == pytest.approx(-9.0)
    assert all(pt["value"] <= -9.0 for pt in bgm_pts)

    synth_tracks = [
        c["params"]["name"]
        for c in cmds
        if c["id"] == "track.new" and c["params"].get("kind") == "instrument"
    ]
    assert synth_tracks == ["Synth-SFX", "Synth-SFX-2"]
    notes = [c["params"] for c in cmds if c["id"] == "midi.note_add"]
    assert [n["clip"] for n in notes] == [2, 4]
