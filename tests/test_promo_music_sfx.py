import subprocess
from pathlib import Path

import pytest

from media_studio import audio, library, media, promo_music_sfx, sfx
from media_studio.promo import PromoBeat


def test_snap_beats_to_music_aligns_boundaries_to_downbeats(monkeypatch, tmp_path: Path):
    music = tmp_path / "bgm.wav"
    music.write_bytes(b"wav")
    monkeypatch.setattr(
        promo_music_sfx.audio,
        "analyze_rhythm",
        lambda p: {
            "bpm": 120.0,
            "beats": [0.5 * i for i in range(40)],
            "downbeats": [0.0, 2.0, 4.0, 6.0, 8.0, 10.0, 12.0, 14.0],
            "energy": [0.3] * 28,
            "window": 0.5,
            "duration": 14.0,
            "sections": [],
        },
    )
    beats = (
        PromoBeat(kind="hook", text="Launch faster", duration=2.2),
        PromoBeat(kind="demo", text="3D Cards", duration=3.7),
        PromoBeat(kind="cta", text="Try now", duration=2.1),
    )
    sync = promo_music_sfx.snap_beats_to_music(beats, music, fps=60)
    assert sync.beat_starts[1] in (2.0, 4.0)
    assert len(sync.effective_beats) == 3
    assert abs(sum(b.duration for b in sync.effective_beats) - sync.total_duration) < 1e-3


def test_build_luxury_sfx_cues_emits_riser_impact_and_intra_beat_foley():
    beats = (
        PromoBeat(kind="hook", text="Hook", duration=2.0),
        PromoBeat(kind="demo", text="Demo", duration=4.0, template="saas-feature-card"),
    )
    sync = promo_music_sfx.BeatSyncPlan(
        bpm=120.0,
        beats=(0.0, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0),
        downbeats=(0.0, 2.0, 4.0),
        beat_starts=(0.0, 2.0),
        effective_beats=beats,
        total_duration=6.0,
    )
    cues = promo_music_sfx.build_luxury_sfx_cues(sync, beats)
    ids = {c.path_or_id for c in cues}
    assert "reverse-vacuum-riser" in ids
    assert "crystalline-impact-hit" in ids or "sub-drop-40hz" in ids
    assert any(c.lead_in_sec > 0.0 for c in cues)


def test_resolve_sfx_path_or_id_with_bundled_and_library(tmp_path: Path):
    # Bundled core ID remains string id
    assert (
        promo_music_sfx.resolve_sfx_path_or_id("reverse-vacuum-riser", library_root=tmp_path)
        == "reverse-vacuum-riser"
    )

    # Register an audio file in test library
    src_wav = tmp_path / "custom-whoosh.wav"
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=0.5",
            "-c:a",
            "pcm_s16le",
            str(src_wav),
        ],
        check=True,
        capture_output=True,
    )
    entry = library.register_asset(
        file=src_wav,
        type="audio",
        tags=["sfx", "custom"],
        name="custom-whoosh",
        root=tmp_path,
    )

    resolved = promo_music_sfx.resolve_sfx_path_or_id("custom-whoosh", library_root=tmp_path)
    assert resolved == str(entry.file_path)
    assert Path(resolved).is_file()


def test_snap_beats_to_music_fallback_without_downbeats(monkeypatch, tmp_path: Path):
    music = tmp_path / "bgm.wav"
    music.write_bytes(b"wav")
    monkeypatch.setattr(
        promo_music_sfx.audio,
        "analyze_rhythm",
        lambda p: {
            "bpm": 120.0,
            "beats": [],
            "downbeats": [],
            "energy": [],
            "window": 0.5,
            "duration": 5.0,
            "sections": [],
        },
    )
    beats = (
        PromoBeat(kind="hook", text="Hook", duration=1.5),
        PromoBeat(kind="cta", text="CTA", duration=1.5),
    )
    sync = promo_music_sfx.snap_beats_to_music(beats, music, fps=60)
    assert len(sync.effective_beats) == 2
    assert sync.effective_beats[0].duration >= 0.8
    assert sync.effective_beats[1].duration >= 0.8
    assert abs(sum(b.duration for b in sync.effective_beats) - sync.total_duration) < 1e-3


