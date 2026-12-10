# media-studio

A headless, script-driven media production toolkit for the OpenCode agent on this machine:
video and audio editing, 3D model editing and rendering, graphic design, and acquisition of
free licensed assets.

Status: phase 0 complete, phase 1 complete. All phase 1 paths (assets, video, design) have
landed; the remaining work is a downloaded preset pack staged through the ledger, and the
phase 3 `scr2026` baseline. The authoritative specification is
[`docs/design.md`](docs/design.md).

Phase 0 ships the project convention and the environment gate: `ms doctor`, `ms project init`,
the project template, the interactive key wizard, and a selftest that includes a live stdio MCP
handshake against `3d-asset-server`.

Phase 1 so far: manifest validation and the asset ledger (`ms project validate`,
`ms assets stage|index|list`) with REUSE sidecars, a derived `assets/index.json` and `CREDITS.md`,
SHA256 dedupe, licence policy, and budget aborts; plus asset search (`ms assets search`) with local
ranking and `ms assets pull` to stage a chosen candidate. Sources are keyless first (Met Museum,
Wikimedia Commons, Internet Archive) with keyed providers on top (Pixabay, Freesound); a keyed
provider without a key is reported as skipped, not failed. Credentials are read from the
environment and then `~/.config/opencode/secrets.env`, always masked.

The video path is Promo v2: `ms promo plan|render|qc|critique` assembles dual-aspect deliverables
through the Craft Suite (`EffectCraft 0.26.0+` 3D SVG extrusion, `FilmCraft 0.21.0+` single-pass
BT.709 / `-14 LUFS`, `SoundCraft 0.21.0+` multitrack DAW), writes `promo-render-meta.json` with the
real `audio_engine` and `render_path`, and runs ffprobe QC plus a contact sheet. Legacy MLT XML
(`melt`, Kdenlive handoff) and Promo v1 remain isolated under `src/media_studio/legacy/`.

## What it provides

| Area | Surface |
| --- | --- |
| Promo v2 & Motion | `EffectCraft 0.26.0+` (`advanced3D`, `continuous_world`, 3D SVG extrusion) + `FilmCraft 0.21.0+` (`.fcproj` single-pass BT.709 / `-14 LUFS`) + `SoundCraft 0.21.0+` (`.scraft` multitrack DAW) |
| Legacy Video | Historical MLT XML (`melt`, Kdenlive `26.08.2` handoff) and Promo v1 isolated under `src/media_studio/legacy/` |
| Footage triage | Local index and ranking first, batched contact sheets via `submodules/media-mcp`, cached decisions |
| 3D | Blender `5.3.0` CLI (`stage_3d`, parametric device/glass rigs) + headless Blender MCP, `gltf-transform`, `trimesh`, `MaterialCraft`, `TextureCraft` |
| Design & Vector | `FigCraft 0.19.0+` UI cards, `VectorCraft 0.25.2+` SVGs/portals, `PhotoCraft`, `DesignCraft`, Inkscape/ImageMagick (`svg_kit`), `LightCraft` |
| Assets | Self-hosted 3D aggregator plus in-house clients for video, audio, music, images, icons, and fonts, with per-asset REUSE SPDX sidecars |
| Presets & Schema | `schemas/promo-plan-v2.schema.json` (`ms promo plan --composer v2 --validate`), engine-native transitions, SFX profiles, LUTs |
| Audio neural | DeepFilterNet denoise and demucs stem separation behind one wrapper CLI |

## Layout

```
docs/design.md            full specification and decision record
src/media_studio/         CLI today; MLT writer, runners, ledger, and asset clients in phase 1
templates/project/        project scaffold used by /media-new
tests/                    pytest suites and fixtures
scripts/selftest.sh       end-to-end selftest behind /studio-test
scripts/keys-wizard.sh    interactive key registration into secrets.env
scripts/mcp_probe.py      stdio MCP handshake used by the selftest
```

## Using it

