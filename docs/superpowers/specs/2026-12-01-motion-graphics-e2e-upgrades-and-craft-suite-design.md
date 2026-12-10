# Motion Graphics E2E Upgrades & Storytold Craft Suite Integration Design

**Date:** 2026-12-01
**Status:** Proposed (derived from `docs/notes/e2e-motion-graphics-evaluation-2026-12-01.md`)
**Target Repos:** `media-studio` (primary) and `submodules/media-mcp` (sibling analytics fixes)

---

## 1. Problem Statement & Evaluation Context

A blind end-to-end promotional video evaluation (`pulseflow-promo`, 22.55 s, 1920x1080 @ 60 fps, `composer: "v2"`) documented in `docs/notes/e2e-motion-graphics-evaluation-2026-12-01.md` confirmed that `media-studio` + `media-mcp` already deliver broadcast-grade mastering (`-14.03 LUFS`, `-1.78 dBTP`, BT.709 compliance) and editable NLE interchange (`.fcproj`, `.ecproj`, `.otio`, REUSE `.license` sidecars). However, benchmarking against two commercial SaaS/app promos (**Supahub** and **Sberbank Online**) plus a repository audit uncovered three gaps:

1. **Trust & Correctness Defects (P0):** Eleven runtime, statistical, and contract bugs undermine automated verification and authoring parity — notably `media_avsync` failing dense upbeat tracks whenever `baseline_share > 0.85`, `ms assets pull` rejecting `svg` searches, `promo_storyboard.py` framing `960x540` previews with unscaled 1080p camera-Z/card dimensions, `media_frames` label cache collisions, and `datetime.utcnow()` deprecation floods.
2. **Motion & Audio Craft Ceilings (P1):** Promo v2 isolates each beat into an independent `.ecproj` clip (preventing continuous infinite-canvas morphing), captures HTML UI cards as frozen PNG stills (`render_html_still_png`), restricts Blender `stage_3d.py` to a hardcoded `luxury-perfume-flacon` primitive, and over-stacks 38 luxury SFX cues (`LRA 1.1 LU`) without using the locally installed Tier 1 Storytold Craft CLIs (`soundcraft-cli 0.21.0`, `figcraft-cli 0.19.0`, `vectorcraft-cli 0.25.1`).
3. **Architectural & Performance Debt (P2):** Overlapping video/promo paths (`promo.py` 2,219 LOC, `effectcraft.py` 2,047 LOC, `svg_kit.py` 1,725 LOC, `media-mcp/media/media.py` 4,702 LOC), distinct CLI dialects across the locally installed Tier 2/3 Craft suite (`photocraft-cli 0.23.1`, `designcraft-cli 0.22.0`, `materialcraft-cli 0.4.1`, `texturecraft-cli 0.6.1`, `anicraft-cli 0.3.0`, `lightcraft-cli 0.22.0`), slow 60 fps render turnaround (~385 s for 22.5 s) from double H.264/triple `loudnorm` passes and missing per-beat cache hits, and stale boilerplate documentation (`docs/ARCHITECTURE.md`, `README.md`).

All media-relevant Storytold Craft Suite binaries listed in this specification are verified installed under `/usr/bin/` on the local workstation (`soundcraft-cli 0.21.0`, `figcraft-cli 0.19.0`, `vectorcraft-cli 0.25.1`, `photocraft-cli 0.23.1`, `designcraft-cli 0.22.0`, `materialcraft-cli 0.4.1`, `texturecraft-cli 0.6.1`, `anicraft-cli 0.3.0`, and `lightcraft-cli 0.22.0`), alongside `effectcraft-cli 0.26.0` and `filmcraft-cli 0.21.0`. This design turns all 15 roadmap items (P0–P2) and the remaining non-blocking Promo v2 review items into a cohesive, phased architecture.

---

## 2. Phasing Strategy & Architectural Invariants

Work is partitioned into three sequential phases (and independent PRs per workstream) to keep every diff focused and reviewable:

