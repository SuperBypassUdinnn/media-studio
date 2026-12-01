# Motion Graphics E2E Upgrades & Storytold Craft Suite Integration Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Eliminate the 11 P0 correctness/trust bugs uncovered during the blind `pulseflow-promo` evaluation, unlock P1 agency-grade motion/audio craft (animated HTML layers, continuous world morphing, shared `craft_adapter.py`, `SoundCraft` / `FigCraft` / `VectorCraft`, parametric 3D Blender UI stages, UI-aware critique), and complete P2 architectural consolidation (`< 600` LOC module splits, `PhotoCraft` / `DesignCraft` / `MaterialCraft` / `TextureCraft` / `AniCraft` / `LightCraft` adapters, beat caching, single-pass export, docs parity).

**Architecture:** Changes are grouped into three phases and independent feature PRs. Fixes inside `submodules/media-mcp` land in the submodule first, then parent `media-studio` tasks consume them. All new Craft Suite integrations (all verified installed under `/usr/bin/`) sit behind a dialect-aware `craft_adapter.py` driver landed at the start of Phase B so every app wrapper stays concise (`~100–250` LOC) with zero duplicated subprocess code.

**Tech Stack:** Python 3.12+, `effectcraft-cli 0.26.0`, `filmcraft-cli 0.21.0`, `soundcraft-cli 0.21.0`, `figcraft-cli 0.19.0`, `vectorcraft-cli 0.25.1`, `photocraft-cli 0.23.1`, `designcraft-cli 0.22.0`, `materialcraft-cli 0.4.1`, `texturecraft-cli 0.6.1`, `anicraft-cli 0.3.0`, `lightcraft-cli 0.22.0`, Blender `5.3.0`, `ffmpeg`/`ffprobe`, Playwright Chromium, `librosa`, `pytest`, `ruff`. (`craft-anything-cli 0.6.1` is explicitly out of scope.)

**Spec:** `docs/superpowers/specs/2026-12-01-motion-graphics-e2e-upgrades-and-craft-suite-design.md`

## Global Constraints

- Every new or split Python module under `src/media_studio/` and `submodules/media-mcp/media/` MUST stay strictly under **600 lines**.
- Every non-trivial source file MUST include a top-of-file architectural header (`Purpose`, `Data & Logic Flow`, `Key Components`) and 2 blank lines between top-level functions/classes.
- All code, comments, schemas, and documentation MUST be formal technical English with zero emojis or decorative icons.
- Every task MUST pass `pytest`, `ruff check`, and `ruff format --check` before moving on; keep `allow_keyless=False` on generative image/video calls.
- Work inside `submodules/media-mcp` MUST be committed separately in the submodule repo before bumping the submodule pointer in `media-studio`.

## Review Focus

- **`media_avsync` statistical validity:** Verify high-density onset tracks (`>= 4.5` onsets/s, `baseline_share >= 0.80`) no longer produce mathematically unreachable `"synced"` thresholds while truly random/off-beat edits still fail or report `"unsynced"`.
- **Gate 1 storyboard vs final 1080p parity:** Ensure `promo_storyboard.py` scales `camera` / HTML card pixels proportionally (or renders at 1080p with `scale=0.5`) without distorting aspect ratios on `9:16` reels.
- **Audio loudness range & BPM parity:** Verify `"minimal-saas"` SFX profile keeps cue density `<= 1.2/s` and `LRA >= 3.0 LU`, and double-time tracks (`~161.5 BPM` vs `~119.7 BPM`) resolve identically in `audio.analyze_rhythm` and `media-mcp`.
- **Dialect-accurate Craft CLI invocation:** Verify `craft_adapter.py` matches each app's actual CLI flags (`soundcraft-cli script`, `figcraft-cli run --no-system-fonts`, `vectorcraft-cli run --cmd/--commands`, `designcraft-cli run --cmd ID[=JSON]`, `materialcraft-cli`/`texturecraft-cli run <in> <cmd>`, `anicraft-cli run` JSON array, `lightcraft-cli run --script`/`key=value`, `photocraft-cli run`/`serve`) and sandbox flags.
- **Submodule clean splits:** When splitting `submodules/media-mcp/media/media.py` and `server.py`, preserve every public import path and MCP tool signature.

