"""Unit tests plus a live effectcraft-cli smoke test for 3D physics, card scene, and SVG paste."""

from __future__ import annotations

from pathlib import Path

import pytest

from media_studio import effectcraft_3d, effectcraft_svg
from media_studio.effectcraft import EFFECTCRAFT, EffectCraftRunner
from media_studio.stage_3d import Stage3DSpec, build_blender_stage_script


def test_sample_spring_3d_overshoots_and_settles():
    samples = effectcraft_3d.sample_spring_3d(
        start=[0.0, 22.0, -320.0],
        end=[0.0, 0.0, 0.0],
        duration=0.6,
        fps=60.0,
        damping=12.0,
        stiffness=180.0,
    )
    assert len(samples) >= 12
    assert samples[0]["v"] == [0.0, 22.0, -320.0]
    assert samples[-1]["v"] == [0.0, 0.0, 0.0]
    assert any(s["v"][2] > 0.0 for s in samples[1:-1])


def test_build_3d_card_comp_generates_advanced3d_and_motion_blur_commands(tmp_path: Path):
    img = tmp_path / "card.png"
    img.write_bytes(b"png")
    cmds = effectcraft_3d.build_3d_card_commands(
        card_paths=[img],
        title="Zero-latency Deploy",
        subtitle="Instant Rollback",
        width=1920,
        height=1080,
        duration=3.2,
        fps=60.0,
        camera_move="orbit_dolly",
        accent_color="#8B5CF6",
    )
    ids = [c["id"] for c in cmds]
    assert "comp.new" in ids
    comp_params = next(c["params"] for c in cmds if c["id"] == "comp.new")
    assert comp_params["renderer"] == "advanced3D"
    assert comp_params["motionBlurSamples"] == 16
    assert comp_params["adaptiveSampleLimit"] == 128
    assert "layer.newCamera" in ids
    assert "layer.newLight" in ids
    assert "file.import" in ids
    import_params = next(c["params"] for c in cmds if c["id"] == "file.import")
    assert str(img) in import_params["paths"]
    assert any(c["id"] == "layer.setSwitch" and c["params"].get("switch") == "threeD" for c in cmds)
    assert any(
        c["id"] == "effect.apply" and c["params"].get("effect") == "ec.generate.cclightsweep"
        for c in cmds
    )


def test_paste_svg_assembly_commands_builds_shape_trim_and_extrusion():
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
        '<path d="M4 12h16M12 4v16" stroke="#fff"/>'
        "</svg>"
    )
    cmds = effectcraft_svg.paste_svg_assembly_commands(
        svg_markup=svg,
        name="plus_icon",
        position=[960.0, 540.0, 0.0],
        duration=2.4,
        stagger_delay=0.12,
        three_d=True,
    )
    assert cmds[0]["id"] == "edit.pasteSvg"
    assert any(c["id"] == "layer.addShapeItem" and c["params"].get("kind") == "trim" for c in cmds)
    assert any(c["id"] == "layer.setSwitch" and c["params"].get("switch") == "threeD" for c in cmds)


def test_sanitize_svg_strips_prolog_and_ensures_viewbox():
    dirty = '<?xml version="1.0"?><!-- comment --><svg><path d="M0 0h10"/></svg>'
    clean = effectcraft_svg.sanitize_svg_for_effectcraft(dirty)
    assert "<?xml" not in clean
    assert "<!--" not in clean
    assert 'viewBox="0 0 24 24"' in clean


def test_sanitize_svg_preserves_stroke_and_prevents_duplicate_attributes():
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
        '<path d="M4 12h16M12 4v16" stroke="#fff"/>'
        "</svg>"
    )
    clean = effectcraft_svg.sanitize_svg_for_effectcraft(svg)
    assert 'stroke="#fff"' in clean
    assert 'fill="none"' in clean
    # Must never duplicate stroke or fill attributes
    assert clean.count("stroke=") == 1
    assert clean.count("fill=") == 1


