# Round 2 E2E Remediation, Native Bezier Choreography & Live-Engine Integration Design

**Date:** 2026-12-08
**Status:** Draft for Review (derived from `docs/notes/e2e-motion-graphics-evaluation-2026-12-08.md`)
**Target Repos:** `submodules/media-mcp` (lands first) and `media-studio` (primary)

---

## 1. Problem Statement & Evaluation Context

A clean-room Round 2 end-to-end production test (`vervepay-promo`, 22.29 s, dual-aspect `16:9` 1920x1080 and `9:16` 1080x1920 at 60 fps) confirmed that 8 of 11 Round 1 runtime bugs are fixed and raised cold `16:9` throughput `3.60x` (`385.0 s -> 107.03 s`; cached `60.14 s`). However, running against real installed binaries uncovered 13 concrete Round 2 defects (`R2-1` through `R2-13`) plus 3 residual Round 1 gaps:

1. **Mock-Tested Native Integrations Failing Live Binaries:** Five upgraded subsystems passed `1,185` mocked unit tests yet failed against real CLIs:
   - `continuous_world` (`effectcraft_scene_world.py`) double-offsets keyframes (`prop.addKey` `+t_offset` plus `layer.timing` `start=t_offset`), freezing Beats `>= 1` (`63.6%` static hold).
   - `type: "html_video"` encodes QuickTime `-c:v png` `.mov` clips that `effectcraft-cli 0.26.0` imports silently yet renders completely invisible.
   - `stage_3d` renders `DEVICE_RIG_PRESETS` under `BLENDER_EEVEE` without transmission, turning `PhoneCoverGlass` into an opaque gray rectangle while keeping perfume bokeh spheres behind hardware rigs.
   - `promo_v2` bounces a SoundCraft `.scraft` file yet discards its audio and leaves FFmpeg stems active (`LRA 2.40 < 3.0 LU`).
   - `ms design render --backend photocraft|designcraft` ignores `project.design.variants` with a fake `verdict: pass` on a blank canvas (`photocraft`) or crashes on flag order (`designcraft`).
2. **Monotone Diagonal/Linear Motion & Static-Hold Conflict (`R2-11`, `R2-12`, `R2-13`):** Ignoring `camera.pos`, defaulting all non-custom beats to diagonal `orbit_dolly`, leaving `camera_move: null` in `promo_planner.py`, sampling piecewise linear keys instead of native EffectCraft Bezier `keys.setEase`, and using a `pow(2*u, 0.38)` curve with a mid-beat plateau under strict `STATIC_DIFF_THRESHOLD = 2.5` forced uniform diagonal linear sweeps across every beat.
3. **Contract, Concurrency, and Hygiene Drift:** `scale_anim_for_dpr` crashes on static `[x, y, z]` lists and `promo_storyboard.py` swallows errors silently (`R2-5`); `FigCraftCardSpec(transparent=False)` fails step 0 on variable ordering (`R2-6`); `iconify` omits SPDX attribution (`R2-8`); concurrent `media_image_quality` crashes `libsvm` BRISQUE (`R2-9`); `critique.py` checks `passed` instead of `ok` (`R2-10`); `render_path` stays `"unknown"` (`promo_v2.py`); `design.py` exceeds `600` LOC (`643` LOC) and flakes under `pytest -n auto` Inkscape D-Bus contention; and `README.md` retains stale Phase 1 MLT wording.

---

## 2. Scope, Phasing & Architectural Invariants

Work spans two coordinated tracks (`media-mcp` submodule first, then `media-studio`) partitioned into focused waves so every diff stays reviewable:

| Wave | Scope | Primary Outcome |
| --- | --- | --- |
| **Wave 1 (`media-mcp`)** | `R2-9` BRISQUE thread lock | `media_image_quality` passes concurrent MCP calls (`Promise.all`) cleanly without gateway crashes. |
| **Wave 2 (P0 Native CLI Fixes)** | `R2-1`, `R2-2`, `R2-5`, `R2-6`, `R2-11`, Inkscape isolation | `continuous_world`, `html_video` (`prores_ks`), storyboard error surfacing, static scale DPR, `camera.pos` alias, `FigCraft` opaque cards, and `xdist`-safe Inkscape queries work live. |
| **Wave 3 (Choreography & 3D)** | `R2-3`, `R2-12`, `R2-13` | Native EffectCraft Bezier easing, narrative shot choreographer, reading-hold calibration, and Cycles RGBA GPU device rigs wired into `effectcraft_scene`. |
| **Wave 4 (Design, Audio & Parity)** | `R2-4`, `R2-7`, `R2-8`, `R2-10`, `design.py` split, telemetry, docs, `@engine` suite | Variant-driven `photocraft`/`designcraft` backends + `< 600` LOC split, SoundCraft primary timeline mix, full Iconify attribution, unified critique flags/schemas, `render_path` propagation, and opt-in `@pytest.mark.engine` live smoke tests. |