---

## Phase A (P0) — Correctness, Statistical Calibration & Critique Trust

### Task 1: Fix `media_avsync` Saturation & `promo_critique_checks` Cross-Check

**Files:**
- Modify: `submodules/media-mcp/media/media.py` (`sync_check`)
- Modify: `submodules/media-mcp/tests/test_sync.py` (or create `tests/test_avsync_density.py` in `submodules/media-mcp`)
- Modify: `src/media_studio/promo_critique_checks.py`
- Modify: `tests/test_promo_v2.py` (or `tests/test_promo_critique_checks.py`)

**Interfaces:**
- `media.sync_check(...)` adds `baseline_median_distance_s: float | None` and `enrichment_z: float | None` to `SyncResult`, clamping saturated baselines (`baseline_share >= 0.80`) cleanly.
- `run_strict_promo_checks(...)` forwards `beat_ranges` cut timestamps and inspects `baseline_share` / `median_distance_s` before raising an error on `avsync`.

- [ ] **Step 1: Write failing tests for high-density onset tracks in `submodules/media-mcp` and `promo_critique_checks.py`**

```python
# In submodules/media-mcp tests:
def test_sync_check_handles_saturated_onset_density():
    # 155 onsets over 22.5s (~6.9/s) -> baseline_share > 0.85
    onsets = [round(i * 0.145, 3) for i in range(155)]
    cuts = [2.53, 4.51, 8.51, 12.51, 16.51, 19.51]
    res = sync_check(cuts=cuts, onsets=onsets, duration=22.5, beats=onsets[::2], tolerance=0.08)
    assert res.verdict in ("synced", "inconclusive")
    assert res.verdict != "unsynced"
```

- [ ] **Step 2: Run tests to verify current failure (`assert 'unsynced' != 'unsynced'`)**
- [ ] **Step 3: Implement Monte Carlo median-distance enrichment in `submodules/media-mcp/media/media.py` and authoritative cut forwarding + saturation guard in `src/media_studio/promo_critique_checks.py`**
- [ ] **Step 4: Run `pytest` and `ruff check` in both `submodules/media-mcp` and `media-studio`**

---

### Task 2: Fix `ms assets pull --class svg` / Ledger Asset Class Parity

**Files:**
- Modify: `src/media_studio/ledger.py`
- Modify: `src/media_studio/cli/assets.py`
- Modify: `tests/test_ledger.py` / `tests/test_svg_search.py`

- [ ] **Step 1: Write failing CLI test verifying `ms assets search "sparkles" --class svg` output works directly with `ms assets pull <proj> --search ... --index 1 --class svg`**
- [ ] **Step 2: Run test (`pytest tests/test_svg_search.py -k pull -v`) to observe `invalid choice: 'svg'` failure**
- [ ] **Step 3: Map `"svg"` cleanly to `"design"` in `STAGING_CLASS_FOR_KIND` (`ledger.py`) and accept `"svg"` as a pull class alias mapped to `"design"` in `cli/assets.py`**
- [ ] **Step 4: Verify `pytest tests/test_ledger.py tests/test_svg_search.py -q` and `ruff check` pass**

---

### Task 3: Fix Gate 1 Storyboard 1:1 Framing Scaling (`promo_storyboard.py`)

**Files:**
- Modify: `src/media_studio/promo_storyboard.py`
- Modify: `src/media_studio/effectcraft_scene.py`
- Modify: `tests/test_promo_polish.py` / `tests/test_effectcraft_scene.py`

