"""Unit and live-smoke tests for the dialect-aware Storytold Craft adapter."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from unittest import mock

import pytest

from media_studio.craft_adapter import (
    CRAFT_DIALECTS,
    CraftAppAdapter,
    CraftCliDialect,
    CraftCommandResult,
    CraftError,
    CraftUnavailableError,
    probe_installed_craft_suite,
)

ALL_EXPECTED_APPS = (
    "soundcraft",
    "figcraft",
    "vectorcraft",
    "photocraft",
    "designcraft",
    "materialcraft",
    "texturecraft",
    "anicraft",
    "lightcraft",
    "effectcraft",
    "filmcraft",
)


def _make_executable(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch()
    path.chmod(0o755)
    return path


def test_craft_dialects_registry_complete():
    for app in ALL_EXPECTED_APPS:
        assert app in CRAFT_DIALECTS
        assert isinstance(CRAFT_DIALECTS[app], CraftCliDialect)

    assert CRAFT_DIALECTS["soundcraft"].project_suffix == ".scraft"
    assert CRAFT_DIALECTS["figcraft"].project_suffix == ".figcraft"
    assert CRAFT_DIALECTS["vectorcraft"].project_suffix == ".vcraft"
    assert CRAFT_DIALECTS["photocraft"].project_suffix == ".pcraft"
    assert CRAFT_DIALECTS["designcraft"].project_suffix == ".designcraft"
    assert CRAFT_DIALECTS["materialcraft"].project_suffix == ".sbs"
    assert CRAFT_DIALECTS["texturecraft"].project_suffix == ".tcraft"
    assert CRAFT_DIALECTS["anicraft"].project_suffix == ".anicraft"
    assert CRAFT_DIALECTS["effectcraft"].project_suffix == ".ecproj"
    assert CRAFT_DIALECTS["filmcraft"].project_suffix == ".fcproj"


def test_unknown_dialect_raises():
    with pytest.raises(CraftError, match="Unknown Craft dialect"):
        CraftAppAdapter("wordcraft")


def test_resolve_binary_explicit_and_env_and_opt_fallback(tmp_path, monkeypatch):
    explicit = _make_executable(tmp_path / "custom-soundcraft")
    adapter = CraftAppAdapter("soundcraft", cli_path=explicit)
    assert adapter.resolve_binary() == explicit
    assert adapter.is_available() is True

    monkeypatch.setattr(shutil, "which", lambda _name: None)
    env_bin = _make_executable(tmp_path / "env-figcraft")
    monkeypatch.setenv("MS_FIGCRAFT_BIN", str(env_bin))
    fig_adapter = CraftAppAdapter("figcraft", opt_root=tmp_path / "opt")
    assert fig_adapter.resolve_binary() == env_bin

    monkeypatch.delenv("MS_FIGCRAFT_BIN", raising=False)
    opt_root = tmp_path / "opt"
    opt_bin = _make_executable(opt_root / "figcraft-0.19.0" / "bin" / "figcraft-cli")
    assert fig_adapter.resolve_binary() == opt_bin


def test_resolve_binary_missing_raises_unavailable(tmp_path, monkeypatch):
    monkeypatch.delenv("MS_SOUNDCRAFT_BIN", raising=False)
    monkeypatch.setattr(shutil, "which", lambda _name: None)
    adapter = CraftAppAdapter("soundcraft", opt_root=tmp_path / "empty-opt")
    assert adapter.is_available() is False
    with pytest.raises(CraftUnavailableError, match="soundcraft-cli"):
        adapter.resolve_binary()


def test_version_probing_and_failure(tmp_path):
    cli = _make_executable(tmp_path / "soundcraft-cli")
    adapter = CraftAppAdapter("soundcraft", cli_path=cli)

    with mock.patch("subprocess.run") as mock_run:
        mock_run.return_value = mock.Mock(
            returncode=0,
            stdout="\nsoundcraft-cli 0.21.0 (linux x86_64)\nextra\n",
            stderr="",
        )
        assert adapter.version() == "soundcraft-cli 0.21.0 (linux x86_64)"
        mock_run.assert_called_once()
        assert mock_run.call_args.args[0] == [str(cli), "--version"]

    with mock.patch("subprocess.run") as mock_run:
        mock_run.return_value = mock.Mock(returncode=2, stdout="", stderr="broken binary")
        with pytest.raises(CraftError, match="broken binary"):
            adapter.version()


def test_list_commands_caching_and_plain_line_parsing(tmp_path):
    cli = _make_executable(tmp_path / "vectorcraft-cli")
    adapter = CraftAppAdapter("vectorcraft", cli_path=cli)
    payload = [{"id": "doc.new", "label": "New"}, {"id": "path.union", "label": "Union"}]

    with mock.patch("subprocess.run") as mock_run:
        mock_run.return_value = mock.Mock(returncode=0, stdout=json.dumps(payload), stderr="")
        first = adapter.list_commands()
        second = adapter.list_commands()
        assert first == payload
        assert second == payload
        assert mock_run.call_count == 1

        refreshed = adapter.list_commands(refresh=True)
        assert refreshed == payload
        assert mock_run.call_count == 2

    tex_cli = _make_executable(tmp_path / "texturecraft-cli")
    tex_adapter = CraftAppAdapter("texturecraft", cli_path=tex_cli)
    plain_output = (
        "edit.undo   Undo   {steps?: 1} -> {undone}\nlayer.add   Add Layer   {kind} -> {id}\n"
    )
    with mock.patch("subprocess.run") as mock_run:
        mock_run.return_value = mock.Mock(returncode=0, stdout=plain_output, stderr="")
        parsed = tex_adapter.list_commands()
        assert [row["id"] for row in parsed] == ["edit.undo", "layer.add"]
        assert "Undo" in parsed[0]["label"]


def test_build_script_payload_dialects():
    cmds = [
        {"id": "track.add", "params": {"name": "BGM"}},
        {"command": "clip.mute", "params": {"muted": True}},
    ]

    sc_payload = CraftAppAdapter("soundcraft").build_script_payload(cmds)
    assert sc_payload.splitlines() == [
        'track.add {"name": "BGM"}',
        'clip.mute {"muted": true}',
    ]

    ani_payload = json.loads(CraftAppAdapter("anicraft").build_script_payload(cmds))
    assert ani_payload == [
        {"cmd": "track.add", "params": {"name": "BGM"}},
        {"cmd": "clip.mute", "params": {"muted": True}},
    ]

    lc_lines = [
        json.loads(line)
        for line in CraftAppAdapter("lightcraft").build_script_payload(cmds).splitlines()
    ]
    assert lc_lines == [
        {"command": "track.add", "params": {"name": "BGM"}},
        {"command": "clip.mute", "params": {"muted": True}},
    ]

    fig_payload = json.loads(CraftAppAdapter("figcraft").build_script_payload(cmds))
    assert fig_payload == [
        {"command": "track.add", "params": {"name": "BGM"}},
        {"command": "clip.mute", "params": {"muted": True}},
    ]

    fc_lines = [
        json.loads(line)
        for line in CraftAppAdapter("filmcraft").build_script_payload(cmds).splitlines()
    ]
    assert fc_lines == [
        {"id": "track.add", "params": {"name": "BGM"}},
        {"id": "clip.mute", "params": {"muted": True}},
    ]

    vc_payload = json.loads(CraftAppAdapter("vectorcraft").build_script_payload(cmds))
    assert vc_payload == [
        {"id": "track.add", "params": {"name": "BGM"}},
        {"id": "clip.mute", "params": {"muted": True}},
    ]


def test_build_mcp_argv_flags(tmp_path):
    r_root = tmp_path / "read"
    w_root = tmp_path / "write"

    vc_argv = CraftAppAdapter("vectorcraft").build_mcp_argv(
        read_roots=[r_root],
        write_roots=[w_root],
        safe_mode=True,
    )
    assert "--safe-mode" in vc_argv
    assert vc_argv.index("--safe-mode") < vc_argv.index("mcp")
    assert "--automation-read-root" in vc_argv
    assert "--automation-write-root" in vc_argv
    assert str(r_root) in vc_argv
    assert str(w_root) in vc_argv

    mat_argv = CraftAppAdapter("materialcraft").build_mcp_argv(
        read_roots=[r_root],
        write_roots=[w_root],
    )
    assert "--read-root" in mat_argv
    assert "--write-root" in mat_argv

    tex_argv = CraftAppAdapter("texturecraft").build_mcp_argv(
        read_roots=[r_root],
        write_roots=[w_root],
    )
    assert "--read-root" in tex_argv
    assert "--write-root" in tex_argv

    fig_argv = CraftAppAdapter("figcraft").build_mcp_argv(connect="7979")
    assert fig_argv[1:] == ["mcp", "--attach", "7979"]

    fc_argv = CraftAppAdapter("filmcraft").build_mcp_argv(connect="127.0.0.1:7777")
    assert fc_argv[1:] == ["--bridge", "127.0.0.1:7777", "mcp"]


def test_build_run_argv_all_dialects(tmp_path):
    inp = tmp_path / "in.dat"
    out = tmp_path / "out.dat"
    script = tmp_path / "steps.json"
    cmds = [{"id": "op.run", "params": {"gain": 0.5}}]

    sc_argv = CraftAppAdapter("soundcraft").build_run_argv(
        cmds, input_path=tmp_path / "s.scraft", output_path=tmp_path / "mix.wav", script_path=script
    )
    assert sc_argv[1:3] == ["script", str(script)]
    assert "--in" in sc_argv
    assert "--bounce" in sc_argv

    fig_argv = CraftAppAdapter("figcraft").build_run_argv(
        cmds, input_path=inp, output_path=out, script_path=script, no_system_fonts=True
    )
    assert "--no-system-fonts" in fig_argv
    assert "run" in fig_argv
    assert str(script) in fig_argv

    vc_argv = CraftAppAdapter("vectorcraft").build_run_argv(
        cmds, input_path=inp, output_path=out, safe_mode=True
    )
    assert vc_argv[1:3] == ["--safe-mode", "run"]
    assert vc_argv[-2:] == ["--export", str(out)]
    assert "--cmd" in vc_argv
    assert "--params" in vc_argv

    pc_argv = CraftAppAdapter("photocraft").build_run_argv(cmds, output_path=out)
    assert pc_argv[1:4] == ["run", "--new", "{}"]
    assert "--cmd" in pc_argv
    assert "--out" in pc_argv

    dc_argv = CraftAppAdapter("designcraft").build_run_argv(
        cmds, input_path=inp, output_path=out, extra_args=["--scale", "2.0"]
    )
    assert dc_argv[1:4] == ["run", "--in", str(inp)]
    assert "--cmd" in dc_argv
    assert 'op.run={"gain": 0.5}' in dc_argv
    # DesignCraft export options apply to the exports that follow them.
    assert dc_argv.index("--scale") < dc_argv.index("--export")
    assert dc_argv[-1] == str(out)

    mc_argv = CraftAppAdapter("materialcraft").build_run_argv(cmds, input_path=inp, output_path=out)
    assert mc_argv[1:4] == ["run", str(inp), "op.run"]
    assert mc_argv[-2:] == ["-o", str(out)]

    tc_argv = CraftAppAdapter("texturecraft").build_run_argv(cmds, output_path=out)
    assert tc_argv[1:4] == ["run", "builtin:material_ball", "op.run"]

    ani_argv = CraftAppAdapter("anicraft").build_run_argv(cmds, script_path=script, output_path=out)
    assert ani_argv[1:] == ["run", "--sample", str(script), "--save", str(out)]

    lc_argv = CraftAppAdapter("lightcraft").build_run_argv(
        [{"id": "develop.set", "params": {"control": "exposure", "value": 0.7}}],
        input_path=inp,
    )
    assert lc_argv[1:4] == ["run", "--import", str(inp)]
    assert "develop.set" in lc_argv
    assert "control=exposure" in lc_argv
    assert "value=0.7" in lc_argv

    ec_argv = CraftAppAdapter("effectcraft").build_run_argv(cmds, script_path=script)
    assert "--empty" in ec_argv
    assert ec_argv[-3:] == ["run", "--commands", str(script)]

    fc_argv = CraftAppAdapter("filmcraft").build_run_argv(cmds, script_path=script)
    assert "--demo" in fc_argv
    assert fc_argv[-2:] == ["run", str(script)]


def test_run_commands_success_jsonl_and_error_mapping(tmp_path):
    cli = _make_executable(tmp_path / "soundcraft-cli")
    adapter = CraftAppAdapter("soundcraft", cli_path=cli)

    with mock.patch("subprocess.run") as mock_run:
        mock_run.return_value = mock.Mock(
            returncode=0,
            stdout='{"ok": true, "track": 1}\n{"ok": true}\n',
            stderr="",
        )
        res = adapter.run_commands([{"id": "track.add", "params": {}}])
        assert isinstance(res, CraftCommandResult)
        assert res.ok is True
        assert res.returncode == 0
        assert res.parsed == [{"ok": True, "track": 1}, {"ok": True}]

    with mock.patch("subprocess.run") as mock_run:
        mock_run.return_value = mock.Mock(
            returncode=1,
            stdout="",
            stderr="line1\nerror: unknown command bad.cmd\n",
        )
        with pytest.raises(CraftError, match=r"unknown command bad\.cmd"):
            adapter.run_commands([{"id": "bad.cmd", "params": {}}])

    with (
        mock.patch("subprocess.run", side_effect=subprocess.TimeoutExpired(["x"], 5)),
        pytest.raises(CraftError, match="timed out"),
    ):
        adapter.run_commands([{"id": "slow.cmd", "params": {}}], timeout=5)


def test_run_commands_material_batch_and_script_paths(tmp_path):
    mat_cli = _make_executable(tmp_path / "materialcraft-cli")
    mat_adapter = CraftAppAdapter("materialcraft", cli_path=mat_cli)
    captured: dict[str, str] = {}

    def fake_run(argv, **_kwargs):
        if len(argv) >= 3 and argv[1] == "batch":
            captured["batch"] = Path(argv[2]).read_text(encoding="utf-8")
        return mock.Mock(returncode=0, stdout='[{"ok": true}, {"ok": true}]\n', stderr="")

    with mock.patch("subprocess.run", side_effect=fake_run):
        res = mat_adapter.run_commands(
            [{"id": "node.add", "params": {"type": "noise"}}, {"id": "graph.cook"}],
            input_path=tmp_path / "in.sbs",
            output_path=tmp_path / "out.sbs",
        )
        assert res.ok is True
        batch_doc = json.loads(captured["batch"])
        assert batch_doc["open"] == str(tmp_path / "in.sbs")
        assert batch_doc["save"] == str(tmp_path / "out.sbs")
        assert len(batch_doc["steps"]) == 2

    scr = tmp_path / "run.json"
    vc_argv = CraftAppAdapter("vectorcraft").build_run_argv(
        [{"id": "a"}], script_path=scr, output_path=tmp_path / "out.svg"
    )
    assert vc_argv[1:] == ["run", "--commands", str(scr), "--export", str(tmp_path / "out.svg")]

    lc_argv = CraftAppAdapter("lightcraft").build_run_argv([{"id": "a"}], script_path=scr)
    assert lc_argv[1:] == ["run", "--demo", "--script", str(scr)]


def test_effectcraft_filmcraft_save_vs_save_as_and_lightcraft_output_error(tmp_path):
    scr = tmp_path / "steps.json"
    inp = tmp_path / "src.ecproj"
    out = tmp_path / "dst.ecproj"
    cmds = [{"id": "comp.new"}]

    for app in ("effectcraft", "filmcraft"):
        ad = CraftAppAdapter(app)
        in_only = ad.build_run_argv(cmds, input_path=inp, script_path=scr)
        assert "--project" in in_only
        assert "--save" in in_only
        assert "--save-as" not in in_only

        save_as = ad.build_run_argv(cmds, input_path=inp, output_path=out, script_path=scr)
        assert "--project" in save_as
        assert "--save-as" in save_as
        assert str(out) in save_as
        assert "--save" not in save_as

        empty_save_as = ad.build_run_argv(cmds, output_path=out, script_path=scr)
        assert "--save-as" in empty_save_as
        assert "--save" not in empty_save_as

    with pytest.raises(CraftError, match="output_path"):
        CraftAppAdapter("lightcraft").build_run_argv(cmds, output_path=tmp_path / "out.jpg")


def test_run_commands_forwards_flags_and_zero_timeout(tmp_path):
    vc_cli = _make_executable(tmp_path / "vectorcraft-cli")
    vc = CraftAppAdapter("vectorcraft", cli_path=vc_cli)
    with mock.patch("subprocess.run") as mock_run:
        mock_run.return_value = mock.Mock(returncode=0, stdout='{"ok": true}\n', stderr="")
        res = vc.run_commands([{"id": "doc.new"}], safe_mode=True, timeout=0)
        assert res.argv[1:3] == ["--safe-mode", "run"]
        assert mock_run.call_args.kwargs["timeout"] == 0

    fig_cli = _make_executable(tmp_path / "figcraft-cli")
    fig = CraftAppAdapter("figcraft", cli_path=fig_cli)
    with mock.patch("subprocess.run") as mock_run:
        mock_run.return_value = mock.Mock(returncode=0, stdout='{"ok": true}\n', stderr="")
        res = fig.run_commands([{"id": "page.add"}], no_system_fonts=True)
        assert res.argv[1:3] == ["--no-system-fonts", "run"]


def test_probe_installed_craft_suite_non_throwing(tmp_path, monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda _name: None)
    for app in ALL_EXPECTED_APPS:
        monkeypatch.delenv(f"MS_{app.upper()}_BIN", raising=False)
    monkeypatch.setattr(Path, "home", lambda: tmp_path)

    status = probe_installed_craft_suite()
    assert set(status.keys()) == set(ALL_EXPECTED_APPS)
    for entry in status.values():
        assert entry["available"] is False
        assert entry["version"] is None


@pytest.mark.skipif(
    any(shutil.which(d.cli_name) is None for d in CRAFT_DIALECTS.values()),
    reason="Not all Storytold Craft Suite CLIs are installed on PATH",
)
def test_live_craft_suite_version_smoke():
    status = probe_installed_craft_suite()
    assert set(status.keys()) == set(ALL_EXPECTED_APPS)
    for app, entry in status.items():
        assert entry["available"] is True, f"{app} missing"
        assert entry["version"], f"{app} returned empty version"
