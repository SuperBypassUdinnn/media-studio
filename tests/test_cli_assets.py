"""End-to-end tests for the assets and project validate commands."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import media_studio.cli as cli_module
import media_studio.ledger as ledger_module
from media_studio.cli import main
from media_studio.ledger import read_sidecar
from media_studio.project import scaffold_project


@pytest.fixture
def project_root(tmp_path: Path) -> Path:
    return scaffold_project("cli-assets", root=tmp_path).path


@pytest.fixture
def source_file(tmp_path: Path) -> Path:
    path = tmp_path / "downloads" / "rock.hdr"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"hdr-payload")
    return path


def test_stage_then_index_reports_licence_and_credit(
    project_root: Path, source_file: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code = main(
        [
            "assets",
            "stage",
            str(project_root),
            "--class",
            "3d",
            "--file",
            str(source_file),
            "--license",
            "CC BY 4.0",
            "--attribution",
            "Example Author",
            "--source-url",
            "https://example.org/rock",
            "--provider",
            "Poly Haven",
        ]
    )
    stage_output = capsys.readouterr().out

    assert exit_code == 0
    assert "staged assets/3d/rock.hdr" in stage_output
    assert "CC-BY-4.0" in stage_output

    exit_code = main(["assets", "index", str(project_root)])
    index_output = capsys.readouterr().out

    assert exit_code == 0
    assert "1 staged" in index_output
    index = json.loads((project_root / "assets" / "index.json").read_text(encoding="utf-8"))
    assert index["assets"][0]["provider"] == "Poly Haven"
    assert index["totals"]["attribution_required"] == 1
    credits = (project_root / "assets" / "CREDITS.md").read_text(encoding="utf-8")
    assert "Example Author" in credits


def test_stage_prints_a_paste_ready_manifest_line(
    project_root: Path, source_file: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code = main(
        [
            "assets",
            "stage",
            str(project_root),
            "--class",
            "3d",
            "--file",
            str(source_file),
            "--license",
            "CC0",
        ]
    )
    output = capsys.readouterr().out

    assert exit_code == 0
    assert "declare:  rock: assets/3d/rock.hdr" in output
    assert "under `assets:` in project.yaml" in output


def test_stage_duplicate_reports_the_original(
    project_root: Path, source_file: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    arguments = [
        "assets",
        "stage",
        str(project_root),
        "--class",
        "3d",
        "--file",
        str(source_file),
        "--license",
        "CC0",
    ]
    main(arguments)
    capsys.readouterr()
    main(arguments)
    output = capsys.readouterr().out

    assert "already staged: assets/3d/rock.hdr" in output


def test_stage_warns_when_credit_is_missing(
    project_root: Path, source_file: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code = main(
        [
            "assets",
            "stage",
            str(project_root),
            "--class",
            "3d",
            "--file",
            str(source_file),
            "--license",
            "CC BY 4.0",
        ]
    )

    assert exit_code == 0
    assert "requires attribution and no credit line was recorded" in capsys.readouterr().err


def test_stage_quarantines_unknown_licence(
    project_root: Path, source_file: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code = main(
        [
            "assets",
            "stage",
            str(project_root),
            "--class",
            "3d",
            "--file",
            str(source_file),
            "--license",
            "unclear",
        ]
    )
    captured = capsys.readouterr()

    assert exit_code == 0
    assert "assets/unverified/rock.hdr" in captured.out
    assert "quarantined" in captured.err


def test_stage_refuses_noncommercial_licence(
    project_root: Path, source_file: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code = main(
        [
            "assets",
            "stage",
            str(project_root),
            "--class",
            "3d",
            "--file",
            str(source_file),
            "--license",
            "CC BY-NC 4.0",
        ]
    )

    assert exit_code == 1
    assert "forbids commercial use" in capsys.readouterr().err
    assert not (project_root / "assets" / "3d" / "rock.hdr").exists()


def test_list_is_empty_for_a_fresh_project(
    project_root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code = main(["assets", "list", str(project_root)])

    assert exit_code == 0
    assert "no staged assets" in capsys.readouterr().out


def test_list_shows_staged_assets(
    project_root: Path, source_file: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    main(
        [
            "assets",
            "stage",
            str(project_root),
            "--class",
            "3d",
            "--file",
            str(source_file),
            "--license",
            "CC0",
        ]
    )
    capsys.readouterr()

    exit_code = main(["assets", "list", str(project_root)])
    output = capsys.readouterr().out

    assert exit_code == 0
    assert "assets/3d/rock.hdr" in output
    assert "CC0-1.0" in output


def test_validate_accepts_the_template(
    project_root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code = main(["project", "validate", str(project_root)])
    output = capsys.readouterr().out

    assert exit_code == 0
    assert "0 error(s), 0 warning(s)" in output


def test_validate_rejects_a_broken_deliverable(
    project_root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (project_root / "project.yaml").write_text(
        "slug: cli-assets\ndeliverables:\n  - {id: one, kind: holo}\n", encoding="utf-8"
    )

    exit_code = main(["project", "validate", str(project_root)])

    assert exit_code == 1
    assert "kind 'holo'" in capsys.readouterr().out


def test_missing_project_is_reported(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    exit_code = main(["assets", "list", str(tmp_path / "nowhere")])

    assert exit_code == 1
    assert "no project.yaml" in capsys.readouterr().err


def _write_svg_search_json(tmp_path: Path) -> Path:
    path = tmp_path / "svg-search.json"
    path.write_text(
        json.dumps(
            {
                "query": "sparkles",
                "kind": "svg",
                "searched_at": "2026-12-01T00:00:00+00:00",
                "sources": [{"source": "iconify", "ok": True, "count": 1, "note": ""}],
                "hidden_unlicensed": 0,
                "candidates": [
                    {
                        "key": "iconify:tabler:sparkles",
                        "source": "iconify",
                        "identifier": "tabler:sparkles",
                        "title": "tabler sparkles",
                        "kind": "svg",
                        "license": "MIT",
                        "license_url": "",
                        "creator": "Tabler Icons",
                        "source_page": "https://icon-sets.iconify.design/tabler/sparkles/",
                        "download_url": "https://api.iconify.design/tabler/sparkles.svg",
                        "width": None,
                        "height": None,
                        "duration": None,
                        "extra": {"mime": "image/svg+xml", "format": "svg"},
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    return path


def _offline_stage(monkeypatch: pytest.MonkeyPatch, payload: bytes) -> list[str]:
    fetched: list[str] = []

    class Response:
        def read(self) -> bytes:
            return payload

        def __enter__(self) -> Response:
            return self

        def __exit__(self, *_args: object) -> None:
            return None

    def opener(request: object, timeout: int | None = None) -> Response:
        fetched.append(request.full_url)  # type: ignore[attr-defined]
        assert timeout is not None
        return Response()

    real_stage = ledger_module.stage_asset

    def stage(project: object, **kwargs: object) -> object:
        kwargs["opener"] = opener
        return real_stage(project, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(cli_module, "stage_asset", stage)
    return fetched


def test_pull_accepts_svg_class_alias_and_maps_to_design(
    project_root: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    search_json = _write_svg_search_json(tmp_path)
    svg_bytes = b'<svg xmlns="http://www.w3.org/2000/svg"/>'
    fetched = _offline_stage(monkeypatch, svg_bytes)

    dry_exit = main(
        [
            "assets",
            "pull",
            str(project_root),
            "--search",
            str(search_json),
            "--index",
            "1",
            "--class",
            "svg",
            "--dry-run",
        ]
    )
    dry_output = capsys.readouterr().out
    assert dry_exit == 0
    assert "class:    design" in dry_output
    assert fetched == []

    exit_code = main(
        [
            "assets",
            "pull",
            str(project_root),
            "--search",
            str(search_json),
            "--index",
            "1",
            "--class",
            "svg",
        ]
    )
    output = capsys.readouterr().out

    assert exit_code == 0
    assert "staged assets/design/sparkles.svg" in output
    staged_path = project_root / "assets" / "design" / "sparkles.svg"
    assert staged_path.read_bytes() == svg_bytes
    assert not (project_root / "assets" / "svg").exists()
    assert read_sidecar(staged_path)["Class"] == "design"

    index_exit = main(["assets", "index", str(project_root)])
    capsys.readouterr()
    assert index_exit == 0
    index_data = json.loads((project_root / "assets" / "index.json").read_text(encoding="utf-8"))
    assert index_data["assets"][0]["class"] == "design"
    assert index_data["assets"][0]["path"] == "assets/design/sparkles.svg"


def test_pull_omitted_class_for_svg_candidate_maps_to_design(
    project_root: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    search_json = _write_svg_search_json(tmp_path)
    svg_bytes = b'<svg xmlns="http://www.w3.org/2000/svg"/>'
    _offline_stage(monkeypatch, svg_bytes)

    exit_code = main(
        ["assets", "pull", str(project_root), "--search", str(search_json), "--index", "1"]
    )
    output = capsys.readouterr().out

    assert exit_code == 0
    assert "staged assets/design/sparkles.svg" in output
    staged_path = project_root / "assets" / "design" / "sparkles.svg"
    assert staged_path.is_file()
    assert read_sidecar(staged_path)["Class"] == "design"


def test_pull_rejects_unknown_class(
    project_root: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    search_json = _write_svg_search_json(tmp_path)

    with pytest.raises(SystemExit) as exc_info:
        main(
            [
                "assets",
                "pull",
                str(project_root),
                "--search",
                str(search_json),
                "--index",
                "1",
                "--class",
                "holograms",
            ]
        )

    assert exc_info.value.code == 2
    assert "invalid choice: 'holograms'" in capsys.readouterr().err