### Non-Negotiable Invariants
- **Focused Scope:** Split only `src/media_studio/design.py` (`643` LOC -> `< 600` LOC by extracting `design_checks.py` with facade compatibility). Leave the other 8 unrelated `> 600` LOC modules untouched in this cycle.
- **Module Ceiling & Headers:** Every new or touched Python module under `src/media_studio/` and `submodules/media-mcp/media/` stays under **600 lines** with a top-of-file architectural header (`Purpose`, `Data & Logic Flow`, `Key Components`) and two blank lines between top-level declarations.
- **No Silent Mock Divergence:** Every native CLI dialect/codec fix includes at least one opt-in `@pytest.mark.engine` live-binary smoke test alongside offline unit tests.
- **Submodule Ordering:** Commit, review, and merge `submodules/media-mcp` before updating the submodule pointer and landing `media-studio`.

---

## 3. Wave 1 (`submodules/media-mcp`): Concurrent IQA Thread Safety

### 3.1 BRISQUE Initialization & Inference Lock (`R2-9`)
- **Root Cause:** `submodules/media-mcp/media/iqa.py:160-188` keeps a process-global `_brisque_model` (`brisque.BRISQUE()`, backed by `libsvm` C++ bindings) with neither lazy-init locking nor per-call serialization. Parallel `media_image_quality` requests inside the gateway's worker threadpool race inside `libsvm`, killing the gateway child process (`gateway child exited before responding`).
- **Design (`submodules/media-mcp/media/iqa.py`):**
  - Introduce `_BRISQUE_LOCK = threading.Lock()` protecting both lazy creation (`_brisque_model = _brisque_pkg.BRISQUE()`) and `_brisque_model.score(rgb)`.
  - Verify via a concurrent `ThreadPoolExecutor(max_workers=8)` unit test in `submodules/media-mcp/tests/test_image_quality.py` using both real `media_image_quality` frames and mocked BRISQUE scorers so thread safety is covered even in minimal environments.

---

## 4. Wave 2 (`media-studio` P0): Native CLI & Storyboard Parity

### 4.1 `continuous_world` Keyframe Clock Alignment & Camera/Stage Bridge (`R2-1`)
- **Root Cause:** `src/media_studio/effectcraft_scene_world.py:205-230` adds `+t_offset` to every `prop.addKey` timestamp while *also* emitting `layer.timing` with `start = t_offset`. EffectCraft interprets `prop.addKey` timestamps relative to `layer.timing.start` unless `timeBase: "comp"` is set, shifting beat `k >= 1` animations to `2 * t_offset` and freezing secondary beats.
- **Design (`src/media_studio/effectcraft_scene_world.py`):**
  - Keep `prop.addKey` timestamps in layer-local beat time (`0..beat_dur`, or emit `timeBase: "comp"` explicitly alongside `layer.timing` `start = t_offset, in = t_offset, out = t_offset + beat_dur`) while only shifting `layer.timing` bounds by `+t_offset`. Verify empirically against `effectcraft-cli get` and rendered frame pixel deltas across beat seams (`t > t_offset`).
  - Add a **continuous camera & background bridge** across beats sharing a `world_group`: keep a single shared composition camera (`__WorldCam`) interpolating smoothly across beat boundaries instead of resetting cameras per beat, and add a `portal_wipe_commands` background stage cross-tween (`transform/opacity` dissolve or `portal_wipe` radial expansion synced with the incoming stage background).

### 4.2 Alpha HTML Video Codec & Layer Materialization (`R2-2`)
- **Root Cause:** `src/media_studio/html_motion.py:150-167` encodes `transparent=True` clips with `-c:v png -pix_fmt rgba` inside `.mov`, which `effectcraft-cli 0.26.0` imports without error yet renders as blank transparent pixels.
- **Design (`src/media_studio/html_motion.py`):**
  - Encode `transparent=True` renders with `-c:v prores_ks -profile:v 4444 -pix_fmt yuva444p10le -vendor apl0` so EffectCraft `advanced3D` decodes RGBA frames cleanly (`type: "html_video"` and `animate_html: true`), and update `tests/test_html_motion.py` codec assertions accordingly.