| Phase | Scope | Key Outcome |
| --- | --- | --- |
| **Phase A (P0)** | Correctness, statistical calibration & critique trust | `ms promo critique`, `ms assets pull --class svg`, Gate 1 storyboards, `media_frames`, and `verify_pipeline.py` operate without false failures or warnings. |
| **Phase B (P1)** | Visual/audio craft upgrades, `craft_adapter` base & Tier 1 Craft Suite | Animated HTML video layers, `continuous_world` transitions, shared `craft_adapter.py` driver, `SoundCraft` / `FigCraft` / `VectorCraft` pipelines, parametric 3D Blender UI rigs, UI-aware IQA/palette checks. |
| **Phase C (P2)** | Monolith splits, Tier 2/3 Craft Suite & performance | `< 600` LOC modules, JSON Schema validation for `promo-plan` v2, `PhotoCraft` / `DesignCraft` / `MaterialCraft` / `TextureCraft` / `AniCraft` / `LightCraft` adapters, single-pass export + beat caching, synchronized docs. |

### Non-Negotiable Invariants
- **Module Ceiling:** Every new or refactored Python file under `src/media_studio/` and `submodules/media-mcp/media/` MUST remain strictly under **600 lines**, include a top-of-file architecture header (`Purpose`, `Data & Logic Flow`, `Key Components`), and pass `ruff check` / `ruff format --check`.
- **Submodule Isolation:** Changes inside `submodules/media-mcp/` MUST be committed and reviewed in the `media-mcp` repository separately from `media-studio`, with `media-studio` advancing the submodule pointer only after `media-mcp` tests pass.
- **License & Generative Guardrails:** Preserve REUSE `.license` sidecars, keep `allow_keyless=False` on generative image/video providers, and restrict `storytold` integrations to media-production Craft apps (explicitly excluding `craft-anything-cli` reverse-engineering/rebuild tooling, `WordCraft`, `GridCraft`, `PdfCraft`, `CADCraft`, `StencilCraft`, `DeckCraft`, and `AutoCraft`).
- **Clean Text:** All code, schemas, documentation, and commit messages remain formal technical English with zero emojis or decorative icons.

---

## 3. Phase A (P0): Correctness, Statistical Calibration & Critique Trust

### 3.1 `media_avsync` High-Density Enrichment & Critique Cross-Check
- **Root Cause:** `submodules/media-mcp/media/media.py:2888-2895` demands `share >= max(0.5, baseline_share + 0.15)` for `"synced"`. On dense tracks (`>= 4.5` onsets/s), `baseline_share` exceeds `0.85`, making `baseline_share + 0.15 > 1.0` mathematically unreachable and emitting false `"unsynced"` verdicts.
- **Design (`submodules/media-mcp`):**
  1. Compute shuffled Monte Carlo median cut-to-onset distances alongside `baseline_share` inside `sync_check()`, deriving a normalized distance enrichment ratio and z-score (`baseline_median_distance_s`, `z_score`).
  2. When `baseline_share >= 0.80`, clamp binary saturation verdicts to `"inconclusive"` unless median distance enrichment (`baseline_median_distance_s - median_distance_s`) and circular `beat_phase` clustering (`>= 0.70` near `0.0/1.0` or `median_distance_s <= tolerance_s * 0.5`) prove alignment.
- **Design (`src/media_studio/promo_critique_checks.py`):**
  - Pass authoritative `beat_ranges` start timestamps from `out/promo/promo-render-meta.json` into `media_avsync` so visual cuts do not depend solely on optical scene-cut thresholds across soft dissolves.
  - Suppress blocking `"error"` severity when `avsync` reports `"inconclusive"` or when `baseline_share >= 0.80` with `median_distance_s <= 0.05`.

### 3.2 `ms assets pull --class svg` / Ledger Parity
- **Design (`src/media_studio/ledger.py`, `src/media_studio/cli/assets.py`):**
  - Keep physical disk directories cleanly under `ASSET_CLASSES` (`"3d"`, `"video"`, `"audio"`, `"music"`, `"design"`) while adding `"svg": "design"` to `STAGING_CLASS_FOR_KIND` and accepting `--class svg` on `ms assets pull` (mapped automatically to `design`, storing files under `assets/design/*.svg` with valid REUSE `.license` sidecars).

### 3.3 Gate 1 Storyboard 1:1 Framing Parity
- **Root Cause:** `src/media_studio/promo_storyboard.py:92-109` calls `render_custom_scene_frame(..., width=640, height=360)` while `effectcraft_scene` uses unscaled 1080p pixel card sizes (`1240x740`) and camera Z (`-1350`), producing ~2x zoomed storyboards.
- **Design:**
  - Render `effectcraft_scene` storyboard stills at canonical deliverable aspect (`1920x1080` for `16:9`, `1080x1920` for `9:16`) and apply an EffectCraft output downscale (`scale=0.5` / `max_side=960`) or proportional `camera_z` and `card_width`/`card_height` scaling inside `effectcraft_scene.render_custom_scene_frame` so Gate 1 `storyboard.png` frames match final 1080p/1920p composition 1:1.