```bash
uv venv && uv pip install -e . pytest        # once, inside the checkout
.venv/bin/python -m media_studio.cli doctor --deep
.venv/bin/python -m media_studio.cli project init my-project
.venv/bin/python -m media_studio.cli project validate my-project
.venv/bin/python -m media_studio.cli assets search "forest canopy" --class image
.venv/bin/python -m media_studio.cli assets pull my-project --search <saved path> --index 1
.venv/bin/python -m media_studio.cli assets stage my-project --class 3d \
  --file ~/Downloads/tree.glb --license "CC0" --source-url https://example.org/tree
.venv/bin/python -m media_studio.cli assets index my-project
.venv/bin/python -m media_studio.cli promo plan my-project --script promo.txt --composer v2 --validate
.venv/bin/python -m media_studio.cli promo render my-project --auto --fps 60
.venv/bin/python -m media_studio.cli promo qc my-project
.venv/bin/python -m media_studio.cli promo critique my-project
.venv/bin/python -m media_studio.cli video render my-project          # legacy MLT fallback (add --preview for a look)
.venv/bin/python -m media_studio.cli video qc my-project --file out/video/master-16x9.mp4
.venv/bin/python -m media_studio.cli video ingest ~/Projects/my-project/assets/video \
  --out ~/Projects/my-project/media --profile proxy    # DNxHR for free Linux Resolve
.venv/bin/python -m media_studio.cli video scenes clip.mp4             # find hard cuts
.venv/bin/python -m media_studio.cli design render my-project         # variants, Inkscape export, checks, contact sheet, QC report
.venv/bin/python -m media_studio.cli design svg build --spec spec.json --out out.svg --base logo.svg --export png --check   # declarative SVG spec -> SVG, with --export/--check/--sheet and --base patching
.venv/bin/python -m media_studio.cli design svg trace logo.png --out logo.svg                                      # PNG -> layered SVG (engine auto: vtracer when installed, potrace fallback)
.venv/bin/python -m media_studio.cli design svg compare logo.png logo.svg --out compare.png                          # source vs SVG: diff metrics + three-panel sheet
.venv/bin/python -m media_studio.cli design logo my-project                                                          # logo derivative kit: variants, size ladder, clear-space check
.venv/bin/python -m media_studio.cli video remove-bg clip.mp4 \
  --select 850,280 --feather 2                         # SAM 2 alpha ProRes 4444
.venv/bin/python -m media_studio.cli video beats music.wav --out beats.json
.venv/bin/python -m media_studio.cli video beatfx shot.mp4 --beats beats.json --offset 3.5 --auto
.venv/bin/python -m media_studio.cli video beatramp shot.mp4 --beats beats.json --offset 3.5
.venv/bin/python -m media_studio.cli video edl generate beats.json shot*.mp4 --music music.wav --out edl.json
.venv/bin/python -m media_studio.cli video edl render edl.json --out final.mp4
.venv/bin/python -m media_studio.cli video lut search --style cinematic
.venv/bin/python -m media_studio.cli video lut apply final.mp4 --lut cinematic-teal-orange.cube
.venv/bin/python -m media_studio.cli image remove-bg photo.jpg --model u2netp
.venv/bin/python -m media_studio.cli see cutout.mov                       # facts + sheet
.venv/bin/python -m media_studio.cli see ~/Projects/my-project            # project state
bash scripts/selftest.sh
```

## Requirements on this machine

Blender 5.3.0, FilmCraft 0.21.0, EffectCraft 0.26.0, Storytold Craft Suite CLIs (`soundcraft-cli 0.21.0`, `figcraft-cli 0.19.0`, `vectorcraft-cli 0.25.2`, `photocraft-cli 0.23.1`, `designcraft-cli 0.22.0`, `materialcraft-cli 0.4.1`, `texturecraft-cli 0.6.1`, `anicraft-cli 0.3.0`, `lightcraft-cli 0.22.0`), FFmpeg, Inkscape, ImageMagick, Node, Python 3.12+/3.14 (`media-mcp`), legacy `melt 7.42.0` / Kdenlive `26.08.2`, and the torch virtualenvs under `~/.clone/Github/DeepFilterNet` and `~/.clone/Github/ultimatevocalremovergui`. Colour tracing prefers vtracer when it is installed (`uv pip install -e '.[vector]'`); potrace is the zero-dependency fallback.

## Non-goals

No GUI automation beyond the Blender and Kdenlive fallbacks, no paid asset services, no
DaVinci Resolve scripting, and no cloud rendering.