### 4.3 Static Scale DPR, Storyboard Diagnostics & Camera Alias (`R2-5`, `R2-11`)
- **Root Cause:** (1) `src/media_studio/effectcraft_scene_text.py:88-102` treats any `list` passed to `scale_anim_for_dpr` as a list of keyframe dicts (`item["v"]`), raising `TypeError` on static `[x, y, 100]` vectors for high-DPI `figcraft`/`card` layers; (2) `src/media_studio/promo_storyboard.py:126` hides scene errors with `except Exception: pass`; (3) `src/media_studio/effectcraft_scene.py:407-408` reads `camera["position"]` only and drops `camera["pos"]`.
- **Design:**
  - In `scale_anim_for_dpr`, inspect element types (`isinstance(anim[0], dict)` vs numeric scalar sequence) so numeric `[sx, sy, sz]` vectors scale cleanly via `_scale_for_logical_card(anim, 1.0 / dpr)`.
  - In `promo_storyboard.py:108-128`, log custom-scene preview exceptions explicitly (never silently fall back to empty backdrop on `beat.scene` failure, or stamp a visible diagnostic note/raise when requested) and keep `camera.get("position") or camera.get("pos")` parity in `effectcraft_scene.py`.

### 4.4 `FigCraft` Opaque Variable Ordering (`R2-6`)
- **Design (`src/media_studio/figcraft.py:154-160`):** Emit `variable.createCollection`, `variable.create`, and `variable.setMode` *before* `page.setBackground({"color": bg})` so `FigCraftCardSpec(transparent=False)` resolves `{"$var": "surface"}` cleanly at step 0.

### 4.5 Inkscape `pytest-xdist` D-Bus/Config Isolation
- **Root Cause:** `src/media_studio/design.py:341-365` (`query_box`) invokes raw `subprocess.run(["inkscape", ...])` without `fonts.run_inkscape` retry or D-Bus/XDG isolation, causing intermittent `Gio::DBus::Error` SIGABRT crashes (`could not measure the safe area 'safe'`) under parallel `pytest -n auto` CI runs.
- **Design (`src/media_studio/fonts.py`, `src/media_studio/design.py`):**
  - Centralize an Inkscape execution helper setting `DBUS_SESSION_BUS_ADDRESS=""` and an ephemeral per-call `XDG_CONFIG_HOME` / `XDG_CACHE_HOME` inside `tempfile.TemporaryDirectory`, with `Gio::DBus::Error` / SIGABRT retry shared by both `fonts.run_inkscape` and `design.query_box`.

---

## 5. Wave 3: Native Bezier Choreography, Critic Calibration & 3D Device Rigs

