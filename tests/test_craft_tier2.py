"""Unit and live-smoke tests for Tier 2 & Tier 3 Storytold Craft Suite adapters."""

from __future__ import annotations

import subprocess
from pathlib import Path
from unittest import mock

import numpy as np
import pytest
from PIL import Image

from media_studio.craft_adapter import CraftAppAdapter, CraftCommandResult, CraftUnavailableError


def _fake_cli(tmp_path: Path, name: str) -> Path:
    cli = tmp_path / name
    cli.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    cli.chmod(0o755)
    return cli


def _ok_result(cli: Path, parsed: object = None) -> CraftCommandResult:
    return CraftCommandResult(True, 0, [str(cli)], "{}\n", "", parsed)


def test_photocraft_composite_thumbnail_and_unavailable(tmp_path: Path) -> None:
    from media_studio.photocraft import PhotoCraftSpec, composite_thumbnail

    missing = CraftAppAdapter("photocraft", cli_path=tmp_path / "missing-pc")
    with pytest.raises(CraftUnavailableError):
        composite_thumbnail(PhotoCraftSpec(title="Hero"), tmp_path / "t.png", adapter=missing)

    cli = _fake_cli(tmp_path, "photocraft-cli")
    adapter = CraftAppAdapter("photocraft", cli_path=cli)
    out = tmp_path / "thumb.png"
    spec = PhotoCraftSpec(title="Launch", width=1280, height=720, quality=92)
    with mock.patch.object(adapter, "run_commands", return_value=_ok_result(cli)) as m_run:
        res = composite_thumbnail(spec, out, adapter=adapter)
    assert res == out
    cmds, kwargs = m_run.call_args.args[0], m_run.call_args.kwargs
    assert cmds[0]["id"] == "file.new"
    assert kwargs["output_path"] == out


def test_designcraft_editorial_layout_and_pdfx4(tmp_path: Path) -> None:
    from media_studio.designcraft import DesignCraftSpec, export_editorial_layout

    cli = _fake_cli(tmp_path, "designcraft-cli")
    adapter = CraftAppAdapter("designcraft", cli_path=cli)
    out_pdf = tmp_path / "lookbook.pdf"
    spec = DesignCraftSpec(title="Q4 Lookbook", columns=3, pages=2, pdf_x4=True)
    with mock.patch.object(adapter, "run_commands", return_value=_ok_result(cli)) as m_run:
        res = export_editorial_layout(spec, out_pdf, adapter=adapter)
    assert res == out_pdf
    cmds = m_run.call_args.args[0]
    assert cmds[0]["id"] == "file.new"
    assert cmds[0]["params"]["columns"] == 3


def test_materialcraft_and_texturecraft_pbr_and_baking(tmp_path: Path) -> None:
    from media_studio.materialcraft import MaterialCraftSpec, synthesize_pbr_material
    from media_studio.texturecraft import TextureCraftSpec, bake_mesh_textures

    mc_cli = _fake_cli(tmp_path, "materialcraft-cli")
    mc_adapter = CraftAppAdapter("materialcraft", cli_path=mc_cli)
    mc_out = tmp_path / "maps"
    with mock.patch(
        "subprocess.run", return_value=subprocess.CompletedProcess([str(mc_cli)], 0, "", "")
    ) as m_mc:
        res_mc = synthesize_pbr_material(
            MaterialCraftSpec(template="pbr", size=1024, depth=16),
            mc_out,
            adapter=mc_adapter,
        )
    assert res_mc == mc_out
    assert any("export" in c.args[0] for c in m_mc.call_args_list)

    tc_cli = _fake_cli(tmp_path, "texturecraft-cli")
    tc_adapter = CraftAppAdapter("texturecraft", cli_path=tc_cli)
    mesh = tmp_path / "hero.glb"
    mesh.write_bytes(b"glTF")
    tc_out = tmp_path / "baked.glb"
    with mock.patch.object(tc_adapter, "run_commands", return_value=_ok_result(tc_cli)) as m_tc:
        res_tc = bake_mesh_textures(
            TextureCraftSpec(source_mesh=mesh, export_format="glb", size=1024),
            tc_out,
            adapter=tc_adapter,
        )
    assert res_tc == tc_out
    assert m_tc.call_args.args[0][0]["id"] == "file.exportMesh"


def test_anicraft_requires_experimental_and_exports_apng_webp(tmp_path: Path) -> None:
    from media_studio.anicraft import AniCraftError, AniCraftSpec, render_vector_tween

    svg = tmp_path / "shape.svg"
    svg.write_text(
        '<svg viewBox="0 0 100 100"><circle cx="50" cy="50" r="40"/></svg>', encoding="utf-8"
    )

    with pytest.raises(AniCraftError, match="experimental=True"):
        render_vector_tween(AniCraftSpec(svg_path=svg, experimental=False), tmp_path / "out.png")

    cli = _fake_cli(tmp_path, "anicraft-cli")
    adapter = CraftAppAdapter("anicraft", cli_path=cli)
    out_apng = tmp_path / "morph.png"
    with (
        mock.patch.object(adapter, "run_commands", return_value=_ok_result(cli)),
        mock.patch(
            "subprocess.run", return_value=subprocess.CompletedProcess([str(cli)], 0, "", "")
        ) as m_sub,
    ):
        res = render_vector_tween(
            AniCraftSpec(svg_path=svg, format="apng", experimental=True),
            out_apng,
            adapter=adapter,
        )
    assert res == out_apng
    assert any("apng" in c.args[0] for c in m_sub.call_args_list)