### 3.4 `media_frames` Label Cache Isolation, Overlay Restraint & Concurrency
- **Design (`submodules/media-mcp/media/server.py`, `media.py`):**
  1. Key individual frame filenames by timestamp, label flag, and edge (`f"{_file_stamp(t)}_l{int(bool(labels))}_e{edge}.png"`) so `labels=False` never overwrites or collides with `labels=True` artifacts.
  2. Replace oversized top-left `drawtext` burn-ins with a compact bottom-right translucent dark pill badge (`fontsize = max(14, int(edge * 0.016))`) so headlines and corner icons remain unobstructed.
  3. Guard `_frames_work` shared temp extraction/conversion buffers with per-call unique subdirectories (`tempfile.mkdtemp`) so concurrent `media_frames` requests do not race.

### 3.5 `datetime.utcnow()` Elimination & Engine Pin Parity
- **Design (`src/media_studio/library.py`):** Replace `datetime.utcnow().isoformat() + "Z"` (`library.py:173`) with `datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")` to eliminate the 654 pytest deprecation warnings. Keep `~/.config/opencode/media-engines.json` and `ms doctor` checks aligned with installed `/usr/bin/filmcraft-cli` (`0.21.0`) and `/usr/bin/effectcraft-cli` (`0.26.0`).

---

## 4. Phase B (P1): Visual & Audio Craft Upgrades + Tier 1 Craft Suite

### 4.1 Live Animated HTML Video Layers Inside `effectcraft_scene`
- **Design (`src/media_studio/effectcraft_scene.py`, `html_motion.py`):**
  - Extend `layer` spec for `type: "card"` / `"html_video"` with optional `animate_html: bool = False` (or explicit `html_duration`).
  - When `animate_html=True`, capture an alpha ProRes 4444 `.mov` via `html_motion.render_html_motion(..., transparent=True)` driving `window.__msSeek(t)` across the beat duration instead of `render_html_still_png`.
  - Import the `.mov` into EffectCraft `advanced3D` (`file.import`, `threeD: true`, `motionBlur: true`, `acceptsLights: false`) with start-time alignment so scrolling SaaS lists, expanding drawers, and live charts animate *inside* tilting 3D frames.

### 4.2 Continuous Multi-Beat World & Portal Bridge Mode (`continuous_world`)
- **Design (`src/media_studio/promo_v2.py`, `effectcraft_scene.py`):**
  - Add an opt-in `PromoPlan.continuous_world: bool = False` (and `beat.world_group: str | None`) allowing adjacent beats sharing a `world_group` to compile into a **single multi-beat `.ecproj` master composition** instead of cut-isolated clips on FilmCraft V1.
  - Add a reusable `portal_wipe` transition layer generator (vector 4-point sparkle / rounded mask scaling from `0%` to `320%` across a beat boundary) so light and dark studios morph across seams continuously, matching Supahub's portal transitions.

### 4.3 Shared `craft_adapter.py` Driver Foundation (Prerequisite for Craft Suite)
- **Design (`src/media_studio/craft_adapter.py`):**
  - Build a shared Craft CLI/MCP runner (`CraftAppAdapter` + `CraftCliDialect`) before adding individual Tier 1–3 wrappers so every app module stays thin (`~100–250` LOC) with zero duplicated subprocess/path plumbing.
  - Handle binary discovery (`shutil.which` + `~/.local/opt`), `--version` probing, `commands --json` capability inspection, `--control <port>` bridge targets, `--automation-read-root`/`--automation-write-root` (or `--read-root`/`--write-root`) sandboxing, and **dialect-aware script execution** matching the verified binaries on disk:
    - `soundcraft-cli` (`script <file>` with `ID JSON` lines, `run`, `convert`, `info`; `.scraft` project files)
    - `figcraft-cli` (`run` step script, `render`, `export`, `--no-system-fonts`; `.figcraft` project files)
    - `vectorcraft-cli` (`run --cmd ID [--params JSON]` / `--commands FILE`, `--export`, `--scale`, `--safe-mode`; `.vcraft`/`.svg`)
    - `photocraft-cli` (`run`, `serve` JSON-lines daemon, `convert`, `batch`; `.pcraft`/`.psd`)
    - `designcraft-cli` (`run --cmd ID[=JSON]`, `--export`, `commands [FILTER]`)
    - `materialcraft-cli` & `texturecraft-cli` (`run <input> <command-id> [params-json] -o <out>`; `.sbs`/`.tcraft`)
    - `anicraft-cli` (`run` JSON array `[{"cmd": ..., "params": ...}]`, `exec`, `render-seq`, `apng`, `webp`, `export`)
    - `lightcraft-cli` (`run [--import PATH] [--script FILE|-] COMMAND key=value...`, `render <IN> -o <OUT>`)

