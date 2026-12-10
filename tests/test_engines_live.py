"""Live native-engine smoke suite (``@pytest.mark.engine``).

These tests exercise the host-installed engine CLIs end to end. They are opt-in
through ``-m engine`` and skip cleanly when a binary is absent, so CI runners
stay green while a workstation catches native dialect regressions.

Set ``MS_ENGINE_EVIDENCE_DIR`` to persist artifacts for a review gate; without
it every test writes under its own ``tmp_path``.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

EFFECTCRAFT = shutil.which("effectcraft-cli") or shutil.which("effectcraft")
FIGCRAFT = shutil.which("figcraft-cli")
DESIGNCRAFT = shutil.which("designcraft-cli")
PHOTOCRAFT = shutil.which("photocraft-cli")
SOUNDCRAFT = shutil.which("soundcraft-cli")
FFMPEG = shutil.which("ffmpeg")
FFPROBE = shutil.which("ffprobe")


def _evidence_dir(tmp_path: Path, name: str) -> Path:
    root = Path(os.environ.get("MS_ENGINE_EVIDENCE_DIR", str(tmp_path)))
    out = root / name
    out.mkdir(parents=True, exist_ok=True)
    return out


def _mean_abs_diff(a: Path, b: Path) -> float:
    first = np.asarray(Image.open(a).convert("RGB"), dtype=np.int16)
    second = np.asarray(Image.open(b).convert("RGB"), dtype=np.int16)
    return float(np.abs(first - second).mean())


def _ffprobe_stream(path: Path) -> dict[str, object]:
    probe = subprocess.run(
        [
            str(FFPROBE),
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=codec_name,pix_fmt,width,height",
            "-of",
            "json",
            str(path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(probe.stdout)["streams"][0]


def _sine_wav(path: Path, *, freq: int, duration: float) -> Path:
    subprocess.run(
        [
            str(FFMPEG),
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


@pytest.mark.engine
@pytest.mark.skipif(EFFECTCRAFT is None, reason="effectcraft-cli not installed")
def test_engine_continuous_world_multibeat_frame_change(tmp_path: Path) -> None:
    from media_studio.effectcraft_runner import EffectCraftRunner
    from media_studio.effectcraft_scene_world import build_continuous_world_commands

    evidence = _evidence_dir(tmp_path, "continuous_world")
    beats = [
        (
            {
                "stage": {"background": "#0B1020"},
                "camera": {
                    "pos": {
                        "start": [0.5, 0.5, -1350.0],
                        "end": [0.5, 0.5, -1220.0],
                        "ease": "expo_out",
                    }
                },
                "layers": [
                    {
                        "type": "text",
                        "name": "headline",
                        "text": "Dark Stage",
                        "animate": {
                            "pos": {
                                "start": [0.45, 0.5, 0.0],
                                "end": [0.5, 0.5, 0.0],
                                "ease": "speed_ramp",
                            }
                        },
                    }
                ],
            },
            1.2,
            "portal_wipe",
        ),
        (
            {
                "stage": {"background": "#F4F7FC"},
                "layers": [
                    {
                        "type": "text",
                        "name": "headline",
                        "text": "Light Stage",
                        "color": "#0B1020",
                        "animate": {
                            "pos": {
                                "start": [0.55, 0.5, 0.0],
                                "end": [0.5, 0.5, 0.0],
                                "ease": "expo_out",
                            }
                        },
                    }
                ],
            },
            1.2,
            "portal_wipe",
        ),
    ]
    commands = build_continuous_world_commands(
        beats,
        width=480,
        height=270,
        fps=10.0,
        scratch=evidence / "scratch",
    )
    comp = next(command for command in commands if command["id"] == "comp.new")
    assert comp["params"]["duration"] == pytest.approx(2.4)

    project = evidence / "world.ecproj"
    runner = EffectCraftRunner()
    runner.run_commands(commands, empty=True, save_as=project)

    first = runner.render_frame(project, evidence / "t04.png", seconds=0.4, transparent=False)
    second = runner.render_frame(project, evidence / "t16.png", seconds=1.6, transparent=False)
    diff = _mean_abs_diff(first, second)
    assert diff > 12.0, f"continuous-world frames are nearly identical (diff={diff:.2f})"


@pytest.mark.engine
@pytest.mark.skipif(
    EFFECTCRAFT is None or FFMPEG is None or FFPROBE is None,
    reason="effectcraft-cli, ffmpeg, or ffprobe not installed",
)
def test_engine_html_motion_prores_mov_nonblank(tmp_path: Path) -> None:
    pytest.importorskip("playwright.sync_api")
    from media_studio.effectcraft_runner import EffectCraftRunner
    from media_studio.html_motion import render_html_motion

    evidence = _evidence_dir(tmp_path, "html_motion")
    template = evidence / "card.html"
    template.write_text(
        "<!doctype html><html><body style='margin:0;background:transparent'>"
        "<div id='panel' style='position:absolute;inset:0;background:#22D3EE;opacity:0.35'></div>"
        "<script>"
        "window.__msSeek = function (t, frame, total) {"
        "  document.getElementById('panel').style.opacity ="
        "    String(0.35 + 0.65 * (frame / Math.max(total - 1, 1)));"
        "};"
        "</script></body></html>",
        encoding="utf-8",
    )
    output = evidence / "motion.mov"
    result = render_html_motion(
        template,
        output=output,
        width=320,
        height=180,
        fps=10,
        duration=0.4,
        transparent=True,
    )
    assert result.output == output
    assert output.is_file() and output.stat().st_size > 1000

    stream = _ffprobe_stream(output)
    assert stream["codec_name"] == "prores"
    assert stream["pix_fmt"] in {"yuva444p10le", "yuva444p12le"}
    assert stream["width"] == 320 and stream["height"] == 180

    project = evidence / "motion.ecproj"
    frame = evidence / "motion_frame.png"
    runner = EffectCraftRunner()
    runner.run_commands(
        [
            {
                "id": "comp.new",
                "params": {
                    "name": "Main",
                    "width": 320,
                    "height": 180,
                    "fps": 10,
                    "duration": 0.4,
                    "renderer": "advanced3D",
                },
            },
            {"id": "file.import", "params": {"paths": [str(output)], "addToComp": True}},
        ],
        empty=True,
        save_as=project,
    )
    runner.render_frame(project, frame, seconds=0.2, transparent=True)
    pixels = np.asarray(Image.open(frame).convert("RGBA"), dtype=np.uint8)
    assert int(pixels[..., 3].max()) > 0, "imported ProRes frame rendered fully transparent"
    assert int(pixels[..., :3].max()) > 0, "imported ProRes frame rendered fully black"


@pytest.mark.engine
@pytest.mark.skipif(EFFECTCRAFT is None, reason="effectcraft-cli not installed")
def test_engine_native_bezier_inspection_via_cli_get(tmp_path: Path) -> None:
    from media_studio.effectcraft_runner import EffectCraftRunner
    from media_studio.effectcraft_scene_helpers import animate_prop_commands

    evidence = _evidence_dir(tmp_path, "native_bezier")
    commands = [
        {
            "id": "comp.new",
            "params": {
                "name": "Main",
                "width": 480,
                "height": 270,
                "fps": 30,
                "duration": 2.0,
            },
        },
        {"id": "layer.newSolid", "params": {"name": "hero", "color": [1, 0, 0, 1]}},
    ]
    commands.extend(
        animate_prop_commands(
            "hero",
            "transform/position",
            [
                {"t": 0.0, "v": [0.0, 0.0, 0.0]},
                {"t": 1.0, "v": [100.0, 100.0, 0.0], "ease": "speed_ramp"},
            ],
            duration=2.0,
            fps=30.0,
            width=480,
            height=270,
        )
    )
    command_ids = [command["id"] for command in commands]
    assert "keys.select" in command_ids
    assert "keys.interpolation" in command_ids
    assert "keys.setEase" in command_ids

    project = evidence / "bezier.ecproj"
    EffectCraftRunner().run_commands(commands, empty=True, save_as=project)

    probe = subprocess.run(
        [
            str(EFFECTCRAFT),
            "--project",
            str(project),
            "get",
            "Main",
            "hero",
            "transform/position",
            "--json",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    payload = json.loads(probe.stdout)
    keys = payload.get("keys") or []
    assert len(keys) >= 2, f"get returned no keyframes: {payload}"
    assert {str(key.get("in")) for key in keys} == {"Bezier"}
    assert {str(key.get("out")) for key in keys} == {"Bezier"}

    # Verify the saved .ecproj carries interior Bezier handle influences (out@t0, in@t1).
    ecproj_data = json.loads(project.read_text(encoding="utf-8"))
    pos_keys = next(
        prop["keys"]
        for item in ecproj_data["items"].values()
        if isinstance(item.get("kind"), dict) and "layers" in item["kind"]
        for layer in item["kind"]["layers"]
        if layer.get("name") == "hero"
        for group in layer.get("props", {}).get("children", [])
        if group.get("name") == "Transform"
        for prop in group.get("children", [])
        if prop.get("name") == "Position" and "keys" in prop
    )
    assert pos_keys[0]["out_ease"][0]["influence"] == pytest.approx(0.65)
    assert pos_keys[-1]["in_ease"][0]["influence"] == pytest.approx(0.65)

    # Probe 2-key expo_out vs expo_in interior handles directly on effectcraft-cli.
    from media_studio.effectcraft_choreography import _emit_segment_samples

    samples: dict[str, float] = {}
    for ease_name in ("expo_out", "expo_in"):
        two_key_cmds = [
            {
                "id": "comp.new",
                "params": {"name": "Main", "width": 480, "height": 270, "fps": 30, "duration": 1.5},
            },
            {"id": "layer.newSolid", "params": {"name": "chip", "color": [1, 1, 1, 1]}},
            *_emit_segment_samples(
                "chip",
                "transform/position",
                [40.0, 135.0, 0.0],
                [400.0, 135.0, 0.0],
                t0=0.0,
                t1=1.0,
                ease=ease_name,
                fps=30.0,
            ),
        ]
        sub_proj = evidence / f"probe_{ease_name}.ecproj"
        EffectCraftRunner().run_commands(two_key_cmds, empty=True, save_as=sub_proj)
        val = subprocess.check_output(
            [
                str(EFFECTCRAFT),
                "--project",
                str(sub_proj),
                "get",
                "Main",
                "chip",
                "transform/position",
                "--time",
                "0.25",
                "--json",
            ],
            text=True,
        )
        samples[ease_name] = float(json.loads(val)["value"][0])
    assert samples["expo_out"] > samples["expo_in"] + 40.0, samples


@pytest.mark.engine
@pytest.mark.skipif(FIGCRAFT is None, reason="figcraft-cli not installed")
def test_engine_figcraft_opaque_card_render(tmp_path: Path) -> None:
    from media_studio.figcraft import FigCraftCardSpec, render_ui_card

    evidence = _evidence_dir(tmp_path, "figcraft")
    output = render_ui_card(
        FigCraftCardSpec(
            title="Engine Smoke",
            subtitle="Opaque card",
            body="No transparency should survive an opaque render.",
            transparent=False,
            width=480,
            height=300,
            scale=1.0,
        ),
        evidence / "opaque_card.png",
    )
    assert output.is_file() and output.stat().st_size > 1000
    with Image.open(output) as image:
        rgba = image.convert("RGBA")
        assert rgba.size == (480, 300)
        assert rgba.getextrema()[3] == (255, 255), "opaque card still contains transparency"


@pytest.mark.engine
@pytest.mark.skipif(DESIGNCRAFT is None, reason="designcraft-cli not installed")
def test_engine_designcraft_scaled_pdf_export(tmp_path: Path) -> None:
    from media_studio.designcraft import DesignCraftSpec, export_editorial_layout

    evidence = _evidence_dir(tmp_path, "designcraft")
    output = evidence / "variant.pdf"
    result = export_editorial_layout(
        DesignCraftSpec(
            title="Engine Smoke",
            columns=2,
            pages=1,
            scale=2.0,
            pdf_x4=True,
            commands=[
                {
                    "id": "frame.create",
                    "params": {
                        "rect": [60.0, 80.0, 360.0, 220.0],
                        "content": "text",
                        "text": "Engine Smoke",
                    },
                }
            ],
        ),
        output,
    )
    assert result == output
    assert output.is_file() and output.stat().st_size > 1000
    payload = output.read_bytes()
    assert payload[:4] == b"%PDF"
    # A blank export has no font resource; this proves the text frame reached
    # the page instead of passing an empty A4 canvas off as a render.
    assert b"/Font" in payload, "PDF export contains no embedded font resource"
    pdftotext = shutil.which("pdftotext")
    if pdftotext:
        extracted = subprocess.run(
            [pdftotext, str(output), "-"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        assert "Engine Smoke" in extracted, extracted[:400]


@pytest.mark.engine
@pytest.mark.skipif(
    PHOTOCRAFT is None or SOUNDCRAFT is None or FFMPEG is None,
    reason="photocraft-cli, soundcraft-cli, or ffmpeg not installed",
)
def test_engine_photocraft_variant_and_soundcraft_non_silent_bounce(tmp_path: Path) -> None:
    from media_studio.photocraft import PhotoCraftSpec, composite_thumbnail
    from media_studio.soundcraft import SoundCraftMixSpec, build_and_bounce_mix

    evidence = _evidence_dir(tmp_path, "photo_sound")

    thumbnail = composite_thumbnail(
        PhotoCraftSpec(
            title="Engine Smoke",
            width=640,
            height=360,
            background="#0B1020",
            quality=88,
            commands=[
                {
                    "id": "type.create",
                    "params": {
                        "x": 40,
                        "y": 180,
                        "text": "Engine Smoke",
                        "font": "Helvetica",
                        "size": 48,
                        "color": "#22D3EE",
                    },
                }
            ],
        ),
        evidence / "thumbnail.png",
    )
    assert thumbnail.is_file() and thumbnail.stat().st_size > 1000
    with Image.open(thumbnail) as image:
        assert image.size == (640, 360)
        rgb = np.asarray(image.convert("RGB"), dtype=np.int16)
        # A flat background canvas has near-zero variance and a single colour;
        # text on the canvas proves PhotoCraft actually composited a document.
        assert float(rgb.std()) > 8.0, f"thumbnail is a flat canvas (std={float(rgb.std()):.2f})"
        assert len(np.unique(rgb.reshape(-1, 3), axis=0)) > 16

    bgm = _sine_wav(evidence / "bgm.wav", freq=220, duration=1.2)
    master = evidence / "master.wav"
    result = build_and_bounce_mix(
        SoundCraftMixSpec(
            session_name="EngineSmoke",
            bgm_path=bgm,
            total_duration=1.0,
        ),
        session_path=evidence / "mix.scraft",
        master_wav_path=master,
        stems_dir=evidence / "stems",
    )
    assert result.result.ok is True
    assert master.is_file() and master.stat().st_size > 1000

    loudness = subprocess.run(
        [
            str(FFMPEG),
            "-hide_banner",
            "-i",
            str(master),
            "-af",
            "volumedetect",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
    )
    assert loudness.returncode == 0, loudness.stderr
    max_volume = [line for line in loudness.stderr.splitlines() if "max_volume:" in line]
    assert max_volume, f"volumedetect produced no measurement: {loudness.stderr}"
    measured = float(max_volume[-1].split("max_volume:")[1].strip().split()[0])
    assert measured > -40.0, f"SoundCraft master is effectively silent ({measured} dB)"


@pytest.mark.engine
@pytest.mark.skipif(
    EFFECTCRAFT is None
    or FIGCRAFT is None
    or shutil.which("vectorcraft-cli") is None
    or shutil.which("filmcraft-cli") is None
    or FFMPEG is None
    or FFPROBE is None,
    reason="live promo v2 craft check needs effectcraft/figcraft/vectorcraft/filmcraft and ffmpeg",
)
def test_engine_promo_v2_figcraft_and_vectorcraft_live_render(tmp_path: Path) -> None:
    import yaml

    from media_studio.manifest import load_project
    from media_studio.promo import PromoBeat, PromoPlan
    from media_studio.promo_v2 import render_promo_v2

    evidence = _evidence_dir(tmp_path, "promo_v2_craft")
    root = evidence / "proj"
    for rel in ("assets/audio", "out/video", "out/promo"):
        (root / rel).mkdir(parents=True, exist_ok=True)
    bgm = _sine_wav(root / "assets" / "audio" / "bgm.wav", freq=220, duration=3.0)
    assert bgm.is_file()
    (root / "project.yaml").write_text(
        yaml.safe_dump(
            {
                "slug": "craft-wire-smoke",
                "title": "Craft Wire",
                "status": "draft",
                "deliverables": [
                    {
                        "id": "master-16x9",
                        "kind": "video",
                        "container": "mp4",
                        "resolution": "1920x1080",
                        "fps": 12,
                        "duration": 2.4,
                        "loudness_lufs": -14.0,
                    }
                ],
                "brand": {
                    "palette": {
                        "primary": "#0B1020",
                        "secondary": "#1E293B",
                        "accent": "#22D3EE",
                        "ink": "#F8FAFC",
                    },
                    "fonts": {"heading": "DejaVu Sans", "body": "DejaVu Sans"},
                },
                "assets": {"music": "assets/audio/bgm.wav"},
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    project = load_project(root)
    plan = PromoPlan(
        project_slug=project.slug,
        aspects=("16:9",),
        script="FigCraft feature card. VectorCraft portal scene.",
        beats=(
            PromoBeat(
                kind="feature",
                text="FigCraft Live Card",
                duration=1.2,
                figcraft={"subtitle": "Live Promo v2", "theme": "dark"},
                vectorcraft={"portal_preset": "sparkle", "width": 240, "height": 240},
            ),
            PromoBeat(
                kind="cta",
                text="Scene Craft",
                duration=1.2,
                scene={
                    "stage": {"background": "#0B1020"},
                    "layers": [
                        {"type": "figcraft", "title": "Scene Branded Card", "theme": "dark"},
                        {
                            "type": "vectorcraft",
                            "portal_preset": "ring",
                            "width": 240,
                            "height": 240,
                        },
                    ],
                },
            ),
        ),
        estimated_gen_calls=0,
        references=(),
        total_duration=2.4,
        audio_mode="bgm-only",
        composer="v2",
        snap_to_music=False,
    )
    res = render_promo_v2(
        project,
        plan,
        auto=True,
        force=True,
        deliverables=("master-16x9",),
        fps=12,
    )
    assert res.gated is False
    out_mp4 = res.deliverables["master-16x9"]
    assert out_mp4.is_file() and out_mp4.stat().st_size > 1000
    stream = _ffprobe_stream(out_mp4)
    assert stream["codec_name"] == "h264"
    assert stream["width"] == 1920 and stream["height"] == 1080
    for idx, ts in enumerate((0.6, 1.8)):
        frame = evidence / f"beat{idx}.png"
        subprocess.run(
            [
                str(FFMPEG),
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                "-ss",
                str(ts),
                "-i",
                str(out_mp4),
                "-vframes",
                "1",
                str(frame),
            ],
            check=True,
        )
        assert frame.is_file()
        arr = np.asarray(Image.open(frame).convert("RGB"))
        assert float(arr.std()) > 5.0, f"beat {idx} frame is blank"
        # Prove the FigCraft card ink (#F8FAFC) renders brightly rather than pitch-black.
        assert int(arr.max()) > 160, (
            f"beat {idx} frame lacks bright card ink (max={int(arr.max())})"
        )
    assert _mean_abs_diff(evidence / "beat0.png", evidence / "beat1.png") > 5.0

    # Also verify standalone PromoBeat.figcraft (without VectorCraft) renders a bright,
    # centered, readable UI card over the V1 backdrop rather than black/cropped.
    solo_root = evidence / "proj_solo"
    for rel in ("assets/audio", "out/video", "out/promo"):
        (solo_root / rel).mkdir(parents=True, exist_ok=True)
    _sine_wav(solo_root / "assets" / "audio" / "bgm.wav", freq=220, duration=1.5)
    (solo_root / "project.yaml").write_text(
        (root / "project.yaml").read_text(encoding="utf-8").replace("2.4", "1.2"),
        encoding="utf-8",
    )
    solo_res = render_promo_v2(
        load_project(solo_root),
        PromoPlan(
            project_slug="craft-wire-smoke",
            aspects=("16:9",),
            script="Standalone FigCraft Card.",
            beats=(
                PromoBeat(
                    kind="feature",
                    text="Standalone FigCraft Card",
                    duration=1.2,
                    figcraft={"subtitle": "Solo V2 Card", "theme": "dark"},
                ),
            ),
            estimated_gen_calls=0,
            references=(),
            total_duration=1.2,
            audio_mode="bgm-only",
            composer="v2",
            snap_to_music=False,
        ),
        auto=True,
        force=True,
        deliverables=("master-16x9",),
        fps=12,
    )
    solo_frame = evidence / "beat0_solo_figcraft.png"
    subprocess.run(
        [
            str(FFMPEG),
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-ss",
            "0.7",
            "-i",
            str(solo_res.deliverables["master-16x9"]),
            "-vframes",
            "1",
            str(solo_frame),
        ],
        check=True,
    )
    solo_arr = np.asarray(Image.open(solo_frame).convert("RGB"))
    assert int(solo_arr.max()) > 180, (
        f"solo FigCraft beat rendered dark (max={int(solo_arr.max())})"
    )
    assert float(solo_arr.std()) > 12.0, (
        f"solo FigCraft beat has low contrast (std={float(solo_arr.std()):.2f})"
    )