def test_lightcraft_develop_and_render(tmp_path: Path) -> None:
    from media_studio.lightcraft import LightCraftSpec, grade_still

    cli = _fake_cli(tmp_path, "lightcraft-cli")
    adapter = CraftAppAdapter("lightcraft", cli_path=cli)
    src = tmp_path / "raw.dng"
    src.write_bytes(b"RAW")
    out = tmp_path / "graded.png"
    spec = LightCraftSpec(preset="filmic-warm", exposure=0.45, contrast=0.15)
    with mock.patch(
        "subprocess.run", return_value=subprocess.CompletedProcess([str(cli)], 0, "", "")
    ) as m_sub:
        res = grade_still(src, out, spec=spec, adapter=adapter)
    assert res == out
    argv = m_sub.call_args.args[0]
    assert "render" in argv
    assert "--preset" in argv and "filmic-warm" in argv
    assert "light.exposure=0.45" in argv


@pytest.mark.parametrize(
    "app",
    ["photocraft", "designcraft", "materialcraft", "texturecraft", "anicraft", "lightcraft"],
)
def test_live_tier2_tier3_craft_binaries_version_and_commands(app: str) -> None:
    adapter = CraftAppAdapter(app)
    if not adapter.is_available():
        pytest.skip(f"{app}-cli not installed")
    ver = adapter.version()
    cmds = adapter.list_commands()
    assert ver
    assert len(cmds) >= 10


def test_anicraft_scene_dispatch_and_cli_backend_hooks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from media_studio import effectcraft_scene
    from media_studio.cli.__main__ import main as cli_main

    assert "anicraft" in effectcraft_scene.SUPPORTED_LAYER_TYPES
    apng = tmp_path / "tween.png"
    apng.write_bytes(b"\x89PNG\r\n\x1a\n")
    monkeypatch.setattr("media_studio.anicraft.materialize_scene_layer", lambda *_a, **_k: apng)
    cmds = effectcraft_scene.build_custom_scene_commands(
        {
            "stage": {"background": "#0B1020"},
            "layers": [{"type": "anicraft", "experimental": True, "path": "icon.svg"}],
        },
        width=1920,
        height=1080,
        duration=2.0,
        fps=30.0,
        scratch=tmp_path / "sc",
    )
    assert any(c["id"] == "file.import" for c in cmds)

    proj = tmp_path / "demo-proj"
    proj.mkdir()
    (proj / "project.yaml").write_text(
        "slug: demo-proj\ntitle: Demo\nstatus: draft\ndeliverables: []\nbrand:\n  palette:\n"
        "    primary: '#0B1020'\nassets: {}\n",
        encoding="utf-8",
    )
    mesh = tmp_path / "m.glb"
    mesh.write_bytes(b"glTF")

    called: list[str] = []

    def _fake_composite_thumbnail(spec, out, **_k):
        called.append("photocraft")

        out = Path(out)
        out.parent.mkdir(parents=True, exist_ok=True)
        arr = np.zeros((int(spec.height), int(spec.width), 3), dtype=np.uint8)
        arr[:, :, 0] = np.linspace(0, 255, int(spec.width), dtype=np.uint8)
        Image.fromarray(arr).save(out)
        return out

    def _fake_export_editorial_layout(spec, out, **_k):
        called.append("designcraft")
        out = Path(out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"%PDF-1.4\n1 0 obj<< /Font << >> >>\n%%EOF\n")
        return out

    monkeypatch.setattr("media_studio.photocraft.composite_thumbnail", _fake_composite_thumbnail)
    monkeypatch.setattr(
        "media_studio.designcraft.export_editorial_layout", _fake_export_editorial_layout
    )
    monkeypatch.setattr(
        "media_studio.materialcraft.synthesize_pbr_material",
        lambda _spec, out, **_k: called.append("materialcraft") or Path(out),
    )
    monkeypatch.setattr(
        "media_studio.texturecraft.bake_mesh_textures",
        lambda _spec, out, **_k: called.append("texturecraft") or Path(out),
    )

    assert cli_main(["design", "render", str(proj), "--backend", "photocraft"]) == 0
    assert cli_main(["design", "render", str(proj), "--backend", "designcraft"]) == 0
    assert (
        cli_main(
            [
                "3d",
                "material",
                str(mesh),
                "--project",
                str(proj),
                "--material",
                "gold",
                "--backend",
                "materialcraft",
            ]
        )
        == 0
    )
    assert (
        cli_main(
            [
                "3d",
                "material",
                str(mesh),
                "--project",
                str(proj),
                "--material",
                "gold",
                "--backend",
                "texturecraft",
            ]
        )
        == 0
    )
    assert called == ["photocraft", "designcraft", "materialcraft", "texturecraft"]