### 5.1 Native EffectCraft Bezier Easing & `speed_ramp` Fix (`R2-13`)
- **Root Cause:** `effectcraft_scene_helpers.py:83-199` approximates easing with `<= 24` piecewise-linear `prop.addKey` samples (never emitting EffectCraft's native Bezier commands), and `"speed_ramp"` uses `0.5 * pow(2*u, 0.38)` which stalls near zero velocity mid-beat and triggers `STATIC_DIFF_THRESHOLD`.
- **Design (`src/media_studio/effectcraft_scene_helpers.py`):**
  - Replace the `"speed_ramp"` piecewise power formula with smooth S-curve / exponential acceleration parameters and emit native EffectCraft commands after `prop.addKey`: `keys.select` -> `keys.interpolation` (`"bezier"` or `"continuousBezier"`) -> `keys.setEase` (e.g., `expo_out`: fast launch `outSpeed`/`inInfluence=82%`, smooth settle; `speed_ramp`: smooth cubic/quartic S-curve with `influence=65%` preserving continuous velocity >= 12% through mid-beat; `linear` remains explicit opt-in). Keep `spring` physics via `sample_spring_3d` followed by `continuousBezier` key smoothing.

### 5.2 Narrative Shot Choreography Planner (`R2-12`)
- **Design (`src/media_studio/promo_planner.py`, `promo_v2_helpers.py`, `effectcraft_3d.py`):**
  - Define a canonical **Shot Choreography Matrix** keyed by beat role (`hook`, `problem`, `reveal`, `demo`, `feature`, `proof`, `cta`) rather than falling back to one diagonal `"orbit_dolly"`:
    - `hook`: `"snap_zoom"` (fast exponential push-in on Z axis, zero diagonal drift)
    - `problem`: `"lateral_glide"` (clean horizontal X slide with subtle counter-tilt)
    - `reveal`: `"center_push"` (symmetric optical dolly forward onto emblem)
    - `demo`: `"locked_drift"` (steady subtle 3D parallax preserving UI legibility)
    - `feature`: `"orbital_arc"` (curved horizontal Y-axis arc around hero 3D hardware)
    - `proof`: `"crane_rise"` (vertical Y elevation reveal across metric cards)
    - `cta`: `"calm_settle"` (gentle deceleration to centered lockup)
  - Update `_camera_move_target` (`effectcraft_3d.py`) and `plan_promo()` (`promo_planner.py`) to assign these moves deterministically by beat kind (`composer="v2"`), and allow custom `beat.scene.camera` blocks to reference `preset_move: "<name>"` without hand-writing raw coordinates.

### 5.3 Reading-Hold Calibration (`promo_critique_checks.py`)
- **Design (`src/media_studio/promo_critique_checks.py:29-86`):**
  - Calibrate `promo_critique_checks.py` so intentional Supahub-style typography reading holds (`<= 1.2s` contiguous settle following an active entrance burst) do not trigger false failures when overall motion bursts exist: treat brief post-entrance plateaus (`<= 1.2s`) inside an otherwise dynamic video as valid reading rests while still blocking full-beat static clips (`max_contig > 0.35` or `total_hold > 0.35`, with `1.5s+` dead segments flagged).

### 5.4 Cycles GPU 3D Device Rigs & `effectcraft_scene` Integration (`R2-3`)
- **Design (`src/media_studio/stage_3d.py`, `src/media_studio/stage_3d_devices.py`, `src/media_studio/effectcraft_scene.py`, `schemas/promo-plan-v2.schema.json`):**
  - Whenever `spec.preset_geometry in DEVICE_RIG_PRESETS` (`curved-phone-ui`, `glass-laptop-slab`, `refractive-lens-orbs`), render via `CYCLES` (GPU CUDA when available with CPU fallback, `samples=48`, `film_transparent=True` RGBA PNG), skip the amber luxury-perfume bokeh corridor (`stage_3d.py:290-302` gated strictly on `preset_geometry == "luxury-perfume-flacon"`), fix `curved-phone-ui` bend axis (`deform_axis = 'X'`) with smooth shading and `Generated` UV alignment, and expose `type: "blender_3d"` inside `effectcraft_scene.py` + `schemas/promo-plan-v2.schema.json` so custom scenes invoke `stage_3d` directly.

---

## 6. Wave 4: Design Backends, SoundCraft Timeline, Attribution & Parity

### 6.1 Variant-Driven `PhotoCraft` & `DesignCraft` Backends + `design.py` Split (`R2-4`)
- **Root Cause:** (1) `craft_adapter.py:292-296` appends `--export <out>` *before* `extra_args`, causing `designcraft-cli` (`--scale` / `--pdf-options` before `--export`) to exit `1`; (2) `cli/design.py:147-165` runs blank single-layer stubs for `--backend photocraft|designcraft` while printing hardcoded `verdict: pass`; (3) `src/media_studio/design.py` sits at `643` LOC (`> 600` ceiling).
- **Design:**
  - Add `extra_before_output: bool = False` on `CraftCliDialect` (`craft_adapter.py`) set `True` for `designcraft` so `--scale` and `--pdf-options` precede `--export`.
  - Extract pure design measurement/validation helpers (`contrast_ratio`, `check_contrast`, `check_min_font_size`, `query_box`, `check_overflow`, `check_variant`, `contact_sheet`, `validate_design`) into `src/media_studio/design_checks.py`, re-exporting them from `src/media_studio/design.py` (keeping both files `< 450` LOC and preserving every test monkeypatch target).
  - Update `design.py` + `cli/design.py` so `--backend photocraft` and `--backend designcraft` process every matching `VariantSpec` in `project.design.variants` (rendering variant compositions with project brand colors, typography, headline/subhead, and logo via `PhotoCraftSpec` / `DesignCraftSpec` or variant SVG->PhotoCraft/DesignCraft pipeline), emit real `out/reports/<slug>-design-qc.json` + contact sheets, and fail with non-zero exit if any variant fails checks or writes a blank canvas.

### 6.2 SoundCraft Primary Timeline Mix & `LRA >= 3.0` (`R2-7`)
- **Design (`src/media_studio/promo_v2.py:289-309`):**
  - Pass explicit `master_wav_path = media_dir / "audio-soundcraft-master.wav"` and `stems_dir = media_dir / "stems"` into `soundcraft.build_and_bounce_mix(...)`.
  - When SoundCraft succeeds and writes a non-empty `master_wav_path` (validated for non-zero RMS and finite `loudnorm`), wire it as the primary `audio_path` fed to `build_promo_v2_fcproj` (suppressing duplicate FFmpeg `audio-bgm`/`audio-sfx` stems, while gracefully falling back to FFmpeg stems whenever SoundCraft is unavailable or raises `CraftError`). Record `"audio_engine": "soundcraft" | "ffmpeg"` in `promo-render-meta.json`.

### 6.3 Iconify Attribution, Critique Parity, Telemetry & Docs (`R2-8`, `R2-10`)
- **Iconify (`src/media_studio/sources/iconify.py`):** Extract `author.name`, `author.url`, `license.url`, and build canonical `source_page = f"https://icon-sets.iconify.design/{prefix}/{name}/"` from Iconify's `collections[prefix]` response so `ms assets pull --class svg` produces complete REUSE sidecars with zero missing-credit warnings.
- **Critique Schema & CLI Flags (`src/media_studio/critique.py:318`, `cli/promo.py`, `.agents/skills/multimodal-critic-gate/SKILL.md`):**
  - Accept either `data.get("passed")` or `data.get("ok")` (`passed_flag = bool(data.get("passed") if "passed" in data else data.get("ok", False))`) in `critique.py:318`, and document `"passed": true` + `"ok": true` consistently in `.agents/skills/multimodal-critic-gate/SKILL.md`.
  - Add `--json` and `--out PATH` consistently across `ms promo qc` and `ms promo critique` (`cli/promo.py`).
- **Telemetry & Stale Docs (`promo_v2.py:502,553`, `promo_v2_filmcraft.py:268`, `README.md`):**
  - Return `(output_mp4, render_path)` (or metadata object preserving `FilmCraftRunner` `render_path`) from `export_promo_v2_fcproj` into `promo_v2.py` -> `video.qc_report(..., render_path=...)` so `promo-qc` and `promo-render-meta.json` report `"gpu"` or `"cpu"` accurately.
  - Refresh `README.md` lines 22-24 so prose matches the Promo v2 + Craft Suite table without referencing retired Phase 1 MLT as the primary video path.

### 6.4 Live Binary `@pytest.mark.engine` Verification Suite
- **Design (`pyproject.toml`, `tests/test_engines_live.py`):**
  - Register `engine: requires live local Craft/Blender CLI binaries` in `pyproject.toml` markers (running locally when binaries exist via `shutil.which(...)` skipif guards; skipping cleanly on headless GitHub runners lacking Storytold Craft CLIs).
  - Add direct live-binary tests covering: (1) `continuous_world` multi-beat keyframe delta at `t > t_offset`; (2) `html_motion` `prores_ks` import + non-blank frame render inside `effectcraft-cli`; (3) `effectcraft_scene_helpers` native `keys.interpolation` / `keys.setEase` query verification; (4) `figcraft-cli` `transparent=False` opaque card render; (5) `designcraft-cli` `--scale` + `--pdf-options` + `--export`; (6) `photocraft-cli` variant render; and (7) `soundcraft-cli` `.scraft` bounce to non-silent WAV.

---

## 7. Governance, Verification & Rollout

1. **Pre-PR Gates:** Every wave runs `ruff check .`, `ruff format --check .`, `pytest -q`, `python3 scripts/check_module_loc.py`, `python3 scripts/doc_drift_check.py --check`, `python3 scripts/sync_backlog_status.py --check`, and full `python3 scripts/verify_pipeline.py` (blocking vulture dead-code scan).
2. **Documentation Contract Alignment:** Update `docs/ARCHITECTURE.md` alongside code changes (`src/media_studio/**` triggers `doc_drift_check.py`) to reflect `design_checks.py`, native Bezier choreography, Cycles device rigs, and SoundCraft primary audio routing.
3. **Post-Implementation Validation:** Run `pytest -m engine -v` locally against all installed binaries and execute a clean-room `ms promo render` smoke check verifying `render_path != "unknown"`, `audio_engine == "soundcraft"`, non-blank `html_video`, and zero freezes under `continuous_world`.