def test_master_bgm_with_sfx_real_ffmpeg(tmp_path: Path):
    bgm = tmp_path / "synth-bgm.wav"
    # Create 2-second sine wave BGM
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=220:duration=2",
            "-c:a",
            "pcm_s16le",
            str(bgm),
        ],
        check=True,
        capture_output=True,
    )

    cues = [
        sfx.SfxCue(path_or_id="crystalline-impact-hit", at=1.0, gain_db=-1.5, layer="impact"),
        sfx.SfxCue(path_or_id="sub-drop-40hz", at=1.0, gain_db=-3.0, layer="impact"),
        sfx.SfxCue(
            path_or_id="reverse-vacuum-riser",
            at=2.0,
            lead_in_sec=0.5,
            gain_db=-2.0,
            layer="transition",
        ),
    ]
    out_wav = tmp_path / "mastered.wav"
    result = promo_music_sfx.master_bgm_with_sfx(
        bgm,
        cues,
        out_wav,
        total_duration=3.5,
        target_lufs=-14.0,
        library_root=tmp_path,
    )

    assert result == out_wav
    assert out_wav.is_file()

    info = media.probe(out_wav)
    assert info.audio_channels == 2
    assert info.duration == pytest.approx(3.5, abs=0.05)

    probe = subprocess.run(
        [
            "ffprobe",
            "-v",
            "quiet",
            "-select_streams",
            "a:0",
            "-show_entries",
            "stream=sample_rate",
            "-of",
            "csv=p=0",
            str(out_wav),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    assert probe.stdout.strip() == "48000"

    loudness = audio.measure_loudness(out_wav)
    assert abs(loudness["integrated"] - (-14.0)) <= 3.5
    assert loudness["true_peak"] <= -1.0


def test_master_bgm_with_sfx_empty_cues(tmp_path: Path):
    bgm = tmp_path / "synth-bgm.wav"
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=330:duration=1",
            "-c:a",
            "pcm_s16le",
            str(bgm),
        ],
        check=True,
        capture_output=True,
    )
    out_wav = tmp_path / "mastered-empty.wav"
    result = promo_music_sfx.master_bgm_with_sfx(
        bgm,
        [],
        out_wav,
        total_duration=2.0,
        target_lufs=-14.0,
        library_root=tmp_path,
    )
    assert result.is_file()
    info = media.probe(out_wav)
    assert info.audio_channels == 2
    assert info.duration == pytest.approx(2.0, abs=0.05)


def test_master_bgm_with_sfx_validates_inputs(tmp_path: Path):
    missing_bgm = tmp_path / "nonexistent.wav"
    out_wav = tmp_path / "out.wav"
    with pytest.raises(promo_music_sfx.PromoMusicSfxError, match="not found"):
        promo_music_sfx.master_bgm_with_sfx(missing_bgm, [], out_wav, total_duration=2.0)

    bgm = tmp_path / "bgm.wav"
    bgm.write_bytes(b"wav")
    with pytest.raises(promo_music_sfx.PromoMusicSfxError, match="duration must be positive"):
        promo_music_sfx.master_bgm_with_sfx(bgm, [], out_wav, total_duration=0.0)

    bad_cue = [sfx.SfxCue(path_or_id="sub-drop-40hz", at=5.0)]
    with pytest.raises(promo_music_sfx.PromoMusicSfxError, match="exceeds total_duration"):
        promo_music_sfx.master_bgm_with_sfx(bgm, bad_cue, out_wav, total_duration=2.0)


def test_build_luxury_sfx_cues_adapts_to_beat_character():
    beats = (
        PromoBeat(kind="hook", text="Hook", duration=1.5),
        PromoBeat(kind="demo", text="Demo", duration=3.0),
        PromoBeat(kind="cta", text="CTA", duration=2.0),
    )
    sync = promo_music_sfx.BeatSyncPlan(
        bpm=120.0,
        beats=(0.0, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0, 4.5, 5.0, 5.5, 6.0),
        downbeats=(0.0, 2.0, 4.0, 6.0),
        beat_starts=(0.0, 1.5, 4.5),
        effective_beats=beats,
        total_duration=6.5,
        beat_details=(
            {"t": 1.5, "strength": 0.25, "character": "light", "is_downbeat": False},
            {"t": 4.5, "strength": 0.92, "character": "heavy", "is_downbeat": True},
        ),
    )
    cues = promo_music_sfx.build_luxury_sfx_cues(sync, beats)
    cut1_ids = {c.path_or_id for c in cues if abs(c.at - 1.5) < 1e-3}
    cut2_ids = {c.path_or_id for c in cues if abs(c.at - 4.5) < 1e-3}
    assert "silk-cloth-sweep" in cut1_ids
    assert "sub-drop-40hz" not in cut1_ids
    assert "sub-drop-40hz" in cut2_ids
    assert "crystalline-impact-hit" in cut2_ids