### 4.4 `SoundCraft` (`v0.21.0`) Integration & Audio Profile De-Coupling
- **Design (`src/media_studio/soundcraft.py`, `promo_music_sfx.py`, `audio.py`):**
  1. **Audio Profiles & Density Cap (`promo_music_sfx.py`):** Refactor `build_luxury_sfx_cues` into profile-driven `build_sfx_cues(..., profile="minimal-saas")` supporting `"minimal-saas"`, `"luxury-cinematic"`, `"kinetic-amv"`, and `"none"`. Enforce a configurable cue density ceiling (`max_cues_per_sec: float = 1.2`) and target loudness range (`LRA >= 3.0 LU`, eliminating the `38 cues / 22.5 s` `LRA 1.1 LU` brickwall).
  2. **Unified Tempo & Beat Grid (`audio.py`):** Reconcile `audio.analyze_rhythm()` with `media-mcp`'s `rhythm/` octave-disambiguation heuristic (preferring `120–175 BPM` energy alignment over half-time sub-harmonics) so `snap_beats_to_music` and `media_avsync` agree on BPM (`161.5 BPM`), plus add `snap_to_music: bool = True` opt-out per plan/beat.
  3. **`soundcraft-cli` Multitrack DAW Backend (`soundcraft.py`):** Drive `/usr/bin/soundcraft-cli` (`v0.21.0`) via `CraftAppAdapter` (`script` / `run` / `convert`) to synthesize original UI pops/risers/melodic stingers via SoundCraft's built-in plugins/synths, configure BGM/SFX/VO bus routing with compressor sidechain + send reverb + breakpoint automation, bounce discrete stems + master WAV, and persist an editable `.scraft` session alongside `.fcproj`/`.ecproj`.

### 4.5 `FigCraft` (`v0.19.0+`) & `VectorCraft` (`v0.25.2+`) Integrations
- **Design (`src/media_studio/figcraft.py`, `vectorcraft.py`, `effectcraft_scene.py`, `promo_v2.py`):**
  1. **`FigCraft` UI Card Pipeline (`figcraft.py`):** Drive `/usr/bin/figcraft-cli` (`v0.19.0+`, verified up to `v0.20.0`, with `--no-system-fonts` option for reproducible CI renders) via `CraftAppAdapter` to instantiate componentized SaaS UI cards from `project.yaml` brand palette/typography tokens mapped to `Light`/`Dark` design variable modes, exporting overflow-free `2x` PNG (`figcraft-cli render`) or layered SVG (`figcraft-cli export`/`convert`) without Playwright startup cost. Support `type: "figcraft"` inside `effectcraft_scene` and `promo_v2`.
  2. **`VectorCraft` Vector & Mask Pipeline (`vectorcraft.py`):** Drive `/usr/bin/vectorcraft-cli` (`v0.25.2+`, verified up to `v0.25.3`, honoring `--safe-mode` and `--automation-read-root`/`--automation-write-root`) via `CraftAppAdapter` to author multi-artboard SVGs, Pathfinder boolean portal shapes, gradient meshes, and isolated stroke/fill SVG sub-layers safe for EffectCraft `edit.pasteSvg` (`extrusion` + `front_color` without flattening nested shapes). Support `type: "vectorcraft"` in `promo_v2` / `ms design` as a modern alternative to `svg_kit.py`.

### 4.6 Parametric 3D Hybrid Device & Refractive Glass Stages
- **Design (`src/media_studio/stage_3d.py`):**
  - Extend `Stage3DSpec.preset_geometry` beyond `"luxury-perfume-flacon"` with three SaaS/product presets: `"curved-phone-ui"`, `"glass-laptop-slab"`, and `"refractive-lens-orbs"`.
  - Accept an optional `screen_texture_path: Path | None` (populated from `html_motion` / `figcraft` renders) bound as an emissive/glossy shader texture on deformed Blender 5.3.0 (`Cycles`/`EEVEE`) display geometry with physical glass IOR refraction (`IOR = 1.48`) and shallow `85mm` `f/1.8` macro DOF.