- [ ] **Step 1: Write failing test asserting `render_custom_scene_frame` / `promo_storyboard` preserves normalized framing proportions at `640x360` / `960x540` relative to `1920x1080` (or renders at 1080p with `scale=0.5`)**
- [ ] **Step 2: Run test to verify framing/camera-Z mismatch**
- [ ] **Step 3: Update `promo_storyboard.py` and `effectcraft_scene.render_custom_scene_frame` to render canonical `1920x1080` (`1080x1920` for `9:16`) and downscale cleanly (or scale camera Z and HTML card dimensions proportionally to `width / base_w`)**
- [ ] **Step 4: Run `pytest tests/test_promo_polish.py tests/test_effectcraft_scene.py -q` and `ruff check`**

---

### Task 4: Fix `media_frames` Label Cache Collision, Overlay Size & Concurrency

**Files:**
- Modify: `submodules/media-mcp/media/server.py`
- Modify: `submodules/media-mcp/media/media.py`
- Modify: `submodules/media-mcp/tests/`

- [ ] **Step 1: Write failing test calling `media_frames` with `labels=True` then `labels=False` at identical timestamp/edge and asserting distinct output paths without overwriting the labelled PNG**
- [ ] **Step 2: Run test to confirm filename collision (`000021-000.png`)**
- [ ] **Step 3: Include `_l{int(bool(labels))}_e{edge}` in cache filenames, switch burn-in label to a small bottom-right translucent badge, and isolate `_frames_work` temporary extraction per invocation**
- [ ] **Step 4: Run `submodules/media-mcp` pytest + ruff check**

---

### Task 5: Eliminate `datetime.utcnow()` Warnings & Verify Engine Pin Parity

**Files:**
- Modify: `src/media_studio/library.py` (`library.py:173`)
- Modify: `tests/test_library_bootstrap.py` / `tests/test_tools.py`

- [ ] **Step 1: Run `pytest tests/test_library_bootstrap.py -W error::DeprecationWarning` to reproduce the `datetime.utcnow()` failure**
- [ ] **Step 2: Replace `datetime.utcnow().isoformat() + "Z"` with `datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")` in `src/media_studio/library.py`**
- [ ] **Step 3: Re-run `pytest tests/test_library_bootstrap.py -W error::DeprecationWarning` and `pytest tests/test_tools.py -q`**

---

## Phase B (P1) — Visual & Audio Craft Upgrades + Tier 1 Craft Suite

### Task 6: Live Animated HTML Video Layers Inside `effectcraft_scene`

**Files:**
- Modify: `src/media_studio/effectcraft_scene.py`
- Modify: `src/media_studio/effectcraft_scene_helpers.py`
- Modify: `tests/test_effectcraft_scene.py`

- [ ] **Step 1: Write failing test for `type: "card"` with `animate_html: true` (and `type: "html_video"`), asserting `html_motion.render_html_motion(..., transparent=True)` is invoked and imported as a `.mov` layer into `comp.new` (`advanced3D`)**
- [ ] **Step 2: Run `pytest tests/test_effectcraft_scene.py -v` to confirm failure**
- [ ] **Step 3: Implement `materialize_card_media` returning `.mov` when `animate_html=True` or `ltype == "html_video"`, preserving static `render_html_still_png` default for zero-motion cards**
- [ ] **Step 4: Run `pytest tests/test_effectcraft_scene.py -q` and `ruff check`**

---

### Task 7: Master-Comp Continuous World Mode & Portal Wipe Bridges (`continuous_world`)

**Files:**
- Modify: `src/media_studio/promo.py` (`PromoPlan.continuous_world`, `PromoBeat.world_group`)
- Modify: `src/media_studio/promo_v2.py`
- Modify: `src/media_studio/effectcraft_scene.py`
- Modify: `tests/test_promo_v2.py` / `tests/test_effectcraft_scene.py`