def test_sanitize_svg_shape_defaults_rect_circle_polygon():
    raw = (
        '<svg viewBox="0 0 100 100">'
        '<rect x="0" y="0" width="10" height="10"/>'
        '<circle cx="5" cy="5" r="5"/>'
        '<polygon points="0,0 10,0 5,10"/>'
        "</svg>"
    )
    clean = effectcraft_svg.sanitize_svg_for_effectcraft(raw)
    assert clean.count('stroke="#000000"') == 3
    assert clean.count('fill="none"') == 3


def test_build_3d_card_commands_fallback_when_empty():
    cmds = effectcraft_3d.build_3d_card_commands(
        card_paths=[],
        title="Zero-latency Deploy",
        subtitle="Instant Rollback",
        width=1920,
        height=1080,
        duration=2.0,
        fps=30.0,
    )
    ids = [c["id"] for c in cmds]
    assert "file.import" not in ids
    assert "layer.newSolid" in ids
    solid_params = next(c["params"] for c in cmds if c["id"] == "layer.newSolid")
    assert solid_params["name"] == "card-0"


def test_paste_svg_assembly_commands_extrusion_and_spring_keys():
    svg = '<svg viewBox="0 0 24 24"><path d="M4 12h16M12 4v16" stroke="#fff"/></svg>'
    cmds = effectcraft_svg.paste_svg_assembly_commands(
        svg_markup=svg,
        name="plus_icon",
        position=[960.0, 540.0, 0.0],
        duration=2.0,
        stagger_delay=0.1,
        three_d=True,
        extrusion=True,
        front_color="#8B5CF6",
        bevel_color="#A78BFA",
        side_color="#6D28D9",
    )
    prop_sets = [c["params"] for c in cmds if c["id"] == "prop.set"]
    paths = {p["path"]: p["value"] for p in prop_sets}
    assert "geometryOptions/extrusionDepth" in paths
    assert paths["geometryOptions/extrusionDepth"] == 12.0
    assert "contents/front/color" in paths
    assert len(paths["contents/front/color"]) == 4
    assert "contents/bevel/color" in paths
    assert "contents/side/color" in paths

    shape_items = [c["params"]["kind"] for c in cmds if c["id"] == "layer.addShapeItem"]
    assert "frontColor" in shape_items
    assert "bevelColor" in shape_items
    assert "sideColor" in shape_items

    # Spring keyframes should be populated across scale, rotationY, and position
    scale_keys = [
        c for c in cmds if c["id"] == "prop.addKey" and c["params"]["path"] == "transform/scale"
    ]
    rot_keys = [
        c for c in cmds if c["id"] == "prop.addKey" and c["params"]["path"] == "transform/rotationY"
    ]
    pos_keys = [
        c for c in cmds if c["id"] == "prop.addKey" and c["params"]["path"] == "transform/position"
    ]
    assert len(scale_keys) >= 8
    assert len(rot_keys) >= 8
    assert len(pos_keys) >= 8


def test_paste_svg_assembly_commands_preserve_shape_colors_skips_front_color():
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
        '<rect x="10" y="10" width="40" height="40" fill="#6366F1"/>'
        '<circle cx="70" cy="70" r="20" fill="none" stroke="#EC4899" stroke-width="3"/>'
        "</svg>"
    )
    cmds = effectcraft_svg.paste_svg_assembly_commands(
        svg_markup=svg,
        name="multi_icon",
        position=[960.0, 540.0, 0.0],
        duration=2.0,
        stagger_delay=0.1,
        three_d=True,
        extrusion=True,
        front_color="#8B5CF6",
        bevel_color="#A78BFA",
        side_color="#6D28D9",
        preserve_shape_colors=True,
    )
    prop_sets = [c["params"] for c in cmds if c["id"] == "prop.set"]
    paths = {p["path"]: p["value"] for p in prop_sets}
    assert paths["geometryOptions/extrusionDepth"] == 12.0
    assert "contents/front/color" not in paths
    assert "contents/bevel/color" in paths
    assert "contents/side/color" in paths

    shape_items = [c["params"]["kind"] for c in cmds if c["id"] == "layer.addShapeItem"]
    assert "frontColor" not in shape_items
    assert "bevelColor" in shape_items
    assert "sideColor" in shape_items


