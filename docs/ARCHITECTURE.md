# media-studio Architecture & System Design

## 1. Overview

`media-studio` is a headless, script-driven media production toolkit for AI coding agents on Linux. It orchestrates video/audio editing, motion graphics, 3D product rendering, graphic design, licensed asset acquisition, and closed-loop multimodal quality control without relying on interactive GUI sessions.

- **Mode:** `standalone` CLI + Python library (`ms` / `media_studio`)
- **Primary Video Stack:** Promo v2 (`EffectCraft 0.26.0+` + `FilmCraft 0.21.0+` + `SoundCraft 0.21.0+`)
- **UI & Vector Engines:** `FigCraft 0.19.0+` (`0.20.0` verified), `VectorCraft 0.25.2+` (`0.25.3` verified), Playwright/Chromium HTML motion, Inkscape/ImageMagick (`svg_kit`)
- **HTML motion:** transparent renders encode ProRes 4444 (`prores_ks`, `yuva444p10le`/`yuva444p12le` depending on ffmpeg profile-derived bit depth, `-vendor apl0`); opaque renders use libx264 `yuv420p` main profile.
- **3D Engine:** Blender `5.3.0` (`Cycles`/`EEVEE`, GPU-accelerated), `gltf-transform`, `trimesh`, `MaterialCraft`, `TextureCraft`
  - Device rigs (`curved-phone-ui`, `glass-laptop-slab`, `refractive-lens-orbs`) render under `CYCLES` with 48 samples, Cycles denoising enabled (guarded `try/except`), CUDA device preference with CPU fallback, RGBA transparent film output, device-centered camera framing (`LookTarget` centered on the device with pullback so the full rig fits inside 16:9), and `ReflectiveFloor`/`Pedestal`/`PlaqueSpot` plus the amber perfume bokeh corridor gated to non-device presets (`luxury-perfume-flacon`) so device rigs composite cleanly with `alpha=0` around the subject.
  - `curved-phone-ui` bends on the `X` axis (chassis, screen, cover glass) with `Bevel`/`Subdiv` (`SIMPLE`) modifiers, optically clean `IOR = 1.48` cover glass (`Roughness = 0.01`, `Transmission Weight = 1.0`), and high-contrast emissive UI screen texture binding (`ShaderNodeTexCoord.outputs['Generated']`, `Emission Strength = 1.6`).
  - `effectcraft_scene.build_custom_scene_commands` delegates `type: "blender_3d"` layers to `stage_3d_devices.materialize_scene_layer`, which resolves relative `screen_texture_path` and `model_path` against `base_dir`, renders an RGBA still via `stage_3d.render_3d_stage_still`, and imports the PNG through `import_media_file_commands`.
- **Verification Stack:** `submodules/media-mcp` (FastMCP stdio server) + `Dual-Gate Critic` (`critique.py`, `promo_qc.py`, `promo_critique_checks.py`)

## 2. High-Level Component Topology

```text
[ Project Manifest (project.yaml) + Promo Plan (schemas/promo-plan-v2.schema.json) ]
                                        │
        ┌───────────────────────────────┼───────────────────────────────┐
        ▼                               ▼                               ▼
[ Visual Asset Layer ]          [ Audio & DAW Layer ]           [ 3D Stage Layer ]
  - FigCraft (UI cards)           - SoundCraft (.scraft DAW)      - Blender 5.3.0
  - VectorCraft (SVGs/portals)    - promo_music_sfx (profiles)    - stage_3d_devices
  - effectcraft_scene / world     - audio.py / tts.py             - MaterialCraft / TextureCraft
        │                               │                               │
        └───────────────────────────────┼───────────────────────────────┘
                                        ▼
                       [ FilmCraft Timeline (.fcproj) ]
                       Single-pass H.264 BT.709 / -14 LUFS
                                        │
                                        ▼
               [ Dual-Gate Critic & media-mcp Signal Analytics ]
               (probe, motion, beats, avsync, ocr, iqa, frames)
```

## 3. Domain Modules & Boundaries (`< 600` LOC Modular Architecture)