- [ ] **Step 1: Write failing test verifying adjacent beats sharing a `world_group` compile into a single multi-beat `.ecproj` command sequence with a `portal_wipe` transition layer spanning the seam**
- [ ] **Step 2: Run test to verify cut-per-beat fallback fails assertion**
- [ ] **Step 3: Add `PromoPlan.continuous_world` / `PromoBeat.world_group`, group contiguous `world_group` beats in `promo_v2.py`, and generate time-offset layer tracks + `portal_wipe` scale masks inside `effectcraft_scene.py`**
- [ ] **Step 4: Run `pytest tests/test_promo_v2.py tests/test_effectcraft_scene.py -q` and `ruff check`**

---

### Task 8: Extract Dialect-Aware `craft_adapter.py` Driver Foundation

**Files:**
- Create: `src/media_studio/craft_adapter.py` (`< 350` LOC)
- Create: `tests/test_craft_adapter.py`

- [ ] **Step 1: Write failing tests for `CraftAppAdapter` covering binary discovery, `--version` probing, `commands --json` parsing, `--automation-read-root` / `--automation-write-root` (and `--read-root` / `--write-root`) flags, and dialect formatting (`soundcraft_script`, `figcraft_run`, `vectorcraft_cmds`, `designcraft_cmd`, `material_positional`, `anicraft_json_array`, `lightcraft_kv`)**
- [ ] **Step 2: Run `pytest tests/test_craft_adapter.py -v` to confirm failure (`ImportError`)**
- [ ] **Step 3: Implement `CraftCliDialect` + `CraftAppAdapter` in `src/media_studio/craft_adapter.py`**
- [ ] **Step 4: Run `pytest tests/test_craft_adapter.py -q`, `ruff check`, and live `--version` probes against all installed Craft CLIs**

---

### Task 9: `SoundCraft` (`v0.21.0`) Integration & Audio Profile / BPM De-Coupling

**Files:**
- Create: `src/media_studio/soundcraft.py` (`< 250` LOC, built on `CraftAppAdapter`)
- Modify: `src/media_studio/promo_music_sfx.py`
- Modify: `src/media_studio/audio.py`
- Modify: `src/media_studio/promo_v2.py`
- Create: `tests/test_soundcraft.py`
- Modify: `tests/test_promo_music_sfx.py` / `tests/test_rhythm.py`

- [ ] **Step 1: Write failing tests for:**
  - `build_sfx_cues(..., profile="minimal-saas")` capping cues at `<= 1.2/s` (and `"none"` emitting `[]`)
  - `audio.analyze_rhythm()` matching `media-mcp` octave disambiguation on double-time tracks (`~161.5 BPM` vs `~119.7 BPM`)
  - `soundcraft.build_and_bounce_mix(...)` emitting `soundcraft-cli script` (`ID JSON` lines) + `.scraft` persistence
- [ ] **Step 2: Run tests to verify failure**
- [ ] **Step 3: Implement `build_sfx_cues` profile system + `LRA >= 3.0 LU` mastering bounds in `promo_music_sfx.py`, octave-aware tempo scoring in `audio.py`, `snap_to_music` opt-out in `promo.py`/`promo_v2.py`, and `soundcraft.py` via `CraftAppAdapter`**
- [ ] **Step 4: Run `pytest tests/test_soundcraft.py tests/test_promo_music_sfx.py tests/test_rhythm.py -q` + live `soundcraft-cli commands` smoke check**

---

### Task 10: `FigCraft` (`v0.19.0`) & `VectorCraft` (`v0.25.1`) Tier 1 Adapters

**Files:**
- Create: `src/media_studio/figcraft.py` (`< 250` LOC, built on `CraftAppAdapter`)
- Create: `src/media_studio/vectorcraft.py` (`< 250` LOC, built on `CraftAppAdapter`)
- Modify: `src/media_studio/effectcraft_scene.py` (`type: "figcraft"` / `type: "vectorcraft"`)
- Modify: `src/media_studio/effectcraft_svg.py` (preserve multi-shape stroke/fill separation on `extrusion` when `preserve_shape_colors=True`)
- Create: `tests/test_figcraft_vectorcraft.py`

