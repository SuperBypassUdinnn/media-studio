# Promo v2 Composer, SVG-First Asset Pipeline & Production Library Design

**Date:** 2026-11-19
**Status:** Approved via `grill-me` (2 rounds)
**Target Repo:** `media-studio`

---

## 1. Problem Statement & Architectural Shift

`promo.py` v1 renders isolated 2D beat clips (mostly Playwright HTML cards + flat EffectCraft text overlays), spawns generative AI video (`Veo 3.1 Lite`) for B-roll by default, relies heavily on voiceover pacing, and stitches outputs linearly through FFmpeg `xfade` and `amix`. It leaves the repository's local asset library empty (`0` registered assets), underuses `effectcraft-cli` (`advanced3D`, `edit.pasteSvg`, `calc_spring`), and bypasses FilmCraft (`.fcproj`) as the master NLE timeline.

Promo v2 establishes a professional NLE-first architecture:

1. **EffectCraft + FilmCraft as Primary Composers**: External tools (`svg_kit`, `Playwright`, `Blender 5.3`, `ms gen` image/cutout) produce modular components; **EffectCraft** (`advanced3D` + `edit.pasteSvg` + physics keyframes) authors motion/3D/vector assemblies, and **FilmCraft** (`.fcproj`) handles final multi-track video/audio composition, mixing, and mastering.
2. **SVG-First Asset Acquisition**: Local library -> external SVG search (`iconify` + `wikimedia` SVG) -> external PNG traced to layered SVG via `vtracer` -> last-resort solid-background image generation (`google_flow` Nano Banana Pro) keyed and traced to SVG (for icons/vectors) or kept as RGBA PNG (for photoreal/glass UI elements).
3. **Strict AI Video Generation Guardrails**: Disabled by default in motion-driven promotional pipelines; permitted only when explicitly requested as (a) a single-object solid-background clip for keying into an overlay layer, or (b) a narrative/educational scene when local/stock search finds no match.
4. **Dual Audio Modes (`vo+bgm` and `bgm-only`)**: Support beat-locked, VO-free promotional edits driven by `librosa` rhythm grids (`beats` / `downbeats`), layered luxury SFX (riser lead-ins -> downbeat impact/sub-drops -> UI tactile clicks/shimmers), EQ/reverb shaping, and transient-aware ducking.
5. **Populated Production Library**: Bootstrap `~/.local/share/media-studio/library/` across all 4 asset categories (CC0/MIT SVG icons, 5-10 full-length CC0 BGM tracks, +40 expanded SFX, +15 commercial `.cube` LUTs).

---

## 2. Architecture & Component Boundaries

All new Python modules under `src/media_studio/` MUST stay strictly under **600 lines**, pass `ruff check` / `ruff format --check`, and carry top-of-file architecture headers (`Purpose`, `Data & Logic Flow`, `Key Components`).

### 2.1 Production Library Bootstrap (`library_bootstrap.py`)

Populates `~/.local/share/media-studio/library/` via `library.register_asset` (idempotent by `sha256` / asset name) and exposes `ms library bootstrap`:

- **SVG Icon Pack**: Curates & indexes >= 100 clean CC0/MIT vector icons (Lucide / Tabler icon sets + core geometric UI primitives) as `.svg` files (`type="image"`, tags `["svg", "icon", ...]`).
- **BGM Pack**: Stages 6-10 full-length (`>= 30s`) CC0/Public-Domain instrumental tracks (sourced from Wikimedia Commons / Internet Archive CC0 music or verified lossless CC0 synthesis/stems when offline) with precomputed BPM/beat metadata (`type="audio"`, tags `["bgm", "cc0", <mood>]`).
- **SFX Pack Expansion**: Expands bundled/library SFX to >= 65 total WAV assets covering UI micro-clicks, glass taps, magnetic snaps, metallic shimmers, reverse risers, sub-drops, cinematic sweeps, and ambient beds (`type="audio"`, tags `["sfx", <layer>]`).
- **LUT Pack Expansion**: Generates and validates >= 15 additional 33x33x33 `.cube` LUTs (clean SaaS tech contrast, indigo-cyan glass, luxury obsidian-gold, warm skin studio, crisp editorial mono, etc.) registered with `type="preset"`, tags `["lut", "cube", ...]`.