### 4.7 UI-Calibrated `media_image_quality` & Multi-Cluster `critique_palette`
- **Design (`submodules/media-mcp/media/media.py`):** Add `profile: Literal["photo", "ui", "auto"] = "photo"` to `image_quality()` (`media_image_quality`), adjusting luminance/contrast thresholds for `"ui"` so crisp `#F4F7FC` light-mode and `#0B1020` dark-mode UI renders are graded on sharpness, clipping, and legibility rather than photographic exposure bands (`40..210`).
- **Design (`src/media_studio/critique.py`):** Upgrade `critique_palette` (`critique.py:159-212`) to compare each keyframe against the full declared surface cluster (`primary`, `secondary`, `surface_light`, `surface_dark`, plus `#F4F7FC` / `#0B1020` editorial inversion when WCAG contrast >= 4.5:1 holds) instead of failing light-mode beats whenever `brand.palette.primary` is dark.

---

## 5. Phase C (P2): Pipeline Consolidation, Monolith Splits, Tier 2/3 Craft & Performance

### 5.1 Legacy Consolidation, Craft Migration & Schema Validation
- **Legacy Refactor onto `CraftAppAdapter`:** Refactor `filmcraft.py` and `effectcraft.py` incrementally onto `craft_adapter.py` subprocess/command primitives without changing existing public signatures.
- **Pipeline Consolidation & Schema Validation:**
  - Isolate legacy MLT/v1 helpers (`mlt.py`, `promo.py` v1 render paths) under `src/media_studio/legacy/` with thin re-exports for backward compatibility, keeping active modules under `< 600` LOC (`promo.py` 2,219 LOC, `effectcraft.py` 2,047 LOC, `svg_kit.py` 1,725 LOC split cleanly into focused sub-modules).
  - Publish `schemas/promo-plan-v2.schema.json` covering `PromoPlan` v2 (`composer: "v2"`, `audio_mode`, `promo_style`, `continuous_world`, `sfx_profile`, `beat_grid`, `scene` schema: `stage`, `lights`, `camera`, `layers[]`, `text_animator`, `color_sweep`, `color_wave`) and expose `ms promo plan --composer v2 [--validate]` + `ms promo schema`.
- **`media-mcp` Modularization (`submodules/media-mcp/media/`):**
  - Split `media.py` (4,702 LOC) and `server.py` (3,493 LOC) into domain modules (`probe.py`, `motion.py`, `rhythm.py`, `iqa.py`, `ocr.py`, `avsync.py`, `frames.py`) strictly under `< 600` LOC each, keeping `media/__init__.py` and MCP tool signatures 100% backward-compatible.

### 5.2 Tier 2 & Tier 3 Craft Suite Adapters (`PhotoCraft`, `DesignCraft`, `MaterialCraft`, `TextureCraft`, `AniCraft`, `LightCraft`)
All six binaries are installed locally under `/usr/bin/` and implement thin domain modules (`< 200` LOC each) on top of `craft_adapter.py`:
- **`photocraft.py` (`v0.23.1`) & `designcraft.py` (`v0.22.0`) (`ms design`):** Optional non-destructive raster layer-style/PSD compositing (`PhotoCraft`, `run`/`serve`/`convert`) for thumbnails/covers and multi-column editorial posters/lookbooks (`DesignCraft`, PDF/X-4 + PNG export).
- **`materialcraft.py` (`v0.4.1`) & `texturecraft.py` (`v0.6.1`) (`ms 3d`):** Procedural 16-bit PBR material synthesis (`MaterialCraft`) and mesh texture baking (`TextureCraft`, `.glb`/`.usd` output) feeding Blender 5.3.0 custom shaders in `stage_3d.py`.
- **`anicraft.py` (`v0.3.0`, experimental flag):** Shape-tween vector contour morphing from `.svg` inputs exporting lossless alpha `apng` / `webp` / PNG sequences into EffectCraft layers behind `experimental=True`.
- **`lightcraft.py` (`v0.22.0`, optional still-grading tier):** Headless photo/RAW color development (`develop.set`, 41 filmic presets, `lightcraft-cli render`) for photo-heavy campaigns or matching hero product stills to `project.yaml` brand palettes before EffectCraft/FilmCraft compositing.
- **Explicitly Out of Scope:** `craft-anything-cli` (`0.6.1`, reverse-engineering/rebuild tool), `WordCraft`, `GridCraft`, `PdfCraft`, `CADCraft`, `StencilCraft`, `DeckCraft`, and `AutoCraft`.