- [ ] **Step 1: Write failing unit tests for `figcraft.render_ui_card(...)` (`--no-system-fonts` + `render`/`export` + Light/Dark design variable sync from `project.yaml`) and `vectorcraft.render_vector_asset(...)` (`run --cmd/--commands --export`, `--safe-mode`, isolated shape groups for EffectCraft `edit.pasteSvg`)**
- [ ] **Step 2: Run tests to confirm failure (`ImportError`)**
- [ ] **Step 3: Implement `figcraft.py`, `vectorcraft.py`, `effectcraft_scene` layer dispatch, and multi-shape `extrusion` guard in `effectcraft_svg.py`**
- [ ] **Step 4: Run `pytest tests/test_figcraft_vectorcraft.py tests/test_effectcraft_3d_svg.py -q` + live `figcraft-cli --version` / `vectorcraft-cli --version` smoke check**

---

### Task 11: Parametric Blender 3D Device Rigs & Refractive Glass (`stage_3d.py`)

**Files:**
- Modify: `src/media_studio/stage_3d.py`
- Modify: `src/media_studio/promo_v2.py`
- Modify: `tests/test_stage_and_typography_3d.py`

- [ ] **Step 1: Write failing tests for `Stage3DSpec(preset_geometry="curved-phone-ui" | "glass-laptop-slab" | "refractive-lens-orbs", screen_texture_path=...)` verifying generated Blender Python scripts bind the UI texture and configure `IOR = 1.48` glass shaders + `f/1.8` macro DOF**
- [ ] **Step 2: Run `pytest tests/test_stage_and_typography_3d.py -v` to confirm failure**
- [ ] **Step 3: Implement parameterized geometry builders (split cleanly if `stage_3d.py` approaches 600 LOC) and wire `screen_texture_path` from HTML/FigCraft card frames in `promo_v2.py`**
- [ ] **Step 4: Run `pytest tests/test_stage_and_typography_3d.py -q` and `ruff check`**

---

### Task 12: Calibrate `media_image_quality` & `critique_palette` for Motion Graphics UI

**Files:**
- Modify: `submodules/media-mcp/media/media.py` (`quality_tier` / `image_quality`)
- Modify: `submodules/media-mcp/media/server.py` (`media_image_quality` `profile` arg)
- Modify: `src/media_studio/critique.py` (`critique_palette`)
- Modify: `tests/` in both `submodules/media-mcp` and `media-studio`

- [ ] **Step 1: Write failing tests asserting:**
  - Crisp light-mode (`mean_gray ~230`, `laplacian > 500`) and dark-mode (`mean_gray ~35`, `laplacian > 500`) SaaS UI frames return `"good"` under `media_image_quality(..., profile="ui")`
  - `critique_palette` accepts intentional `#F4F7FC` editorial light beats alongside dark `#0B1020` `brand.palette.primary` when `surface_light` / `surface_dark` or WCAG >= 4.5:1 cluster passes
- [ ] **Step 2: Run tests to observe false `"poor"` / off-palette errors**
- [ ] **Step 3: Implement `profile` parameter in `media-mcp` and multi-cluster palette matching in `src/media_studio/critique.py`**
- [ ] **Step 4: Run `pytest` and `ruff check` across both repos**

---

## Phase C (P2) — Legacy Consolidation, Monolith Splitting, Tier 2/3 Craft & Performance

### Task 13: Promo Plan v2 Schema Validation & Legacy Craft Runner Migration

**Files:**
- Create: `schemas/promo-plan-v2.schema.json`
- Modify: `src/media_studio/cli/promo.py` (`--composer v2 --validate`, `ms promo schema`)
- Modify: `src/media_studio/filmcraft.py` & `src/media_studio/effectcraft.py` (adopt `craft_adapter.py` subprocess/command helpers)
- Create / Modify: `tests/test_promo.py`