### 2.2 SVG-First Search & Fallback Pipeline (`sources/iconify.py`, `sources/wikimedia.py`, `search.py`, `svg_acquire.py`)

1. **`sources/iconify.py`**: Keyless client querying `https://api.iconify.design/search` across permissive vector sets (`lucide`, `tabler`, `solar`, `ph`, `heroicons`) returning direct `.svg` URLs (`https://api.iconify.design/<prefix>/<icon>.svg`) with verified MIT/Apache-2.0/CC0 license metadata (`KINDS = ("image", "svg")`).
2. **`sources/wikimedia.py`**: Add `svg` support (`filetype:drawing` / `mime:image/svg+xml`) for `kind="svg"` and optionally include SVG hits when `prefer_svg=True`.
3. **`search.py`**: Support `SEARCH_KINDS = ("image", "video", "audio", "music", "svg")` and `--format svg` preference in `rank_candidates` so vector `.svg` results rank ahead of bitmaps when vector assets are requested.
4. **`svg_acquire.py`**: Implements `acquire_svg_asset(query, dest_dir, ...) -> SvgAcquireResult`:
   - Step 1: Query local library (`type="image"`, `tags=["svg", ...]`).
   - Step 2: Query external SVG sources (`iconify`, `wikimedia`).
   - Step 3: Query external PNG (`wikimedia`, `openverse`), strip solid/flat background via `cutout` / ImageMagick if needed, and trace with `svg_kit.trace(..., engine="vtracer", mode="color")`.
   - Step 4 (explicit fallback): Generate solid-background PNG via `google_flow` (`Nano Banana Pro`), remove background, and trace via `svg_kit.trace`.
   - *Raster preservation rule*: Complex photorealistic shots or glassmorphic screenshots are NOT forced through `vtracer`; they remain clean RGBA `.png` assets for 3D plane manipulation.

### 2.3 Hybrid 3D, Physics Motion & SVG Assembly (`effectcraft_3d.py`, `effectcraft_svg.py`)

- **`effectcraft_3d.py`**:
  - Builds native EffectCraft `.ecproj` compositions with `renderer: "advanced3D"`, `motionBlurSamples: 16`, `adaptiveSampleLimit: 128`, and composition/layer `motionBlur: true`.
  - Adds a 3D physics keyframe sampler using `calc_spring()` + smooth cubic-bezier easing (`keys.interpolation` `continuousBezier` / `keys.velocity`) across `position` (`[x, y, z]`), `scale` (`[sx, sy, sz]`), `rotationX`, `rotationY`, `rotationZ`, `orientation`, and `opacity`.
  - Provides camera rig helpers (`layer.newCamera` twoNode + `orbit`/`dolly`/`pan`/`dof`) and PBR/accent lighting (`layer.newLight` Spot/Ambient/Environment) plus `ec.generate.cclightsweep` and `ec.stylize.glow` polish.
  - Adds `apply_solid_key()` wrapping `ec.key.linearcolor` + `ec.key.advancedspill` for solid-background image/video layers.
- **`effectcraft_svg.py`**:
  - Wraps `effectcraft-cli` `edit.pasteSvg` to convert `.svg` markup directly into editable EffectCraft Shape Layers.
  - Supports multi-part vector assembly/disassembly: `layer.addShapeItem` (`trim` path reveal, `frontColor`/`bevelColor`/`sideColor` 3D extrusion in `advanced3D`) and staggered spring entrance keyframes per group/layer.
- **Blender 5.3 Hybrid Routing**:
  - EffectCraft `advanced3D` handles 3D tilted UI cards, extruded SVG shapes, kinetic 3D typography, light sweeps, and camera motion.
  - Blender 5.3 (`stage_3d.py`) is triggered only when a scene specifies `engine="blender"` / `model_path` (`.glb`/`.fbx`) / refractive glass or volumetric 3D product stage; its rendered RGBA/ProRes pass is imported directly into the EffectCraft/FilmCraft timeline.