1. **Craft Suite Driver (`craft_adapter.py`):** Unified dialect-aware CLI/MCP runner supporting all 11 installed Storytold Craft binaries (`effectcraft`, `filmcraft`, `soundcraft`, `figcraft`, `vectorcraft`, `photocraft`, `designcraft`, `materialcraft`, `texturecraft`, `anicraft`, `lightcraft`).
2. **Promo v2 Orchestrator (`promo_v2.py`, `promo_v2_filmcraft.py`, `promo_types.py`, `promo_planner.py`, `promo_schema.py`):**
   - Validates plans against `schemas/promo-plan-v2.schema.json`.
   - Executes Gate 1 storyboard framing (`1:1` canonical scaling via `promo_storyboard.py`).
   - Compiles EffectCraft `advanced3D` scenes and `continuous_world` multi-beat compositions (`effectcraft_scene.py`, `effectcraft_scene_helpers.py`, `effectcraft_scene_world.py`) with per-beat SHA-256 caching, bounded concurrency, `.ecproj` persistence, and single-pass FilmCraft BT.709 export. `continuous_world` keeps `prop.addKey` keyframes in layer-local beat seconds while shifting only `layer.timing` by `+t_offset`, rewrites `keys.select` layer names and `SceneCam` ease commands onto a single shared `__WorldCam` camera spanning `0..total_duration`, and cross-tweens a shared `__stage_bg` opacity at beat seams alongside `portal_wipe`.
   - **Camera choreography matrix:** `promo_planner.BEAT_CAMERA_CHOREOGRAPHY` maps each beat kind (`hook`, `problem`, `reveal`, `demo`, `feature`, `proof`, `cta`) to a distinct named move (`snap_zoom`, `lateral_glide`, `center_push`, `locked_drift`, `orbital_arc`, `crane_rise`, `calm_settle`) and is the single source of truth imported by `effectcraft_3d` and `promo_v2_helpers`. `plan_promo(composer="v2")` assigns `camera_move` per beat from the matrix (v1 leaves it `None`); `_camera_move_target` implements each named move as a distinct target vector/orientation while preserving `dolly`, `pan`, `orbit`, `dof`, and `orbit_dolly` fallback behavior.
   - **Native Bezier easing:** `effectcraft_choreography._emit_segment_samples` converts non-linear, non-spring eased segments into native EffectCraft commands (`keys.select` `{"keys": [...]}` + `keys.interpolation` of `bezier`/`continuousBezier` + interior-handle `keys.setEase` targeting `out@t0` and `in@t1`). `expo_out`/`expo_in` ease one interior side (`speed ~55`, `influence 82`); `speed_ramp` uses a smooth symmetric S-curve (`6u^5 - 15u^4 + 10u^3`) with symmetric interior endpoint easing (`speed ~25`, `influence 65`) preserving continuous mid-beat velocity, with `_ease_progress(0.5) == 0.5`, monotonicity, and mid-beat slope invariants.
   - **Reading-hold calibration:** `promo_critique_checks.measure_static_hold_ratio` treats post-entrance static plateaus `<= 1.2 s` as reading rests (excluded from failure) while still blocking dead segments `>= 1.5 s` via `max_contig > 0.35` / `total_hold > 0.35`; `STATIC_DIFF_THRESHOLD = 2.5` unchanged.
   - **FigCraft & VectorCraft Wiring:** `promo_v2` (`promo_v2.py`, `promo_v2_helpers.py`, `promo_types.py`) dispatches `PromoBeat.figcraft` (2x branded UI cards) and `PromoBeat.vectorcraft` (VectorCraft SVGs / Pathfinder portals via EffectCraft `edit.pasteSvg`) on standard beats and injects `project.brand` palette/font defaults into `beat.scene` `type: "figcraft"` / `type: "vectorcraft"` layers; `promo_storyboard.py` renders `figcraft` and `vectorcraft` previews; `cli/design.py` (`ms design render --backend vectorcraft|figcraft|photocraft|designcraft` and `ms design svg build --backend vectorcraft`) exposes all four engines for static/SVG design deliverables; the `photocraft` and `designcraft` backends render declared `project.design.variants` (headline, subhead, brand palette) into non-blank PNG/PDF outputs and write `out/reports/<slug>-design-qc.json`, failing non-zero on a blank or missing canvas.
**SoundCraft primary mix:** `promo_audio_stems.bounce_soundcraft_master` bounces the multitrack mix (BGM + VO + SFX) to `audio-soundcraft-master.wav`, validated present, larger than 1000 bytes, and non-silent via `ffmpeg -af volumedetect` (`max_volume > -60.0 dB`), falling back cleanly to the ffmpeg BGM stem on any `CraftError`/exception/missing/silent WAV. The resulting master rides on `A2`; when the engine is `"soundcraft"` the `A1`/`A3` tracks are omitted since the master already contains VO/SFX, otherwise the ffmpeg `mastered_audio`, `vo_audio` (`A1`), and `sfx_audio` (`A3`) stems are used. `"audio_engine"` (`"soundcraft"`/`"ffmpeg"`) and the real `"render_path"` (`"gpu"`/`"cpu"` from `FilmCraftRunner.export`) are recorded in `promo-render-meta.json` and propagated into `video.qc_report(..., render_path=...)` instead of `"unknown"`.
3. **3D & Design Pipelines (`stage_3d.py`, `stage_3d_devices.py`, `design.py`, `design_checks.py`, `svg_paths.py`, `svg_compose.py`, `svg_export.py`, `svg_trace.py`):**
   - Parametric Blender device rigs (`curved-phone-ui`, `glass-laptop-slab`, `refractive-lens-orbs`) with `IOR = 1.48` glass and UI screen texture binding.
   - Pure design validation helpers (`design_checks.py`, re-exported via `design.py` facade proxy lookups) and modular SVG geometry, composition, Inkscape export, and two-stage raster tracing.