@pytest.mark.skipif(EFFECTCRAFT is None, reason="effectcraft-cli not installed")
def test_live_render_svg_assembly_comp_preserves_multi_shape_colors(tmp_path: Path):
    """Live test: extrusion=True + preserve_shape_colors=True retains multi-shape fills."""
    import numpy as np
    from PIL import Image

    svg_markup = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="300" height="300" viewBox="0 0 300 300">'
        '<rect x="20" y="20" width="110" height="110" fill="#6366F1" stroke="none"/>'
        '<circle cx="210" cy="210" r="55" fill="#EC4899" stroke="none"/>'
        "</svg>"
    )
    out_mov = tmp_path / "multi_extrude.mov"
    rendered = effectcraft_svg.render_svg_assembly_comp(
        svg_markup,
        out_mov,
        duration=0.4,
        stagger_delay=0.05,
        extrusion=True,
        front_color="#FFFFFF",
        bevel_color="#A78BFA",
        side_color="#4C1D95",
        preserve_shape_colors=True,
        render_fps=15.0,
    )
    assert rendered == out_mov
    assert out_mov.exists() and out_mov.stat().st_size > 0
    ecproj = out_mov.with_suffix(".ecproj")
    frame_png = tmp_path / "check_frame.png"
    EffectCraftRunner().render_frame(ecproj, frame_png, seconds=0.35)
    arr = np.array(Image.open(frame_png).convert("RGBA"))
    assert int(((arr[..., 0] < 140) & (arr[..., 2] > 180)).sum()) > 100
    assert int(((arr[..., 0] > 180) & (arr[..., 1] < 120)).sum()) > 100


def test_apply_solid_key_commands_emits_linearcolor_and_spill():
    cmds = effectcraft_3d.apply_solid_key_commands(
        Path("/tmp/clip.mov"), background="#00FF00", spill_suppression=0.6
    )
    effect_cmds = [c for c in cmds if c["id"] == "effect.apply"]
    assert len(effect_cmds) == 2
    for c in effect_cmds:
        # effect.apply must only receive effect and layers (no color or suppression!)
        assert set(c["params"].keys()) == {"effect", "layers"}

    effects = [c["params"].get("effect") for c in effect_cmds]
    assert "ec.key.linearcolor" in effects
    assert "ec.key.advancedspill" in effects

    prop_cmds = [c for c in cmds if c["id"] == "prop.set"]
    paths = [c["params"]["path"] for c in prop_cmds]
    assert "effects/#1/keyColor" in paths
    assert "effects/#1/tolerance" in paths
    assert "effects/#1/softness" in paths
    assert "effects/#2/suppression" in paths


def test_should_use_blender_stage_model_and_preset():
    assert effectcraft_3d.should_use_blender_stage({"model_path": "/tmp/product.glb"}) is True
    assert effectcraft_3d.should_use_blender_stage({"model_path": "/tmp/product.obj"}) is True
    assert effectcraft_3d.should_use_blender_stage({"blender_preset": "refractive-glass"}) is True
    assert effectcraft_3d.should_use_blender_stage({"shot_scale": "MS"}) is False
    assert effectcraft_3d.should_use_blender_stage({}) is False


