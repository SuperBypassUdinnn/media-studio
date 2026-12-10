"""Unit and live-smoke tests for FigCraft and VectorCraft Tier 1 adapters.

Purpose:
    Verifies ``figcraft`` UI card command generation, Light/Dark design variable
    synchronisation from ``project.yaml`` brand palettes, ``--no-system-fonts``
    rendering/exporting, ``vectorcraft`` ``--safe-mode`` vector asset
    authoring with Pathfinder portal presets and isolated colour layers, and
    ``effectcraft_scene`` dispatch for ``type: "figcraft"`` and
    ``type: "vectorcraft"``.

Data & Logic Flow:
    Spec dataclasses -> command builders -> mocked or live ``CraftAppAdapter``
    invocations -> verified CLI flags, SVG/PNG outputs, and EffectCraft scene
    command sequences.

Key Components:
    - ``test_build_ui_card_commands_maps_palette_to_light_dark_variables``
    - ``test_render_ui_card_uses_no_system_fonts_for_render_and_svg_export``
    - ``test_build_vector_commands_isolates_shapes_and_portal_presets``
    - ``test_effectcraft_scene_dispatches_figcraft_and_vectorcraft_layers``
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from unittest import mock

import pytest
from PIL import Image

from media_studio import effectcraft_scene
from media_studio.craft_adapter import CraftAppAdapter, CraftCommandResult
from media_studio.figcraft import (
    FigCraftCardSpec,
    FigCraftError,
    build_ui_card_commands,
    render_ui_card,
)
from media_studio.vectorcraft import (
    VectorArtSpec,
    VectorCraftError,
    build_vector_commands,
    render_vector_asset,
)


def _fake_cli(tmp_path: Path, name: str) -> Path:
    cli = tmp_path / name
    cli.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    cli.chmod(0o755)
    return cli


def test_build_ui_card_commands_maps_palette_to_light_dark_variables() -> None:
    palette = {
        "primary": "#0B1020",
        "secondary": "#1E293B",
        "accent": "#8B5CF6",
        "ink": "#F8FAFC",
        "surface_light": "#F4F7FC",
        "muted": "#94A3B8",
    }
    dark_spec = FigCraftCardSpec(
        title="Zero-Latency Sync",
        subtitle="Real-time Edge Replication",
        body="Deterministic rollout with instant state verification.",
        items=("99.99% Uptime", "Sub-10ms Global Edge"),
        theme="dark",
        palette=palette,
        font_family="Inter",
        width=640,
        height=400,
    )
    cmds = build_ui_card_commands(dark_spec)
    by_cmd = [(c["command"], c["params"]) for c in cmds]

    col = next(p for cid, p in by_cmd if cid == "variable.createCollection")
    assert col["modes"] == ["Light", "Dark"]

    vars_created = {p["name"]: p["values"] for cid, p in by_cmd if cid == "variable.create"}
    assert vars_created["surface"]["Dark"] == "#0B1020"
    assert vars_created["surface"]["Light"] == "#F4F7FC"
    assert vars_created["accent"]["Dark"] == "#8B5CF6"
    assert vars_created["ink"]["Dark"] == "#F8FAFC"

    card_node = next(p for cid, p in by_cmd if cid == "node.create" and p.get("type") == "frame")
    assert card_node["props"]["layout"] == "vertical"
    assert card_node["props"]["fill"] == {"$var": "surface"}
    assert len(card_node["children"]) >= 4

    mode_cmd = next(p for cid, p in by_cmd if cid == "variable.setMode")
    assert mode_cmd["mode"] == "Dark"

    light_cmds = build_ui_card_commands(
        FigCraftCardSpec(title="Light Card", theme="light", palette=palette)
    )
    light_mode = next(c["params"] for c in light_cmds if c["command"] == "variable.setMode")
    assert light_mode["mode"] == "Light"


def test_figcraft_opaque_card_creates_variables_before_background() -> None:
    spec = FigCraftCardSpec(title="Opaque Card", transparent=False)
    cmds = build_ui_card_commands(spec)
    ordered = [(c["command"], c["params"]) for c in cmds]
    collect_idx = next(
        i for i, (cid, _) in enumerate(ordered) if cid == "variable.createCollection"
    )
    bg_idx = next(i for i, (cid, _) in enumerate(ordered) if cid == "page.setBackground")
    set_mode_idx = next(i for i, (cid, _) in enumerate(ordered) if cid == "variable.setMode")
    assert collect_idx < bg_idx
    assert set_mode_idx < bg_idx
    assert any(cid == "variable.create" for cid, _ in ordered)


def test_build_ui_card_commands_validates_inputs() -> None:
    with pytest.raises(FigCraftError, match="theme"):
        build_ui_card_commands(FigCraftCardSpec(title="Bad", theme="sepia"))  # type: ignore[arg-type]
    with pytest.raises(FigCraftError, match="width"):
        build_ui_card_commands(FigCraftCardSpec(title="Bad", width=0))
    with pytest.raises(FigCraftError, match="format"):
        build_ui_card_commands(FigCraftCardSpec(title="Bad", format="gif"))  # type: ignore[arg-type]


def test_render_ui_card_uses_no_system_fonts_for_render_and_svg_export(tmp_path: Path) -> None:
    cli = _fake_cli(tmp_path, "figcraft-cli")
    adapter = CraftAppAdapter("figcraft", cli_path=cli)
    out_png = tmp_path / "out" / "card.png"
    save_proj = tmp_path / "out" / "card.figcraft"

    def _fake_run_commands(commands, *, output_path=None, no_system_fonts=False, **_kwargs):
        assert no_system_fonts is True
        assert output_path == save_proj
        Path(output_path).parent.mkdir(parents=True, exist_ok=True)
        Path(output_path).write_text("{}", encoding="utf-8")
        return CraftCommandResult(True, 0, [str(cli)], "{}\n", "", {"ok": True})

    def _fake_subproc(argv, **_kwargs):
        out_idx = argv.index("--out") + 1
        Path(argv[out_idx]).parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGBA", (1280, 800), (11, 16, 32, 255)).save(argv[out_idx])
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

    spec = FigCraftCardSpec(
        title="PulseFlow",
        subtitle="Deploy",
        scale=2.0,
        format="png",
        no_system_fonts=True,
    )
    with (
        mock.patch.object(adapter, "run_commands", side_effect=_fake_run_commands) as m_run,
        mock.patch("subprocess.run", side_effect=_fake_subproc) as m_sub,
    ):
        result = render_ui_card(spec, out_png, save_project=save_proj, adapter=adapter)

    assert result == out_png
    assert out_png.is_file()
    assert save_proj.is_file()
    m_run.assert_called_once()
    render_argv = m_sub.call_args.args[0]
    assert render_argv[0] == str(cli)
    assert "--no-system-fonts" in render_argv
    assert "render" in render_argv
    assert "--scale" in render_argv
    assert "2.0" in render_argv
    assert str(save_proj) in render_argv

    # Existing source_file + SVG export bypasses script run and invokes `export --format svg`.
    out_svg = tmp_path / "out" / "card.svg"
    svg_spec = FigCraftCardSpec(title="Ignored", format="svg", no_system_fonts=True)

    def _fake_svg_subproc(argv, **_kwargs):
        out_idx = argv.index("--out") + 1
        Path(argv[out_idx]).write_text('<svg viewBox="0 0 100 100"/>', encoding="utf-8")
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

    with (
        mock.patch.object(adapter, "run_commands") as m_run2,
        mock.patch("subprocess.run", side_effect=_fake_svg_subproc) as m_sub2,
    ):
        res_svg = render_ui_card(svg_spec, out_svg, source_file=save_proj, adapter=adapter)

    assert res_svg == out_svg
    m_run2.assert_not_called()
    exp_argv = m_sub2.call_args.args[0]
    assert "--no-system-fonts" in exp_argv
    assert "export" in exp_argv
    assert "--format" in exp_argv
    assert "svg" in exp_argv
    assert str(save_proj) in exp_argv


def test_build_vector_commands_isolates_shapes_and_portal_presets() -> None:
    spec = VectorArtSpec(
        width=500,
        height=500,
        portal_preset="sparkle",
        fill="#6366F1",
        shapes=(
            {
                "kind": "rectangle",
                "x": 40,
                "y": 40,
                "width": 120,
                "height": 80,
                "radius": 16,
                "fill": "#22D3EE",
                "layer": "Badges",
            },
            {
                "kind": "ellipse",
                "cx": 250,
                "cy": 250,
                "radius": 60,
                "fill": "none",
                "stroke": "#EC4899",
                "stroke_width": 4,
                "layer": "Rings",
            },
        ),
        paths=({"d": "M 10 10 L 90 10 L 50 80 Z", "fill": "#F59E0B", "layer": "Glyphs"},),
    )
    cmds = build_vector_commands(spec)
    ids = [c["id"] for c in cmds]
    assert ids[0] == "file.new"
    assert "object.pathfinder.unite" in ids
    assert "shape.star" in ids
    assert "shape.rectangle" in ids
    assert "shape.ellipse" in ids
    assert "path.create" in ids

    new_art_cmds = [c["params"] for c in cmds if c["id"] == "appearance.setNewArt"]
    assert any(p.get("fill") == {"color": "#22D3EE"} for p in new_art_cmds)
    assert any(
        p.get("stroke") == {"color": "#EC4899"} and p.get("weight") == 4.0 for p in new_art_cmds
    )

    layer_names = [c["params"]["name"] for c in cmds if c["id"] == "layer.new"]
    assert "Badges" in layer_names
    assert "Rings" in layer_names
    assert "Glyphs" in layer_names


def test_build_vector_commands_validates_bad_inputs() -> None:
    with pytest.raises(VectorCraftError, match="width"):
        build_vector_commands(VectorArtSpec(width=0, height=100))
    with pytest.raises(VectorCraftError, match="portal_preset"):
        build_vector_commands(VectorArtSpec(portal_preset="nonexistent-portal"))
    with pytest.raises(VectorCraftError, match="shape"):
        build_vector_commands(VectorArtSpec(shapes=({"kind": "tesseract"},)))


def test_render_vector_asset_enforces_safe_mode_and_supports_source_file(tmp_path: Path) -> None:
    cli = _fake_cli(tmp_path, "vectorcraft-cli")
    adapter = CraftAppAdapter("vectorcraft", cli_path=cli)
    out_svg = tmp_path / "out" / "art.svg"

    captured: dict[str, object] = {}

    def _fake_proc(argv, **_kwargs):
        captured["argv"] = argv
        exp_idx = argv.index("--export") + 1
        Path(argv[exp_idx]).parent.mkdir(parents=True, exist_ok=True)
        Path(argv[exp_idx]).write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 200">'
            '<rect x="10" y="10" width="80" height="80" fill="#6366f1"/></svg>',
            encoding="utf-8",
        )
        return subprocess.CompletedProcess(argv, 0, stdout='{"ok": true}\n', stderr="")

    spec = VectorArtSpec(
        width=200,
        height=200,
        shapes=({"kind": "rectangle", "x": 10, "y": 10, "width": 80, "height": 80},),
        safe_mode=True,
    )
    with mock.patch("subprocess.run", side_effect=_fake_proc):
        res = render_vector_asset(spec, out_svg, adapter=adapter)

    assert res == out_svg
    assert out_svg.is_file()
    argv = captured["argv"]
    assert isinstance(argv, list)
    assert argv[0] == str(cli)
    assert "--safe-mode" in argv
    assert "run" in argv
    assert "--commands" in argv
    assert "--export" in argv
    assert str(out_svg) in argv

    src_vc = tmp_path / "existing.vectorcraft"
    src_vc.write_text("{}", encoding="utf-8")
    out_svg2 = tmp_path / "out" / "from_src.svg"
    with mock.patch("subprocess.run", side_effect=_fake_proc):
        res2 = render_vector_asset(VectorArtSpec(), out_svg2, source_file=src_vc, adapter=adapter)

    assert res2 == out_svg2
    argv2 = captured["argv"]
    assert isinstance(argv2, list)
    assert "--safe-mode" in argv2
    assert "--in" in argv2
    assert str(src_vc) in argv2


def test_effectcraft_scene_dispatches_figcraft_and_vectorcraft_layers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert "figcraft" in effectcraft_scene.SUPPORTED_LAYER_TYPES
    assert "vectorcraft" in effectcraft_scene.SUPPORTED_LAYER_TYPES

    rendered_png = tmp_path / "fig_card.png"
    Image.new("RGBA", (800, 500), (15, 23, 42, 255)).save(rendered_png)

    multi_svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 300 300">'
        '<rect x="10" y="10" width="100" height="100" fill="#6366F1"/>'
        '<circle cx="200" cy="200" r="50" fill="none" stroke="#EC4899" stroke-width="4"/>'
        "</svg>"
    )

    monkeypatch.setattr(
        "media_studio.figcraft.materialize_scene_layer",
        lambda *_args, **_kwargs: rendered_png,
    )
    monkeypatch.setattr(
        "media_studio.vectorcraft.materialize_scene_svg",
        lambda *_args, **_kwargs: multi_svg,
    )

    scene_spec = {
        "stage": {"background": "#070913"},
        "layers": [
            {
                "type": "figcraft",
                "name": "hero_fig_card",
                "title": "Realtime Sync",
                "theme": "dark",
                "dpr": 2.0,
            },
            {
                "type": "vectorcraft",
                "name": "portal_vec",
                "portal_preset": "sparkle",
                "extrusion": True,
                "preserve_shape_colors": True,
                "front_color": "#FFFFFF",
                "bevel_color": "#A78BFA",
                "side_color": "#6D28D9",
                "trim": True,
            },
        ],
    }

    cmds = effectcraft_scene.build_custom_scene_commands(
        scene_spec, width=1920, height=1080, duration=3.0, fps=60.0, scratch=tmp_path / "s"
    )
    imported = [c["params"]["paths"][0] for c in cmds if c["id"] == "file.import"]
    assert len(imported) == 1
    assert imported[0].endswith("fig_card.png")
    fig_layer_name = Path(imported[0]).name
    assert any(
        c["id"] == "prop.set"
        and c["params"].get("layer") == fig_layer_name
        and c["params"].get("path") == "transform/scale"
        and c["params"].get("value") == [50.0, 50.0, 100.0]
        for c in cmds
    )

    pasted = [c["params"] for c in cmds if c["id"] == "edit.pasteSvg"]
    assert len(pasted) == 1
    assert pasted[0]["name"] == "portal_vec"
    assert "#6366F1" in pasted[0]["svg"]
    assert "#EC4899" in pasted[0]["svg"]

    shape_items = [
        c["params"]["kind"]
        for c in cmds
        if c["id"] == "layer.addShapeItem" and c["params"].get("layer") == "portal_vec"
    ]
    assert "trim" in shape_items
    assert "bevelColor" in shape_items
    assert "sideColor" in shape_items
    assert "frontColor" not in shape_items


def test_materialize_helpers_and_sandbox_validation(tmp_path: Path) -> None:
    from media_studio.figcraft import materialize_scene_layer
    from media_studio.vectorcraft import materialize_scene_svg

    fig_cli = _fake_cli(tmp_path, "figcraft-cli")
    fig_adapter = CraftAppAdapter("figcraft", cli_path=fig_cli)

    def _fake_fig_subproc(argv, **_kwargs):
        out_idx = argv.index("--out") + 1
        Path(argv[out_idx]).parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGBA", (640, 400), (15, 23, 42, 255)).save(argv[out_idx])
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

    with (
        mock.patch.object(
            fig_adapter,
            "run_commands",
            return_value=CraftCommandResult(True, 0, [str(fig_cli)], "{}\n", "", None),
        ),
        mock.patch("subprocess.run", side_effect=_fake_fig_subproc),
    ):
        png = materialize_scene_layer(
            {
                "type": "figcraft",
                "title": "Latency",
                "card_width": 520,
                "card_height": 320,
                "scale": [80, 80, 100],
            },
            tmp_path / "scratch",
            width=1920,
            height=1080,
            index=2,
            adapter=fig_adapter,
        )
    assert png.is_file() and png.name.startswith("figcraft_02_")

    vc_cli = _fake_cli(tmp_path, "vectorcraft-cli")
    vc_adapter = CraftAppAdapter("vectorcraft", cli_path=vc_cli)

    def _fake_vc_run(cmds, *, output_path=None, **_kwargs):
        assert output_path is not None
        Path(output_path).write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 200">'
            '<circle cx="100" cy="100" r="80" fill="#8B5CF6"/></svg>',
            encoding="utf-8",
        )
        return CraftCommandResult(True, 0, [str(vc_cli)], "{}\n", "", None)

    with mock.patch.object(vc_adapter, "run_commands", side_effect=_fake_vc_run):
        svg_text = materialize_scene_svg(
            {"type": "vectorcraft", "portal_preset": "ring", "width": 200, "height": 200},
            tmp_path / "scratch",
            width=1920,
            height=1080,
            index=3,
            adapter=vc_adapter,
        )
    assert "<svg" in svg_text and "#8B5CF6" in svg_text

    # Sandbox root validation & missing source file errors.
    allowed_dir = tmp_path / "allowed"
    allowed_dir.mkdir()
    with pytest.raises(VectorCraftError, match="automation roots"):
        render_vector_asset(
            VectorArtSpec(),
            tmp_path / "outside.svg",
            write_roots=(allowed_dir,),
            adapter=vc_adapter,
        )
    with pytest.raises(VectorCraftError, match="not found"):
        render_vector_asset(
            VectorArtSpec(),
            allowed_dir / "out.svg",
            source_file=tmp_path / "missing.vectorcraft",
            adapter=vc_adapter,
        )
    with pytest.raises(FigCraftError, match="not found"):
        render_ui_card(
            FigCraftCardSpec(title="Missing"),
            allowed_dir / "out.png",
            source_file=tmp_path / "missing.figcraft",
            adapter=fig_adapter,
        )


@pytest.mark.skipif(
    not CraftAppAdapter("figcraft").is_available(),
    reason="figcraft-cli not installed",
)
def test_live_figcraft_cli_smoke_render_and_export(tmp_path: Path) -> None:
    adapter = CraftAppAdapter("figcraft")
    assert "figcraft-cli" in adapter.version()

    spec = FigCraftCardSpec(
        title="PulseFlow Cloud",
        subtitle="v2.4 Telemetry",
        body="Zero-drop observability across distributed workers.",
        items=("1.2M events/s", "99.98% SLA"),
        theme="dark",
        palette={"primary": "#0B1020", "accent": "#8B5CF6", "ink": "#F8FAFC"},
        width=480,
        height=300,
        scale=2.0,
        format="png",
        no_system_fonts=True,
    )
    out_png = tmp_path / "live_card.png"
    proj = tmp_path / "live_card.figcraft"
    res_png = render_ui_card(spec, out_png, save_project=proj, adapter=adapter)
    assert res_png.is_file() and res_png.stat().st_size > 1000
    assert proj.is_file()
    with Image.open(res_png).convert("RGBA") as im:
        assert im.size == (960, 600)
        assert im.getextrema()[3][0] == 0  # transparent corners preserved

    out_svg = tmp_path / "live_card.svg"
    res_svg = render_ui_card(
        FigCraftCardSpec(title="SVG Export", format="svg", no_system_fonts=True),
        out_svg,
        source_file=proj,
        adapter=adapter,
    )
    assert res_svg.is_file() and "<svg" in res_svg.read_text(encoding="utf-8")


@pytest.mark.skipif(
    not CraftAppAdapter("vectorcraft").is_available(),
    reason="vectorcraft-cli not installed",
)
def test_live_vectorcraft_cli_smoke_multi_shape_and_portal(tmp_path: Path) -> None:
    adapter = CraftAppAdapter("vectorcraft")
    assert "vectorcraft-cli" in adapter.version()

    spec = VectorArtSpec(
        width=400,
        height=400,
        portal_preset="sparkle",
        fill="#6366F1",
        shapes=(
            {
                "kind": "rectangle",
                "x": 20,
                "y": 20,
                "width": 80,
                "height": 80,
                "radius": 12,
                "fill": "#22D3EE",
                "layer": "AccentSquare",
            },
            {
                "kind": "ellipse",
                "x": 280,
                "y": 280,
                "width": 90,
                "height": 90,
                "fill": "none",
                "stroke": "#EC4899",
                "stroke_width": 5,
                "layer": "StrokeRing",
            },
        ),
        safe_mode=True,
    )
    out_svg = tmp_path / "live_vector.svg"
    res_svg = render_vector_asset(spec, out_svg, adapter=adapter)
    assert res_svg.is_file()
    svg_text = res_svg.read_text(encoding="utf-8")
    assert "<svg" in svg_text
    assert "#22d3ee" in svg_text.lower()
    assert "#ec4899" in svg_text.lower()
    assert "#6366f1" in svg_text.lower()


def test_cli_design_supports_vectorcraft_and_figcraft_backends(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ms design render/svg build expose vectorcraft and figcraft per Spec §4.5."""
    import json

    from media_studio.cli.__main__ import main as cli_main

    proj = tmp_path / "design-craft"
    proj.mkdir()
    (proj / "project.yaml").write_text(
        "slug: design-craft\ntitle: Design Craft\nstatus: draft\ndeliverables: []\n"
        "brand:\n  palette:\n    primary: '#0B1020'\n    accent: '#38BDF8'\n"
        "  fonts:\n    heading: Inter\nassets: {}\n",
        encoding="utf-8",
    )

    seen_calls: list[str] = []
    monkeypatch.setattr(
        "media_studio.vectorcraft.render_vector_asset",
        lambda spec, out, **_k: (
            seen_calls.append(f"render_vector:{spec.portal_preset}:{spec.fill}")
            or Path(out).parent.mkdir(parents=True, exist_ok=True)
            or Path(out).write_text("<svg/>", encoding="utf-8")
            or Path(out)
        ),
    )
    monkeypatch.setattr(
        "media_studio.figcraft.render_ui_card",
        lambda spec, out, **_k: (
            seen_calls.append(f"render_card:{spec.title}:{spec.font_family}")
            or Path(out).parent.mkdir(parents=True, exist_ok=True)
            or Path(out).write_bytes(b"png")
            or Path(out)
        ),
    )
    monkeypatch.setattr(
        "media_studio.vectorcraft.materialize_scene_svg",
        lambda spec, *_a, **_k: (
            seen_calls.append(f"materialize:{spec.get('portal_preset')}")
            or '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 200"/>'
        ),
    )

    assert cli_main(["design", "render", str(proj), "--backend", "vectorcraft"]) == 0
    assert cli_main(["design", "render", str(proj), "--backend", "figcraft"]) == 0

    spec_file = tmp_path / "portal.json"
    spec_file.write_text(
        json.dumps({"type": "vectorcraft", "portal_preset": "sparkle", "width": 200}),
        encoding="utf-8",
    )
    out_svg = tmp_path / "out_portal.svg"
    assert (
        cli_main(["design", "svg", "build", "--spec", str(spec_file), "--out", str(out_svg)]) == 0
    )
    assert out_svg.is_file() and "<svg" in out_svg.read_text(encoding="utf-8")
    assert seen_calls == [
        "render_vector:sparkle:#38BDF8",
        "render_card:Design Craft:Inter",
        "materialize:sparkle",
    ]