- [ ] **Step 1: Write failing tests for `schemas/promo-plan-v2.schema.json` validation (`ms promo plan --composer v2 --validate`) rejecting malformed `scene.layers` / `audio_mode` values**
- [ ] **Step 2: Run tests to verify failure**
- [ ] **Step 3: Publish `schemas/promo-plan-v2.schema.json`, add CLI `--validate` / `schema` subcommand, and delegate low-level Craft binary discovery/execution in `filmcraft.py` / `effectcraft.py` to `craft_adapter.py`**
- [ ] **Step 4: Run `pytest tests/test_promo.py tests/test_effectcraft.py tests/test_filmcraft.py -q` and `ruff check`**

---

### Task 14: Monolith Splitting & Legacy Pipeline Isolation (`< 600` LOC Ceiling)

**Files:**
- Split: `submodules/media-mcp/media/media.py` (`4,702` LOC) & `server.py` (`3,493` LOC) -> `probe.py`, `motion.py`, `rhythm.py`, `iqa.py`, `ocr.py`, `avsync.py`, `frames.py` (all `< 600` LOC)
- Split / Isolate: `src/media_studio/legacy/` (`mlt.py`, v1 `promo` helpers) and modularize `promo.py` (`2,219` LOC), `effectcraft.py` (`2,047` LOC), `svg_kit.py` (`1,725` LOC) preserving public re-exports
- Create / Modify: `scripts/check_module_loc.py` (optional CI check reporting files > 600 LOC)

- [ ] **Step 1: Snapshot existing public import surface (`media.__all__`, `promo`, `effectcraft`, `svg_kit`) with an import compatibility test**
- [ ] **Step 2: Extract domain modules under `< 600` LOC each with `Purpose` / `Data & Logic Flow` / `Key Components` headers**
- [ ] **Step 3: Run full `submodules/media-mcp` pytest + `media-studio` `verify_pipeline.py` to confirm zero import regressions**

---

### Task 15: Tier 2 & Tier 3 Craft Suite Adapters (`PhotoCraft`, `DesignCraft`, `MaterialCraft`, `TextureCraft`, `AniCraft`, `LightCraft`)

**Files:**
- Create: `src/media_studio/photocraft.py` (`< 200` LOC)
- Create: `src/media_studio/designcraft.py` (`< 200` LOC)
- Create: `src/media_studio/materialcraft.py` (`< 200` LOC)
- Create: `src/media_studio/texturecraft.py` (`< 200` LOC)
- Create: `src/media_studio/anicraft.py` (`< 200` LOC, gated behind `experimental=True`)
- Create: `src/media_studio/lightcraft.py` (`< 200` LOC, optional photo/RAW color-grading pass)
- Modify: `src/media_studio/cli/design.py`, `src/media_studio/cli/three_d.py`, `src/media_studio/effectcraft_scene.py`
- Create: `tests/test_craft_tier2.py`

- [ ] **Step 1: Write failing unit tests for all six adapters via `CraftAppAdapter` (PSD/thumbnail layers, PDF/X-4 editorial layout, 16-bit PBR map synthesis, GLB/USD baking, experimental AniCraft SVG shape-tween export to `apng`/`webp`/PNG-seq, and LightCraft `develop.set` + `render`) + graceful `UnavailableError` when missing**
- [ ] **Step 2: Run tests to verify failure**
- [ ] **Step 3: Implement the six thin `CraftAppAdapter` modules and wire optional `--backend` hooks in `ms design` / `ms 3d` / `effectcraft_scene`**
- [ ] **Step 4: Run `pytest tests/test_craft_tier2.py -q` and live smoke checks (`--version` / `commands`) against all six installed binaries (`photocraft-cli`, `designcraft-cli`, `materialcraft-cli`, `texturecraft-cli`, `anicraft-cli`, `lightcraft-cli`)**

