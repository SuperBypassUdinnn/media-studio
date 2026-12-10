"""Tests for open declarative multi-layer EffectCraft scene authoring.

Purpose:
    Verifies ``effectcraft_scene`` command generation (custom stage gradients,
    multi-card 3D stacking, SVG assembly, kinetic 3D text, and live frame
    rendering) plus ``PromoBeat.scene`` routing in ``promo_v2``.

Data & Logic Flow:
    Scene spec dict -> ``build_custom_scene_commands`` / ``render_custom_scene_frame``
    -> asserted EffectCraft command sequence and real PNG output.

Key Components:
    - ``test_build_custom_scene_supports_multi_card_stack_and_bright_stage``
    - ``test_live_render_custom_scene_frame_creates_png``
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from PIL import Image

from media_studio import effectcraft_scene
from media_studio.effectcraft_choreography import _ease_progress
from media_studio.effectcraft_scene_helpers import animate_prop_commands
from media_studio.promo import PromoBeat


def test_build_custom_scene_supports_multi_card_stack_and_bright_stage(tmp_path: Path) -> None:
    card1 = tmp_path / "c1.png"
    card2 = tmp_path / "c2.png"
    Image.new("RGBA", (320, 220), (255, 255, 255, 255)).save(card1)
    Image.new("RGBA", (320, 220), (99, 102, 241, 255)).save(card2)

    spec = {
        "stage": {
            "background": "#F5F3FF",
            "gradient": ["#FFFFFF", "#EDE9FE", "#E0E7FF", "#F8FAFC"],
        },
        "camera": {"position": {"start": [0.5, 0.5, -1350], "end": [0.5, 0.48, -1100]}},
        "layers": [
            {
                "type": "card",
                "name": "card_back",
                "path": str(card1),
                "animate": {"pos": {"start": [0.5, 0.5, -240], "end": [0.35, 0.48, -180]}},
            },
            {
                "type": "card",
                "name": "card_front",
                "path": str(card2),
                "light_sweep": True,
                "animate": {"rotationY": {"start": 32.0, "end": -10.0, "spring": True}},
            },
            {
                "type": "svg",
                "name": "vector_badge",
                "svg": (
                    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
                    '<path d="M4 12h16"/></svg>'
                ),
                "trim": True,
                "extrusion": True,
                "front_color": "#6366F1",
            },
            {"type": "text", "name": "headline", "text": "Visualize", "color": "#1E1B4B"},
        ],
    }

    cmds = effectcraft_scene.build_custom_scene_commands(
        spec, width=1920, height=1080, duration=3.0, fps=60.0, scratch=tmp_path / "s"
    )
    ids = [c["id"] for c in cmds]
    assert ids.count("file.import") == 2
    assert "edit.pasteSvg" in ids
    assert "layer.newText" in ids
    assert any(
        c["id"] == "effect.apply" and c["params"].get("effect") == "ec.generate.fourcolor"
        for c in cmds
    )
    assert any(
        c["id"] == "effect.apply" and c["params"].get("effect") == "ec.generate.cclightsweep"
        for c in cmds
    )


def test_promo_beat_round_trips_custom_scene() -> None:
    beat = PromoBeat(
        kind="demo",
        text="3D Card Fan",
        duration=3.2,
        scene={"stage": {"background": "#FFFFFF"}, "layers": [{"type": "text", "text": "Hi"}]},
    )
    restored = PromoBeat.from_dict(beat.to_dict())
    assert restored.scene == beat.scene


def test_build_custom_scene_commands_blender_3d_layer_imports_rendered_png(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import media_studio.effectcraft_scene as es

    def fake_render(spec, output_png, *, width=1920, height=1080, matte_png=None) -> None:
        Path(output_png).write_bytes(b"\x89PNG-rendered-dummy")

    monkeypatch.setattr(es, "render_3d_stage_still", fake_render)

    spec = {
        "stage": {"background": "#080B11"},
        "layers": [
            {
                "type": "blender_3d",
                "preset": "curved-phone-ui",
                "pos": [0.5, 0.5, 0],
                "scale": [52, 52, 100],
            }
        ],
    }
    cmds = es.build_custom_scene_commands(
        spec, width=1920, height=1080, duration=3.0, fps=60.0, scratch=tmp_path / "s"
    )
    import_cmds = [c for c in cmds if c["id"] == "file.import"]
    assert len(import_cmds) == 1
    assert import_cmds[0]["params"]["addToComp"] is True
    assert "blender3d_00.png" in import_cmds[0]["params"]["paths"][0]


def test_build_custom_scene_commands_blender_3d_resolves_relative_paths_against_base_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import media_studio.effectcraft_scene as es

    seen_specs: list[object] = []

    def fake_render(spec, output_png, *, width=1920, height=1080, matte_png=None) -> None:
        seen_specs.append(spec)
        Path(output_png).write_bytes(b"\x89PNG-rendered-dummy")

    monkeypatch.setattr(es, "render_3d_stage_still", fake_render)

    spec = {
        "stage": {"background": "#080B11"},
        "layers": [
            {
                "type": "blender_3d",
                "preset": "curved-phone-ui",
                "screen_texture_path": "assets/ui_screen.png",
                "model_path": "assets/custom_phone.glb",
            }
        ],
    }
    es.build_custom_scene_commands(
        spec,
        width=1920,
        height=1080,
        duration=3.0,
        fps=60.0,
        scratch=tmp_path / "s",
        base_dir=tmp_path / "project",
    )
    assert len(seen_specs) == 1
    captured = seen_specs[0]
    assert captured.screen_texture_path == tmp_path / "project" / "assets/ui_screen.png"
    assert captured.model_path == tmp_path / "project" / "assets/custom_phone.glb"


@pytest.mark.skipif(shutil.which("effectcraft-cli") is None, reason="effectcraft-cli not installed")
def test_live_render_custom_scene_frame_creates_png(tmp_path: Path) -> None:
    card = tmp_path / "ui_card.png"
    Image.new("RGBA", (400, 260), (99, 102, 241, 255)).save(card)
    out_png = tmp_path / "preview.png"
    spec = {
        "stage": {
            "background": "#F5F3FF",
            "gradient": ["#FFFFFF", "#EDE9FE", "#DDD6FE", "#E0E7FF"],
        },
        "layers": [
            {
                "type": "shape",
                "name": "halo",
                "kind": "ellipse",
                "size": [0.42, 0.42],
                "stroke": "#7C3AED",
                "trim": True,
            },
            {
                "type": "card",
                "name": "card",
                "path": str(card),
                "animate": {"rotationY": {"start": 25.0, "end": -12.0}},
            },
            {
                "type": "text",
                "name": "title",
                "text": "NovaPulse",
                "color": "#1E1B4B",
                "size": 0.08,
            },
        ],
    }
    res = effectcraft_scene.render_custom_scene_frame(
        spec, out_png, width=640, height=360, duration=2.0
    )
    assert res.is_file() and res.stat().st_size > 1000


def test_build_custom_scene_self_lit_glow_pulse_and_color_wave(tmp_path: Path) -> None:
    html_card = tmp_path / "card.html"
    html_card.write_text("<html><body style='background:#fff'>Card</body></html>", encoding="utf-8")
    fake_png = tmp_path / "card_2x.png"
    Image.new("RGBA", (1200, 800), (255, 255, 255, 255)).save(fake_png)

    spec = {
        "stage": {"background": "#0B0F1A"},
        "camera": {
            "position": [
                {"t": 0.0, "v": [0.5, 0.5, -1400.0]},
                {"t": 1.2, "v": [0.56, 0.48, -1100.0], "ease": "speed_ramp"},
                {"t": 2.4, "v": [0.5, 0.5, -600.0], "ease": "expo_in"},
            ],
            "poi": [
                {"t": 0.0, "v": [0.5, 0.5, 0.0]},
                {"t": 2.4, "v": [0.55, 0.45, 0.0], "ease": "expo_in_out"},
            ],
        },
        "layers": [
            {
                "type": "card",
                "name": "hero_card",
                "path": str(fake_png),
                "card_width": 600,
                "card_height": 400,
                "animate": {
                    "pos": [
                        {"t": 0.0, "v": [0.5, 0.9, -200]},
                        {"t": 0.7, "v": [0.5, 0.5, -150], "ease": "expo_out"},
                        {"t": 1.8, "v": [0.42, 0.48, -120], "ease": "speed_ramp"},
                        {"t": 2.4, "v": [0.5, 0.5, 400], "ease": "expo_in"},
                    ]
                },
            },
            {
                "type": "text",
                "name": "kinetic_title",
                "text": "Faster Signal",
                "glow": True,
                "glow_pulse": True,
                "text_animator": {"preset": "rise_in", "based_on": "word", "ease": "expo_out"},
                "color_wave": {"base_color": "#F8FAFC", "hue": 90.0, "cycle": 1.2},
            },
        ],
    }

    cmds = effectcraft_scene.build_custom_scene_commands(
        spec, width=1920, height=1080, duration=2.4, fps=60.0, scratch=tmp_path / "s"
    )
    mat_cmds = [c for c in cmds if c["id"] == "material.set"]
    assert any(
        c["params"].get("acceptsLights") is False
        and c["params"].get("layers") == ["l00_card_2x.png"]
        for c in mat_cmds
    )
    # No 3D backing quads: card depth accents live in the card HTML.
    assert not any(
        c["id"] == "layer.newShape" and "_backing" in str(c["params"].get("name", "")) for c in cmds
    )
    anim_cmds = [c for c in cmds if c["id"] == "layer.addTextAnimator"]
    assert len(anim_cmds) == 2  # rise_in + color_wave
    assert any("animator#2/properties/fillHue" in str(c["params"].get("path", "")) for c in cmds)
    assert any(
        c["id"] == "prop.addKey"
        and "animator#2/selectors/rangeSelector/offset" in c["params"].get("path", "")
        for c in cmds
    )
    # Glow pulse: intensity keys on the glow effect (effects/#1 for this layer).
    assert any(
        c["id"] == "prop.addKey"
        and c["params"].get("path") == "effects/#1/intensity"
        and c["params"].get("layer") == "kinetic_title"
        for c in cmds
    )
    assert any(
        c["id"] == "prop.addKey"
        and c["params"].get("layer") == "SceneCam"
        and c["params"].get("path") == "transform/poi"
        for c in cmds
    )


def test_render_custom_scene_frame_uses_canonical_comp_res_and_scales(tmp_path: Path) -> None:
    seen: list[dict[str, object]] = []

    class _FakeRunner:
        def run_commands(self, cmds, *, empty: bool = False, save_as: Path | None = None) -> None:
            comp = next(c["params"] for c in cmds if c["id"] == "comp.new")
            seen.append({"comp_w": comp["width"], "comp_h": comp["height"], "save_as": save_as})
            if save_as is not None:
                save_as.parent.mkdir(parents=True, exist_ok=True)
                save_as.write_text("{}", encoding="utf-8")

        def render_frame(
            self,
            project_path: Path,
            output_png: Path,
            seconds: float = 0.0,
            comp: str | None = None,
            transparent: bool = True,
            scale: float = 1.0,
            timeout: int = 15,
        ) -> Path:
            seen.append({"scale": scale, "seconds": seconds, "transparent": transparent})
            w = max(1, round(int(seen[0]["comp_w"]) * scale))
            h = max(1, round(int(seen[0]["comp_h"]) * scale))
            Image.new("RGBA", (w, h), (15, 23, 42, 255)).save(output_png)
            return output_png

    out_landscape = tmp_path / "sb_16x9.png"
    effectcraft_scene.render_custom_scene_frame(
        {"stage": {"background": "#0B1020"}, "layers": []},
        out_landscape,
        width=640,
        height=360,
        duration=2.0,
        runner=_FakeRunner(),  # type: ignore[arg-type]
    )
    assert seen[0]["comp_w"] == 1920
    assert seen[0]["comp_h"] == 1080
    assert seen[1]["scale"] == pytest.approx(640 / 1920, abs=1e-3)
    with Image.open(out_landscape) as im:
        assert im.size == (640, 360)

    seen.clear()
    out_portrait = tmp_path / "sb_9x16.png"
    effectcraft_scene.render_custom_scene_frame(
        {"stage": {"background": "#0B1020"}, "layers": []},
        out_portrait,
        width=360,
        height=640,
        duration=2.0,
        runner=_FakeRunner(),  # type: ignore[arg-type]
    )
    assert seen[0]["comp_w"] == 1080
    assert seen[0]["comp_h"] == 1920
    assert seen[1]["scale"] == pytest.approx(360 / 1080, abs=1e-3)
    with Image.open(out_portrait) as im:
        assert im.size == (360, 640)


def test_build_custom_scene_animates_html_video_layer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    html_card = tmp_path / "dashboard.html"
    html_card.write_text("<html><body>Live UI</body></html>", encoding="utf-8")
    motion_calls: list[dict[str, object]] = []
    still_calls: list[Path] = []

    def _fake_render_html_motion(template, **kwargs):
        motion_calls.append({"template": Path(template), **kwargs})
        out = Path(kwargs["output"])
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"fake-prores-alpha-mov")
        return type("Res", (), {"output": out})()

    def _fake_render_still(template, **kwargs):
        still_calls.append(Path(template))
        out = Path(kwargs["output"])
        out.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGBA", (200, 120), (255, 255, 255, 255)).save(out)
        return out

    monkeypatch.setattr("media_studio.html_motion.render_html_motion", _fake_render_html_motion)
    monkeypatch.setattr("media_studio.html_motion.render_html_still_png", _fake_render_still)

    spec = {
        "stage": {"background": "#0B1020"},
        "layers": [
            {
                "type": "card",
                "name": "live_card",
                "html": str(html_card),
                "animate_html": True,
                "card_width": 960,
                "card_height": 600,
                "start_time": 0.25,
                "motion_blur": True,
            },
            {
                "type": "html_video",
                "name": "drawer_vid",
                "html": str(html_card),
                "html_duration": 1.8,
                "card_width": 800,
                "card_height": 500,
            },
            {
                "type": "card",
                "name": "static_card",
                "html": str(html_card),
            },
        ],
    }

    cmds = effectcraft_scene.build_custom_scene_commands(
        spec, width=1920, height=1080, duration=3.0, fps=60.0, scratch=tmp_path / "s"
    )
    assert len(motion_calls) == 2
    assert motion_calls[0]["transparent"] is True
    assert motion_calls[0]["width"] == 960
    assert motion_calls[0]["height"] == 600
    assert motion_calls[0]["duration"] == pytest.approx(3.0)
    assert motion_calls[1]["duration"] == pytest.approx(1.8)
    assert len(still_calls) == 1

    imported_paths = [c["params"]["paths"][0] for c in cmds if c["id"] == "file.import"]
    assert sum(p.endswith(".mov") for p in imported_paths) == 2
    assert sum(p.endswith(".png") for p in imported_paths) == 1
    assert any(
        c["id"] == "layer.timing" and c["params"].get("start") == pytest.approx(0.25) for c in cmds
    )
    mov_name = Path(imported_paths[0]).name
    assert any(
        c["id"] == "material.set"
        and c["params"].get("acceptsLights") is False
        and c["params"].get("layers") == [mov_name]
        for c in cmds
    )
    assert not any(
        c["id"] == "prop.set"
        and c["params"].get("layer") == mov_name
        and c["params"].get("path") == "transform/scale"
        for c in cmds
    )


def test_continuous_world_merges_beats_with_portal_wipe(tmp_path: Path) -> None:
    from media_studio import effectcraft_scene_world
    from media_studio.promo import PromoPlan

    beat0 = PromoBeat(
        kind="hook",
        text="Dark Stage",
        duration=2.0,
        world_group="hero_flow",
        transition="portal_wipe",
        scene={
            "stage": {"background": "#0B1020"},
            "layers": [{"type": "text", "name": "headline", "text": "Dark Stage"}],
        },
    )
    beat1 = PromoBeat(
        kind="demo",
        text="Light Stage",
        duration=2.5,
        world_group="hero_flow",
        scene={
            "stage": {"background": "#F4F7FC"},
            "layers": [{"type": "text", "name": "headline", "text": "Light Stage"}],
        },
    )
    plan = PromoPlan(
        project_slug="world-demo",
        aspects=("16:9",),
        script="Dark Stage. Light Stage.",
        beats=(beat0, beat1),
        estimated_gen_calls=0,
        references=(),
        total_duration=4.5,
        composer="v2",
        continuous_world=True,
    )
    restored = PromoPlan.from_dict(plan.to_dict())
    assert restored.continuous_world is True
    assert restored.beats[0].world_group == "hero_flow"

    groups = effectcraft_scene_world.group_contiguous_world_beats(
        restored.beats, continuous_world=restored.continuous_world
    )
    assert len(groups) == 1 and len(groups[0]) == 2

    cmds = effectcraft_scene_world.build_continuous_world_commands(
        [
            (beat0.scene or {}, beat0.duration, beat0.transition),
            (beat1.scene or {}, beat1.duration, beat1.transition),
        ],
        width=1920,
        height=1080,
        fps=60.0,
        scratch=tmp_path / "w",
    )
    comps = [c for c in cmds if c["id"] == "comp.new"]
    assert len(comps) == 1
    assert comps[0]["params"]["duration"] == pytest.approx(4.5)
    assert any(
        c["id"] == "layer.newShape" and "portal_wipe" in str(c["params"].get("name", ""))
        for c in cmds
    )
    assert any(
        c["id"] == "prop.addKey"
        and "portal_wipe" in str(c["params"].get("layer", ""))
        and c["params"].get("path") == "transform/scale"
        and c["params"].get("value") == [320.0, 320.0, 100.0]
        for c in cmds
    )
    assert any(
        c["id"] == "layer.timing" and c["params"].get("start") == pytest.approx(2.0) for c in cmds
    )
    timed_layers = {
        str(name)
        for command in cmds
        if command["id"] == "layer.timing"
        for name in (command["params"].get("layers") or [])
    }
    assert not any(name.endswith("SceneCam") for name in timed_layers), (
        "suppressed per-beat camera still appears in layer.timing"
    )


def test_continuous_world_rewrites_eased_layer_and_camera_keys_select(tmp_path: Path) -> None:
    """Native Bezier keys.select/setEase remap beat layers and SceneCam onto __WorldCam."""
    from media_studio import effectcraft_scene_world

    s0 = {
        "stage": {"background": "#0B1020"},
        "camera": {
            "pos": {"start": [0.5, 0.5, -1350.0], "end": [0.5, 0.5, -1100.0], "ease": "expo_out"}
        },
        "layers": [
            {
                "type": "text",
                "name": "A",
                "text": "Beat Zero",
                "animate": {
                    "pos": {"start": [0.3, 0.5, 0.0], "end": [0.5, 0.5, 0.0], "ease": "speed_ramp"}
                },
            }
        ],
    }
    s1 = {
        "stage": {"background": "#F4F7FC"},
        "camera": {
            "pos": {"start": [0.5, 0.5, -1100.0], "end": [0.5, 0.45, -1250.0], "ease": "speed_ramp"}
        },
        "layers": [
            {
                "type": "text",
                "name": "B",
                "text": "Beat One",
                "color": "#0B1020",
                "animate": {
                    "pos": {"start": [0.7, 0.5, 0.0], "end": [0.5, 0.5, 0.0], "ease": "expo_out"}
                },
            }
        ],
    }
    cmds = effectcraft_scene_world.build_continuous_world_commands(
        [(s0, 1.5, "portal_wipe"), (s1, 1.5, "portal_wipe")],
        width=480,
        height=270,
        fps=12.0,
        scratch=tmp_path / "cw",
    )
    sel_layers = {
        str(entry["layer"])
        for cmd in cmds
        if cmd["id"] == "keys.select"
        for entry in (cmd["params"].get("keys") or [])
    }
    assert "w00_A" in sel_layers
    assert "w01_B" in sel_layers
    assert "__WorldCam" in sel_layers
    assert not any(name == "A" or name == "B" or name.endswith("SceneCam") for name in sel_layers)

    ease_layers = {str(cmd["params"].get("layer")) for cmd in cmds if cmd["id"] == "keys.setEase"}
    assert {"w00_A", "w01_B", "__WorldCam"}.issubset(ease_layers)
    assert not any(name.endswith("SceneCam") for name in ease_layers)


def test_continuous_world_disambiguates_imported_cards_and_preserves_sub_beat_timing(
    tmp_path: Path,
) -> None:
    from media_studio import effectcraft_scene_world

    shared_card = tmp_path / "card.png"
    Image.new("RGBA", (320, 200), (59, 130, 246, 255)).save(shared_card)

    beat0_scene = {
        "stage": {"background": "#0B1020"},
        "layers": [{"type": "card", "path": str(shared_card)}],
    }
    beat1_scene = {
        "stage": {"background": "#F4F7FC"},
        "layers": [{"type": "card", "path": str(shared_card), "start_time": 0.35}],
    }
    cmds = effectcraft_scene_world.build_continuous_world_commands(
        [(beat0_scene, 2.0, "portal_wipe"), (beat1_scene, 2.5, "portal_wipe")],
        width=1920,
        height=1080,
        fps=60.0,
        scratch=tmp_path / "w_cards",
    )
    imported = [Path(c["params"]["paths"][0]) for c in cmds if c["id"] == "file.import"]
    assert len(imported) == 2
    assert imported[0].name == "w00_l00_card.png"
    assert imported[1].name == "w01_l00_card.png"
    assert imported[0].is_file() and imported[1].is_file()

    card1_timings = [
        c["params"]
        for c in cmds
        if c["id"] == "layer.timing" and "w01_l00_card.png" in (c["params"].get("layers") or [])
    ]
    assert len(card1_timings) == 1
    assert card1_timings[0]["start"] == pytest.approx(2.35)
    assert card1_timings[0]["out"] == pytest.approx(4.5)


def test_continuous_world_keeps_layer_local_key_times_with_start_offset(tmp_path: Path) -> None:
    from media_studio import effectcraft_scene_world

    s0 = {
        "stage": {"background": "#071410"},
        "layers": [
            {
                "type": "text",
                "name": "A",
                "text": "ONE",
                "animate": {"pos": {"start": [0.4, 0.5, 0], "end": [0.5, 0.5, 0]}},
            }
        ],
    }
    s1 = {
        "stage": {"background": "#F4F7F4"},
        "layers": [
            {
                "type": "text",
                "name": "B",
                "text": "TWO",
                "animate": {"pos": {"start": [0.3, 0.5, 0], "end": [0.5, 0.5, 0]}},
            }
        ],
    }
    cmds = effectcraft_scene_world.build_continuous_world_commands(
        [(s0, 2.0, "portal_wipe"), (s1, 2.0, "portal_wipe")],
        width=1920,
        height=1080,
        fps=30.0,
        scratch=tmp_path,
    )
    b1_keys = [
        c
        for c in cmds
        if c["id"] == "prop.addKey" and str(c["params"].get("layer", "")).startswith("w01_")
    ]
    assert b1_keys and all(float(c["params"]["time"]) <= 2.0 for c in b1_keys)
    timings = [
        c
        for c in cmds
        if c["id"] == "layer.timing" and "w01_B" in (c["params"].get("layers") or [])
    ]
    assert timings and timings[0]["params"]["start"] == pytest.approx(2.0)


def test_scale_anim_for_dpr_handles_static_numeric_vector() -> None:
    from media_studio.effectcraft_scene_text import scale_anim_for_dpr

    assert scale_anim_for_dpr([74, 74, 100], 2.0) == [37.0, 37.0, 100.0]


def test_custom_scene_accepts_camera_pos_alias(tmp_path: Path) -> None:
    spec = {
        "stage": {"background": "#FFFFFF"},
        "camera": {
            "pos": {"start": [0.5, 0.5, -1350.0], "end": [0.5, 0.48, -1100.0]},
            "poi_norm": {"start": [0.5, 0.5, 0.0], "end": [0.55, 0.45, 0.0]},
        },
        "layers": [{"type": "text", "name": "headline", "text": "Hi"}],
    }
    cmds = effectcraft_scene.build_custom_scene_commands(
        spec, width=1920, height=1080, duration=2.0, fps=60.0, scratch=tmp_path / "s"
    )
    new_cam = next(c for c in cmds if c["id"] == "layer.newCamera")
    assert new_cam["params"]["position"] == [960.0, 540.0, -1350.0]
    assert new_cam["params"]["poi"] == [960.0, 540.0, 0.0]


def test_native_bezier_emission_speed_ramp() -> None:
    """Native Bezier emission for speed_ramp produces keys.select/interpolation/setEase."""

    cmds = animate_prop_commands(
        "hero_card",
        "transform/position",
        [
            {"t": 0.0, "v": [0.0, 0.0, -200]},
            {"t": 1.0, "v": [100.0, 100.0, -120], "ease": "speed_ramp"},
        ],
        duration=2.0,
        fps=60.0,
        width=1920,
        height=1080,
    )
    ids = [c["id"] for c in cmds]
    assert "keys.select" in ids
    assert "keys.interpolation" in ids
    assert "keys.setEase" in ids

    select = next(c for c in cmds if c["id"] == "keys.select")
    selected = select["params"]["keys"]
    assert len(selected) >= 2
    assert all(key["layer"] == "hero_card" for key in selected)
    assert all(key["path"] == "transform/position" for key in selected)
    assert [key["time"] for key in selected] == sorted(key["time"] for key in selected)

    interp = next(c for c in cmds if c["id"] == "keys.interpolation")
    # The engine accepts interpolation flags only; the selection is carried by
    # the preceding keys.select, whose schema is the ``keys`` array above.
    assert interp["params"] == {"interpolation": "bezier"}

    ease_cmds = [c for c in cmds if c["id"] == "keys.setEase"]
    assert len(ease_cmds) == 2  # symmetric in + out for speed_ramp
    by_side = {c["params"]["side"]: c["params"] for c in ease_cmds}
    assert set(by_side) == {"in", "out"}
    # Interior segment handles: out leaves t=0.0, in arrives at t=1.0.
    assert by_side["out"]["time"] == pytest.approx(0.0)
    assert by_side["in"]["time"] == pytest.approx(1.0)
    for params in by_side.values():
        assert params["speed"] == 25.0
        assert params["influence"] == 65
        assert params["layer"] == "hero_card"
        assert params["path"] == "transform/position"

    expo_out_cmds = animate_prop_commands(
        "hero_card",
        "transform/opacity",
        {"start": 0.0, "end": 100.0, "ease": "expo_out", "duration": 1.0},
        duration=2.0,
        fps=60.0,
        width=1920,
        height=1080,
    )
    expo_out_ease = [c["params"] for c in expo_out_cmds if c["id"] == "keys.setEase"]
    assert len(expo_out_ease) == 1
    assert expo_out_ease[0]["side"] == "in"
    assert expo_out_ease[0]["time"] == pytest.approx(1.0)

    expo_in_cmds = animate_prop_commands(
        "hero_card",
        "transform/opacity",
        {"start": 0.0, "end": 100.0, "ease": "expo_in", "duration": 1.0},
        duration=2.0,
        fps=60.0,
        width=1920,
        height=1080,
    )
    expo_in_ease = [c["params"] for c in expo_in_cmds if c["id"] == "keys.setEase"]
    assert len(expo_in_ease) == 1
    assert expo_in_ease[0]["side"] == "out"
    assert expo_in_ease[0]["time"] == pytest.approx(0.0)

    # speed_ramp S-curve invariants
    assert _ease_progress(0.5, "speed_ramp") == 0.5
    assert _ease_progress(0.45, "speed_ramp") <= 0.42
    assert _ease_progress(0.55, "speed_ramp") >= 0.58
    assert (_ease_progress(0.55, "speed_ramp") - _ease_progress(0.45, "speed_ramp")) >= 0.08
    # monotonic
    prev = _ease_progress(0.0, "speed_ramp")
    for step in range(1, 101):
        cur = _ease_progress(step / 100, "speed_ramp")
        assert cur >= prev - 1e-9
        prev = cur