@pytest.mark.skipif(EFFECTCRAFT is None, reason="effectcraft-cli not installed")
def test_live_paste_svg_and_advanced3d_render(tmp_path: Path):
    """Live smoke test: edit.pasteSvg + advanced3D + render_frame end-to-end."""

    svg_markup = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
        '<path d="M4 12h16M12 4v16" stroke="#fff" stroke-width="2" fill="none"/>'
        "</svg>"
    )
    commands = [
        {
            "id": "comp.new",
            "params": {
                "name": "Main",
                "width": 1920,
                "height": 1080,
                "fps": 60,
                "duration": 2.0,
                "renderer": "advanced3D",
                "motionBlurSamples": 16,
                "adaptiveSampleLimit": 128,
            },
        },
        {
            "id": "comp.setSwitch",
            "params": {"switch": "motionBlur", "value": True},
        },
        {
            "id": "layer.newSolid",
            "params": {"name": "card", "color": "#FFFFFF", "width": 400, "height": 300},
        },
        {
            "id": "layer.setSwitch",
            "params": {"layers": ["card"], "switch": "threeD", "value": True},
        },
        {
            "id": "prop.set",
            "params": {
                "layer": "card",
                "path": "transform/position",
                "value": [960, 540, 0],
            },
        },
        {
            "id": "edit.pasteSvg",
            "params": {"svg": svg_markup, "name": "plus_icon"},
        },
        {
            "id": "layer.setSwitch",
            "params": {"layers": ["plus_icon"], "switch": "threeD", "value": True},
        },
        {
            "id": "prop.addKey",
            "params": {
                "layer": "plus_icon",
                "path": "transform/scale",
                "time": 0,
                "value": [0, 0, 0],
            },
        },
        {
            "id": "prop.addKey",
            "params": {
                "layer": "plus_icon",
                "path": "transform/scale",
                "time": 1,
                "value": [100, 100, 100],
            },
        },
    ]

    runner = EffectCraftRunner()
    ecproj = tmp_path / "smoke.ecproj"
    runner.run_commands(commands, save_as=ecproj, empty=True)
    assert ecproj.exists()

    out = tmp_path / "frame.png"
    runner.render_frame(ecproj, out, seconds=1.0)
    assert out.exists()

    from PIL import Image

    with Image.open(out).convert("RGBA") as im:
        assert im.size == (1920, 1080)
        alpha_extrema = im.getextrema()[3]
        assert alpha_extrema[1] > 0  # some opaque pixels present


@pytest.mark.skipif(EFFECTCRAFT is None, reason="effectcraft-cli not installed")
def test_live_render_3d_card_scene(tmp_path: Path):
    """Live test: render_3d_card_scene with real imported card PNG."""
    from PIL import Image

    png_path = tmp_path / "card.png"
    Image.new("RGBA", (320, 240), (200, 60, 60, 255)).save(png_path)

    out_mov = tmp_path / "card_scene.mov"
    rendered = effectcraft_3d.render_3d_card_scene(
        [png_path],
        out_mov,
        title="Zero-latency Deploy",
        subtitle="Instant Rollback",
        duration=0.4,
        render_fps=15.0,
    )
    assert rendered == out_mov
    assert out_mov.exists()
    assert out_mov.stat().st_size > 0


@pytest.mark.skipif(EFFECTCRAFT is None, reason="effectcraft-cli not installed")
def test_live_render_svg_assembly_comp_with_extrusion(tmp_path: Path):
    """Live test: render_svg_assembly_comp with stroke, extrusion, and spring entrance."""
    svg_markup = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
        '<path d="M4 12h16M12 4v16" stroke="#fff"/>'
        "</svg>"
    )
    out_mov = tmp_path / "svg_assembly.mov"
    rendered = effectcraft_svg.render_svg_assembly_comp(
        svg_markup,
        out_mov,
        duration=0.4,
        stagger_delay=0.05,
        extrusion=True,
        front_color="#8B5CF6",
        bevel_color="#A78BFA",
        side_color="#6D28D9",
        render_fps=15.0,
    )
    assert rendered == out_mov
    assert out_mov.exists()
    assert out_mov.stat().st_size > 0