---

### Task 16: 60 fps Render Speed, Single-Pass Export & Promo v2 Review Parity

**Files:**
- Modify: `src/media_studio/promo_v2.py` (beat-level content-hash cache for `custom_scene` + parallel pre-renders + single-pass BT.709 export + `.ecproj` persistence under `out/promo/ecproj/`)
- Modify: `src/media_studio/promo_v2_filmcraft.py` (direct BT.709 color tags on export)
- Modify: `src/media_studio/effectcraft_3d.py` & `src/media_studio/effectcraft_svg.py` (`render_fps: float | None = None` defaulting to `fps`; clamp SVG trim end inside `duration`)
- Modify: `src/media_studio/library_bootstrap_assets.py`, `library_bootstrap_audio.py`, `cli/library.py`, `sources/wikimedia.py`, `promo.py` (`qc_promo` telemetry)
- Modify: `tests/test_promo_v2.py`, `tests/test_library_bootstrap.py`, `tests/test_effectcraft_3d_svg.py`

- [ ] **Step 1: Write failing tests covering:**
  - `render_promo_v2` skipping unchanged cached `custom_scene` beats on second render and persisting `.ecproj` under `out/promo/ecproj/`
  - `render_3d_card_scene(..., fps=60.0)` / `render_svg_assembly_comp(..., fps=60.0)` inheriting `render_fps == 60.0` and trim end `<= duration`
  - `library_bootstrap` registering `data/luts/*.cube`, tagging Iconify icons with true `MIT`/`ISC` SPDX, normalizing synth BGM to `-16.0 LUFS` with `<mood>` tags, accepting CSV `--category svg,bgm`, and `wikimedia.search(..., prefer_svg=True)`
- [ ] **Step 2: Run targeted tests to verify failures**
- [ ] **Step 3: Implement caching, bounded concurrency, FilmCraft single-pass export tags, `.ecproj` saving, bootstrap parity fixes, and `qc_promo` `engine_version` / `render_path` reporting**
- [ ] **Step 4: Run `pytest tests/test_promo_v2.py tests/test_library_bootstrap.py tests/test_effectcraft_3d_svg.py -q` and `ruff check`**

---

### Task 17: Documentation, `ms doctor` Alignment & E2E PulseFlow Regression Benchmark

**Files:**
- Modify: `docs/ARCHITECTURE.md` (replace generic web-API template with actual `media-studio` + Storytold Craft + Blender + `media-mcp` architecture)
- Modify: `README.md` (reflect Promo v2 EffectCraft + FilmCraft as primary video path alongside legacy MLT notes)
- Modify: `src/media_studio/tools.py` & `~/.config/opencode/media-engines.json` (sync installed `filmcraft >= 0.21.0`, `effectcraft >= 0.26.0`, and optional Craft Suite checks)

- [ ] **Step 1: Update `docs/ARCHITECTURE.md`, `README.md`, and `tools.py` engine baselines**
- [ ] **Step 2: Run full repository verification:**
  - `python3 scripts/verify_pipeline.py` (expect `exit=0`, zero `utcnow()` warnings)
  - `python3 scripts/sync_backlog_status.py --check` (expect `exit=0`)
  - `ms doctor --deep` (expect `0` engine failures)
- [ ] **Step 3: Re-run `pulseflow-promo` E2E regression benchmark (`1920x1080@60fps` + `9:16`) and verify:**
  - `ms promo qc` PASS (`-14.0 +/- 0.5 LUFS`, `<= -1.5 dBTP`, `LRA >= 3.0 LU`)
  - `ms promo critique` exits `0` cleanly (zero `avsync`, `image_quality`, or `palette` false positives)
  - Gate 1 `storyboard.png` matches `1920x1080` framing 1:1
  - `.fcproj`, `.ecproj`, and `.scraft` artifacts persist with valid media references and cached re-render finishes faster than baseline (`< 180s` incremental)


