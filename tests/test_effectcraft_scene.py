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