### 5.3 60 fps Render Speed, Single-Pass Export & Promo v2 Parity Polish
1. **Beat Caching & Parallel Pre-Render (`promo_v2.py`):**
   - Honor `compute_beat_cache_key` inside `render_promo_v2` (including `custom_scene` beats) under `out/promo/cache/` so single-beat tweaks skip unchanged beats.
   - Render independent HTML/FigCraft cards and per-beat EffectCraft clips concurrently via a bounded worker pool (`max_workers = min(4, cpu_count)` respecting GPU VRAM).
2. **Single-Pass Export (`promo_v2.py`, `promo_v2_filmcraft.py`):**
   - Pass BT.709 color tags (`bt709`, `tv`, `yuv420p`) and `-14.0 LUFS` mastering parameters directly in FilmCraft export when supported, eliminating the redundant post-export FFmpeg re-encode and triple `loudnorm` chain.
3. **Promo v2 Non-Blocking Review Follow-Ups:**
   - Persist `.ecproj` project files alongside `.fcproj` under `out/promo/ecproj/` (with valid media references).
   - Default `render_fps` in `effectcraft_3d.render_3d_card_scene` and `effectcraft_svg.render_svg_assembly_comp` to `fps` when omitted (`render_fps: float | None = None`).
   - Clamp `effectcraft_svg` trim animation completion inside `[0.0, duration]` instead of `stagger_delay + duration`.
   - Complete `library_bootstrap` parity: target `>= 100` online SVGs, register bundled `src/media_studio/data/luts/*.cube`, record accurate `MIT`/`ISC` SPDX licenses for Iconify sets, loudnorm-master synthesized BGM to `-16.0 LUFS` with `<mood>` tags, accept CSV `--category svg,bgm`, and wire `prefer_svg=True` inside `sources/wikimedia.py`.
   - Record accurate `engine_version` and `render_path` telemetry in `qc_promo` (`promo.py`) for `promo_v2` outputs.

### 5.4 Documentation & Doctor Synchronization
- Replace generic web-API boilerplate in `docs/ARCHITECTURE.md` with accurate `media-studio` + Storytold Craft + Blender 5.3.0 + `media-mcp` system topology.
- Update `README.md` to reflect `Promo v2` (EffectCraft + FilmCraft) as the primary video workflow alongside MLT legacy notes, and keep `ms doctor` / `~/.config/opencode/media-engines.json` aligned with current engine baselines (`filmcraft >= 0.21.0`, `effectcraft >= 0.26.0`, plus optional Craft Suite binary discovery).

---

## 6. Verification & Acceptance Criteria

1. **Automated Test Gates:**
   - `python3 scripts/verify_pipeline.py` (full suite + `ruff check` + `ruff format --check`) passes `exit=0` with zero `utcnow()` deprecation warnings from `library.py`.
   - `submodules/media-mcp` unit test suite passes against `media_avsync`, `media_frames`, `media_image_quality`, and modularized submodules.
   - `python3 scripts/sync_backlog_status.py --check` passes `exit=0`.
2. **Live Smoke & Schema Contracts:**
   - `ms assets search "sparkles" --class svg` followed by `ms assets pull <project> --search ... --index 1` stages `assets/design/*.svg` + `.license`.
   - `ms promo plan --composer v2 --validate` validates against `schemas/promo-plan-v2.schema.json`.
   - Live smoke tests verify installed `soundcraft-cli 0.21.0`, `figcraft-cli 0.19.0`, `vectorcraft-cli 0.25.1`, and Tier 2/3 Craft adapters (`photocraft-cli 0.23.1`, `designcraft-cli 0.22.0`, `materialcraft-cli 0.4.1`, `texturecraft-cli 0.6.1`, `anicraft-cli 0.3.0`, `lightcraft-cli 0.22.0`) via `craft_adapter.py`.
3. **E2E Regression Benchmark (`pulseflow-promo`):**
   - Gate 1 `storyboard.png` frames match `1920x1080` render framing 1:1.
   - `ms promo critique` exits `0` on `pulseflow-promo` with zero `avsync`, `image_quality`, or `palette` false positives.
   - Regenerated `master-16x9.mp4` achieves `LRA >= 3.0 LU`, `-14.0 +/- 0.5 LUFS`, `<= -1.5 dBTP`, persistent `.fcproj` + `.ecproj` + `.scraft` artifacts, and measurable speedup via per-beat caching.