@pytest.mark.skipif(EFFECTCRAFT is None, reason="effectcraft-cli not installed")
def test_live_apply_solid_key_commands(tmp_path: Path):
    """Live test: effectcraft-cli executes solid key and spill suppression cleanly."""
    runner = EffectCraftRunner()
    ecproj = tmp_path / "solid_key.ecproj"
    cmds = [
        {
            "id": "comp.new",
            "params": {
                "name": "Main",
                "width": 1920,
                "height": 1080,
                "fps": 30,
                "duration": 1.0,
            },
        },
        {
            "id": "layer.newSolid",
            "params": {
                "name": "greenscreen",
                "color": "#00FF00",
                "width": 1920,
                "height": 1080,
            },
        },
        *effectcraft_3d.apply_solid_key_commands(
            "greenscreen", background="#00FF00", spill_suppression=0.5
        ),
    ]

    runner.run_commands(cmds, save_as=ecproj, empty=True)
    assert ecproj.exists()

    out_frame = tmp_path / "keyed_frame.png"
    runner.render_frame(ecproj, out_frame, seconds=0.1)
    assert out_frame.exists()
    assert out_frame.stat().st_size > 0


def test_render_fps_defaults_to_fps_and_svg_trim_clamped_within_duration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from media_studio import effectcraft_3d, effectcraft_svg
    from media_studio.effectcraft import CompRenderResult

    seen_fps: list[float] = []

    class _FakeRunner:
        def run_commands(self, *_a, **_kw):
            return []

        def render_comp(self, _proj, out, *, fps=30.0, **_kw):
            seen_fps.append(float(fps))
            Path(out).parent.mkdir(parents=True, exist_ok=True)
            Path(out).write_bytes(b"fake-mov")
            return CompRenderResult(
                output=Path(out),
                render_path="cpu",
                gpu_requested=False,
                render_seconds=0.1,
                duration_seconds=2.0,
                alpha_coverage=1.0,
                report_path=Path(out).with_suffix(".json"),
            )

    monkeypatch.setattr(effectcraft_3d, "EffectCraftRunner", lambda: _FakeRunner())
    monkeypatch.setattr(effectcraft_svg, "EffectCraftRunner", lambda: _FakeRunner())

    card = tmp_path / "c.png"
    card.write_bytes(b"png")
    effectcraft_3d.render_3d_card_scene(
        [card], tmp_path / "card.mov", title="T", subtitle="S", fps=60.0
    )
    effectcraft_svg.render_svg_assembly_comp(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path d="M2 2 L22 22"/></svg>',
        tmp_path / "svg.mov",
        duration=2.0,
        stagger_delay=0.4,
        fps=60.0,
    )
    assert seen_fps == [60.0, 60.0]

    cmds = effectcraft_svg.paste_svg_assembly_commands(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path d="M2 2 L22 22"/></svg>',
        name="svg_test",
        position=[960.0, 540.0, 0.0],
        duration=2.0,
        stagger_delay=0.4,
    )
    trim_keys = [
        c["params"]["time"]
        for c in cmds
        if c["id"] == "prop.addKey" and c["params"].get("path") == "contents/trim/end"
    ]
    assert trim_keys
    assert all(0.0 <= t <= 2.0 for t in trim_keys), trim_keys