4. **Multimodal Analytics (`submodules/media-mcp/media/`):**
   - Modularized into `< 600` LOC domain engines (`proc.py`, `probe.py`, `events.py`, `candidates.py`, `motion.py`, `rhythm.py`, `music.py`, `music_mix.py`, `vocal.py`, `avsync.py`, `frames.py`, `frames_crop.py`, `ocr.py`, `iqa.py`) and FastMCP server workers (`server_*.py`).
5. **Legacy Isolation (`src/media_studio/legacy/`):**
   - Isolates historical MLT/Kdenlive XML builders (`legacy/mlt*.py`) and Promo v1 FFmpeg clip orchestration (`legacy/promo_v1*.py`) behind backward-compatible top-level facades (`mlt.py`, `promo.py`).

## 4. Cross-Cutting Invariants

- **Clean Asset Compliance:** All acquired assets carry REUSE SPDX sidecars, SHA-256 deduplication, and `CREDITS.md` attribution (`ledger.py`, `library.py`).
- **Broadcast Color & Loudness:** Deliverables target `h264`, `yuv420p`, `bt709`, `color_range=tv`, `-14.0 +/- 0.5 LUFS`, `<= -1.5 dBTP`, and `LRA >= 3.0 LU`.
- **Dual-Gate Quality Verification:** Quantitative `media-mcp` and CIELAB/WCAG gates run alongside 7-axis visual rubric sign-off before delivery (`critique.py`, `promo_qc.py`, `promo_critique_checks.py`). The vision rubric gate accepts either the `"passed"` key or the `"ok"` key (`evaluate_vision_critique` in `critique.py`), and Iconify search results carry `creator`, `license_url`, and `source_page` attribution.
- **High-DPI & Rendering Reliability:** `scale_anim_for_dpr` scales static numeric scale vectors (`[sx, sy, sz]`) alongside keyframe/dict forms; custom-scene camera reads `position`/`pos` and `poi`/`poi_norm` aliases; storyboard custom-scene preview failures log a warning instead of being silently swallowed; FigCraft `build_ui_card_commands` creates design variables (`variable.createCollection`/`create`/`setMode`) before `page.setBackground`; and both `fonts.run_inkscape` and `design_checks.query_box` run Inkscape in an isolated per-call environment (`DBUS_SESSION_BUS_ADDRESS=""`, ephemeral `XDG_CONFIG_HOME`/`XDG_CACHE_HOME`) with one retry on `Gio::DBus::Error` / SIGABRT (exit 134).

## 5. Governance & Verification Gates

- **Verification Pipeline (`scripts/verify_pipeline.py`):** one entrypoint for ruff, pytest, the vulture dead-code gate (`whitelist.py` carries documented false positives), the documentation drift gate, TypeScript package checks, and E2E detection. `--fast` gates pre-commit; the hook forwards staged files so docs-only commits skip pytest and vulture, fast mode deselects the slow SFX bundle smoke test and scopes vulture to staged Python files; full mode gates CI with the dead-code findings blocking.
- **Documentation Drift Gate (`scripts/doc_drift_check.py` + `docs/contracts/doc-contracts.json`):** code paths are contract-mapped to their governing documents (`src/media_studio/**` to this file and `README.md`, `schemas/**` to this file, `scripts/**`/`.githooks/**` to `AGENTS.md`); stale references to removed subsystems (for example the retired Remotion renderer) fail the gate.
- **Pre-Commit Review Gate (`.githooks/pre-commit` + `.agents/skills/code-review/SKILL.md`):** implementation and technical-contract changes pass the two-axis `code-review` (Standards against `CODING_STANDARDS.md` + `.agents/rules/`, Spec against `.planning/` and `docs/backlog/features/`) before committing.
- **Agent Governance:** `AGENTS.md` is the canonical contract; `CODING_STANDARDS.md` holds judgement-call standards; `.agents/rules/` and `.agents/skills/` carry domain rules and workflows.