### 2.4 AI Video Generation Guardrail (`promo_gen_policy.py`)

Centralizes video generation eligibility via `validate_video_gen_request(...)`:
- **Motion-first promo modes** (`motion-html`, `3d-motion`, `bgm-only`): `Veo 3.1 Lite` video generation is **blocked by default** (`estimated_gen_calls = 0`).
- **Two explicit allowances**:
  1. `gen_mode == "solid_object"`: single-object generation with enforced solid chroma background prompt for downstream keying into a timeline overlay layer.
  2. `gen_mode == "narrative_scene"` under `promo_style in ("narrative", "education", "storytelling")` when local library and stock search yield no match.

### 2.5 Beat-Locked Audio, Layered SFX & FilmCraft Master (`promo_music_sfx.py`, `promo_v2.py`)

- **`PromoPlan` additions**: `audio_mode` (`"vo+bgm"` | `"bgm-only"`), `promo_style` (`"motion"` | `"narrative"` | `"education"` | `"storytelling"`), `beat_grid` (optional BPM/beats/downbeats metadata), and per-beat `camera_move`, `card_3d` (`rx`, `ry`, `z_depth`, `light_sweep`), `svg_assets`, and `sfx_layers`.
- **`promo_music_sfx.py`**:
  - Runs `audio.analyze_rhythm(bgm_path)` to extract `bpm`, `beats`, `downbeats`, and energy `sections`.
  - `snap_beats_to_music()`: aligns promo beat durations/boundaries to exact musical bar/downbeat timestamps (`quantized` to frame boundaries).
  - `build_layered_sfx_cues()`: schedules multi-layered SFX per beat transition and intra-beat 3D card/SVG action:
    - Pre-impact `reverse-vacuum-riser` (`lead_in_sec`) landing on the downbeat.
    - Downbeat impact pair (`crystalline-impact-hit` + `sub-drop-40hz`).
    - Card tilt / SVG assembly / click micro-foley (`magnetic-cap-click`, `silk-cloth-sweep`, `metallic-gleam-shimmer`, `glass-crystal-resonance`).
  - Applies audio polish (sub-bass reinforcement, subtle transition stereo reverb/EQ via FFmpeg/EffectCraft/FilmCraft, transient ducking of BGM around heavy impacts/VO, and final `-14.0 LUFS` / `-1.5 dBTP` limiting).
- **`promo_v2.py` (EffectCraft -> FilmCraft Master Pipeline)**:
  - Orchestrates component renders (EffectCraft `advanced3D` + `pasteSvg` comps, Playwright high-DPI transparent 3D-ready UI cards, optional Blender 3D mesh pass) -> builds a native **FilmCraft `.fcproj`** timeline (`V1` backdrop/stage, `V2` 3D cards & SVG assemblies, `V3` kinetic 3D titles/captions, `A1` VO if `vo+bgm`, `A2` BGM with EQ/ducking, `A3` layered SFX) with native FilmCraft transitions (`flip_motion`, `spin_3d`, `light_sweep`, `whip`) -> exports dual-aspect `16:9` and `9:16` deliverables via `filmcraft-cli` (with FFmpeg BT.709 color compliance + LUFS verification).

---

## 3. Verification & Benchmark Project

After all implementation tasks pass unit tests (`pytest`), linting (`ruff`), and `verify_pipeline.py --fast`:
1. Create a brand-new No-VO SaaS Promo v2 test project at `~/Projects/novapulse-promo-v2` (`audio_mode="bgm-only"`, `promo_style="motion"`, `fps=60`, `0` AI video generation calls).
2. Combine visual/motion grammar from both user references:
   - *SberBank* style: 3D perspective card tilt/fan, tactile glass cards, crisp foley clicks, responsive `9:16` framing.
   - *Supahub* style: obsidian-indigo aurora, bold kinetic 3D typography, SVG feature assembly, beat-locked `16:9` flow.
3. Render `master-16x9.mp4` and `reel-9x16.mp4` through EffectCraft -> FilmCraft, verify with `ms promo qc`, `ms promo critique`, `media_motion`, `media_avsync`, `media_frames`, and compare side-by-side against both reference videos.