def test_reading_hold_calibration_accepts_brief_pause_rejects_frozen(tmp_path, monkeypatch):
    """Brief <=1.2s reading pauses are reading rests; >=1.5s frozen segments fail."""
    import media_studio.promo_critique_checks as pc
    from media_studio.promo_critique_checks import run_strict_promo_checks

    w, h = 64, 36
    fb = w * h

    def build(static_flags):
        frames = []
        val = 128
        for is_stat in static_flags:
            frames.append(bytes([128 if is_stat else val]) * fb)
            if not is_stat:
                val = (val + 7) % 256
        return b"".join(frames)

    class _Proc:
        def __init__(self, out):
            self.stdout = out
            self.returncode = 0

    def fake_run(cmd, **kwargs):
        return _Proc(build(flags[0]))

    deliv = tmp_path / "out" / "video" / "master.mp4"
    deliv.parent.mkdir(parents=True)
    deliv.write_bytes(b"mp4")

    # Scenario A: dynamic beat with a 0.8s reading pause (<= 1.2s) -> accepted.
    # 50 frames @5fps = 10s; a 4-frame static run = 0.8s reading rest.
    flags = [[False] * 10 + [True] * 4 + [False] * 36]
    monkeypatch.setattr(pc.subprocess, "run", fake_run)
    defects_a = run_strict_promo_checks(
        tmp_path, "master", deliv, mcp_result={"avsync": "verdict: synced"}
    )
    total_a, contig_a = pc.measure_static_hold_ratio(deliv)
    assert (total_a, contig_a) == (0.0, 0.0)
    assert not any(d["category"] == "motion" for d in defects_a)

    # Scenario B: a 1.8s frozen segment (>= 1.5s) -> motion defect.
    # 20 frames @5fps = 4s; a 9-frame static run = 1.8s dead.
    flags = [[False] * 5 + [True] * 9 + [False] * 6]
    monkeypatch.setattr(pc.subprocess, "run", fake_run)
    defects_b = run_strict_promo_checks(
        tmp_path, "master", deliv, mcp_result={"avsync": "verdict: synced"}
    )
    total_b, contig_b = pc.measure_static_hold_ratio(deliv)
    assert contig_b > 0.35
    assert total_b > 0.25
    assert any(d["category"] == "motion" and d["severity"] == "error" for d in defects_b)


def test_build_blender_stage_script_device_rig_uses_cycles_gpu_and_no_perfume_bokeh():
    spec = Stage3DSpec(model_path=None, preset_geometry="curved-phone-ui")
    script = build_blender_stage_script(spec)
    assert "scene.render.engine = 'CYCLES'" in script
    assert "scene.render.film_transparent = True" in script
    assert "deform_axis = 'X'" in script
    assert "bpy.ops.mesh.primitive_ico_sphere_add" not in script


def test_build_blender_stage_script_luxury_flacon_preserves_eevee_and_bokeh():
    spec = Stage3DSpec(model_path=None, preset_geometry="luxury-perfume-flacon")
    script = build_blender_stage_script(spec)
    assert "scene.render.engine = 'BLENDER_EEVEE'" in script
    assert "bpy.ops.mesh.primitive_ico_sphere_add" in script
    assert "WarmBokeh" in script
    assert "ReflectiveFloor" in script
    assert "Pedestal" in script
    assert "PlaqueSpot" in script


def test_build_blender_stage_script_device_rigs_omit_floor_enable_denoising_and_clean_glass(
    tmp_path: Path,
):
    screen_png = tmp_path / "screen.png"
    screen_png.write_bytes(b"\x89PNG")
    for preset in ("curved-phone-ui", "glass-laptop-slab", "refractive-lens-orbs"):
        spec = Stage3DSpec(
            model_path=None,
            preset_geometry=preset,
            screen_texture_path=screen_png if preset != "refractive-lens-orbs" else None,
        )
        script = build_blender_stage_script(spec)
        assert "ReflectiveFloor" not in script
        assert "Pedestal" not in script
        assert "PlaqueSpot" not in script
        assert "scene.cycles.use_denoising = True" in script
        assert "bsdf_glass.inputs['Roughness'].default_value = 0.01" in script
        assert "bsdf_glass.inputs['Transmission Weight'].default_value = 1.0" in script

    phone_script = build_blender_stage_script(
        Stage3DSpec(
            model_path=None,
            preset_geometry="curved-phone-ui",
            screen_texture_path=screen_png,
        )
    )
    assert "bsdf_scr.inputs['Emission Strength'].default_value = 1.6" in phone_script
    assert "target.location = (0.0, 0.0, 0.72)" in phone_script
